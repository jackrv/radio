import Foundation

struct PTTCalibration {
    static let initialDelay = 1000
    let count: Int
    let longest: Int

    init(stored: Int = 0) {
        let count = stored & 3
        let longest = stored >> 2
        self.count = (1...350).contains(longest) ? count : 0
        self.longest = self.count > 0 ? longest : 0
    }

    var stored: Int { longest << 2 | count }
    var needsSample: Bool { count < 3 }
    var reserve: Int { count < 2 ? 180 : (count == 2 ? 100 : 55) }
    var delay: Int { count == 0 ? Self.initialDelay : max(90, longest + reserve) }

    func adding(_ estimate: Int) -> Self {
        guard needsSample, (1...350).contains(estimate) else { return self }
        return Self(stored: max(longest, estimate) << 2 | (count + 1))
    }
}

/// Рівні PCM у коротких вікнах до й після вібровідгуку. Зберігається лише час кінця імпульсу.
final class PTTClickDetector {
    private var baselineSum = 0.0
    private var baselineCount = 0
    private var lastSound: Double?
    private(set) var finished = false
    private(set) var estimate: Int?

    func observe(level: Double, ending end: Double) {
        guard !finished else { return }
        if end <= 0 {
            baselineSum += level
            baselineCount += 1
            return
        }
        let noise = baselineSum / Double(max(1, baselineCount))
        let attack = max(0.004, noise * 3)
        let release = max(0.002, noise * 1.7, attack * 0.5)
        if let lastSound {
            if end > 350 {
                finished = true
            } else if level >= release {
                self.lastSound = end
            } else if end - lastSound >= 45 {
                estimate = max(1, Int(ceil(lastSound)))
                finished = true
            }
        } else if end > 120 {
            finished = true
        } else if level >= attack {
            lastSound = end
        }
    }
}
