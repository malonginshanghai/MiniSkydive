import AppKit
import Foundation
import SwiftUI

/// Core identifiers and defaults shared across DragonDiveKit and DragonDiveApp.
public enum DragonDiveConstants {
    public static let appName = "DragonDive"
    public static let clientName = "DragonDive.app/1.0"
    public static let defaultBrainWSURL = "ws://127.0.0.1:8790/v1/session"
    public static let defaultBrainHTTPURL = "http://127.0.0.1:8790"
    /// Tag attached to `kCGEventSourceUserData` on every synthetic input event so our global
    /// keyboard monitor distinguishes agent actions from physical user input.
    public static let syntheticEventTag: Int64 = 0x534B_5944
    public static let escapeKeyCode: UInt16 = 53

    // Match actions/esc_monitor.py, including events from a pre-upgrade client.
    static func isStopEscape(keyCode: UInt16, isRepeat: Bool, sourceTag: Int64?) -> Bool {
        keyCode == escapeKeyCode && !isRepeat &&
            sourceTag != syntheticEventTag && sourceTag != 0x05C7_D1FE
    }

    static func isStopEscape(_ event: NSEvent) -> Bool {
        isStopEscape(keyCode: event.keyCode, isRepeat: event.isARepeat,
                     sourceTag: event.cgEvent?.getIntegerValueField(.eventSourceUserData))
    }
}

// MARK: - Connection & Agent Phase

public enum ConnectionStatus: String, Equatable, Sendable {
    case offline
    case connecting
    case connected
    case unreachable
}

public enum AgentPhase: String, Equatable, Sendable {
    case idle
    case listening
    case working
    case paused
    case error

    public var displayTitle: String {
        switch self {
        case .idle: return "Idle"
        case .listening: return "Listening"
        case .working: return "Working"
        case .paused: return "Paused"
        case .error: return "Error"
        }
    }
}

public struct DisplayDescriptor: Codable, Equatable, Sendable {
    public let id: Int
    public let width: Int
    public let height: Int
    public let scale: Double

    public init(id: Int, width: Int, height: Int, scale: Double) {
        self.id = id
        self.width = width
        self.height = height
        self.scale = scale
    }
}

public struct TaskRecord: Identifiable, Equatable, Sendable {
    public let id: String
    public var title: String
    public var state: String // "active" | "done" | "stopped"
    public var notes: [String]
    public var updatedAt: Date
    public var startedAt: Date
    public var cursorID: Int?
    public var objective: String
    public var stage: String
    public var step: Int
    public var outcome: String
    public var reason: String = ""

    public var cursorLabel: String { cursorID.map { "M\($0 + 1)" } ?? "主任务" }
    public var statusText: String {
        if isActive { return step > 0 ? "第 \(step) 步 · \(stage)" : stage }
        if state == "done" { return "已完成" }
        switch outcome {
        case "error": return "执行失败"
        case "max_steps": return "达到步数上限"
        case "paused": return "已暂停"
        case "disconnect": return "连接中断"
        case "superseded": return "已替换"
        case "cancelled":
            switch reason {
            case "user_esc", "nack:key_esc": return "Esc 已停止"
            case "user_double_esc", "nack:escape": return "双击 Esc 已暂停"
            case "nack:user", "user_stop": return "收到停止指令"
            case "live_stop": return "监听已关闭"
            case "drive_consent_revoked": return "操作权限已关闭"
            case "clarification_needed": return "等待确认"
            case "api_stop", "ws_stop": return "外部请求停止"
            default: return "已停止"
            }
        default: return "已停止"
        }
    }

    public init(id: String, title: String, state: String, notes: [String] = [], updatedAt: Date = Date(),
                cursorID: Int? = nil, stage: String = "分析中", step: Int = 0, objective: String = "", outcome: String = "", reason: String = "") {
        self.startedAt = updatedAt
        self.cursorID = cursorID
        self.objective = objective
        self.stage = stage
        self.step = step
        self.outcome = outcome
        self.reason = reason
        self.id = id
        self.title = title
        self.state = state
        self.notes = notes
        self.updatedAt = updatedAt
    }

    public var isActive: Bool { state == "active" }
}

public struct LiveBubble: Equatable, Sendable {
    public let id: UUID
    public let text: String
    public let isTranscript: Bool
    public let isFinal: Bool
    public let usesScreenCaption: Bool

    public init(
        id: UUID = UUID(),
        text: String,
        isTranscript: Bool = false,
        isFinal: Bool = true,
        usesScreenCaption: Bool = false
    ) {
        self.id = id
        self.text = text
        self.isTranscript = isTranscript
        self.isFinal = isFinal
        self.usesScreenCaption = usesScreenCaption
    }
}

// MARK: - Ink Palette & Overlay Tool Types

public enum InkToolKind: String, CaseIterable, Equatable, Sendable {
    case pen
    case marker
}

public enum InkPalette {
    public static let names: [String] = [
        "coral", "amber", "sky", "mint", "violet", "white", "ink",
    ]

    public static func color(_ rawName: String?) -> NSColor {
        let name = (rawName ?? "coral").trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if name.first == "#", name.count == 7, let hex = UInt32(name.dropFirst(), radix: 16) {
            return NSColor(hex: hex)
        }
        switch name {
        case "coral": return NSColor(hex: 0xFF685C)
        case "amber", "yellow", "gold": return NSColor(hex: 0xFFD451)
        case "sky", "blue", "cyan", "teal": return NSColor(hex: 0x45B8FF)
        case "mint", "green", "emerald", "lime": return NSColor(hex: 0x43DCA4)
        case "violet", "purple", "indigo": return NSColor(hex: 0xAC8BFF)
        case "white", "cream": return .white
        case "ink", "black", "navy": return NSColor(hex: 0x162235)
        case "gray", "grey", "silver": return NSColor(hex: 0x94A3B8)
        case "red", "crimson", "maroon": return NSColor(hex: 0xFF4149)
        case "pink", "rose", "magenta": return NSColor(hex: 0xFF78AE)
        case "orange", "peach": return NSColor(hex: 0xFF923F)
        case "brown", "chocolate", "tan", "beige": return NSColor(hex: 0xA16207)
        default: return NSColor(hex: 0xFF685C)
        }
    }

    public static func swiftUIColor(_ rawName: String?) -> Color {
        Color(nsColor: color(rawName))
    }
}

public extension NSColor {
    convenience init(hex: UInt32, alpha: CGFloat = 1.0) {
        let r = CGFloat((hex >> 16) & 0xFF) / 255.0
        let g = CGFloat((hex >> 8) & 0xFF) / 255.0
        let b = CGFloat(hex & 0xFF) / 255.0
        self.init(srgbRed: r, green: g, blue: b, alpha: alpha)
    }
}

// MARK: - Wire Payloads

public struct IncomingCommand: Equatable, Sendable {
    public let cmdId: String
    public let line: String
    public let frameSeq: UInt32
    public let mode: String
    public let displayId: Int?

    public let frameSize: CGSize?
    public let targetLabel: String?
    public let expectedChecked: Bool?
    public let fieldToken: String?
    public let tileClick: Bool
    public let expectedApp: String?
    public let expectedWindow: String?

    public init(cmdId: String, line: String, frameSeq: UInt32, mode: String, displayId: Int?,
                frameSize: CGSize? = nil, targetLabel: String? = nil, tileClick: Bool = false,
                expectedApp: String? = nil, expectedWindow: String? = nil, expectedChecked: Bool? = nil,
                fieldToken: String? = nil) {
        self.fieldToken = fieldToken
        self.expectedChecked = expectedChecked
        self.expectedWindow = expectedWindow
        self.expectedApp = expectedApp
        self.tileClick = tileClick
        self.frameSize = frameSize
        self.targetLabel = targetLabel
        self.cmdId = cmdId
        self.line = line
        self.frameSeq = frameSeq
        self.mode = mode
        self.displayId = displayId
    }
}

public struct CommandOutcome: Equatable, Sendable {
    public let cmdId: String
    public let ok: Bool
    public let error: String?

    public let inputVerified: Bool

    public init(cmdId: String, ok: Bool, error: String? = nil, inputVerified: Bool = false) {
        self.inputVerified = inputVerified
        self.cmdId = cmdId
        self.ok = ok
        self.error = error
    }
}

public struct InkDrawInstruction: Equatable, Sendable {
    public let shape: String
    public let color: String?
    public let ttlMs: Int?
    public let text: String?
    public let points: [[Double]]
    public let normPoints: [[Double]]
    public let frameWidth: Double
    public let frameHeight: Double
    public let width: Double?
    public let x: Double?
    public let y: Double?
    public let nx: Double?
    public let ny: Double?
    public let bg: Bool

    public init(
        shape: String,
        color: String? = nil,
        ttlMs: Int? = nil,
        text: String? = nil,
        points: [[Double]] = [],
        normPoints: [[Double]] = [],
        frameWidth: Double = 0,
        frameHeight: Double = 0,
        width: Double? = nil,
        x: Double? = nil,
        y: Double? = nil,
        nx: Double? = nil,
        ny: Double? = nil,
        bg: Bool = true
    ) {
        self.shape = shape
        self.color = color
        self.ttlMs = ttlMs
        self.text = text
        self.points = points
        self.normPoints = normPoints
        self.frameWidth = frameWidth
        self.frameHeight = frameHeight
        self.width = width
        self.x = x
        self.y = y
        self.nx = nx
        self.ny = ny
        self.bg = bg
    }
}

public struct BackendRuntimeConfig: Equatable, Sendable {
    public var llmDialect: String
    public var llmBaseURL: String
    public var llmModel: String
    public var llmHasToken: Bool
    public var virtualCursor: Bool
    public var cursorCount: Int
    public var multiCursorEnabled: Bool
    public var asrMode: String
    public var asrEndpoint: String
    public var asrModel: String
    public var asrHasToken: Bool
    public var captureMaxEdge: Int
    public var captureJpegQuality: Int

    public init(
        llmDialect: String = "deepseek",
        llmBaseURL: String = "",
        llmModel: String = "",
        llmHasToken: Bool = false,
        virtualCursor: Bool = true,
        cursorCount: Int = 1,
        multiCursorEnabled: Bool = true,
        asrMode: String = "local",
        asrEndpoint: String = "https://api.siliconflow.cn/v1/audio/transcriptions",
        asrModel: String = "FunAudioLLM/SenseVoiceSmall",
        asrHasToken: Bool = false,
        captureMaxEdge: Int = 1280,
        captureJpegQuality: Int = 58
    ) {
        self.llmDialect = llmDialect
        self.llmBaseURL = llmBaseURL
        self.llmModel = llmModel
        self.llmHasToken = llmHasToken
        self.virtualCursor = virtualCursor
        self.cursorCount = cursorCount
        self.multiCursorEnabled = multiCursorEnabled
        self.asrMode = asrMode
        self.asrEndpoint = asrEndpoint
        self.asrModel = asrModel
        self.asrHasToken = asrHasToken
        self.captureMaxEdge = captureMaxEdge
        self.captureJpegQuality = captureJpegQuality
    }
}

// MARK: - Media Binary Framing (>BdI)

public enum MediaChannel: UInt8, Sendable {
    case jpegFrame = 1
    case pcm24kMono = 2
}

public enum MediaPacketCodec {
    public static let headerByteCount = 13

    /// Encode big-endian `>BdI` (1 byte channel + 8 byte IEEE754 double timestamp + 4 byte uint32 seq) + payload.
    public static func encode(channel: MediaChannel, timestamp: Double, sequence: UInt32, payload: Data) -> Data {
        var out = Data(capacity: headerByteCount + payload.count)
        out.append(channel.rawValue)
        var tsBits = timestamp.bitPattern.bigEndian
        withUnsafeBytes(of: &tsBits) { out.append(contentsOf: $0) }
        var seqBE = sequence.bigEndian
        withUnsafeBytes(of: &seqBE) { out.append(contentsOf: $0) }
        out.append(payload)
        return out
    }

    public static func decodeHeader(_ data: Data) -> (channel: UInt8, timestamp: Double, sequence: UInt32)? {
        guard data.count >= headerByteCount else { return nil }
        let ch = data[data.startIndex]
        var tsBits: UInt64 = 0
        for i in 0..<8 {
            tsBits = (tsBits << 8) | UInt64(data[data.startIndex + 1 + i])
        }
        var seq: UInt32 = 0
        for i in 0..<4 {
            seq = (seq << 8) | UInt32(data[data.startIndex + 9 + i])
        }
        return (ch, Double(bitPattern: tsBits), seq)
    }
}
