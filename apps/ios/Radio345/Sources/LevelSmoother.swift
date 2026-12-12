import Foundation

/// Готує ряд рівнів для смуг. Ряд зсувається на одну смугу за крок, тож кожна смуга бере висоту сусідньої:
/// часті зсуви й різкі перепади між сусідами мерехтять. Тому нова смуга з'являється не частіше ніж раз на
/// ≈ 0,1 с (найгучніше за цей час), а рівень швидко росте (≈ 45 мс) і повільніше спадає (≈ 140 мс).
struct LevelSmoother {
    private static let columnMs = 80.0
    private static let riseMs = 45.0
    private static let fallMs = 140.0
    private var value = 0.0
    private var lastAt: TimeInterval?
    private var pending = 0.0

    /// Новий рівень смуги, коли настав час зсунути ряд; інакше nil.
    mutating func add(_ level: Double, now: TimeInterval = ProcessInfo.processInfo.systemUptime) -> Double? {
        // NaN/∞ лишився б у value назавжди, а розмір кілець PTT із NaN кидає кнопку в кут екрана.
        if level.isFinite { pending = max(pending, min(max(level, 0), 1)) }
        if let lastAt, (now - lastAt) * 1000 < Self.columnMs { return nil }
        let step = min(lastAt.map { (now - $0) * 1000 } ?? Self.columnMs, 300)
        lastAt = now
        let target = pending
        pending = 0
        value += (target - value) * (1 - exp(-step / (target > value ? Self.riseMs : Self.fallMs)))
        return value
    }

    mutating func reset() {
        value = 0
        lastAt = nil
        pending = 0
    }
}
