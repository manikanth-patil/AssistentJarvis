package com.manik.kanmani

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Stores the user's averaged voiceprint encrypted locally using Android Keystore AES-256-GCM.
 * Raw audio and embedding values are never logged or transmitted off-device.
 */
class VoiceprintStore(context: Context) {

    companion object {
        private const val PREFS_NAME = "jarvis_secure_voiceprint"
        private const val KEY_ALIAS = "jarvis_voiceprint_aes_key"
        private const val KEY_PAYLOAD = "encrypted_voiceprint_v1"
        private const val KEY_PHRASE_COUNT = "enrolled_phrase_count"
        private const val ANDROID_KEYSTORE = "AndroidKeyStore"
        private const val TRANSFORMATION = "AES/GCM/NoPadding"
        private const val GCM_TAG_BITS = 128
        private const val IV_LENGTH_BYTES = 12
    }

    private val prefs = context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    fun hasVoiceprint(): Boolean = prefs.contains(KEY_PAYLOAD)

    fun enrolledPhraseCount(): Int = prefs.getInt(KEY_PHRASE_COUNT, 0)

    fun saveVoiceprint(embedding: FloatArray, phraseCount: Int): Boolean {
        val normalized = VoiceprintMath.l2Normalize(embedding) ?: return false
        return try {
            val plainBytes = ByteBuffer.allocate(normalized.size * 4)
                .order(ByteOrder.LITTLE_ENDIAN)
                .apply {
                    for (value in normalized) putFloat(value)
                }
                .array()

            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(Cipher.ENCRYPT_MODE, getOrCreateSecretKey())
            val iv = cipher.iv
            val cipherText = cipher.doFinal(plainBytes)

            val combined = ByteArray(1 + iv.size + cipherText.size)
            combined[0] = iv.size.toByte()
            System.arraycopy(iv, 0, combined, 1, iv.size)
            System.arraycopy(cipherText, 0, combined, 1 + iv.size, cipherText.size)

            val encoded = Base64.encodeToString(combined, Base64.NO_WRAP)
            prefs.edit()
                .putString(KEY_PAYLOAD, encoded)
                .putInt(KEY_PHRASE_COUNT, phraseCount)
                .apply()
            true
        } catch (_: Exception) {
            false
        }
    }

    fun loadVoiceprint(): FloatArray? {
        val encoded = prefs.getString(KEY_PAYLOAD, null) ?: return null
        return try {
            val combined = Base64.decode(encoded, Base64.NO_WRAP)
            if (combined.size <= 1 + IV_LENGTH_BYTES) return null

            val ivLen = combined[0].toInt() and 0xFF
            if (ivLen <= 0 || combined.size <= 1 + ivLen) return null

            val iv = combined.copyOfRange(1, 1 + ivLen)
            val cipherText = combined.copyOfRange(1 + ivLen, combined.size)

            val cipher = Cipher.getInstance(TRANSFORMATION)
            cipher.init(
                Cipher.DECRYPT_MODE,
                getOrCreateSecretKey(),
                GCMParameterSpec(GCM_TAG_BITS, iv)
            )
            val plainBytes = cipher.doFinal(cipherText)
            if (plainBytes.isEmpty() || plainBytes.size % 4 != 0) return null

            val buffer = ByteBuffer.wrap(plainBytes).order(ByteOrder.LITTLE_ENDIAN)
            FloatArray(plainBytes.size / 4) { buffer.float }
        } catch (_: Exception) {
            null
        }
    }

    fun deleteVoiceprint() {
        prefs.edit().remove(KEY_PAYLOAD).remove(KEY_PHRASE_COUNT).apply()
    }

    private fun getOrCreateSecretKey(): SecretKey {
        val keyStore = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        val existing = keyStore.getKey(KEY_ALIAS, null) as? SecretKey
        if (existing != null) return existing

        val keyGenerator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        val spec = KeyGenParameterSpec.Builder(
            KEY_ALIAS,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
        )
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build()
        keyGenerator.init(spec)
        return keyGenerator.generateKey()
    }
}
