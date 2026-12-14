package com.manik.kanmani

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.sin

class SpeakerVerificationTest {

    @Test
    fun cosineSimilarityHandlesMatchMismatchAndEdgeCases() {
        val a = floatArrayOf(1f, 0f, 0f)
        val b = floatArrayOf(1f, 0f, 0f)
        val orthogonal = floatArrayOf(0f, 1f, 0f)
        val opposite = floatArrayOf(-1f, 0f, 0f)

        assertEquals(1.0f, VoiceprintMath.cosineSimilarity(a, b), 1e-5f)
        assertEquals(0.0f, VoiceprintMath.cosineSimilarity(a, orthogonal), 1e-5f)
        assertEquals(-1.0f, VoiceprintMath.cosineSimilarity(a, opposite), 1e-5f)

        // Edge cases: empty, mismatched dimension, zero norm
        assertEquals(0.0f, VoiceprintMath.cosineSimilarity(floatArrayOf(), a), 1e-5f)
        assertEquals(0.0f, VoiceprintMath.cosineSimilarity(floatArrayOf(1f, 2f), a), 1e-5f)
        assertEquals(0.0f, VoiceprintMath.cosineSimilarity(floatArrayOf(0f, 0f, 0f), a), 1e-5f)
    }

    @Test
    fun thresholdMatchingChecksBoundariesAccurately() {
        assertTrue(VoiceprintMath.isMatch(0.85f, 0.78f))
        assertTrue(VoiceprintMath.isMatch(0.78f, 0.78f))
        assertFalse(VoiceprintMath.isMatch(0.779f, 0.78f))
        assertFalse(VoiceprintMath.isMatch(Float.NaN, 0.78f))
    }

    @Test
    fun averageAndNormalizeProducesUnitVector() {
        val e1 = floatArrayOf(3f, 0f, 0f)
        val e2 = floatArrayOf(0f, 4f, 0f)
        val avg = VoiceprintMath.averageAndNormalize(listOf(e1, e2))
        assertNotNull(avg)
        assertEquals(1.0f, VoiceprintMath.cosineSimilarity(avg!!, avg), 1e-5f)
        assertEquals(0.7071f, avg[0], 1e-3f)
        assertEquals(0.7071f, avg[1], 1e-3f)
        assertNull(VoiceprintMath.averageAndNormalize(emptyList()))
    }

    @Test
    fun acousticExtractorRejectsEmptyAndSilentAudio() {
        val extractor = AcousticVoiceprintExtractor()
        assertNull(extractor.extractEmbedding(ShortArray(0), 16_000))
        assertNull(extractor.extractEmbedding(ShortArray(16_000) { 0 }, 16_000))
    }

    @Test
    fun acousticExtractorProducesConsistentNormalizedEmbeddingForVoicedSignal() {
        val extractor = AcousticVoiceprintExtractor()
        val lowVoice = ShortArray(16_000) { i ->
            val t = i / 16_000.0
            ((0.4 * sin(2 * PI * 130.0 * t) + 0.25 * sin(2 * PI * 260.0 * t)) * 20000).toInt().toShort()
        }
        val lowVoice2 = ShortArray(16_000) { i ->
            val t = i / 16_000.0
            ((0.35 * sin(2 * PI * 132.0 * t) + 0.22 * sin(2 * PI * 264.0 * t)) * 18000).toInt().toShort()
        }
        val highVoice = ShortArray(16_000) { i ->
            val t = i / 16_000.0
            ((0.4 * sin(2 * PI * 320.0 * t) + 0.25 * sin(2 * PI * 1900.0 * t)) * 20000).toInt().toShort()
        }

        val emb1 = extractor.extractEmbedding(lowVoice, 16_000)
        val emb2 = extractor.extractEmbedding(lowVoice2, 16_000)
        val embHigh = extractor.extractEmbedding(highVoice, 16_000)

        assertNotNull(emb1)
        assertNotNull(emb2)
        assertNotNull(embHigh)
        val sameSpeakerSim = VoiceprintMath.cosineSimilarity(emb1!!, emb2!!)
        val diffSpeakerSim = VoiceprintMath.cosineSimilarity(emb1, embHigh!!)
        assertTrue("Expected same-pitch signals ($sameSpeakerSim) to score higher than distinct ($diffSpeakerSim)", sameSpeakerSim > diffSpeakerSim)
    }

    @Test
    fun failedAttemptTrackerLocksOutAndResets() {
        val tracker = FailedAttemptTracker(maxAttempts = 3)
        assertFalse(tracker.isLockedOut())
        assertEquals(3, tracker.remainingAttempts())

        assertEquals(1, tracker.recordFailure())
        assertFalse(tracker.isLockedOut())
        assertEquals(2, tracker.remainingAttempts())

        assertEquals(2, tracker.recordFailure())
        assertFalse(tracker.isLockedOut())

        assertEquals(3, tracker.recordFailure())
        assertTrue(tracker.isLockedOut())
        assertEquals(0, tracker.remainingAttempts())

        tracker.recordSuccess()
        assertFalse(tracker.isLockedOut())
        assertEquals(0, tracker.failureCount())
        assertEquals(3, tracker.remainingAttempts())
    }
}
