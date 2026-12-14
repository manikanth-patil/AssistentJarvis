package com.manik.kanmani

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class PerformanceMode(val displayName: String, val subtitle: String) {
    HIGH("High", "Full particles, parallax, bloom, and scanlines (60 fps target)"),
    BALANCED("Balanced", "Moderate particles and subtle glow for smooth battery life"),
    BATTERY_SAVER("Battery saver", "Minimal particles; disables parallax, bloom, and scanlines")
}

sealed class OrbState(
    val statusLabel: String,
    val accessibilityDescription: String
) {
    data class Idle(
        val isWakeWordActive: Boolean = true,
        val usingLegacyModel: Boolean = false
    ) : OrbState(
        statusLabel = when {
            !isWakeWordActive -> "STANDBY // PAUSED"
            usingLegacyModel -> "ONLINE // LEGACY WAKE"
            else -> "ONLINE // LISTENING"
        },
        accessibilityDescription = when {
            !isWakeWordActive -> "Jarvis orb idle, wake-word listening paused"
            usingLegacyModel -> "Jarvis orb idle, listening with legacy wake-word model"
            else -> "Jarvis orb idle, listening for wake word"
        }
    )

    data object WakeWordDetected : OrbState(
        statusLabel = "WAKE SIGNAL DETECTED",
        accessibilityDescription = "Jarvis orb active, wake word detected"
    )

    data class Listening(
        val amplitudeRms: Float = 0f
    ) : OrbState(
        statusLabel = "MIC LIVE // CAPTURING",
        accessibilityDescription = "Jarvis orb listening to your voice"
    )

    data class VoiceVerifying(
        val progress: Float = 0f
    ) : OrbState(
        statusLabel = "VOICE LOCK: SCANNING",
        accessibilityDescription = "Jarvis orb scanning your voiceprint"
    )

    data class VoiceMatched(
        val similarity: Float = 1f
    ) : OrbState(
        statusLabel = "ACCESS GRANTED",
        accessibilityDescription = "Voice Lock matched, access granted"
    )

    data class VoiceRejected(
        val attempts: Int = 1,
        val lockedOut: Boolean = false
    ) : OrbState(
        statusLabel = if (lockedOut) "LOCKOUT // PIN REQUIRED" else "VOICE NOT RECOGNIZED",
        accessibilityDescription = if (lockedOut) {
            "Voice not recognized, locked out after $attempts attempts, PIN or biometric required"
        } else {
            "Voice not recognized, attempt $attempts"
        }
    )

    data object Thinking : OrbState(
        statusLabel = "PROCESSING // CORE LINK",
        accessibilityDescription = "Jarvis orb thinking and processing your request"
    )

    data class Speaking(
        val utteranceActive: Boolean = true
    ) : OrbState(
        statusLabel = "VOICE OUTPUT ACTIVE",
        accessibilityDescription = "Jarvis orb speaking response"
    )

    data class ErrorOffline(
        val reason: String = "LINK OFFLINE"
    ) : OrbState(
        statusLabel = reason,
        accessibilityDescription = "Jarvis orb error or offline: $reason"
    )
}

sealed class OrbEvent {
    data class ServiceStatus(val isListening: Boolean, val usingLegacyModel: Boolean, val modelLoaded: Boolean) : OrbEvent()
    data object WakeDetected : OrbEvent()
    data class MicListening(val amplitudeRms: Float = 0f) : OrbEvent()
    data class VoiceVerifyStarted(val progress: Float = 0f) : OrbEvent()
    data class VoiceVerifyResult(val matched: Boolean, val similarity: Float = 0f, val attempts: Int = 0, val lockedOut: Boolean = false) : OrbEvent()
    data object QueryStarted : OrbEvent()
    data object TtsStarted : OrbEvent()
    data class TtsFinished(val wakeWordActive: Boolean, val usingLegacyModel: Boolean) : OrbEvent()
    data class LinkError(val reason: String = "LINK OFFLINE") : OrbEvent()
    data class AssistantToggled(val active: Boolean, val usingLegacyModel: Boolean) : OrbEvent()
}

object OrbStateReducer {

    fun reduce(current: OrbState, event: OrbEvent): OrbState {
        return when (event) {
            is OrbEvent.ServiceStatus -> {
                if (!event.modelLoaded) {
                    OrbState.ErrorOffline("WAKE MODEL MISSING")
                } else if (current is OrbState.Idle || current is OrbState.ErrorOffline) {
                    OrbState.Idle(
                        isWakeWordActive = event.isListening,
                        usingLegacyModel = event.usingLegacyModel
                    )
                } else {
                    current
                }
            }
            OrbEvent.WakeDetected -> OrbState.WakeWordDetected
            is OrbEvent.MicListening -> OrbState.Listening(event.amplitudeRms.coerceIn(0f, 1f))
            is OrbEvent.VoiceVerifyStarted -> OrbState.VoiceVerifying(event.progress.coerceIn(0f, 1f))
            is OrbEvent.VoiceVerifyResult -> {
                if (event.matched) {
                    OrbState.VoiceMatched(event.similarity)
                } else {
                    OrbState.VoiceRejected(attempts = event.attempts, lockedOut = event.lockedOut)
                }
            }
            OrbEvent.QueryStarted -> OrbState.Thinking
            OrbEvent.TtsStarted -> OrbState.Speaking(utteranceActive = true)
            is OrbEvent.TtsFinished -> OrbState.Idle(
                isWakeWordActive = event.wakeWordActive,
                usingLegacyModel = event.usingLegacyModel
            )
            is OrbEvent.LinkError -> OrbState.ErrorOffline(event.reason)
            is OrbEvent.AssistantToggled -> OrbState.Idle(
                isWakeWordActive = event.active,
                usingLegacyModel = event.usingLegacyModel
            )
        }
    }
}

class JarvisOrbStateHolder(
    initialState: OrbState = OrbState.Idle()
) {
    private val _orbState = MutableStateFlow(initialState)
    val orbState: StateFlow<OrbState> = _orbState.asStateFlow()

    fun setState(state: OrbState) {
        _orbState.value = state
    }

    fun dispatch(event: OrbEvent) {
        _orbState.value = OrbStateReducer.reduce(_orbState.value, event)
    }
}

object MotionPolicy {
    const val MAX_PARTICLES = 48

    fun isReducedMotion(animatorDurationScale: Float): Boolean {
        return !animatorDurationScale.isFinite() || animatorDurationScale <= 0f
    }

    fun effectiveParticleCount(mode: PerformanceMode, reducedMotion: Boolean): Int {
        if (reducedMotion) return 0
        return when (mode) {
            PerformanceMode.HIGH -> MAX_PARTICLES
            PerformanceMode.BALANCED -> 24
            PerformanceMode.BATTERY_SAVER -> 8
        }
    }

    fun allowParallax(mode: PerformanceMode, reducedMotion: Boolean): Boolean {
        return !reducedMotion && mode != PerformanceMode.BATTERY_SAVER
    }

    fun allowBloomAndScanlines(mode: PerformanceMode, reducedMotion: Boolean): Boolean {
        return !reducedMotion && mode != PerformanceMode.BATTERY_SAVER
    }
}
