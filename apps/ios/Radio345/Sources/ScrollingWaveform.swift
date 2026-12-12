import Foundation

struct ScrollingWaveform {
    static let sampleInterval: UInt64 = 50_000_000
    private static let rise = 1 - exp(-0.05 / 0.09)
    private static let fall = 1 - exp(-0.05 / 0.16)

    struct Bar {
        let column: Double
        let level: Double
    }

    private var levels: [Double]
    private var lastSlot: UInt64?

    init(columns: Int) {
        levels = Array(repeating: 0, count: columns + 2)
    }

    mutating func advance(to time: UInt64, level: Double) {
        let slot = time / Self.sampleInterval
        let previous = lastSlot ?? slot
        lastSlot = slot
        guard slot > previous else { return }
        let steps = Int(min(slot - previous, UInt64(levels.count)))
        var value = levels[levels.count - 1]
        levels.removeFirst(steps)
        for _ in 0..<steps {
            let delta = level - value
            value += delta * (delta > 0 ? Self.rise : Self.fall)
            levels.append(value)
        }
    }

    func bars(at time: UInt64) -> [Bar] {
        let start = (lastSlot ?? time / Self.sampleInterval) * Self.sampleInterval
        let phase = Double(min(time - min(time, start), Self.sampleInterval)) / Double(Self.sampleInterval)
        return levels.enumerated().map { Bar(column: Double($0.offset) - 0.5 - phase, level: $0.element) }
    }
}
