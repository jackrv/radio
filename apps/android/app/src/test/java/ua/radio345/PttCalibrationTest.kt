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
        assertEquals(listOf(1000, 220, 140, 95), listOf(initial, first, second, third).map { it.delay })
        assertEquals(3, PttCalibration(third.stored).count)
        assertEquals(third.stored, third.adding(80).stored)
        assertEquals(first.stored, first.adding(500).stored)
    }

    @Test fun savesAnEarlyClickOnlyAfterQuiet() {
        val detector = PttClickDetector()
        for (ms in -25..0 step 5) detector.observe(0.001, ms.toDouble())
        for (ms in 5..25 step 5) detector.observe(0.03, ms.toDouble())
        for (ms in 30..65 step 5) detector.observe(0.001, ms.toDouble())
        assertNull(detector.estimate)
        detector.observe(0.001, 70.0)
        assertEquals(25, detector.estimate)
    }

    @Test fun ignoresLateOrContinuousNoise() {
        val late = PttClickDetector()
        for (ms in 5..125 step 5) late.observe(0.001, ms.toDouble())
        late.observe(0.03, 130.0)
        assertTrue(late.finished)
        assertNull(late.estimate)

        val sustained = PttClickDetector()
        for (ms in 5..355 step 5) sustained.observe(0.03, ms.toDouble())
        assertTrue(sustained.finished)
        assertNull(sustained.estimate)
    }
}
