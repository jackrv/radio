package ua.radio345

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ScrollingWaveformTest {
    @Test fun onePeakKeepsItsHeightAndPositionAcrossTheNextColumnBoundary() {
        val waveform = ScrollingWaveform(36)
        val interval = ScrollingWaveform.SAMPLE_INTERVAL
        waveform.advance(0, 0.0)
        waveform.advance(interval, 1.0)
        val atEntry = waveform.bars(interval).maxBy { it.level }
        val halfway = waveform.bars(interval + interval / 2).maxBy { it.level }
        val edge = waveform.bars(interval * 2 - 1).maxBy { it.level }
        waveform.advance(interval * 2, 0.0)
        val next = waveform.bars(interval * 2).maxBy { it.level }

        assertTrue(atEntry.level > 0)
        assertEquals(atEntry.column - 0.5f, halfway.column, 0.0001f)
        assertEquals(edge.column, next.column, 0.0001f)
        assertEquals(atEntry.level, next.level, 0.0)
    }
}
