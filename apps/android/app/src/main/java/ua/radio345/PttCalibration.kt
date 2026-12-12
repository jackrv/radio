package ua.radio345

import kotlin.math.ceil
import kotlin.math.max

internal class PttCalibration(stored: Int = 0) {
    private val savedLongest = stored shr 2
    val count = if (savedLongest in 1..350) stored and 3 else 0
    private val longest = if (count > 0) savedLongest else 0
    val stored: Int get() = (longest shl 2) or count
    val needsSample: Boolean get() = count < 3
    val reserve: Int get() = when (count) {
        3 -> 55
        2 -> 100
        else -> 180
    }
    val delay: Int get() = if (count == 0) INITIAL_DELAY else max(90, longest + reserve)

    fun adding(estimate: Int): PttCalibration {
        if (!needsSample || estimate !in 1..350) return this
        return PttCalibration((max(longest, estimate) shl 2) or (count + 1))
    }

    companion object {
        const val INITIAL_DELAY = 1000
    }
}

/** Рівні PCM у коротких вікнах до й після вібровідгуку. Зберігається лише час кінця імпульсу. */
internal class PttClickDetector {
    private var baselineSum = 0.0
    private var baselineCount = 0
    private var lastSound: Double? = null
    var finished = false
        private set
    var estimate: Int? = null
        private set

    fun observe(level: Double, end: Double) {
        if (finished) return
        if (end <= 0) {
            baselineSum += level
            baselineCount += 1
            return
        }
        val noise = baselineSum / max(1, baselineCount)
        val attack = max(0.004, noise * 3)
        val release = maxOf(0.002, noise * 1.7, attack * 0.5)
        val last = lastSound
        if (last != null) {
            if (end > 350) {
                finished = true
            } else if (level >= release) {
                lastSound = end
            } else if (end - last >= 45) {
                estimate = max(1, ceil(last).toInt())
                finished = true
            }
        } else if (end > 120) {
            finished = true
        } else if (level >= attack) {
            lastSound = end
        }
    }
}
