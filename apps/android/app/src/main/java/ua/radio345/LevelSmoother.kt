package ua.radio345

import android.os.SystemClock
import kotlin.math.exp
import kotlin.math.max

/**
 * Готує ряд рівнів для смуг. Ряд зсувається на одну смугу за крок, тож кожна смуга бере висоту сусідньої:
 * часті зсуви й різкі перепади між сусідами мерехтять. Тому нова смуга з'являється не частіше ніж раз на
 * ≈ 0,1 с (найгучніше за цей час), а рівень швидко росте (≈ 45 мс) і повільніше спадає (≈ 140 мс).
 */
internal class LevelSmoother(private val clock: () -> Long = SystemClock::elapsedRealtime) {
    private var value = 0.0
    private var lastAt: Long? = null
    private var pending = 0.0

    /** Новий рівень смуги, коли настав час зсунути ряд; інакше null. */
    fun add(level: Double): Double? {
        // NaN/∞ лишився б у value назавжди (кнопка PTT на iPhone від цього стрибала в кут).
        if (level.isFinite()) pending = max(pending, level.coerceIn(0.0, 1.0))
        val now = clock()
        val last = lastAt
        if (last != null && now - last < COLUMN_MS) return null
        val step = (if (last == null) COLUMN_MS else now - last).coerceAtMost(MAX_STEP_MS).toDouble()
        lastAt = now
        val target = pending
        pending = 0.0
        value += (target - value) * (1 - exp(-step / if (target > value) RISE_MS else FALL_MS))
        return value
    }

    fun reset() {
        value = 0.0
        lastAt = null
        pending = 0.0
    }

    private companion object {
        const val COLUMN_MS = 80L
        const val RISE_MS = 45.0
        const val FALL_MS = 140.0
        const val MAX_STEP_MS = 300L
    }
}
