import AppKit
import DragonDiveKit
import SwiftUI

/// Shared by the floating drawer and Settings. Never delete on the first click.
struct ClearModelKeyButton: View {
    @ObservedObject var vm: DragonDiveViewModel
    @State private var confirming = false

    var body: some View {
        Button("清除") { confirming = true }
            .disabled(vm.isSavingConfig)
            .alert("清除模型 API Key？", isPresented: $confirming) {
                Button("取消", role: .cancel) {}
                Button("清除密钥", role: .destructive) { vm.applyConfig(clearLLMToken: true) }
            } message: {
                Text("仅清除所选服务的密钥，其他服务的密钥会保留。")
            }
    }
}

struct ModelPicker: View {
    @ObservedObject var vm: DragonDiveViewModel

    var body: some View {
        Picker("模型", selection: Binding(get: { vm.presetID }, set: vm.selectPreset)) {
            ForEach([true, false], id: \.self) { domestic in
                Section(domestic ? "国内" : "国际") {
                    ForEach(ModelPreset.presets.filter { $0.domestic == domestic }) { preset in
                        Text(preset.title).tag(preset.id)
                    }
                }
            }
            Divider()
            Text("自定义接口").tag("custom")
        }
        .pickerStyle(.menu)
        .disabled(vm.isSavingConfig)
    }
}

struct ModelKeyField: View {
    @ObservedObject var vm: DragonDiveViewModel

    var body: some View {
        HStack(spacing: 6) {
            SecureField(vm.hasSavedLLMToken ? "已配置，留空沿用" : "填写所选服务的 API Key", text: $vm.llmTokenInput)
                .font(.system(.body, design: .monospaced))
                .textFieldStyle(.roundedBorder)
            if vm.hasSavedLLMToken {
                Image(systemName: "checkmark.circle.fill").foregroundStyle(MSDesign.emerald)
                ClearModelKeyButton(vm: vm)
            }
        }
        .disabled(vm.isSavingConfig)
    }
}

struct CustomModelFields: View {
    @ObservedObject var vm: DragonDiveViewModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Picker("协议", selection: Binding(get: { vm.llmDialect }, set: { dialect in
                vm.customEndpoint("", dialect: dialect)
                vm.llmModel = ""
            })) {
                Text("OpenAI 兼容").tag("openai")
                Text("本地模板").tag("deepseek")
                Text("OpenAI Realtime").tag("openai_realtime")
                Text("Gemini Live").tag("gemini_live")
            }.pickerStyle(.menu)
            TextField("接口地址（HTTPS 或 WSS）", text: Binding(get: { vm.llmBaseURL },
                set: { vm.customEndpoint($0, dialect: vm.llmDialect) }))
            TextField("模型 ID", text: $vm.llmModel)
        }.textFieldStyle(.roundedBorder).disabled(vm.isSavingConfig)
    }
}

struct SettingsWindowView: View {
    @ObservedObject var vm: DragonDiveViewModel

    enum SectionTab: String, CaseIterable, Identifiable {
        case api = "API & Model"
        case general = "General"
        case permissions = "Permissions"
        case shortcuts = "Shortcuts"

        var id: String { rawValue }
        var icon: (String, Color) {
            switch self {
            case .api: return ("key.horizontal.fill", MSDesign.sky)
            case .general: return ("gearshape.fill", .gray)
            case .permissions: return ("lock.fill", MSDesign.emerald)
            case .shortcuts: return ("command", .gray)
            }
        }
    }

    @State private var selectedTab: SectionTab? = .api

    var body: some View {
        NavigationSplitView {
            List(SectionTab.allCases, selection: $selectedTab) { tab in
                Label {
                    Text(tab.rawValue).font(.system(size: 13))
                } icon: {
                    Image(systemName: tab.icon.0)
                        .font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(.white)
                        .frame(width: 20, height: 20)
                        .background(RoundedRectangle(cornerRadius: 5).fill(tab.icon.1.opacity(0.85)))
                }
                .tag(tab)
            }
            .navigationSplitViewColumnWidth(170)
        } detail: {
            Group {
                switch selectedTab ?? .api {
                case .api: apiTab
                case .general: generalTab
                case .permissions: permissionsTab
                case .shortcuts: shortcutsTab
                }
            }
            .formStyle(.grouped)
            .toggleStyle(IndigoSwitchStyle())
        }
        .tint(MSDesign.indigo)
        .frame(width: 680, height: 500)
        .onAppear {
            vm.refreshPermissions()
            Task { await vm.syncConfigFromBackend() }
        }
    }

    private var apiTab: some View {
        Form {
            Section("模型与密钥") {
                ModelPicker(vm: vm)
                if vm.presetID == "custom" {
                    CustomModelFields(vm: vm)
                } else {
                    Text(vm.llmBaseURL).font(.caption.monospaced()).foregroundStyle(.secondary)
                }
                ModelKeyField(vm: vm)
                Text("各服务独立保存密钥。执行任务时，指令和所需截图会发给所选服务。")
                    .font(.caption).foregroundStyle(.secondary)
            }

            Section("Speech Recognition") {
                Picker("Engine", selection: $vm.asrMode) {
                    Text("Local").tag("local")
                    Text("Custom API").tag("http")
                }
                .pickerStyle(.segmented)

                if vm.asrMode == "local" {
                    Text("On-device speech recognition — works offline with no API key required.")
                        .font(.callout)
                        .foregroundStyle(.secondary)
                } else {
                    TextField("ASR Endpoint", text: $vm.asrEndpoint)
                        .font(.system(.body, design: .monospaced))
                    TextField("ASR Model", text: $vm.asrModel)
                        .font(.system(.body, design: .monospaced))
                    HStack {
                        SecureField(
                            vm.hasSavedASRToken ? "Saved (enter to replace)" : "API Key",
                            text: $vm.asrTokenInput
                        )
                        .font(.system(.body, design: .monospaced))
                        if vm.hasSavedASRToken {
                            Button("Clear") { vm.applyConfig(clearASRToken: true) }
                        }
                    }
                }
            }

            Section {
                HStack {
                    if let banner = vm.configBanner {
                        Text(banner)
                            .foregroundStyle((banner == "已保存并应用" || banner.hasPrefix("已清除")) ? .green : .red)
                    }
                    Spacer()
                    Button(vm.isSavingConfig ? "应用中…" : "保存并应用") {
                        vm.applyConfig()
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(vm.isSavingConfig)
                }
            }
        }
    }

    private var generalTab: some View {
        Form {
            Section("麦克风收音") {
                Picker("近讲过滤", selection: $vm.micPickup) {
                    Text("关闭").tag(MicPickup.standard)
                    Text("轻度").tag(MicPickup.gentle)
                    Text("近讲").tag(MicPickup.near)
                    Text("严格").tag(MicPickup.strict)
                }
                .pickerStyle(.segmented)
                if vm.liveEnabled && vm.session.micCapture.isRunning {
                    HStack {
                        Text("输入音量")
                        ProgressView(value: Double(vm.micLevel), total: 1)
                            .frame(maxWidth: 160)
                        Spacer()
                        Text(vm.micPickup == .standard ? "未过滤" :
                             (vm.session.micCapture.isPickupOpen ? "声音通过" : "正在过滤"))
                            .foregroundStyle(.secondary)
                    }
                }
                HStack {
                    Text("系统模式 · " + vm.micModeName)
                    Spacer()
                    Button("打开麦克风模式") { vm.showMicModes() }
                }
                Text("建议选择系统的“语音突显”。周围说话仍会触发时选“严格”，轻声说话容易漏听时选“轻度”。近讲过滤按音量判断，不能完全隔离侧面人声。")
                    .font(.callout)
                    .foregroundStyle(.secondary)
            }

            Section("Runtime Connection") {
                TextField("Backend WebSocket URL", text: $vm.brainWSURL)
                    .font(.system(.body, design: .monospaced))
                HStack {
                    Text("Status: \(vm.connection.rawValue.capitalized)")
                        .foregroundStyle(.secondary)
                    Spacer()
                    Button("Reconnect") { vm.bootAndConnect() }
                }
            }

            Section("Control Target (Desktop & Phone)") {
                Picker("Target Device", selection: Binding(
                    get: { vm.deviceTarget },
                    set: { vm.applyDeviceTarget(target: $0) }
                )) {
                    Text("macOS Desktop").tag("auto")
                    Text("Android Phone (ADB)").tag("android")
                }
                .pickerStyle(.segmented)

                if vm.deviceTarget == "android" {
                    HStack {
                        TextField("ADB Serial (blank = auto first USB/Wi-Fi phone)", text: $vm.adbSerial)
                            .font(.system(.body, design: .monospaced))
                            .onSubmit { vm.applyDeviceTarget() }
                        Button("Refresh ADB") {
                            Task { await vm.syncDeviceFromBackend(scanADB: true) }
                        }
                        Button("Open Live Phone Mirror") {
                            vm.openPhoneConsole()
                        }
                        .buttonStyle(.borderedProminent)
                    }
                    if !vm.adbDevices.isEmpty {
                        Text("Detected ADB devices: \(vm.adbDevices.joined(separator: ", "))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    } else {
                        Text("Connect an Android phone with USB Debugging enabled (or `adb connect <ip>:5555`). Speak into your Mac mic to control the phone.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section("Behavior") {
                Toggle("Allow desktop control (Drive mode)", isOn: $vm.driveMode)
                Toggle("Show virtual AI cursor overlay", isOn: $vm.virtualCursorEnabled)
                Stepper(value: Binding(get: { vm.cursorCount }, set: vm.changeCursorCount), in: 1...8) {
                    HStack {
                        Text("Virtual mouse count")
                        Spacer()
                        Text("\(vm.cursorCount)")
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                    }
                }
                .disabled(vm.activeTask != nil || vm.isSavingConfig)
                Text("在悬浮栏的任务列表中选择 M1–M8 分配工作。任务可同时分析，点击和输入依次执行。")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                Toggle("Route short replies & transcripts to bottom captions", isOn: $vm.routeRepliesToCaptions)
                Toggle("Let model see DragonDive's own windows", isOn: $vm.letModelSeeOwnWindow)
            }
        }
    }

    private var permissionsTab: some View {
        Form {
            Section("macOS Privacy & Security") {
                permissionRow(
                    title: "Screen Recording",
                    detail: "Required for live vision context and proactive screen watch.",
                    granted: vm.hasScreenPermission,
                    action: { vm.requestScreenPermission() }
                )
                permissionRow(
                    title: "Accessibility",
                    detail: "Required to click, type, scroll, and execute shortcuts on macOS.",
                    granted: vm.hasAccessibilityPermission,
                    action: { vm.requestAccessibilityPermission() }
                )
                permissionRow(
                    title: "Microphone",
                    detail: "Required for 7×24 real-time streaming voice input.",
                    granted: vm.hasMicPermission,
                    action: { vm.requestMicPermission() }
                )
            }

            Section {
                HStack(spacing: 12) {
                    Button("Refresh Status") {
                        vm.refreshPermissions()
                    }
                    Button("Relaunch App") {
                        vm.relaunchApp()
                    }
                }
                Text("Tip: After replacing DragonDive with a newer build, if a switch in System Settings already shows ON but isn't recognized, select DragonDive, click '−' to remove it, then '+' to re-add it.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private func permissionRow(title: String, detail: String, granted: Bool, action: @escaping () -> Void) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.headline)
                Text(detail).font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if granted {
                Label("Granted", systemImage: "checkmark.circle.fill")
                    .foregroundStyle(.green)
            } else {
                Button("Grant…", action: action)
                    .buttonStyle(.borderedProminent)
            }
        }
    }

    private var shortcutsTab: some View {
        Form {
            Section("Global Shortcuts") {
                shortcutRow("⌃Space", "Mute / resume 7×24 live voice listening")
                shortcutRow("⌥Space", "Show or hide the Floating Companion Bar")
                shortcutRow("⌥D", "Toggle interactive Metal screen drawing mode")
                shortcutRow("Esc", "Clear screen ink / stop the current task")
                shortcutRow("Esc × 2", "Pause 7×24 voice & screen watch immediately")
            }
        }
    }

    private func shortcutRow(_ keys: String, _ desc: String) -> some View {
        HStack {
            Text(keys)
                .font(.system(.body, design: .monospaced).weight(.semibold))
                .frame(width: 90, alignment: .leading)
            Text(desc)
                .foregroundStyle(.secondary)
        }
    }
}
