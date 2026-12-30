import AppKit
import CoreGraphics
import Foundation
import Testing
@testable import DragonDiveKit

@Suite("DragonDiveKit Clean-Room Tests")
struct DragonDiveKitTests {
    @Test("Named fields distinguish adjacent labels and reject unknown bindings")
    func namedField() {
        #expect(EditableFields.normalize("* 控件名称： ") == "控件名称")
        #expect(EditableFields.normalize("模板名称") != EditableFields.normalize("控件名称"))
        #expect(EditableFields().consume("not-issued") == nil)
        #expect(EditableFields.labels(Data(), names: ["控件名称"]).isEmpty)
    }

    @Test("Field requests use the screen containing the front window")
    func frontScreen() {
        let id = CGMainDisplayID()
        #expect(ScreenCaptureEngine.frontDisplay("22:1:0,0,320,180", displays: [id]) == id)
        for invalid in ["unknown", "2:3:0,0,,222,44", "1:2:0,0,0,10", "1:2:0,0,NaN,1"] {
            #expect(ScreenCaptureEngine.frontDisplay(invalid, displays: [id]) == nil)
        }
    }

    @Test("Local and Python Escape actions never cancel a task or clear ink")
    func escapeOrigin() {
        for tag: Int64 in [DragonDiveConstants.syntheticEventTag, 0x534B5944, 0x05C7D1FE] {
            #expect(!DragonDiveConstants.isStopEscape(keyCode: 53, isRepeat: false, sourceTag: tag))
        }
        #expect(DragonDiveConstants.isStopEscape(keyCode: 53, isRepeat: false, sourceTag: 0))
        #expect(DragonDiveConstants.isStopEscape(keyCode: 53, isRepeat: false, sourceTag: nil))
        #expect(!DragonDiveConstants.isStopEscape(keyCode: 53, isRepeat: true, sourceTag: 0))
        #expect(!DragonDiveConstants.isStopEscape(keyCode: 0, isRepeat: false, sourceTag: 0))
    }


    @Test("Stop reasons stay visible and unfinished input never reaches Quartz")
    func interruptedTask() {
        let task = TaskRecord(id: "1", title: "表格", state: "stopped", outcome: "cancelled", reason: "user_esc")
        #expect(task.statusText.contains("Esc"))
        #expect(QuartzActionExecutor.parse(line: #"type "日期\t产品\n今天\t牛"#) == nil)
    }

    @Test("Icon targeting refines only the hit control and rejects a label mismatch")
    func iconRefinement() {
        let point = CGPoint(x: 111, y: 103)
        let rect = CGRect(x: 100, y: 100, width: 24, height: 24)
        #expect(QuartzActionExecutor.buttonPoint(point, rect: rect, role: "AXButton", names: ["插入图表"], expected: "插入图表") == CGPoint(x: 112, y: 112))
        #expect(QuartzActionExecutor.buttonPoint(point, rect: rect, role: "AXButton", names: ["不保存"], expected: "保存") == nil)
        #expect(QuartzActionExecutor.buttonPoint(point, rect: rect, role: "AXCell", names: [], expected: nil) == point)
        let outside = CGPoint(x: 99, y: 112)
        #expect(QuartzActionExecutor.buttonPoint(outside, rect: rect, role: "AXButton", names: [], expected: nil) == outside)
    }

    @Test("Named actions require an enabled control with an exact accessible title")
    func namedTarget() {
        let p = CGPoint(x: 30, y: 20)
        let box = CGRect(x: 10, y: 10, width: 40, height: 20)
        #expect(QuartzActionExecutor.buttonPoint(p, rect: box, role: "AXButton", names: [], expected: "Save") == nil)
        #expect(QuartzActionExecutor.buttonPoint(p, rect: box, role: "AXButton", names: ["Save"], expected: "Save", enabled: false) == nil)
        #expect(QuartzActionExecutor.buttonPoint(.zero, rect: box, role: "AXButton", names: ["Save"], expected: "Save") == nil)
        #expect(QuartzActionExecutor.buttonPoint(p, rect: box, role: "AXGroup", names: ["Save"], expected: "Save") == nil)
        #expect(QuartzActionExecutor.buttonPoint(p, rect: box, role: "AXLink", names: ["  Save "], expected: "save") == p)
    }

    @Test("A different document or moved window invalidates the planning frame")
    func windowGuard() {
        let c = IncomingCommand(cmdId: "1", line: "click 20 30", frameSeq: 1, mode: "drive",
                                displayId: 1, expectedApp: "test", expectedWindow: "7:1:0,0,600,480")
        #expect(DesktopFocus(app: "test", window: "7:1:0,0,600,480").mismatch(c) == nil)
        #expect(DesktopFocus(app: "test", window: "7:2:0,0,600,480").mismatch(c) == "window_changed")
        #expect(DesktopFocus(app: "test", window: "7:1:0,5,600,480").mismatch(c) == "window_changed")
        #expect(DesktopFocus(app: "other", window: "7:1:0,0,600,480").mismatch(c) == "foreground_changed")
    }

    @Test("Only one visible matching control can provide a location hint")
    func siblingHint() {
        let screen = CGRect(x: -1200, y: 0, width: 1200, height: 800)
        let r = CGRect(x: -620, y: 190, width: 40, height: 20)
        #expect(QuartzActionExecutor.uniqueHint([r], display: screen) == "target_label_mismatch:hint=5000,2500")
        #expect(QuartzActionExecutor.uniqueHint([r, r], display: screen) == nil)
        #expect(QuartzActionExecutor.uniqueHint([r], display: screen.offsetBy(dx: 1200, dy: 0)) == nil)
    }

    @MainActor
    @Test("Vision reads Chinese and English screen labels and maps them to top-left origin")
    func bilingualScreenLabels() throws {
        let image = NSImage(size: NSSize(width: 640, height: 256), flipped: false) { rect in
            NSColor.white.setFill()
            rect.fill()
            let style: [NSAttributedString.Key: Any] = [
                .font: NSFont.systemFont(ofSize: 40, weight: .semibold),
                .foregroundColor: NSColor.black,
            ]
            ("Export report" as NSString).draw(at: .init(x: 72, y: 90), withAttributes: style)
            ("导出报告" as NSString).draw(at: .init(x: 72, y: 15), withAttributes: style)
            return true
        }
        let tiff = try #require(image.tiffRepresentation)
        let bitmap = try #require(NSBitmapImageRep(data: tiff))
        let jpeg = try #require(bitmap.representation(using: .jpeg, properties: [:]))
        let observations = DesktopObservation.text(in: jpeg)
        let english = try #require(observations.first { ($0["label"] as? String) == "Export report" })
        let chinese = try #require(observations.first { ($0["label"] as? String) == "导出报告" })
        let upper = try #require(english["y"] as? Int)
        let lower = try #require(chinese["y"] as? Int)
        #expect(upper < lower)
    }

    @Test("Retina scaling tolerates rounded captures but rejects a rotated screen")
    func captureGeometry() {
        let bounds = CGRect(x: -1920, y: -1080, width: 1920, height: 1080)
        let frame = CGSize(width: 1600, height: 900)
        #expect(QuartzActionExecutor.compatibleGeometry(frame: frame, display: bounds))
        #expect(QuartzActionExecutor.compatibleGeometry(frame: CGSize(width: 1600, height: 898), display: bounds))
        #expect(!QuartzActionExecutor.compatibleGeometry(frame: CGSize(width: 900, height: 1600), display: bounds))
        #expect(!QuartzActionExecutor.compatibleGeometry(frame: .zero, display: bounds))
        #expect(QuartzActionExecutor.mapToDisplayPoint(x: 800, y: 450, frameSize: frame, displayBounds: bounds) == CGPoint(x: -960, y: -540))
    }

    @Test("Task progress distinguishes mouse assignment, waiting, completion and failures")
    func taskProgress() {
        var task = TaskRecord(id: "a", title: "操作", state: "active", cursorID: 1, stage: "等待桌面", step: 3)
        #expect(task.cursorLabel == "M2")
        #expect(task.statusText == "第 3 步 · 等待桌面")
        task.state = "done"
        #expect(task.statusText == "已完成")
        task.state = "stopped"
        task.outcome = "error"
        #expect(task.statusText == "执行失败")
        task.outcome = "max_steps"
        #expect(task.statusText == "达到步数上限")
    }

    @Test("MediaPacketCodec encodes and decodes big-endian >BdI headers accurately")
    func mediaPacketRoundTrip() {
        let payload = Data([0xDE, 0xAD, 0xBE, 0xEF])
        let encoded = MediaPacketCodec.encode(channel: .jpegFrame, timestamp: 12.345, sequence: 42, payload: payload)
        #expect(encoded.count == 13 + payload.count)

        let decoded = MediaPacketCodec.decodeHeader(encoded)
        #expect(decoded != nil)
        #expect(decoded?.channel == MediaChannel.jpegFrame.rawValue)
        #expect(abs((decoded?.timestamp ?? 0) - 12.345) < 1e-6)
        #expect(decoded?.sequence == 42)
        #expect(encoded.subdata(in: 13..<encoded.count) == payload)
    }

    @Test("BrainLauncher prefers embedded DMG Python, then legacy bootstrap, then brain.json, then ancestor venv")
    func brainLauncherResolutionOrder() {
        let allInOne = BrainLauncher.resolvePlan(
            bundlePath: "/Applications/DragonDive.app",
            supportDir: "/Users/test/Library/Application Support/Skydive-Agent",
            installRecord: nil,
            fileExists: { path in
                path == "/Applications/DragonDive.app/Contents/Resources/backend/config.toml"
                    || path == "/Applications/DragonDive.app/Contents/Resources/backend/python/bin/python3"
            }
        )
        #expect(allInOne?.pythonExecutable == "/Applications/DragonDive.app/Contents/Resources/backend/python/bin/python3")
        #expect(allInOne?.workingDirectory == "/Users/test/Library/Application Support/Skydive-Agent")
        #expect(allInOne?.bootstrapScript == nil)

        let embedded = BrainLauncher.resolvePlan(
            bundlePath: "/Applications/DragonDive.app",
            supportDir: "/Users/test/Library/Application Support/Skydive-Agent",
            installRecord: nil,
            fileExists: { path in
                path == "/Applications/DragonDive.app/Contents/Resources/backend/config.toml"
                    || path == "/Applications/DragonDive.app/Contents/Resources/backend/setup_runtime.sh"
            }
        )
        #expect(embedded?.pythonExecutable == "/Users/test/Library/Application Support/Skydive-Agent/venv/bin/python")
        #expect(embedded?.workingDirectory == "/Users/test/Library/Application Support/Skydive-Agent")
        #expect(embedded?.bootstrapScript == "/Applications/DragonDive.app/Contents/Resources/backend/setup_runtime.sh")

        let record = BrainLauncher.InstallRecord(python: "/repo/.venv/bin/python", root: "/repo")
        let fromRecord = BrainLauncher.resolvePlan(
            bundlePath: "/tmp/Other.app",
            supportDir: "/tmp/support",
            installRecord: record,
            fileExists: { path in
                path == "/repo/.venv/bin/python" || path == "/repo/config.toml"
            }
        )
        #expect(fromRecord?.pythonExecutable == "/repo/.venv/bin/python")
        #expect(fromRecord?.configPath == "/repo/config.toml")
        #expect(fromRecord?.bootstrapScript == nil)
    }

    @Test("TSV wire payload survives paste and restores the prior clipboard unless ownership changed")
    func tablePaste() {
        let board = NSPasteboard.withUniqueName()
        defer { board.releaseGlobally() }
        board.clearContents()
        board.setString("original", forType: .string)
        let tsv = "品名\t数量\n苹果\t12"
        #expect(QuartzActionExecutor.parse(line: #"type "品名\t数量\n苹果\t12""#) == .typeText(tsv))
        let error = QuartzActionExecutor.withTablePaste(tsv, board: board) {
            #expect(board.string(forType: .string) == tsv)
            return nil
        }
        #expect(error == nil)
        #expect(board.string(forType: .string) == "original")
        let changed = QuartzActionExecutor.withTablePaste(tsv, board: board) {
            board.clearContents()
            board.setString("user copy", forType: .string)
            return nil
        }
        #expect(changed == nil)
        #expect(board.string(forType: .string) == "user copy")
        #expect(QuartzActionExecutor.quartzScrollDelta(120) == -120)
        #expect(QuartzActionExecutor.quartzScrollDelta(-120) == 120)
    }

    @Test("QuartzActionExecutor parses all supported wire commands and maps Retina coordinates")
    func wireCommandParsingAndMapping() {
        #expect(QuartzActionExecutor.parse(line: "click 735 478") == .click(x: 735, y: 478, button: "left", clicks: 1))
        #expect(QuartzActionExecutor.parse(line: "click 100 200 right") == .click(x: 100, y: 200, button: "right", clicks: 1))
        #expect(QuartzActionExecutor.parse(line: "double 320 180") == .click(x: 320, y: 180, button: "left", clicks: 2))
        #expect(QuartzActionExecutor.parse(line: "drag 10 20 300 400") == .drag(x1: 10, y1: 20, x2: 300, y2: 400))
        #expect(QuartzActionExecutor.parse(line: "scroll 500 500 0 -120") == .scroll(x: 500, y: 500, dx: 0, dy: -120))
        #expect(QuartzActionExecutor.parse(line: "type \"你好 DragonDive\"") == .typeText("你好 DragonDive"))
        #expect(QuartzActionExecutor.parse(line: "press cmd+shift+p") == .press(keys: ["cmd", "shift", "p"]))
        #expect(QuartzActionExecutor.parse(line: "wait 450") == .wait(milliseconds: 450))
        #expect(QuartzActionExecutor.parse(line: "done \"all set\"") == .done("all set"))

        let pt = QuartzActionExecutor.mapToDisplayPoint(
            x: 1470, y: 956,
            frameSize: CGSize(width: 2940, height: 1912),
            displayBounds: CGRect(x: 0, y: 0, width: 1470, height: 956)
        )
        #expect(abs(pt.x - 735.0) < 0.01)
        #expect(abs(pt.y - 478.0) < 0.01)
    }

    @Test("FrameDiffEstimator detects localized visual change bounding rect")
    func frameDiffRectDetection() {
        let gridW = 16
        let gridH = 10
        let prev = [UInt8](repeating: 40, count: gridW * gridH)
        var curr = prev
        // Mutate a localized patch at (x=4..6, y=2..3)
        for y in 2...3 {
            for x in 4...6 {
                curr[y * gridW + x] = 200
            }
        }
        let rect = FrameDiffEstimator.computeChangedRect(
            previous: prev,
            current: curr,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000
        )
        #expect(rect == [400, 200, 300, 200])

        let identical = FrameDiffEstimator.computeChangedRect(
            previous: prev,
            current: prev,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000
        )
        #expect(identical == [0, 0, 0, 0])

        // Two tiny distant corner pixels must produce a tiny true changeRatio (< 2%), NOT a 90% bounding box
        var twoCorners = prev
        twoCorners[1 * gridW + 0] = 220
        twoCorners[(gridH - 1) * gridW + (gridW - 1)] = 220
        let cornerMetrics = FrameDiffEstimator.computeChangedMetrics(
            previous: prev,
            current: twoCorners,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000,
            skipMenuBarRow: true
        )
        #expect(cornerMetrics.ratio > 0.0)
        #expect(cornerMetrics.ratio < 0.02)

        // Menu-bar row 0 and bottom-center Floating Bar zone must produce 0.0 ratio
        var hudOnly = prev
        hudOnly[0 * gridW + 14] = 250 // menu bar clock / ClashX speed
        hudOnly[(gridH - 1) * gridW + (gridW / 2)] = 250 // floating bar center
        let hudMetrics = FrameDiffEstimator.computeChangedMetrics(
            previous: prev,
            current: hudOnly,
            gridWidth: gridW,
            gridHeight: gridH,
            frameWidth: 1600,
            frameHeight: 1000,
            skipMenuBarRow: true
        )
        #expect(hudMetrics.ratio == 0.0)
    }

    @Test("InkDrawInstruction parses extended colors and projects Retina norm_points accurately")
    func inkParsingAndProjection() {
        let raw: [String: Any] = [
            "shape": "pen",
            "color": "emerald",
            "ttl_ms": 9000,
            "params": [
                "points": [[735, 478], [1470, 956]],
                "norm_points": [[0.25, 0.5], [0.75, 0.5]],
                "frame_w": 2940,
                "frame_h": 1912,
                "width": 5.5,
            ],
        ]
        let inst = SkydiveSessionClient.parseInkInstruction(from: raw)
        #expect(inst != nil)
        #expect(inst?.shape == "pen")
        #expect(inst?.color == "emerald")
        #expect(inst?.ttlMs == 9000)

        let projected = OverlayController.projectPoints(
            instruction: inst!,
            displaySize: CGSize(width: 1470, height: 956)
        )
        #expect(projected.count == 2)
        #expect(abs(projected[0].x - 367.5) < 0.01)
        #expect(abs(projected[0].y - 478.0) < 0.01)
        #expect(abs(projected[1].x - 1102.5) < 0.01)
        #expect(abs(projected[1].y - 478.0) < 0.01)
    }

    @Test("InkPalette resolves ink, coral, brown, and hex colors accurately without sky fallback")
    func inkPaletteColors() {
        let ink = InkPalette.color("ink").usingColorSpace(.sRGB)!
        #expect(ink.redComponent < 0.15 && ink.greenComponent < 0.20 && ink.blueComponent < 0.30)

        let coral = InkPalette.color("coral").usingColorSpace(.sRGB)!
        #expect(coral.redComponent > 0.90 && coral.greenComponent < 0.50 && coral.blueComponent < 0.45)

        let sky = InkPalette.color("sky").usingColorSpace(.sRGB)!
        #expect(abs(ink.blueComponent - sky.blueComponent) > 0.5)

        let hex = InkPalette.color("#123456").usingColorSpace(.sRGB)!
        #expect(abs(hex.redComponent - (0x12 / 255.0)) < 0.01)
        #expect(abs(hex.greenComponent - (0x34 / 255.0)) < 0.01)
        #expect(abs(hex.blueComponent - (0x56 / 255.0)) < 0.01)
    }

    @Test("MicCaptureEngine skips AVAudioEngine cleanly without crashing when no default input device exists (Issue #27)")
    func micCaptureSkipsWithoutDefaultInputDevice() {
        let engine = MicCaptureEngine(defaultInputDeviceAvailable: { false })
        var receivedError: String?
        engine.onError = { msg in
            receivedError = msg
        }

        engine.start()

        #expect(engine.isRunning == false)
        #expect(engine.voiceProcessingActive == false)
        #expect(receivedError?.contains("No default microphone input device") == true)

        // Calling stop() after skipped start must also remain a safe no-op
        engine.stop()
        #expect(engine.isRunning == false)
    }
}

@Test("Check the replacement in UTF-16 without exporting field text")
func checkLocalField() {
    #expect(QuartzActionExecutor.replacedText("甲😀乙", range: CFRange(location: 1, length: 2), text: "新") == "甲新乙")
    #expect(QuartzActionExecutor.replacedText("abc", range: CFRange(location: -1, length: 3), text: "x") == nil)
    #expect(QuartzActionExecutor.replacedText("abc", range: CFRange(location: 1, length: 4), text: "x") == nil)
}

@Suite("Cloud model selection")
struct ModelPresetTests {
    @Test("Each preset maps back to its selection and a distinct credential")
    func mapping() {
        let models = ModelPreset.presets
        #expect(models.filter { $0.domestic }.count == 4)
        #expect(models.filter { !$0.domestic }.count == 3)
        #expect(Set(models.map { ModelPreset.account(url: $0.url, dialect: $0.dialect) }).count == models.count)
        for item in models {
            #expect(item.url.hasPrefix("https://"))
            #expect(ModelPreset.match(url: item.url + "/", model: item.model, dialect: item.dialect) == item)
            #expect(ModelPreset.match(url: item.url, model: "custom", dialect: item.dialect) == nil)
        }
    }

    @Test("Legacy DeepSeek alias stays scoped to its own official API")
    func isolation() {
        let key = ModelPreset.account(url: "https://api.deepseek.com", dialect: "deepseek")
        #expect(ModelPreset.account(url: "https://api.deepseek.com/v1/", dialect: "deepseek") == key)
        for url in ["https://api.deepseek.com.example.org", "http://api.deepseek.com", "https://api.deepseek.com/other"] {
            #expect(ModelPreset.account(url: url, dialect: "deepseek") != key)
        }
        #expect(ModelPreset.account(url: "https://api.deepseek.com", dialect: "gemini_live") != key)
    }
}
