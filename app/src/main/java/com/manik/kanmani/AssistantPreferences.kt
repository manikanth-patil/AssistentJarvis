package com.manik.kanmani

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

enum class AiProvider(val displayName: String, val subtitle: String) {
    GEMINI("Google Gemini (Direct HTTPS)", "Uses your Gemini API key directly from this phone"),
    OFFLINE_SMART("Smart Offline Only", "100% on-device commands, date/time, battery, and math")
}

data class ReminderItem(
    val id: String = UUID.randomUUID().toString(),
    val title: String,
    val timeNote: String = "",
    val isDone: Boolean = false,
    val createdAt: Long = System.currentTimeMillis()
)

data class AssistantSettings(
    val provider: AiProvider = AiProvider.GEMINI,
    val geminiApiKey: String = "",
    val geminiModel: String = "gemini-2.5-flash",
    val userName: String = "Mani",
    val ttsEnabled: Boolean = true,
    val keepListeningInBackground: Boolean = false,
    val wakeWordThreshold: Float = 0.35f,
    // Voice Lock (speaker verification) settings
    val voiceAuthEnabled: Boolean = false,
    val voiceSimilarityThreshold: Float = 0.78f,
    val maxFailedVoiceAttempts: Int = 3,
    // Deep male "hacker" TTS voice settings
    val ttsVoiceName: String = "",
    val ttsPitch: Float = 0.68f,
    val ttsSpeechRate: Float = 0.90f,
    // HUD motion & performance mode
    val performanceMode: PerformanceMode = PerformanceMode.BALANCED
)

class AssistantPreferences(context: Context) {

    companion object {
        private const val PREFS_NAME = "jarvis_assistant_prefs"
        // Legacy preferences name kept strictly for one-time migration from older installs.
        private const val LEGACY_PREFS_NAME = "kanmani_assistant_prefs"
        private const val KEY_MIGRATED = "migrated_from_legacy_prefs"

        private const val KEY_PROVIDER = "ai_provider"
        private const val KEY_GEMINI_API_KEY = "gemini_api_key"
        private const val KEY_GEMINI_MODEL = "gemini_model"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_TTS_ENABLED = "tts_enabled"
        private const val KEY_KEEP_LISTENING = "keep_listening_background"
        private const val KEY_WAKE_THRESHOLD = "wake_word_threshold"
        private const val KEY_VOICE_AUTH_ENABLED = "voice_auth_enabled"
        private const val KEY_VOICE_SIMILARITY_THRESHOLD = "voice_similarity_threshold"
        private const val KEY_MAX_FAILED_VOICE_ATTEMPTS = "max_failed_voice_attempts"
        private const val KEY_TTS_VOICE_NAME = "tts_voice_name"
        private const val KEY_TTS_PITCH = "tts_pitch"
        private const val KEY_TTS_SPEECH_RATE = "tts_speech_rate"
        private const val KEY_PERFORMANCE_MODE = "performance_mode"
        private const val KEY_REMINDERS = "saved_reminders"
    }

    private val appContext = context.applicationContext
    private val prefs: SharedPreferences =
        appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    init {
        migrateLegacyPreferencesIfNeeded()
    }

    private fun migrateLegacyPreferencesIfNeeded() {
        if (prefs.getBoolean(KEY_MIGRATED, false)) return
        val legacy = appContext.getSharedPreferences(LEGACY_PREFS_NAME, Context.MODE_PRIVATE)
        val editor = prefs.edit()
        if (legacy.all.isNotEmpty()) {
            legacy.getString(KEY_PROVIDER, null)?.let { editor.putString(KEY_PROVIDER, it) }
            legacy.getString(KEY_GEMINI_API_KEY, null)?.let { editor.putString(KEY_GEMINI_API_KEY, it) }
            legacy.getString(KEY_GEMINI_MODEL, null)?.let { editor.putString(KEY_GEMINI_MODEL, it) }
            legacy.getString(KEY_USER_NAME, null)?.let { editor.putString(KEY_USER_NAME, it) }
            if (legacy.contains(KEY_TTS_ENABLED)) editor.putBoolean(KEY_TTS_ENABLED, legacy.getBoolean(KEY_TTS_ENABLED, true))
            if (legacy.contains(KEY_KEEP_LISTENING)) editor.putBoolean(KEY_KEEP_LISTENING, legacy.getBoolean(KEY_KEEP_LISTENING, false))
            if (legacy.contains(KEY_WAKE_THRESHOLD)) editor.putFloat(KEY_WAKE_THRESHOLD, legacy.getFloat(KEY_WAKE_THRESHOLD, 0.35f))
            legacy.getString(KEY_REMINDERS, null)?.let { editor.putString(KEY_REMINDERS, it) }
        }
        editor.putBoolean(KEY_MIGRATED, true).apply()
    }

    fun loadSettings(): AssistantSettings {
        val providerName = prefs.getString(KEY_PROVIDER, AiProvider.GEMINI.name)
        val provider = runCatching { AiProvider.valueOf(providerName ?: "") }
            .getOrDefault(AiProvider.GEMINI)

        val perfName = prefs.getString(KEY_PERFORMANCE_MODE, PerformanceMode.BALANCED.name)
        val perfMode = runCatching { PerformanceMode.valueOf(perfName ?: "") }
            .getOrDefault(PerformanceMode.BALANCED)

        val voiceAuth = if (VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) {
            prefs.getBoolean(KEY_VOICE_AUTH_ENABLED, false)
        } else {
            false
        }

        return AssistantSettings(
            provider = provider,
            geminiApiKey = prefs.getString(KEY_GEMINI_API_KEY, "") ?: "",
            geminiModel = prefs.getString(KEY_GEMINI_MODEL, "gemini-2.5-flash") ?: "gemini-2.5-flash",
            userName = prefs.getString(KEY_USER_NAME, "Mani")?.ifBlank { "Mani" } ?: "Mani",
            ttsEnabled = prefs.getBoolean(KEY_TTS_ENABLED, true),
            keepListeningInBackground = prefs.getBoolean(KEY_KEEP_LISTENING, false),
            wakeWordThreshold = prefs.getFloat(KEY_WAKE_THRESHOLD, 0.35f).coerceIn(0.15f, 0.90f),
            voiceAuthEnabled = voiceAuth,
            voiceSimilarityThreshold = prefs.getFloat(KEY_VOICE_SIMILARITY_THRESHOLD, 0.78f).coerceIn(0.40f, 0.95f),
            maxFailedVoiceAttempts = prefs.getInt(KEY_MAX_FAILED_VOICE_ATTEMPTS, 3).coerceIn(1, 10),
            ttsVoiceName = prefs.getString(KEY_TTS_VOICE_NAME, "") ?: "",
            ttsPitch = prefs.getFloat(KEY_TTS_PITCH, 0.68f).coerceIn(0.45f, 1.20f),
            ttsSpeechRate = prefs.getFloat(KEY_TTS_SPEECH_RATE, 0.90f).coerceIn(0.60f, 1.50f),
            performanceMode = perfMode
        )
    }

    fun saveSettings(settings: AssistantSettings) {
        prefs.edit()
            .putString(KEY_PROVIDER, settings.provider.name)
            .putString(KEY_GEMINI_API_KEY, settings.geminiApiKey.trim())
            .putString(KEY_GEMINI_MODEL, settings.geminiModel.trim().ifBlank { "gemini-2.5-flash" })
            .putString(KEY_USER_NAME, settings.userName.trim().ifBlank { "Mani" })
            .putBoolean(KEY_TTS_ENABLED, settings.ttsEnabled)
            .putBoolean(KEY_KEEP_LISTENING, settings.keepListeningInBackground)
            .putFloat(KEY_WAKE_THRESHOLD, settings.wakeWordThreshold.coerceIn(0.15f, 0.90f))
            .putBoolean(KEY_VOICE_AUTH_ENABLED, if (VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) settings.voiceAuthEnabled else false)
            .putFloat(KEY_VOICE_SIMILARITY_THRESHOLD, settings.voiceSimilarityThreshold.coerceIn(0.40f, 0.95f))
            .putInt(KEY_MAX_FAILED_VOICE_ATTEMPTS, settings.maxFailedVoiceAttempts.coerceIn(1, 10))
            .putString(KEY_TTS_VOICE_NAME, settings.ttsVoiceName)
            .putFloat(KEY_TTS_PITCH, settings.ttsPitch.coerceIn(0.45f, 1.20f))
            .putFloat(KEY_TTS_SPEECH_RATE, settings.ttsSpeechRate.coerceIn(0.60f, 1.50f))
            .putString(KEY_PERFORMANCE_MODE, settings.performanceMode.name)
            .apply()
    }

    fun loadReminders(): List<ReminderItem> {
        val raw = prefs.getString(KEY_REMINDERS, null) ?: return emptyList()
        return runCatching {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val obj = arr.getJSONObject(i)
                    add(
                        ReminderItem(
                            id = obj.optString("id", UUID.randomUUID().toString()),
                            title = obj.optString("title", ""),
                            timeNote = obj.optString("timeNote", ""),
                            isDone = obj.optBoolean("isDone", false),
                            createdAt = obj.optLong("createdAt", System.currentTimeMillis())
                        )
                    )
                }
            }.filter { it.title.isNotBlank() }
        }.getOrDefault(emptyList())
    }

    fun saveReminders(reminders: List<ReminderItem>) {
        val arr = JSONArray()
        for (item in reminders) {
            arr.put(
                JSONObject().apply {
                    put("id", item.id)
                    put("title", item.title)
                    put("timeNote", item.timeNote)
                    put("isDone", item.isDone)
                    put("createdAt", item.createdAt)
                }
            )
        }
        prefs.edit().putString(KEY_REMINDERS, arr.toString()).apply()
    }
}
