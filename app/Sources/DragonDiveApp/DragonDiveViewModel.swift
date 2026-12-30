import AppKit
import ApplicationServices
import AVFoundation
import Combine
import CoreGraphics
import Foundation
import DragonDiveKit
import SwiftUI

/// Central `@MainActor` state store driving the Floating Bar, Menu Bar, Settings, History,
/// OverlayController, BrainLauncher, and SkydiveSessionClient.
@MainActor
final class DragonDiveViewModel: ObservableObject {
    private let defaults = UserDefaults.standard
    private var llmKeyAccount: String {
        let scope = ModelPreset.account(url: llmBaseURL, dialect: llmDialect)
        return defaults.string(forKey: "ms.legacyLLMScope") == scope ? "vision_llm_api_key" : scope
    }
    private var activeAccount = ""
    private var activeHasKey = false
    @Published private(set) var presetID = "custom"
    private var editRevision = 0
    private let asrKeyAccount = "remote_asr_api_key"

    let brainLauncher = BrainLauncher()
    let session: SkydiveSessionClient
    let overlay = OverlayController()
    let hotkeys = GlobalHotkeyMonitor()

    // Connection & live runtime state
    @Published var connection: ConnectionStatus = .offline
    @Published var connectionNote: String? = nil
    @Published var phase: AgentPhase = .idle
    @Published var phaseLabel: String = "Listening"
    @Published var phaseDetail: String? = nil
    @Published var liveEnabled: Bool = true
    @Published var isSpeaking: Bool = false
    @Published var micLevel: Float = 0
    @Published var micPickup: MicPickup {
        didSet {
            defaults.set(micPickup.rawValue, forKey: "ms.micPickup")
            session.micCapture.setPickup(micPickup)
        }
    }
    @Published private(set) var micModeName = "未启用"

    func showMicModes() {
        AVCaptureDevice.showSystemUserInterface(.microphoneModes)
    }
    @Published var draftText: String = ""
    @Published var bubble: LiveBubble? = nil
    @Published var tasks: [TaskRecord] = []
    var activeTasks: [TaskRecord] {
        tasks.filter(\.isActive).sorted { ($0.cursorID ?? -1) < ($1.cursorID ?? -1) }
    }
    var activeTask: TaskRecord? { tasks.first(where: \.isActive) }
    @Published var selectedCursor: Int?
    @Published var lastFinished: TaskRecord?
    private var finishDismiss: Task<Void, Never>?

    func occupied(_ cursor: Int) -> Bool {
        tasks.contains { $0.isActive && ($0.cursorID ?? 0) == cursor }
    }

    // Persisted configuration
    @Published var brainWSURL: String {
        didSet { defaults.set(brainWSURL, forKey: "ms.brainWSURL") }
    }
    @Published var driveMode: Bool {
        didSet {
            defaults.set(driveMode, forKey: "ms.driveMode")
            session.setDriveMode(driveMode)
            refreshPermissions()
        }
    }
    @Published var letModelSeeOwnWindow: Bool {
        didSet {
            defaults.set(letModelSeeOwnWindow, forKey: "ms.seeOwnWindow")
            session.setIncludeOwnWindows(letModelSeeOwnWindow)
            overlay.setVisibleToCapture(letModelSeeOwnWindow)
        }
    }
    @Published var routeRepliesToCaptions: Bool {
        didSet {
            defaults.set(routeRepliesToCaptions, forKey: "ms.routeCaptions")
            overlay.model.routeRepliesToCaptions = routeRepliesToCaptions
        }
    }
    @Published var virtualCursorEnabled: Bool {
        didSet {
            defaults.set(virtualCursorEnabled, forKey: "ms.virtualCursor")
            overlay.virtualCursorEnabled = virtualCursorEnabled
            if !virtualCursorEnabled {
                overlay.hideVirtualCursor()
            } else if overlay.virtualCursorsPersistent {
                overlay.presentVirtualCursors()
            }
        }
    }
    @Published var cursorCount: Int {
        didSet {
            let clamped = max(1, min(8, cursorCount))
            if clamped != cursorCount { cursorCount = clamped }
            defaults.set(clamped, forKey: "ms.cursorCount")
            overlay.setVirtualCursorCount(clamped)
        }
    }

    // Vision LLM / Realtime API + ASR API config
    @Published var llmDialect: String = "deepseek" // "deepseek" (HTTP VLM) | "openai_realtime" | "gemini_live"
    @Published var llmBaseURL: String = ""
    @Published var llmModel: String = ""
    @Published var llmTokenInput: String = "" { didSet { editRevision += 1 } }
    @Published var hasSavedLLMToken: Bool = false

    @Published var asrMode: String = "local" // "local" | "http"
    @Published var asrEndpoint: String = "https://api.siliconflow.cn/v1/audio/transcriptions"
    @Published var asrModel: String = "FunAudioLLM/SenseVoiceSmall"
    @Published var asrTokenInput: String = ""
    @Published var hasSavedASRToken: Bool = false

    @Published var configBanner: String? = nil
    @Published var isSavingConfig: Bool = false

    // Multi-device target (macOS Desktop vs Android Phone via ADB)
    @Published var deviceTarget: String = "auto"
    @Published var adbSerial: String = ""
    @Published var adbDevices: [String] = []

    // macOS Permissions snapshot
    @Published var hasScreenPermission: Bool = false
    @Published var hasAccessibilityPermission: Bool = false
    @Published var hasMicPermission: Bool = false
    @Published var micAuthStatus: AVAuthorizationStatus = .notDetermined
    @Published var screenCaptureBlocked: Bool = false
    @Published var micCaptureBlocked: Bool = false
    @Published var micSilentWarning: Bool = false
    @Published var accessibilityBlocked: Bool = false
    @Published var permissionBannerDismissed: Bool = false

    private var bubbleDismissWork: DispatchWorkItem?
    private var permissionTimer: Timer?
    private var lastScreenRetryAt: Date = .distantPast
    private var cancellables = Set<AnyCancellable>()
    var onToggleBarRequested: (() -> Void)?

    init() {
        let savedWS = defaults.string(forKey: "ms.brainWSURL") ?? DragonDiveConstants.defaultBrainWSURL
        self.brainWSURL = savedWS
        self.micPickup = MicPickup(rawValue: defaults.string(forKey: "ms.micPickup") ?? "") ?? .near
        self.driveMode = defaults.object(forKey: "ms.driveMode") == nil ? true : defaults.bool(forKey: "ms.driveMode")
        self.letModelSeeOwnWindow = defaults.bool(forKey: "ms.seeOwnWindow")
        self.routeRepliesToCaptions = defaults.bool(forKey: "ms.routeCaptions")
        self.virtualCursorEnabled = defaults.object(forKey: "ms.virtualCursor") == nil ? true : defaults.bool(forKey: "ms.virtualCursor")
        self.cursorCount = max(1, min(8, defaults.integer(forKey: "ms.cursorCount") == 0 ? 4 : defaults.integer(forKey: "ms.cursorCount")))
        self.llmDialect = defaults.string(forKey: "ms.saved.llmDialect") ?? "deepseek"
        self.llmBaseURL = defaults.string(forKey: "ms.saved.llmBaseURL") ?? ""
        self.llmModel = defaults.string(forKey: "ms.saved.llmModel") ?? ""
        self.asrMode = defaults.string(forKey: "ms.saved.asrMode") ?? "local"
        self.asrEndpoint = defaults.string(forKey: "ms.saved.asrEndpoint") ?? "https://api.siliconflow.cn/v1/audio/transcriptions"
        self.asrModel = defaults.string(forKey: "ms.saved.asrModel") ?? "FunAudioLLM/SenseVoiceSmall"
        self.hasSavedASRToken = KeychainStore.load(account: asrKeyAccount) != nil

        let url = URL(string: savedWS) ?? URL(string: DragonDiveConstants.defaultBrainWSURL)!
        self.session = SkydiveSessionClient(wsURL: url)
        // Bind the pre-upgrade credential once to its original endpoint.
        if defaults.string(forKey: "ms.legacyLLMScope") == nil, !llmBaseURL.isEmpty,
           KeychainStore.load(account: "vision_llm_api_key") != nil {
            defaults.set(ModelPreset.account(url: llmBaseURL, dialect: llmDialect), forKey: "ms.legacyLLMScope")
        }
        refreshSelection()
        self.session.delegate = self
        self.session.micCapture.setPickup(micPickup)

        overlay.model.routeRepliesToCaptions = routeRepliesToCaptions
        overlay.virtualCursorEnabled = virtualCursorEnabled
        overlay.setVirtualCursorCount(cursorCount)
        overlay.model.objectWillChange
            .sink { [weak self] _ in self?.objectWillChange.send() }
            .store(in: &cancellables)

        NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)
            .merge(with: NotificationCenter.default.publisher(for: NSWindow.didBecomeKeyNotification))
            .sink { [weak self] _ in
                Task { @MainActor [weak self] in
                    self?.pollPermissionsAndRecover()
                }
            }
            .store(in: &cancellables)

        wireHotkeys()
        refreshPermissions()
    }

    var parsedWSURL: URL {
        URL(string: brainWSURL.trimmingCharacters(in: .whitespacesAndNewlines))
            ?? URL(string: DragonDiveConstants.defaultBrainWSURL)!
    }

    func startApp() {
        overlay.install()
        overlay.setVisibleToCapture(letModelSeeOwnWindow)
        hotkeys.start()
        refreshPermissions()
        proactivelyRequestMicIfNeeded()
        proactivelyRequestAccessibilityIfNeeded()
        startPermissionWatchdog()
        bootAndConnect()
    }

    private func proactivelyRequestAccessibilityIfNeeded() {
        guard driveMode, !AXIsProcessTrusted(), !defaults.bool(forKey: "ms.promptedAccessibilityOnce") else { return }
        defaults.set(true, forKey: "ms.promptedAccessibilityOnce")
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.9) { [weak self] in
            guard let self, self.driveMode, !AXIsProcessTrusted() else { return }
            let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
            _ = AXIsProcessTrustedWithOptions(opts)
            self.refreshPermissions()
        }
    }

    /// On fresh macOS installs (`LSUIElement = true`), proactively activate and trigger the native
    /// Microphone TCC prompt immediately instead of waiting for backend WebSocket handshake.
    private func proactivelyRequestMicIfNeeded() {
        guard liveEnabled, AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            guard let self else { return }
            guard AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else {
                self.refreshPermissions()
                return
            }
            NSApp.activate(ignoringOtherApps: true)
            AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    self.refreshPermissions()
                    if granted && self.liveEnabled && self.connection == .connected && !self.session.micCapture.isRunning {
                        self.session.micCapture.start()
                    }
                }
            }
        }
    }

    func shutdown() {
        permissionTimer?.invalidate()
        permissionTimer = nil
        hotkeys.stop()
        session.disconnect()
        brainLauncher.stopIfOwned()
    }

    func bootAndConnect() {
        let wsURL = parsedWSURL
        session.updateEndpoint(wsURL)
        connection = .connecting
        connectionNote = "Starting local runtime..."

        var env: [String: String] = [:]
        if defaults.object(forKey: "ms.cursorCount") != nil {
            env["SKYDIVE_CURSOR_COUNT"] = String(cursorCount)
        }
        if let savedDialect = defaults.string(forKey: "ms.saved.llmDialect"), !savedDialect.isEmpty {
            env["SKYDIVE_DS_LLM_DIALECT"] = savedDialect
        }
        if let savedURL = defaults.string(forKey: "ms.saved.llmBaseURL"), !savedURL.isEmpty {
            env["SKYDIVE_API_BASE_URL"] = savedURL
            env["DRAGONDIVE_MANAGED_LLM"] = "1"
            let scope = ModelPreset.account(url: savedURL, dialect: defaults.string(forKey: "ms.saved.llmDialect") ?? "deepseek")
            let account = defaults.string(forKey: "ms.legacyLLMScope") == scope ? "vision_llm_api_key" : scope
            env["DRAGONDIVE_MODEL_KEY"] = KeychainStore.load(account: account) ?? "-"
        }
        if let savedModel = defaults.string(forKey: "ms.saved.llmModel"), !savedModel.isEmpty {
            env["SKYDIVE_MODEL"] = savedModel
        }
        if let savedASRMode = defaults.string(forKey: "ms.saved.asrMode"), !savedASRMode.isEmpty {
            env["SKYDIVE_ASR_MODE"] = savedASRMode
        }
        if let savedASREndpoint = defaults.string(forKey: "ms.saved.asrEndpoint"), !savedASREndpoint.isEmpty {
            env["SKYDIVE_ASR_URL"] = savedASREndpoint
        }
        if let savedASRModel = defaults.string(forKey: "ms.saved.asrModel"), !savedASRModel.isEmpty {
            env["SKYDIVE_ASR_MODEL"] = savedASRModel
        }
        if let asrTok = KeychainStore.load(account: asrKeyAccount) {
            let cleanAsrTok = Self.sanitizeASCIIIdentifier(asrTok)
            if !cleanAsrTok.isEmpty {
                env["SKYDIVE_ASR_TOKEN"] = cleanAsrTok
            }
        }

        Task {
            let outcome = await brainLauncher.ensureRunning(
                wsURL: wsURL,
                extraEnv: env,
                onProgress: { [weak self] msg in
                    Task { @MainActor [weak self] in self?.connectionNote = msg }
                }
            )
            switch outcome {
            case .alreadyRunning, .started:
                self.connectionNote = nil
                await self.syncConfigFromBackend()
                self.session.connect(
                    liveOn: self.liveEnabled,
                    driveMode: self.driveMode,
                    includeOwnWindows: self.letModelSeeOwnWindow
                )
            case .failed(let msg):
                self.connection = .unreachable
                self.connectionNote = msg
            }
        }
    }

    func syncConfigFromBackend() async {
        Task { await syncDeviceFromBackend(scanADB: false) }
        let revision = editRevision
        guard let cfg = await SkydiveSessionClient.fetchRuntimeConfig(wsURL: parsedWSURL),
              revision == editRevision, !isSavingConfig, llmTokenInput.isEmpty else { return }
        llmDialect = cfg.llmDialect
        llmBaseURL = cfg.llmBaseURL
        llmModel = cfg.llmModel
        activeAccount = llmKeyAccount
        activeHasKey = cfg.llmHasToken
        if llmModel == "your-vision-model" && (!activeHasKey || llmBaseURL == "https://api.example.com/v1") {
            selectPreset(ModelPreset.deepSeek.id)
        } else {
            refreshSelection()
        }
        virtualCursorEnabled = cfg.virtualCursor
        cursorCount = max(1, min(8, cfg.cursorCount))
        asrMode = cfg.asrMode
        asrEndpoint = cfg.asrEndpoint
        asrModel = cfg.asrModel
        hasSavedASRToken = cfg.asrHasToken || (KeychainStore.load(account: asrKeyAccount) != nil)
        session.screenCapture.updateCaptureQuality(maxEdge: cfg.captureMaxEdge, jpegQuality: cfg.captureJpegQuality)
    }

    private var backendHTTPBase: URL {
        var comps = URLComponents(url: parsedWSURL, resolvingAgainstBaseURL: false) ?? URLComponents()
        comps.scheme = (comps.scheme == "wss") ? "https" : "http"
        comps.path = ""
        comps.query = nil
        return comps.url ?? URL(string: "http://127.0.0.1:8790")!
    }

    func syncDeviceFromBackend(scanADB: Bool = false) async {
        var comps = URLComponents(url: backendHTTPBase.appendingPathComponent("v1/device"), resolvingAgainstBaseURL: false)
        if scanADB {
            comps?.queryItems = [URLQueryItem(name: "scan_adb", value: "1")]
        }
        guard let url = comps?.url,
              let (data, resp) = try? await URLSession.shared.data(from: url),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let obj = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return }
        let rawTarget = (obj["configured_target"] as? String) ?? "auto"
        self.deviceTarget = (rawTarget == "android") ? "android" : "auto"
        self.adbSerial = (obj["adb_serial"] as? String) ?? ""
        if let devs = obj["adb_devices"] as? [[String: Any]] {
            self.adbDevices = devs.compactMap { $0["serial"] as? String }
        }
    }

    func applyDeviceTarget(target: String? = nil, serial: String? = nil) {
        let chosenTarget = target ?? deviceTarget
        let chosenSerial = serial ?? adbSerial
        deviceTarget = chosenTarget
        adbSerial = chosenSerial
        let url = backendHTTPBase.appendingPathComponent("v1/device")
        Task {
            var req = URLRequest(url: url)
            req.httpMethod = "POST"
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            let body: [String: Any] = ["device_target": chosenTarget, "adb_serial": chosenSerial]
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
            _ = try? await URLSession.shared.data(for: req)
            await syncDeviceFromBackend(scanADB: chosenTarget == "android")
        }
    }

    func openPhoneConsole() {
        let url = backendHTTPBase.appendingPathComponent("console")
        NSWorkspace.shared.open(url)
    }

    private static func sanitizeASCIIIdentifier(_ raw: String) -> String {
        let dashChars: Set<Character> = ["\u{2010}", "\u{2011}", "\u{2012}", "\u{2013}", "\u{2014}", "\u{2015}", "\u{2212}", "\u{FE58}", "\u{FE63}", "\u{FF0D}"]
        var normalized = String(raw.map { dashChars.contains($0) ? "-" : $0 })
        normalized = normalized.replacingOccurrences(of: "：", with: ":").replacingOccurrences(of: "／", with: "/")
        // Strip whitespace, zero-width chars, and stray macOS Option-key characters (e.g. Option+S -> 'ß' \xdf)
        let scalars = normalized.unicodeScalars.filter { $0.value >= 0x21 && $0.value <= 0x7E }
        return String(String.UnicodeScalarView(scalars))
    }

    private func refreshSelection() {
        presetID = ModelPreset.match(url: llmBaseURL, model: llmModel, dialect: llmDialect)?.id ?? "custom"
        refreshKey()
    }

    private func refreshKey() {
        hasSavedLLMToken = (activeAccount == llmKeyAccount && activeHasKey)
            || (BrainLauncher.isLocalURL(parsedWSURL) && KeychainStore.load(account: llmKeyAccount) != nil)
    }

    func selectPreset(_ id: String) {
        guard !isSavingConfig else { return }
        llmTokenInput = ""
        configBanner = nil
        presetID = id
        if let model = ModelPreset.presets.first(where: { $0.id == id }) {
            llmDialect = model.dialect
            llmBaseURL = model.url
            llmModel = model.model
        }
        refreshKey()
    }

    func customEndpoint(_ url: String, dialect: String) {
        guard !isSavingConfig else { return }
        llmTokenInput = ""
        configBanner = nil
        llmDialect = dialect
        llmBaseURL = url
        refreshKey()
    }

    func applyConfig(clearLLMToken: Bool = false, clearASRToken: Bool = false) {
        guard !isSavingConfig else { return }
        let local = BrainLauncher.isLocalURL(parsedWSURL)
        let account = llmKeyAccount
        let newLLMTok = Self.sanitizeASCIIIdentifier(llmTokenInput)
        let newASRTok = Self.sanitizeASCIIIdentifier(asrTokenInput)
        let saved = local ? KeychainStore.load(account: account) : nil
        if clearLLMToken && account != activeAccount {
            KeychainStore.delete(account: account)
            llmTokenInput = ""
            refreshKey()
            configBanner = hasSavedLLMToken ? "清除失败" : "已清除所选模型的密钥"
            return
        }
        let key = newLLMTok.isEmpty ? saved : newLLMTok
        guard llmTokenInput.isEmpty || !newLLMTok.isEmpty || clearLLMToken else {
            configBanner = "请检查 API Key 格式"
            return
        }
        if presetID != "custom" && !clearLLMToken && key == nil && !(account == activeAccount && activeHasKey) {
            configBanner = "请填写所选模型的 API Key"
            return
        }
        let realtime = ["openai_realtime", "gemini_live"].contains(llmDialect)
        guard llmBaseURL == Self.sanitizeASCIIIdentifier(llmBaseURL),
              !Self.sanitizeASCIIIdentifier(llmModel).isEmpty,
              let endpoint = URLComponents(string: llmBaseURL), let host = endpoint.host,
              endpoint.user == nil, endpoint.password == nil, endpoint.query == nil, endpoint.fragment == nil,
              endpoint.scheme == (realtime ? "wss" : "https") ||
                (["localhost","127.0.0.1","::1","[::1]"].contains(host) && endpoint.scheme == (realtime ? "ws" : "http"))
        else { configBanner = "请检查模型名称和安全接口地址"; return }
        llmModel = Self.sanitizeASCIIIdentifier(llmModel)
        asrEndpoint = Self.sanitizeASCIIIdentifier(asrEndpoint)
        asrModel = Self.sanitizeASCIIIdentifier(asrModel)
        isSavingConfig = true
        configBanner = nil
        editRevision += 1
        let effectiveLLMTok = clearLLMToken ? nil : key
        let effectiveASRTok: String? = clearASRToken || newASRTok.isEmpty ? nil : newASRTok
        Task {
            let result = await SkydiveSessionClient.postRuntimeConfig(
                wsURL: parsedWSURL,
                llmDialect: llmDialect,
                llmBaseURL: llmBaseURL,
                llmModel: llmModel,
                llmToken: effectiveLLMTok,
                clearLLMToken: clearLLMToken,
                virtualCursor: virtualCursorEnabled,
                cursorCount: cursorCount,
                multiCursorEnabled: true,
                asrMode: asrMode,
                asrEndpoint: asrEndpoint,
                asrModel: asrModel,
                asrToken: effectiveASRTok,
                clearASRToken: clearASRToken
            )
            self.isSavingConfig = false
            switch result {
            case .success(let updated):
                guard updated.llmBaseURL == self.llmBaseURL.trimmingCharacters(in: CharacterSet(charactersIn: "/")),
                      updated.llmModel == self.llmModel, updated.llmDialect == self.llmDialect else {
                    self.configBanner = "服务端配置不一致，请重新打开设置"
                    return
                }
                if clearLLMToken { KeychainStore.delete(account: account) }
                else if !newLLMTok.isEmpty { KeychainStore.save(account: account, secret: newLLMTok) }
                if clearASRToken { KeychainStore.delete(account: asrKeyAccount) }
                else if !newASRTok.isEmpty { KeychainStore.save(account: asrKeyAccount, secret: newASRTok) }
                self.activeAccount = account
                self.activeHasKey = updated.llmHasToken
                self.llmTokenInput = ""
                self.asrTokenInput = ""
                self.llmDialect = updated.llmDialect
                self.llmBaseURL = updated.llmBaseURL
                self.llmModel = updated.llmModel
                self.virtualCursorEnabled = updated.virtualCursor
                self.cursorCount = max(1, min(8, updated.cursorCount))
                self.asrMode = updated.asrMode
                self.asrEndpoint = updated.asrEndpoint
                self.asrModel = updated.asrModel
                self.hasSavedLLMToken = updated.llmHasToken
                self.hasSavedASRToken = updated.asrHasToken
                self.defaults.set(updated.llmDialect, forKey: "ms.saved.llmDialect")
                self.defaults.set(updated.llmBaseURL, forKey: "ms.saved.llmBaseURL")
                self.defaults.set(updated.llmModel, forKey: "ms.saved.llmModel")
                self.defaults.set(updated.asrMode, forKey: "ms.saved.asrMode")
                self.defaults.set(updated.asrEndpoint, forKey: "ms.saved.asrEndpoint")
                self.defaults.set(updated.asrModel, forKey: "ms.saved.asrModel")
                self.refreshSelection()
                let persisted = KeychainStore.load(account: account)
                if (clearLLMToken && persisted != nil) || (!clearLLMToken && !newLLMTok.isEmpty && persisted != newLLMTok) {
                    self.configBanner = "已应用，本机密钥保存失败"
                } else {
                    self.configBanner = clearLLMToken ? "已清除当前模型的密钥" : "已保存并应用"
                }
            case .failure(let err):
                self.configBanner = "保存失败，\(err.localizedDescription)"
            }
        }
    }

    func toggleLive() {
        setLive(!liveEnabled)
    }

    func setLive(_ enabled: Bool) {
        liveEnabled = enabled
        session.setLive(enabled)
        if !enabled {
            isSpeaking = false
            micLevel = 0
        }
    }

    func changeCursorCount(_ count: Int) {
        guard activeTask == nil, !isSavingConfig, connection == .connected else { return }
        var req = URLRequest(url: SkydiveSessionClient.httpBaseURL(from: parsedWSURL).appendingPathComponent("v1/cursors"))
        req.httpMethod = "POST"
        req.timeoutInterval = 4
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["count": count, "enabled": true])
        isSavingConfig = true
        Task {
            defer { isSavingConfig = false }
            guard let (_, response) = try? await URLSession.shared.data(for: req),
                  (response as? HTTPURLResponse)?.statusCode == 200 else {
                presentBubble(LiveBubble(text: "鼠标数量未能更新，请检查连接。"), autoDismissAfter: 5)
                return
            }
            cursorCount = count
            selectedCursor = nil
        }
    }

    func submitDraft() {
        let text = draftText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, connection == .connected else { return }
        if let cursor = selectedCursor {
            guard cursor < cursorCount, !occupied(cursor) else {
                selectedCursor = nil
                return
            }
            session.sendText("M\(cursor + 1): \(text)")
            selectedCursor = nil
        } else {
            session.sendText(text)
        }
        draftText = ""
    }

    func stopCurrentTask(scope: String = "user") {
        session.sendStop(scope: scope)
        if scope == "escape" {
            liveEnabled = false
            isSpeaking = false
        }
    }

    func dismissBubble() {
        bubbleDismissWork?.cancel()
        bubble = nil
    }

    func rerunTask(_ task: TaskRecord) {
        session.sendTaskAction("task.activate", taskId: task.id)
    }

    func dismissTask(_ task: TaskRecord) {
        session.sendTaskAction("task.dismiss", taskId: task.id)
    }

    func clearCompletedTasks() {
        tasks.removeAll { !$0.isActive }
    }

    func refreshPermissions() {
        hasScreenPermission = CGPreflightScreenCaptureAccess()
        hasAccessibilityPermission = AXIsProcessTrusted()
        micAuthStatus = AVCaptureDevice.authorizationStatus(for: .audio)
        hasMicPermission = (micAuthStatus == .authorized)
        screenCaptureBlocked = !hasScreenPermission || session.screenCapture.permissionDenied
        if session.micCapture.isRunning && liveEnabled {
            switch AVCaptureDevice.activeMicrophoneMode {
            case .voiceIsolation: micModeName = "语音突显"
            case .wideSpectrum: micModeName = "宽谱"
            case .standard: micModeName = "标准"
            @unknown default: micModeName = "其他"
            }
        } else {
            micModeName = "未启用"
        }
        micCaptureBlocked = liveEnabled && !hasMicPermission
        micSilentWarning = liveEnabled && hasMicPermission && session.micCapture.isDeliveringZeroSilence
        accessibilityBlocked = driveMode && !hasAccessibilityPermission
        if !screenCaptureBlocked && !micCaptureBlocked && !micSilentWarning && !accessibilityBlocked {
            permissionBannerDismissed = false
        }
    }

    func dismissPermissionBanner() {
        permissionBannerDismissed = true
    }

    func retryMicCapture() {
        session.micCapture.stop()
        if liveEnabled && hasMicPermission {
            session.micCapture.start()
        }
        refreshPermissions()
    }

    private func startPermissionWatchdog() {
        permissionTimer?.invalidate()
        permissionTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.pollPermissionsAndRecover()
            }
        }
    }

    private func pollPermissionsAndRecover() {
        refreshPermissions()
        guard connection == .connected else { return }

        // Only auto-start ScreenCaptureKit when preflight says authorized AND it did not already fail with TCC -3801,
        // so macOS never repeatedly pops the system Screen Recording modal while the user is opening System Settings.
        if hasScreenPermission && !session.screenCapture.permissionDenied && !session.screenCapture.isCapturing &&
            Date().timeIntervalSince(lastScreenRetryAt) >= 4.0 {
            lastScreenRetryAt = Date()
            Task {
                await session.retryScreenCaptureIfNeeded()
                await MainActor.run { self.refreshPermissions() }
            }
        }
        if liveEnabled && hasMicPermission && !session.micCapture.isRunning && !session.micCapture.isRestarting {
            session.micCapture.start()
        }
    }

    func relaunchApp() {
        let bundlePath = Bundle.main.bundleURL.path
        shutdown()
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/sh")
        proc.arguments = ["-c", "sleep 0.65 && /usr/bin/open -n \"$1\"", "--", bundlePath]
        try? proc.run()
        NSApp.terminate(nil)
    }

    func requestScreenPermission() {
        CGRequestScreenCaptureAccess()
        openPrivacyPane("Privacy_ScreenCapture")
    }

    func requestAccessibilityPermission() {
        let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opts)
        openPrivacyPane("Privacy_Accessibility")
    }

    func requestMicPermission() {
        let status = AVCaptureDevice.authorizationStatus(for: .audio)
        switch status {
        case .notDetermined:
            // Activate first so macOS presents the native TCC prompt cleanly without System Settings covering it.
            NSApp.activate(ignoringOtherApps: true)
            AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
                Task { @MainActor [weak self] in
                    guard let self else { return }
                    self.refreshPermissions()
                    if granted && self.liveEnabled && self.connection == .connected {
                        self.session.micCapture.start()
                    } else if !granted {
                        self.openPrivacyPane("Privacy_Microphone")
                    }
                }
            }
        case .denied, .restricted:
            openPrivacyPane("Privacy_Microphone")
        case .authorized:
            retryMicCapture()
        @unknown default:
            openPrivacyPane("Privacy_Microphone")
        }
    }

    func openSoundInputSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Sound-Settings.extension") {
            NSWorkspace.shared.open(url)
        }
    }

    private func openPrivacyPane(_ anchor: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(anchor)") {
            NSWorkspace.shared.open(url)
        }
    }

    private func wireHotkeys() {
        hotkeys.onToggleVoiceMute = { [weak self] in
            Task { @MainActor [weak self] in self?.toggleLive() }
        }
        hotkeys.onToggleFloatingBar = { [weak self] in
            Task { @MainActor [weak self] in self?.onToggleBarRequested?() }
        }
        hotkeys.onToggleDrawMode = { [weak self] in
            Task { @MainActor [weak self] in self?.overlay.toggleDrawMode() }
        }
        hotkeys.onEscapePressed = { [weak self] isDouble in
            Task { @MainActor in
                guard let self else { return }
                if self.overlay.handlesEscape && !isDouble {
                    self.overlay.clearInk()
                }
                if self.activeTask != nil || self.phase == .working || isDouble {
                    self.stopCurrentTask(scope: isDouble ? "escape" : "key_esc")
                }
            }
        }
    }

    private func presentBubble(_ newBubble: LiveBubble, autoDismissAfter seconds: Double?) {
        bubbleDismissWork?.cancel()
        bubble = newBubble
        if let seconds {
            let work = DispatchWorkItem { [weak self] in
                if self?.bubble?.id == newBubble.id {
                    self?.bubble = nil
                }
            }
            bubbleDismissWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
        }
    }
}

// MARK: - SkydiveSessionDelegate

extension DragonDiveViewModel: SkydiveSessionDelegate {
    nonisolated func sessionDidChangeConnection(_ status: ConnectionStatus, detail: String?) {
        Task { @MainActor in
            self.connection = status
            self.connectionNote = (status == .connected) ? nil : detail
            if status == .connected {
                await self.syncConfigFromBackend()
            } else {
                self.selectedCursor = nil
                self.lastFinished = nil
                self.phase = .idle
                for i in self.tasks.indices where self.tasks[i].isActive {
                    self.tasks[i].state = "stopped"
                    self.tasks[i].outcome = "disconnect"
                }
            }
        }
    }

    nonisolated func sessionDidUpdatePhase(_ phase: AgentPhase, label: String, detail: String?) {
        Task { @MainActor in
            self.phase = phase
            self.phaseLabel = detail?.isEmpty == false ? detail! : label
            self.phaseDetail = detail
        }
    }

    nonisolated func sessionDidChangeLiveState(_ on: Bool, provider: String?) {
        Task { @MainActor in
            self.liveEnabled = on
            if !on {
                self.isSpeaking = false
                self.micLevel = 0
            }
        }
    }

    nonisolated func sessionDidUpdateVoiceActivity(speaking: Bool) {
        Task { @MainActor in
            self.isSpeaking = speaking
        }
    }

    nonisolated func sessionDidReceiveTranscript(_ text: String, final: Bool) {
        Task { @MainActor in
            let useCaption = self.routeRepliesToCaptions && text.count <= 140
            if useCaption {
                self.overlay.showCaption(text, ttlMs: final ? 4500 : nil, isTranscript: true)
            }
            self.presentBubble(
                LiveBubble(text: text, isTranscript: true, isFinal: final, usesScreenCaption: useCaption),
                autoDismissAfter: final ? 5.0 : nil
            )
        }
    }

    nonisolated func sessionDidReceiveReply(_ text: String) {
        Task { @MainActor in
            let useCaption = self.routeRepliesToCaptions && text.count <= 180
            if useCaption {
                self.overlay.showCaption(text, ttlMs: 8000, isTranscript: false)
            }
            self.presentBubble(
                LiveBubble(text: text, isTranscript: false, isFinal: true, usesScreenCaption: useCaption),
                autoDismissAfter: text.count > 160 ? nil : 12.0
            )
        }
    }

    nonisolated func sessionDidReceiveInk(_ instruction: InkDrawInstruction) {
        Task { @MainActor in
            self.overlay.applyInk(instruction)
        }
    }

    nonisolated func sessionDidUpdateTask(_ task: TaskRecord) {
        Task { @MainActor in
            var updated = task
            if let idx = self.tasks.firstIndex(where: { $0.id == task.id }) {
                let old = self.tasks.remove(at: idx)
                if old.isActive { updated.startedAt = old.startedAt }
            }
            self.tasks.insert(updated, at: 0)
            if self.tasks.count > 60, let i = self.tasks.lastIndex(where: { !$0.isActive }) {
                self.tasks.remove(at: i)
            }
            if !task.isActive {
                self.finishDismiss?.cancel()
                self.lastFinished = updated
                self.finishDismiss = Task { @MainActor [weak self] in
                    try? await Task.sleep(nanoseconds: 5_000_000_000)
                    if !Task.isCancelled { self?.lastFinished = nil }
                }
            }
        }
    }

    nonisolated func sessionDidExecuteClick(atDisplayPoint point: CGPoint) {
        Task { @MainActor in
            self.overlay.showClickRipple(atDisplayPoint: point)
        }
    }

    nonisolated func sessionDidMoveVirtualCursor(atDisplayPoint point: CGPoint, verb: String) {
        Task { @MainActor in
            self.overlay.showVirtualCursor(atDisplayPoint: point, verb: verb)
        }
    }

    nonisolated func sessionDidMoveVirtualCursor(
        cursorId: Int,
        label: String,
        colorHex: Int,
        atDisplayPoint point: CGPoint,
        verb: String
    ) {
        Task { @MainActor in
            self.overlay.showVirtualCursor(cursorId: cursorId, label: label, colorHex: colorHex, atDisplayPoint: point, verb: verb)
        }
    }

    nonisolated func sessionDidSelectDisplay(_ displayId: CGDirectDisplayID) {
        Task { @MainActor in
            self.overlay.setActiveDisplay(displayId)
        }
    }

    nonisolated func sessionDidUpdateCursorCount(_ count: Int, enabled: Bool) {
        Task { @MainActor in
            if enabled { self.cursorCount = count }
            self.overlay.virtualCursorEnabled = enabled && self.virtualCursorEnabled
        }
    }

    nonisolated func sessionDidUpdateMicLevel(_ level: Float) {
        Task { @MainActor in
            self.micLevel = level
        }
    }

    nonisolated func sessionDidReceiveError(code: String, message: String) {
        Task { @MainActor in
            self.refreshPermissions()
            if code == "screen" || code == "mic" {
                // Keep the compact permission strip visible rather than spamming transient toast bubbles
                return
            }
            let cleanMsg = message.trimmingCharacters(in: .whitespacesAndNewlines)
            self.presentBubble(
                LiveBubble(text: cleanMsg.isEmpty ? "Request failed" : cleanMsg, isTranscript: false, isFinal: true, usesScreenCaption: false),
                autoDismissAfter: 9.0
            )
        }
    }
}
