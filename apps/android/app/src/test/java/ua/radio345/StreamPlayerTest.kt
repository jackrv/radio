package ua.radio345

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class StreamPlayerTest {
    @Test fun liveQueueDoesNotDiscardFramesBeforeAudioTrackStarts() {
        // Типовий поріг AudioTrack — 3,5 с, програмний ліміт «Наживо» — 2,5 с.
        assertFalse(shouldDropStreamFrame(playedFrames = 0, queuedSeconds = 3.0, limitSeconds = 2.5))
        assertTrue(shouldDropStreamFrame(playedFrames = 1, queuedSeconds = 3.0, limitSeconds = 2.5))
        assertFalse(shouldDropStreamFrame(playedFrames = 1, queuedSeconds = 2.5, limitSeconds = 2.5))
    }
}
