package com.manik.kanmani

import org.junit.Assert.assertFalse
import org.junit.Test

class VoiceLockConfigTest {

    @Test
    fun voiceLockFeatureFlagIsDisabled() {
        assertFalse("Voice lock feature must be disabled by default for the release", VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED)
    }
}
