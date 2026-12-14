package com.manik.kanmani

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OrbStateTest {

    @Test
    fun reducerMapsFullAssistantLifecycleEvents() {
        var state: OrbState = OrbState.Idle()

        state = OrbStateReducer.reduce(state, OrbEvent.WakeDetected)
        assertEquals(OrbState.WakeWordDetected, state)

        state = OrbStateReducer.reduce(state, OrbEvent.MicListening(1.4f))
        assertTrue(state is OrbState.Listening)
        assertEquals(1.0f, (state as OrbState.Listening).amplitudeRms, 1e-5f)

        state = OrbStateReducer.reduce(state, OrbEvent.VoiceVerifyStarted(0.5f))
        assertTrue(state is OrbState.VoiceVerifying)

        state = OrbStateReducer.reduce(state, OrbEvent.VoiceVerifyResult(matched = true, similarity = 0.91f))
        assertTrue(state is OrbState.VoiceMatched)
        assertEquals("ACCESS GRANTED", state.statusLabel)

        state = OrbStateReducer.reduce(state, OrbEvent.QueryStarted)
        assertEquals(OrbState.Thinking, state)

        state = OrbStateReducer.reduce(state, OrbEvent.TtsStarted)
        assertTrue(state is OrbState.Speaking)

        state = OrbStateReducer.reduce(state, OrbEvent.TtsFinished(wakeWordActive = true, usingLegacyModel = true))
        assertTrue(state is OrbState.Idle)
        assertTrue((state as OrbState.Idle).usingLegacyModel)
    }

    @Test
    fun reducerMapsRejectionLockoutAndMissingModelErrors() {
        val rejected = OrbStateReducer.reduce(
            OrbState.VoiceVerifying(),
            OrbEvent.VoiceVerifyResult(matched = false, attempts = 3, lockedOut = true)
        )
        assertTrue(rejected is OrbState.VoiceRejected)
        assertTrue((rejected as OrbState.VoiceRejected).lockedOut)
        assertEquals("LOCKOUT // PIN REQUIRED", rejected.statusLabel)

        val missingModel = OrbStateReducer.reduce(
            OrbState.Idle(),
            OrbEvent.ServiceStatus(isListening = false, usingLegacyModel = false, modelLoaded = false)
        )
        assertTrue(missingModel is OrbState.ErrorOffline)
        assertEquals("WAKE MODEL MISSING", missingModel.statusLabel)
    }

    @Test
    fun motionPolicyScalesParticlesAndDisablesEffectsInBatterySaverOrReducedMotion() {
        assertTrue(MotionPolicy.isReducedMotion(0f))
        assertTrue(MotionPolicy.isReducedMotion(-1f))
        assertTrue(MotionPolicy.isReducedMotion(Float.NaN))
        assertFalse(MotionPolicy.isReducedMotion(1.0f))

        assertEquals(MotionPolicy.MAX_PARTICLES, MotionPolicy.effectiveParticleCount(PerformanceMode.HIGH, false))
        assertEquals(24, MotionPolicy.effectiveParticleCount(PerformanceMode.BALANCED, false))
        assertEquals(8, MotionPolicy.effectiveParticleCount(PerformanceMode.BATTERY_SAVER, false))
        assertEquals(0, MotionPolicy.effectiveParticleCount(PerformanceMode.HIGH, true))

        assertTrue(MotionPolicy.allowParallax(PerformanceMode.HIGH, false))
        assertTrue(MotionPolicy.allowParallax(PerformanceMode.BALANCED, false))
        assertFalse(MotionPolicy.allowParallax(PerformanceMode.BATTERY_SAVER, false))
        assertFalse(MotionPolicy.allowParallax(PerformanceMode.HIGH, true))

        assertFalse(MotionPolicy.allowBloomAndScanlines(PerformanceMode.BATTERY_SAVER, false))
        assertFalse(MotionPolicy.allowBloomAndScanlines(PerformanceMode.BALANCED, true))
        assertTrue(MotionPolicy.allowBloomAndScanlines(PerformanceMode.BALANCED, false))
    }
}
