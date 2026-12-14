package com.manik.kanmani

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CommandGateTest {

    @Test
    fun whenVoiceLockDisabledFlagIsFalse_neverRequiresAuth() {
        val result = CommandGate.shouldRequireVoiceAuth(
            voiceAuthEnabled = true,
            isVoiceLockFeatureEnabled = false,
            hasEnrolledVoiceprint = true,
            fromVerifiedVoice = false,
            isSensitive = true
        )
        assertFalse("CommandGate must never require auth when VOICE_LOCK_FEATURE_ENABLED is false", result)
    }

    @Test
    fun whenVoiceLockEnabledFlagIsTrue_requiresAuthForSensitiveActions() {
        val result = CommandGate.shouldRequireVoiceAuth(
            voiceAuthEnabled = true,
            isVoiceLockFeatureEnabled = true,
            hasEnrolledVoiceprint = true,
            fromVerifiedVoice = false,
            isSensitive = true
        )
        assertTrue("CommandGate should require auth when enabled and unverified", result)
    }
}
