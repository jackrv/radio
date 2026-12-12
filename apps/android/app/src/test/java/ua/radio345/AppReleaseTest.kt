package ua.radio345

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AppReleaseTest {
    private val sha = "ab".repeat(32)

    @Test
    fun parsesAndComparesVersion() {
        val release = AppRelease.parse("""{"versionCode": 7, "versionName": "1.6", "size": 13, "sha256": "${sha.uppercase()}"}""")!!
        assertEquals(AppRelease(7, "1.6", 13, sha), release)
        assertTrue(release.isNewerThan(6))
        assertFalse(release.isNewerThan(7))
    }

    @Test
    fun rejectsBrokenDescriptions() {
        assertNull(AppRelease.parse("not json"))
        assertNull(AppRelease.parse("""{"versionCode": 7, "versionName": "1.6", "size": 13, "sha256": "zz"}"""))
        assertNull(AppRelease.parse("""{"versionCode": 0, "versionName": "1.6", "size": 13, "sha256": "$sha"}"""))
        assertNull(AppRelease.parse("""{"versionCode": 7, "versionName": "1.6", "size": 0, "sha256": "$sha"}"""))
    }
}
