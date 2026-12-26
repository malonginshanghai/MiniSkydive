import Testing
@testable import DragonDiveKit

@Suite("Near speech filtering")
struct NearSpeechGateTests {
    private func feed(_ gate: NearSpeechGate, _ amplitude: Int16, _ frames: Int) -> [Int16] {
        var samples = [Int16](repeating: amplitude, count: 480 * frames)
        samples.withUnsafeMutableBufferPointer { gate.filter($0) }
        return samples
    }

    @Test("Quiet continuous audio and a single transient stay silent")
    func distantAudio() {
        let gate = NearSpeechGate()
        #expect(gate.pickup == .near)
        #expect(feed(gate, 250, 60).allSatisfy { $0 == 0 })
        #expect(feed(gate, 6000, 1).allSatisfy { $0 == 0 })
        #expect(feed(gate, 0, 10).allSatisfy { $0 == 0 })
        #expect(!gate.isOpen)
    }

    @Test("Preserve weak onset, brief pauses and tails, then close even if background speech continues")
    func speech() {
        let gate = NearSpeechGate()
        _ = feed(gate, 100, 3)
        _ = feed(gate, 1800, 3)
        #expect(gate.isOpen)
        #expect(feed(gate, 0, 3) == [Int16](repeating: 100, count: 1440))
        #expect(feed(gate, 250, 3) == [Int16](repeating: 1800, count: 1440))
        #expect(gate.isOpen)
        _ = feed(gate, 250, 30)
        #expect(!gate.isOpen)
        #expect(feed(gate, 250, 10).allSatisfy { $0 == 0 })
    }

    @Test("Presets change threshold immediately and standard is bit-exact")
    func sensitivity() {
        let gate = NearSpeechGate()
        gate.reset(to: .strict)
        #expect(feed(gate, 500, 12).allSatisfy { $0 == 0 })
        gate.reset(to: .near)
        #expect(feed(gate, 500, 12).last == 500)
        gate.reset(to: .gentle)
        #expect(feed(gate, 250, 12).last == 250)
        gate.reset(to: .standard)
        #expect(feed(gate, 45, 2) == [Int16](repeating: 45, count: 960))
    }

    @Test("No speech survives reset or leaks across mute and device changes")
    func reset() {
        let gate = NearSpeechGate()
        _ = feed(gate, 1000, 5)
        gate.reset()
        #expect(!gate.isOpen)
        #expect(feed(gate, 2000, 6).allSatisfy { $0 == 0 })
    }

    @Test("The same stream gives identical output across tap boundaries")
    func arbitraryPackets() {
        let signal = (0..<12345).map { Int16(($0 * 13) % 2300 - 1150) }
        let gate = NearSpeechGate()
        var reference = signal
        reference.withUnsafeMutableBufferPointer { gate.filter($0) }
        gate.reset()
        var chunks = [Int16]()
        for i in stride(from: 0, to: signal.count, by: 701) {
            var chunk = Array(signal[i..<min(signal.count, i + 701)])
            chunk.withUnsafeMutableBufferPointer { gate.filter($0) }
            chunks += chunk
        }
        #expect(chunks == reference)
        #expect(chunks.contains { $0 != 0 })
    }
}
