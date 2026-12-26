import Foundation

/// Sensitivity presets for the 24 kHz mono uplink. Level is a proxy for
/// proximity. These presets do not estimate an angle or identify a speaker.
public enum MicPickup: String, Sendable, CaseIterable {
    case standard, gentle, near, strict

    var openingDBFS: Double? {
        switch self {
        case .standard: return nil
        case .gentle: return -44
        case .near: return -38
        case .strict: return -32
        }
    }
}

/// Gate before the WebSocket, including for remote realtime providers. Always
/// return the same number of samples so downstream VAD still observes silence.
final class NearSpeechGate {
    private static let frameSize = 480 // 20 ms
    private static let delay = 6 * frameSize
    private let lock = NSLock()
    private var profile: MicPickup = .near
    private var threshold = NearSpeechGate.powerThreshold(.near)
    private var ring = [Int16](repeating: 0, count: delay)
    private var index = 0
    private var energy = 0.0
    private var recent: UInt8 = 0
    private var hold = 0
    private var sinceStrong = 0

    private static func powerThreshold(_ pickup: MicPickup) -> Double {
        guard let db = pickup.openingDBFS else { return 0 }
        return pow(10, db / 10) * 32768 * 32768 * Double(frameSize)
    }

    var pickup: MicPickup {
        lock.lock()
        defer { lock.unlock() }
        return profile
    }

    var isOpen: Bool {
        lock.lock()
        defer { lock.unlock() }
        return profile == .standard || hold > 0
    }

    func reset(to pickup: MicPickup? = nil) {
        lock.lock()
        defer { lock.unlock() }
        if let pickup {
            profile = pickup
            threshold = Self.powerThreshold(pickup)
        }
        ring = [Int16](repeating: 0, count: Self.delay)
        index = 0
        energy = 0
        recent = 0
        hold = 0
        sinceStrong = 0
    }

    func filter(_ samples: UnsafeMutableBufferPointer<Int16>) {
        lock.lock()
        defer { lock.unlock() }
        guard profile != .standard else { return }
        for i in samples.indices {
            let input = samples[i]
            energy += Double(input) * Double(input)
            samples[i] = hold > 0 ? ring[index] : 0
            ring[index] = input
            index += 1
            if index == Self.delay { index = 0 }
            if index % Self.frameSize == 0 {
                updateGate()
                energy = 0
            }
        }
    }

    private func updateGate() {
        let strong = energy >= threshold
        recent = ((recent << 1) | (strong ? 1 : 0)) & 0b11111
        if hold == 0 {
            // Three of five frames reject isolated taps while preserving short
            // commands. The delay restores the consonant preceding the vowel.
            if recent.nonzeroBitCount >= 3 {
                hold = 15
                sinceStrong = 0
            }
            return
        }
        sinceStrong = strong ? 0 : sinceStrong + 1
        // Allow quieter word endings, but sustained distant speech below the
        // opening level must not hold an already open microphone indefinitely.
        if strong || (sinceStrong <= 10 && energy >= threshold * 0.2) {
            hold = 15
        } else {
            hold -= 1
        }
    }
}
