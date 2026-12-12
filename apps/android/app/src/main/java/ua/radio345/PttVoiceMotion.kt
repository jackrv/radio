package ua.radio345

import kotlin.math.exp

/**
 * Рух довкола PTT під час передачі: плавний розмах хвилі й круги «на воді» на початку кожного складу.
 * Склад — рівень швидко росте й уже вище порогу; наступний не раніше ніж за 0,12 с.
 */
internal class PttVoiceMotion {
    data class Ripple(val born: Float, val strength: Float)

    var amplitude = 0f
        private set
    val ripples = ArrayDeque<Ripple>()
    private var last: Float? = null
    private var rising = false
    private var lastOnset = -1f

    fun advance(now: Float, level: Float) {
        val dt = (now - (last ?: now)).coerceIn(0f, 0.1f)
        last = now
        val before = amplitude
        amplitude += (level - amplitude) * (1 - exp(-dt / if (level > amplitude) RISE_S else FALL_S))
        val speed = if (dt > 0) (amplitude - before) / dt else 0f
        if (!rising && speed > ONSET_SPEED && amplitude > ONSET_LEVEL && now - lastOnset > ONSET_GAP_S) {
            rising = true
            lastOnset = now
            ripples.addLast(Ripple(now, level.coerceIn(0f, 1f)))
        }
        if (speed < 0) rising = false
        while (ripples.isNotEmpty() && now - ripples.first().born > RIPPLE_LIFE_S) ripples.removeFirst()
    }

    companion object {
        const val RIPPLE_LIFE_S = 1.5f
        private const val RISE_S = 0.06f
        private const val FALL_S = 0.18f
        private const val ONSET_SPEED = 0.25f   // частка повного рівня за секунду
        private const val ONSET_LEVEL = 0.15f
        private const val ONSET_GAP_S = 0.12f
    }
}
