package ua.radio345

import kotlin.math.exp

internal class ScrollingWaveform(columns: Int) {
    data class Bar(val column: Float, val level: Double)

    private val levels = ArrayDeque(List(columns + 2) { 0.0 })
    private var lastSlot: Long? = null

    fun advance(time: Long, level: Double) {
        val slot = time / SAMPLE_INTERVAL
        val previous = lastSlot ?: slot
        lastSlot = slot
        if (slot <= previous) return
        val steps = (slot - previous).coerceAtMost(levels.size.toLong()).toInt()
        repeat(steps) {
            val value = levels.last()
            val delta = level - value
            levels.removeFirst()
            levels.addLast(value + delta * (if (delta > 0) rise else fall))
        }
    }

    fun bars(time: Long): List<Bar> {
        val start = (lastSlot ?: (time / SAMPLE_INTERVAL)) * SAMPLE_INTERVAL
        val phase = (time - start).coerceIn(0L, SAMPLE_INTERVAL).toFloat() / SAMPLE_INTERVAL
        return levels.mapIndexed { index, level -> Bar(index - 0.5f - phase, level) }
    }

    companion object {
        const val SAMPLE_INTERVAL = 50_000_000L
        private val rise = 1 - exp(-0.05 / 0.09)
        private val fall = 1 - exp(-0.05 / 0.16)
    }
}
