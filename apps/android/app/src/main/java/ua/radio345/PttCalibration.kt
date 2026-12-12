package ua.radio345

import kotlin.math.ceil
import kotlin.math.max

/**
 * Пауза після натискання PTT за трьома вдалими вимірами вібровідгуку. Android: вібромотор
 * гасне довше, ніж Taptic Engine iPhone, тож вікна й запас ширші, ніж у PTTCalibration.swift.
 */
internal class PttCalibration(stored: Int = 0) {
    private val savedLongest = stored shr 2
    val count = if (savedLongest in 1..MAX_IMPULSE) stored and 3 else 0
    private val longest = if (count > 0) savedLongest else 0
    val stored: Int get() = (longest shl 2) or count
    val needsSample: Boolean get() = count < 3
    val reserve: Int get() = when (count) {
        3 -> 80  // решту згасання (мотор ще крутиться за інерцією) глушить наростання звуку
        2 -> 150
        else -> 250
    }
    val delay: Int get() = if (count == 0) INITIAL_DELAY else max(90, longest + reserve)

    fun adding(estimate: Int): PttCalibration {
        if (!needsSample || estimate !in 1..MAX_IMPULSE) return this
        return PttCalibration((max(longest, estimate) shl 2) or (count + 1))
    }

    companion object {
        const val INITIAL_DELAY = 1000
        /** Найдовший імпульс, який ще вважаємо вібрацією, мс. */
        const val MAX_IMPULSE = 900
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

    private val noise: Double get() = baselineSum / max(1, baselineCount)
    private var peak = 0.0
    private var peakAt = 0.0

    fun observe(level: Double, end: Double) {
        if (finished) return
        if (end > 0 && level > peak) {
            peak = level
            peakAt = end
            stepAt = end
            stepMax = 0.0
            stepPrev = 0.0
            plateauAt = null
        }
        // Фон — до удару, зокрема й після виклику: перші мілісекунди мікрофон ще «глухий».
        if (end <= 0 || (lastSound == null && level < max(0.02, noise * 8))) {
            baselineSum += level
            baselineCount += 1
            if (end <= 0) return
        }
        val noise = noise
        // Удар вібрації на Android у десятки разів гучніший за фон (Mi 9 SE: ≈ 0,15 проти 0,003).
        val attack = max(0.02, noise * 8)
        // Кінець — коли згасання впало на ≈ 26 дБ від піку або до подвійного фону.
        val release = maxOf(0.003, noise * 2, peak * 0.05)
        val last = lastSound
        if (last != null) {
            // Згасання по 50 мс: коли рівень після удару перестав падати, далі — шум кімнати, а не вібрація.
            if (end > peakAt) {
                if (end - stepAt >= STEP_MS) {
                    val settled = stepMax < peak * 0.2 && stepPrev > 0 && stepMax >= stepPrev * PLATEAU
                    if (settled && plateauAt == null) plateauAt = stepAt
                    if (stepPrev > 0 && stepMax < stepPrev * PLATEAU) plateauAt = null
                    stepPrev = stepMax
                    stepMax = 0.0
                    stepAt = end
                }
                stepMax = max(stepMax, level)
            }
            val plateau = plateauAt
            if (plateau != null && end - plateau >= STEP_MS * 2) {
                estimate = max(1, ceil(plateau).toInt())
                finished = true
            } else if (end > PttCalibration.MAX_IMPULSE) {
                finished = true
            } else if (level >= release) {
                lastSound = end
            } else if (end - last >= QUIET_MS) {
                estimate = max(1, ceil(last).toInt())
                finished = true
            }
        } else if (end > ATTACK_WINDOW_MS) {
            // Удару не чути взагалі (вібрацію вимкнено або вона беззвучна): пауза не потрібна.
            // Якщо ж у кімнаті гучно, удар міг сховатися в шумі — такий замір не рахуємо.
            if (peak < SILENT_PEAK) estimate = 1
            finished = true
        } else if (level >= attack) {
            lastSound = end
        }
    }

    private var stepAt = 0.0
    private var stepMax = 0.0
    private var stepPrev = 0.0
    private var plateauAt: Double? = null

    private companion object {
        const val STEP_MS = 50.0
        /** Нижче цього рівня у вікні не було нічого, схожого на удар вібрації. */
        const val SILENT_PEAK = 0.02
        /** Рівень, що впав менш ніж на 20 % за 50 мс, уже не згасає. */
        const val PLATEAU = 0.8
        /** Вібровідгук Android іде через системну службу: на Mi 9 SE мікрофон чує його ≈ через 300 мс. */
        const val ATTACK_WINDOW_MS = 700
        /** Стільки тиші поспіль означає кінець: подвійний імпульс має паузу ≈ 20 мс. */
        const val QUIET_MS = 90
    }
}
