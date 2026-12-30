import ApplicationServices
import AppKit
import CoreGraphics
import Foundation
import Vision

/// An observation belongs to one screenshot. AX values and document paths stay local.
enum DesktopObservation {
    static let controlRoles: Set<String> = [
        "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton", "AXDockItem",
        "AXMenuButton", "AXMenuItem", "AXMenuBarItem", "AXTab", "AXLink", "AXDisclosureTriangle"
    ]
    private static let labelRoles: Set<String> = ["AXHeading", "AXSheet", "AXDialog", "AXTextField"]

    private static func child(_ element: AXUIElement, _ key: String) -> AXUIElement? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success,
              let value, CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return (value as! AXUIElement)
    }

    private static func children(_ element: AXUIElement, limit: Int) -> [AXUIElement] {
        var values: CFArray?
        guard AXUIElementCopyAttributeValues(element, kAXChildrenAttribute as CFString, 0, limit, &values) == .success
        else { return [] }
        return values as? [AXUIElement] ?? []
    }

    static func controls(display: CGRect) -> [[String: Any]] {
        guard AXIsProcessTrusted(), display.width > 0, display.height > 0,
              let front = NSWorkspace.shared.frontmostApplication else { return [] }
        let started = ProcessInfo.processInfo.systemUptime
        let app = AXUIElementCreateApplication(front.processIdentifier)
        AXUIElementSetMessagingTimeout(app, 0.04)
        guard let window = child(app, kAXFocusedWindowAttribute) else { return [] }
        // Breadth first so content and toolbars both get a chance in large apps.
        var queue = [window]
        var index = 0
        var result: [[String: Any]] = []
        let attrs = [kAXRoleAttribute, kAXTitleAttribute, kAXDescriptionAttribute, kAXEnabledAttribute,
                     kAXPositionAttribute, kAXSizeAttribute, kAXSelectedAttribute, kAXFocusedAttribute]
        while index < min(90, queue.count), result.count < 32,
              ProcessInfo.processInfo.systemUptime - started < 0.09 {
            let element = queue[index]
            index += 1
            AXUIElementSetMessagingTimeout(element, 0.035)
            var values: CFArray?
            guard AXUIElementCopyMultipleAttributeValues(element, attrs as CFArray, [], &values) == .success,
                  let items = values as? [AnyObject], items.count == attrs.count, let role = items[0] as? String
            else { continue }
            if !controlRoles.contains(role), queue.count < 150,
               !["AXCell", "AXRow", "AXStaticText", "AXTextArea"].contains(role) {
                queue.append(contentsOf: children(element, limit: 32))
            }
            guard controlRoles.contains(role) || labelRoles.contains(role),
                  let title = items[1...2].compactMap({ $0 as? String }).first(where: { !$0.isEmpty }),
                  title.count <= 96, CFGetTypeID(items[4]) == AXValueGetTypeID(),
                  CFGetTypeID(items[5]) == AXValueGetTypeID() else { continue }
            var origin = CGPoint.zero
            var size = CGSize.zero
            guard AXValueGetValue(items[4] as! AXValue, .cgPoint, &origin),
                  AXValueGetValue(items[5] as! AXValue, .cgSize, &size),
                  size.width > 0, size.height > 0 else { continue }
            let center = CGPoint(x: origin.x + size.width / 2, y: origin.y + size.height / 2)
            guard display.contains(center) else { continue }
            var item: [String: Any] = [
                "w": min(10000, Int(size.width * 10000 / display.width)),
                "h": min(10000, Int(size.height * 10000 / display.height)),
                "label": title, "role": role, "source": "ax",
                "x": Int((center.x - display.minX) * 10000 / display.width),
                "y": Int((center.y - display.minY) * 10000 / display.height),
                "enabled": (items[3] as? Bool) ?? true,
                "selected": (items[6] as? Bool) ?? false,
                "focused": (items[7] as? Bool) ?? false,
            ]
            // Only expose a boolean state. Field values never leave this process.
            if ["AXCheckBox", "AXRadioButton"].contains(role) {
                var state: CFTypeRef?
                if AXUIElementCopyAttributeValue(element, kAXValueAttribute as CFString, &state) == .success,
                   let n = state as? NSNumber, [0, 1].contains(n.intValue) {
                    item["checked"] = n.boolValue
                }
            }
            result.append(item)
        }
        return result
    }

    // A slow OCR request must never hold back a usable screenshot or queue
    // additional OCR scans. AX and the capture remain available during warm-up.
    private static let axSlot = DispatchSemaphore(value: 1)
    private static let ocrSlot = DispatchSemaphore(value: 1)

    static func collect(jpeg: Data, display: CGRect, inspectText: Bool, region: CGRect? = nil) async -> [[String: Any]] {
        // Run targeted recognition concurrently with AX. Never accumulate
        // a backlog of AX scans or wait on a slow previous OCR request.
        let (stream, output) = AsyncStream<(Bool, [[String: Any]])>.makeStream()
        func startText() {
            guard ocrSlot.wait(timeout: .now()) == .success else {
                output.yield((false, []))
                return
            }
            DispatchQueue.global(qos: .userInitiated).async {
                defer { ocrSlot.signal() }
                output.yield((false, text(in: jpeg, region: region)))
            }
        }
        if inspectText { startText() }
        DispatchQueue.global(qos: .userInitiated).async {
            guard axSlot.wait(timeout: .now()) == .success else {
                output.yield((true, []))
                return
            }
            defer { axSlot.signal() }
            output.yield((true, controls(display: display)))
        }
        DispatchQueue.global(qos: .userInitiated).asyncAfter(deadline: .now() + .milliseconds(480)) {
            output.finish()
        }
        defer { output.finish() }
        var ax: [[String: Any]]?
        var ocr: [[String: Any]]?
        for await (isAX, latest) in stream {
            if isAX {
                ax = latest
                if !inspectText {
                    if latest.count >= 3 { break }
                    startText()
                }
            } else { ocr = latest }
            if ax != nil && ocr != nil { break }
        }
        return (ax ?? []) + (ocr ?? [])
    }

    /// OCR provides evidence for custom-drawn views. Text boxes carry no AX click authority.
    static func text(in jpeg: Data, region: CGRect? = nil) -> [[String: Any]] {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        if let languages = try? request.supportedRecognitionLanguages() {
            let preferred = ["zh-Hans", "en-US"].filter(languages.contains)
            if !preferred.isEmpty { request.recognitionLanguages = preferred }
        }
        if let region { request.regionOfInterest = region }
        request.minimumTextHeight = region == nil ? 0.015 : 0.007
        guard (try? VNImageRequestHandler(data: jpeg).perform([request])) != nil else { return [] }
        return (request.results ?? []).prefix(25).compactMap { result in
            guard let best = result.topCandidates(1).first, best.confidence >= 0.5,
                  !best.string.isEmpty, best.string.count <= 72 else { return nil }
            return ["label": best.string, "role": "text", "source": "ocr",
                    "w": Int(result.boundingBox.width * 10000),
                    "h": Int(result.boundingBox.height * 10000),
                    "x": Int(result.boundingBox.midX * 10000),
                    "y": Int((1 - result.boundingBox.midY) * 10000)]
        }
    }
}
