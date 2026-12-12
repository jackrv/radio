package ua.radio345

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PttCalibrationTest {
    @Test fun keepsTheLongestValidImpactAndLowersTheReserveAfterEachMeasurement() {
        val initial = PttCalibration()
        val first = initial.adding(40)
        val second = first.adding(30)
        val third = second.adding(35)
        assertEquals(listOf(1000, 290, 190, 120), listOf(initial, first, second, third).map { it.delay })
        assertEquals(3, PttCalibration(third.stored).count)
        assertEquals(third.stored, third.adding(80).stored)
        assertEquals(first.stored, first.adding(1000).stored)
    }

    @Test fun savesAnEarlyClickOnlyAfterQuiet() {
        val detector = PttClickDetector()
        for (ms in -25..0 step 5) detector.observe(0.001, ms.toDouble())
        for (ms in 5..25 step 5) detector.observe(0.03, ms.toDouble())
        // Подвійний імпульс: коротка пауза не означає кінця.
        for (ms in 30..45 step 5) detector.observe(0.001, ms.toDouble())
        for (ms in 50..60 step 5) detector.observe(0.03, ms.toDouble())
        for (ms in 65..145 step 5) detector.observe(0.001, ms.toDouble())
        assertNull(detector.estimate)
        detector.observe(0.001, 150.0)
        assertEquals(60, detector.estimate)
    }

    @Test fun measuresAClickHeardLate() {
        val detector = PttClickDetector()
        for (ms in -25..0 step 5) detector.observe(0.0003, ms.toDouble())
        for (ms in 5..295 step 5) detector.observe(0.0003, ms.toDouble())
        for (ms in 300..320 step 5) detector.observe(0.15, ms.toDouble())
        for (ms in 325..415 step 5) detector.observe(0.0003, ms.toDouble())
        assertEquals(320, detector.estimate)
    }

    @Test fun endsAfterRingdownOverRealRoomNoise() {
        // Профіль із журналу Mi 9 SE: глухий початок мікрофона, фон кімнати, удар ≈ 300 мс і довге згасання.
        val detector = PttClickDetector()
        for (ms in -25..0 step 5) detector.observe(0.0002, ms.toDouble())
        for (ms in 5..245 step 5) detector.observe(if (ms % 20 == 0) 0.004 else 0.002, ms.toDouble())
        val decay = mapOf(250 to 0.15, 300 to 0.15, 350 to 0.1, 400 to 0.05, 450 to 0.022, 500 to 0.01)
        for (ms in 250..545 step 5) detector.observe(decay.getValue(ms / 50 * 50), ms.toDouble())
        for (ms in 550..900 step 5) detector.observe(if (ms % 20 == 0) 0.006 else 0.003, ms.toDouble())
        assertEquals(545, detector.estimate)
    }

    @Test fun stopsWhereDecayMeetsLoudRoom() {
        // Шумна кімната (≈ 0,02) після удару: кінець — там, де рівень перестав падати.
        val detector = PttClickDetector()
        for (ms in -25..0 step 5) detector.observe(0.0002, ms.toDouble())
        for (ms in 5..245 step 5) detector.observe(0.0015, ms.toDouble())
        val decay = mapOf(250 to 0.2, 300 to 0.16, 350 to 0.11, 400 to 0.047, 450 to 0.028)
        for (ms in 250..495 step 5) detector.observe(decay.getValue(ms / 50 * 50), ms.toDouble())
        for (ms in 500..900 step 5) detector.observe(if (ms % 20 == 0) 0.023 else 0.015, ms.toDouble())
        assertEquals(500, detector.estimate)
    }

    @Test fun silentVibrationNeedsNoPause() {
        // Вібрацію вимкнено: у тихій кімнаті удару немає — замір вдалий, пауза мінімальна.
        val detector = PttClickDetector()
        for (ms in 5..705 step 5) detector.observe(0.002, ms.toDouble())
        assertTrue(detector.finished)
        assertEquals(1, detector.estimate)
    }

    @Test fun ignoresLateOrContinuousNoise() {
        val late = PttClickDetector()
        for (ms in 5..705 step 5) late.observe(0.001, ms.toDouble())
        late.observe(0.03, 710.0)
        assertTrue(late.finished)
        assertEquals(1, late.estimate)  // за вікном удару звук уже не вібрація

        val sustained = PttClickDetector()
        for (ms in 5..905 step 5) sustained.observe(0.03, ms.toDouble())
        assertTrue(sustained.finished)
        assertNull(sustained.estimate)
    }
}
