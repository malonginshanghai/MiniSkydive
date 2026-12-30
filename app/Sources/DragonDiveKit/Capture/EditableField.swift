import AppKit
import ApplicationServices
import Vision

/// One-use reference to a field on an observed screen. No field value is sent to Python.
final class EditableFields: @unchecked Sendable {
    // First Vision use can spend seconds loading Chinese recognition. Start
    // once on synthetic text, without reading the desktop or blocking input.
    private static let warmup: Void = {
        DispatchQueue.global(qos: .utility).async {
            let sample = NSImage(size: NSSize(width: 240, height: 72), flipped: false) { rect in
                NSColor.white.setFill()
                rect.fill()
                ("字段名称" as NSString).draw(at: CGPoint(x: 20, y: 15),
                    withAttributes: [.font: NSFont.systemFont(ofSize: 26), .foregroundColor: NSColor.black])
                return true
            }
            if let data = sample.tiffRepresentation { _ = labels(data, names: ["字段名称"]) }
        }
    }()
    static func prepareRecognition() { _ = warmup }

    private struct Binding {
        let element: AXUIElement
        let point: CGPoint
        let focus: DesktopFocus
        let expiry: TimeInterval
    }
    private let lock = NSLock()
    private let scan = DispatchSemaphore(value: 1)
    private var bindings = [String: Binding]()

    static func normalize(_ name: String) -> String {
        name.trimmingCharacters(in: CharacterSet(charactersIn: " *:：\n\t")).lowercased()
    }

    // Only return requested labels. Ignore document content outside the label list.
    static func labels(_ jpeg: Data, names: [String]) -> [(String, CGRect)] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        request.minimumTextHeight = 0.006
        guard (try? VNImageRequestHandler(data: jpeg).perform([request])) != nil else { return [] }
        return (request.results ?? []).compactMap { result in
            guard let top = result.topCandidates(1).first, top.confidence >= 0.25,
                  let name = names.first(where: { normalize($0) == normalize(top.string) }) else { return nil }
            return (name, result.boundingBox)
        }
    }

    // Read only visible static labels. Incomplete enumeration cannot prove uniqueness.
    private static func accessibleLabels(display: CGRect, names: [String]) -> [(String, CGRect)] {
        guard let front = NSWorkspace.shared.frontmostApplication else { return [] }
        let app = AXUIElementCreateApplication(front.processIdentifier)
        AXUIElementSetMessagingTimeout(app, 0.05)
        var window: CFTypeRef?
        guard AXUIElementCopyAttributeValue(app, kAXFocusedWindowAttribute as CFString, &window) == .success,
              let window, CFGetTypeID(window) == AXUIElementGetTypeID() else { return [] }
        var nodes = [window as! AXUIElement]
        var matches: [(String, CGRect)] = []
        let end = ProcessInfo.processInfo.systemUptime + 0.4
        let attrs = [kAXRoleAttribute, kAXChildrenAttribute, kAXPositionAttribute, kAXSizeAttribute]
        while let node = nodes.popLast() {
            guard ProcessInfo.processInfo.systemUptime < end else { return [] }
            AXUIElementSetMessagingTimeout(node, 0.025)
            var values: CFArray?
            guard AXUIElementCopyMultipleAttributeValues(node, attrs as CFArray, [], &values) == .success,
                  let items = values as? [AnyObject], let role = items.first as? String, items.count == attrs.count
            else { return [] }
            if role != "AXStaticText" {
                if let children = items[1] as? [AXUIElement], !["AXTextField","AXTextArea"].contains(role) {
                    guard children.count + nodes.count < 800 else { return [] }
                    nodes.append(contentsOf: children)
                }
                continue
            }
            var text: CFTypeRef?
            guard AXUIElementCopyAttributeValue(node, kAXValueAttribute as CFString, &text) == .success,
                  let title = text as? String, title.count <= 48,
                  let name = names.first(where: { normalize($0) == normalize(title) }),
                  CFGetTypeID(items[2]) == AXValueGetTypeID(), CFGetTypeID(items[3]) == AXValueGetTypeID()
            else { continue }
            var origin = CGPoint.zero
            var size = CGSize.zero
            guard AXValueGetValue(items[2] as! AXValue, .cgPoint, &origin),
                  AXValueGetValue(items[3] as! AXValue, .cgSize, &size), size.width > 0, size.height > 0
            else { continue }
            let rect = CGRect(origin: origin, size: size)
            var hit: AXUIElement?
            guard display.contains(rect),
                  AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(rect.midX), Float(rect.midY), &hit) == .success,
                  let hit, CFEqual(hit, node) else { continue }
            matches.append((name, rect))
            if matches.count > 1 { break }
        }
        return matches
    }

    private static func field(at point: CGPoint) -> AXUIElement? {
        var hit: AXUIElement?
        var pid: pid_t = 0
        guard AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(point.x), Float(point.y), &hit) == .success,
              var node = hit, AXUIElementGetPid(node, &pid) == .success,
              pid == NSWorkspace.shared.frontmostApplication?.processIdentifier else { return nil }
        for _ in 0..<3 {
            AXUIElementSetMessagingTimeout(node, 0.045)
            var role: CFTypeRef?
            guard AXUIElementCopyAttributeValue(node, kAXRoleAttribute as CFString, &role) == .success else { return nil }
            if role as? String == "AXTextField" { return node }
            var parent: CFTypeRef?
            guard ["AXStaticText", "AXGroup"].contains(role as? String ?? ""),
                  AXUIElementCopyAttributeValue(node, kAXParentAttribute as CFString, &parent) == .success,
                  let parent, CFGetTypeID(parent) == AXUIElementGetTypeID() else { return nil }
            node = parent as! AXUIElement
        }
        return nil
    }

    func locate(_ jpeg: Data, display: CGRect, names: [String], focus: DesktopFocus) -> [[String: Any]] {
        guard !names.isEmpty, names.count <= 2, names.allSatisfy({ !$0.isEmpty && $0.count <= 32 }),
              display.width > 0, display.height > 0, AXIsProcessTrusted() else { return [] }
        // A timed-out request may still be inside Vision. Never stack OCR jobs.
        guard scan.wait(timeout: .now() + 0.45) == .success else { return [] }
        defer { scan.signal() }
        var found = Self.accessibleLabels(display: display, names: names)
        if found.isEmpty {
            found = Self.labels(jpeg, names: names).map { name, box in
                (name, CGRect(x: display.minX + box.minX * display.width,
                              y: display.minY + (1 - box.maxY) * display.height,
                              width: box.width * display.width, height: box.height * display.height))
            }
        }
        // Multiple plausible labels are ambiguous, including two homophones.
        guard found.count == 1, let (name, box) = found.first, DesktopFocus.current() == focus else { return [] }
        let x = box.maxX
        let y = box.midY
        for gap: CGFloat in [6, 16, 28, 42, 60, 82, 108, 136] {
            let point = CGPoint(x: x + gap, y: y)
            guard display.contains(point), let element = Self.field(at: point) else { continue }
            var values: CFArray?
            let keys = [kAXSubroleAttribute, kAXEnabledAttribute, kAXTitleAttribute, kAXPositionAttribute, kAXSizeAttribute]
            guard AXUIElementCopyMultipleAttributeValues(element, keys as CFArray, [], &values) == .success,
                  let items = values as? [AnyObject], items.count == keys.count,
                  items[0] as? String != "AXSecureTextField", items[1] as? Bool == true,
                  CFGetTypeID(items[3]) == AXValueGetTypeID(), CFGetTypeID(items[4]) == AXValueGetTypeID()
            else { return [] }
            let title = Self.normalize(items[2] as? String ?? "")
            guard title.isEmpty || title == Self.normalize(name) else { return [] }
            var origin = CGPoint.zero
            var size = CGSize.zero
            guard AXValueGetValue(items[3] as! AXValue, .cgPoint, &origin),
                  AXValueGetValue(items[4] as! AXValue, .cgSize, &size),
                  size.height > 0, size.width > 0, origin.x >= x - 5,
                  abs(origin.y + size.height / 2 - y) <= size.height * 0.45 else { return [] }
            let center = CGPoint(x: origin.x + size.width / 2, y: origin.y + size.height / 2)
            guard display.contains(center), let middle = Self.field(at: center), CFEqual(element, middle) else { return [] }
            let token = UUID().uuidString
            let now = ProcessInfo.processInfo.systemUptime
            lock.withLock {
                bindings = bindings.filter { $0.value.expiry > now }
                bindings[token] = Binding(element: element, point: center, focus: focus, expiry: now + 4)
            }
            return [["source": "ax", "role": "AXTextField", "enabled": true,
                     "field_token": token, "label": name,
                     "x": Int((center.x - display.minX) * 10000 / display.width),
                     "y": Int((center.y - display.minY) * 10000 / display.height)]]
        }
        return []
    }

    func consume(_ token: String) -> AXUIElement? {
        guard let binding = lock.withLock({ bindings.removeValue(forKey: token) }),
              ProcessInfo.processInfo.systemUptime < binding.expiry, DesktopFocus.current() == binding.focus,
              let current = Self.field(at: binding.point), CFEqual(current, binding.element) else { return nil }
        return current
    }
}
