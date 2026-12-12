package ua.radio345

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class PttVoiceMotionTest {
    @Test fun oneRipplePerSyllableAndNoneInSilence() {
        val motion = PttVoiceMotion()
        var t = 0f
        fun run(seconds: Float, level: Float) { repeat((seconds * 60).toInt()) { t += 1 / 60f; motion.advance(t, level) } }
        run(0.5f, 0.02f)
        assertEquals(0, motion.ripples.size)
        run(0.2f, 0.8f); run(0.2f, 0.05f)   // склад
        run(0.2f, 0.7f); run(0.2f, 0.05f)   // ще склад
        assertEquals(2, motion.ripples.size)
        run(2f, 0.02f)
        assertEquals(0, motion.ripples.size)
        assertTrue(motion.amplitude < 0.05f)
    }
}
