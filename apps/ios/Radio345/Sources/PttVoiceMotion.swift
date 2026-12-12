import Foundation

/// Рух довкола PTT під час передачі: плавний розмах хвилі й круги «на воді» на початку кожного складу.
/// Склад — рівень швидко росте й уже вище порогу; наступний не раніше ніж за 0,12 с.
final class PttVoiceMotion {
    struct Ripple { let born: Double; let strength: Double }

    static let rippleLife = 1.5
    private(set) var amplitude = 0.0
    private(set) var ripples: [Ripple] = []
    private var last: Double?
    private var rising = false
    private var lastOnset = -1.0

    func advance(to now: Double, level: Double) {
        let dt = min(0.1, max(0, now - (last ?? now)))
        last = now
        let before = amplitude
        amplitude += (level - amplitude) * (1 - exp(-dt / (level > amplitude ? 0.06 : 0.18)))
        let speed = dt > 0 ? (amplitude - before) / dt : 0
        if !rising, speed > 0.25, amplitude > 0.15, now - lastOnset > 0.12 {
            rising = true
            lastOnset = now
            ripples.append(Ripple(born: now, strength: min(1, max(0, level))))
        }
        if speed < 0 { rising = false }
        ripples.removeAll { now - $0.born > Self.rippleLife }
    }
}
