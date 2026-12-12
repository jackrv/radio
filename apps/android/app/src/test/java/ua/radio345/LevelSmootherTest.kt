package ua.radio345

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LevelSmootherTest {
    @Test fun oneColumnPerTenthOfASecondWithTheLoudestLevel() {
        var now = 0L
        val smoother = LevelSmoother { now }
        assertEquals(0.0, smoother.add(0.0)!!, 1e-9)
        now += 32; assertNull(smoother.add(1.0))
        now += 32; assertNull(smoother.add(0.0))
        now += 32
        val up = smoother.add(0.0)!!
        assertTrue("крок угору $up", up > 0.8)  // найгучніше за 96 мс, швидкий зріст
        now += 96
        val down = smoother.add(0.0)!!
        assertTrue("крок униз $down", down in 0.4..0.6)  // спад повільніший
    }

    @Test fun brokenLevelsDoNotStick() {
        var now = 0L
        val smoother = LevelSmoother { now }
        smoother.add(Double.NaN)
        now += 100
        assertEquals(0.0, smoother.add(Double.POSITIVE_INFINITY)!!, 1e-9)
    }
}
