package com.manik.kanmani

object CommandGate {
    fun shouldRequireVoiceAuth(
        voiceAuthEnabled: Boolean,
        isVoiceLockFeatureEnabled: Boolean,
        hasEnrolledVoiceprint: Boolean,
        fromVerifiedVoice: Boolean,
        isSensitive: Boolean
    ): Boolean {
        if (!isVoiceLockFeatureEnabled) return false
        return isSensitive && voiceAuthEnabled && hasEnrolledVoiceprint && !fromVerifiedVoice
    }
}
