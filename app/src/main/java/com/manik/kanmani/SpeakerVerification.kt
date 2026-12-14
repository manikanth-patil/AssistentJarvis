package com.manik.kanmani

import android.content.res.AssetManager
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.nio.channels.FileChannel
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Pure-Kotlin vector math utilities for speaker verification.
 */
object VoiceprintMath {

    fun l2Normalize(vector: FloatArray): FloatArray? {
        if (vector.isEmpty()) return null
        var sumSq = 0.0
        for (v in vector) {
            if (!v.isFinite()) return null
            sumSq += v.toDouble() * v.toDouble()
        }
        if (sumSq <= 1e-12) return null
        val norm = sqrt(sumSq).toFloat()
        return FloatArray(vector.size) { i -> vector[i] / norm }
    }

    fun cosineSimilarity(a: FloatArray, b: FloatArray): Float {
        if (a.isEmpty() || b.isEmpty() || a.size != b.size) return 0f
        var dot = 0.0
        var normA = 0.0
        var normB = 0.0
        for (i in a.indices) {
            val va = a[i].toDouble()
            val vb = b[i].toDouble()
            if (!va.isFinite() || !vb.isFinite()) return 0f
            dot += va * vb
            normA += va * va
            normB += vb * vb
        }
        val denom = sqrt(normA) * sqrt(normB)
        if (denom <= 1e-12) return 0f
        return (dot / denom).toFloat().coerceIn(-1f, 1f)
    }

    fun averageAndNormalize(embeddings: List<FloatArray>): FloatArray? {
        if (embeddings.isEmpty()) return null
        val dim = embeddings.first().size
        if (dim == 0 || embeddings.any { it.size != dim }) return null

        val avg = FloatArray(dim)
        var validCount = 0
        for (emb in embeddings) {
            val normalized = l2Normalize(emb) ?: continue
            for (i in 0 until dim) {
                avg[i] += normalized[i]
            }
            validCount++
        }
        if (validCount == 0) return null
        for (i in 0 until dim) {
            avg[i] /= validCount.toFloat()
        }
        return l2Normalize(avg)
    }

    fun isMatch(similarity: Float, threshold: Float): Boolean {
        if (!similarity.isFinite() || !threshold.isFinite()) return false
        return similarity >= threshold
    }
}

/**
 * Tracks consecutive voice verification failures and enforces biometric/PIN fallback lockout.
 */
class FailedAttemptTracker(
    maxAttempts: Int = 3
) {
    private val limit = maxAttempts.coerceAtLeast(1)
    private var failures = 0

    @Synchronized
    fun recordFailure(): Int {
        failures = (failures + 1).coerceAtMost(limit)
        return failures
    }

    @Synchronized
    fun recordSuccess() {
        failures = 0
    }

    @Synchronized
    fun isLockedOut(): Boolean = failures >= limit

    @Synchronized
    fun failureCount(): Int = failures

    @Synchronized
    fun remainingAttempts(): Int = (limit - failures).coerceAtLeast(0)
}

interface SpeakerEmbeddingExtractor {
    fun extractEmbedding(pcmData: ShortArray, sampleRate: Int = 16_000): FloatArray?
    fun isNeuralModelLoaded(): Boolean
    fun modelDescription(): String
    fun close()
}

/**
 * Pure-Kotlin acoustic voiceprint extractor (16 mel-spaced spectral band log energies +
 * 8 vocal/spectral summary descriptors = 24-dim L2-normalized vector).
 *
 * Serves as an on-device fallback when no pretrained neural speaker-embedding TFLite/ONNX
 * model (such as WeSpeaker / 3D-Speaker) is bundled in assets.
 */
class AcousticVoiceprintExtractor : SpeakerEmbeddingExtractor {

    companion object {
        private const val FRAME_SIZE = 256
        private const val HOP_SIZE = 160
        private const val NUM_MEL_BANDS = 16
        private const val FEATURE_DIM = 24
        private const val MIN_ACTIVE_SAMPLES = 1600 // 100ms at 16kHz
        private const val MIN_RMS_ENERGY = 0.008
    }

    override fun extractEmbedding(pcmData: ShortArray, sampleRate: Int): FloatArray? {
        if (pcmData.size < max(FRAME_SIZE, MIN_ACTIVE_SAMPLES) || sampleRate <= 0) return null

        val floatAudio = FloatArray(pcmData.size) { i -> pcmData[i] / 32768.0f }

        // Overall energy gate to reject silence/empty clips
        var totalSq = 0.0
        for (s in floatAudio) totalSq += s * s
        val totalRms = sqrt(totalSq / floatAudio.size)
        if (totalRms < MIN_RMS_ENERGY) return null

        // Pre-emphasis filter: y[n] = x[n] - 0.97 * x[n-1]
        val preEmph = FloatArray(floatAudio.size)
        preEmph[0] = floatAudio[0]
        for (i in 1 until floatAudio.size) {
            preEmph[i] = floatAudio[i] - 0.97f * floatAudio[i - 1]
        }

        val hann = FloatArray(FRAME_SIZE) { i ->
            (0.5 - 0.5 * cos(2.0 * PI * i / (FRAME_SIZE - 1))).toFloat()
        }

        // Precompute 16 mel-spaced bin frequencies up to Nyquist (up to 7600 Hz)
        val maxHz = min(7600.0, sampleRate / 2.0)
        val minMel = hzToMel(80.0)
        val maxMel = hzToMel(maxHz)
        val bandFreqs = DoubleArray(NUM_MEL_BANDS) { b ->
            val mel = minMel + (maxMel - minMel) * (b + 0.5) / NUM_MEL_BANDS
            melToHz(mel)
        }

        val bandSum = DoubleArray(NUM_MEL_BANDS)
        var zcrSum = 0.0
        var zcrSqSum = 0.0
        var centroidSum = 0.0
        var rolloffSum = 0.0
        var pitchPeriodSum = 0.0
        var pitchStrengthSum = 0.0
        var voicedFrames = 0
        var totalFrames = 0

        var start = 0
        val frame = FloatArray(FRAME_SIZE)
        while (start + FRAME_SIZE <= preEmph.size) {
            totalFrames++
            var frameSq = 0.0
            var zeroCrossings = 0
            for (i in 0 until FRAME_SIZE) {
                val raw = floatAudio[start + i]
                frameSq += raw * raw
                if (i > 0 && ((raw >= 0f && floatAudio[start + i - 1] < 0f) ||
                        (raw < 0f && floatAudio[start + i - 1] >= 0f))
                ) {
                    zeroCrossings++
                }
                frame[i] = preEmph[start + i] * hann[i]
            }

            val frameRms = sqrt(frameSq / FRAME_SIZE)
            if (frameRms >= MIN_RMS_ENERGY * 0.75) {
                voicedFrames++
                val zcr = zeroCrossings.toDouble() / FRAME_SIZE
                zcrSum += zcr
                zcrSqSum += zcr * zcr

                // Compute energy at each mel band frequency using Goertzel power
                val bandPowers = DoubleArray(NUM_MEL_BANDS)
                var totalPower = 1e-12
                var weightedFreqSum = 0.0
                for (b in 0 until NUM_MEL_BANDS) {
                    val p = goertzelPower(frame, bandFreqs[b], sampleRate)
                    bandPowers[b] = p
                    totalPower += p
                    weightedFreqSum += bandFreqs[b] * p
                    bandSum[b] += ln(1.0 + p)
                }

                centroidSum += (weightedFreqSum / totalPower) / maxHz

                // 85% spectral rolloff normalized to [0, 1]
                var cumulative = 0.0
                var rolloffNorm = 1.0
                for (b in 0 until NUM_MEL_BANDS) {
                    cumulative += bandPowers[b]
                    if (cumulative >= 0.85 * totalPower) {
                        rolloffNorm = bandFreqs[b] / maxHz
                        break
                    }
                }
                rolloffSum += rolloffNorm

                // Fundamental pitch estimate via normalized autocorrelation (75 Hz .. 350 Hz)
                val minLag = max(1, sampleRate / 350)
                val maxLag = min(FRAME_SIZE - 2, sampleRate / 75)
                var bestLag = minLag
                var bestCorr = 0.0
                val zeroLagEnergy = max(1e-9, frameSq)
                for (lag in minLag..maxLag) {
                    var ac = 0.0
                    for (i in 0 until FRAME_SIZE - lag) {
                        ac += floatAudio[start + i] * floatAudio[start + i + lag]
                    }
                    val normAc = ac / zeroLagEnergy
                    if (normAc > bestCorr) {
                        bestCorr = normAc
                        bestLag = lag
                    }
                }
                pitchPeriodSum += bestLag.toDouble() / maxLag
                pitchStrengthSum += bestCorr.coerceIn(0.0, 1.0)
            }

            start += HOP_SIZE
        }

        if (voicedFrames < 3) return null

        val features = FloatArray(FEATURE_DIM)
        var bandMean = 0.0
        for (b in 0 until NUM_MEL_BANDS) {
            bandMean += bandSum[b] / voicedFrames
        }
        bandMean /= NUM_MEL_BANDS

        // Mean-centered log-mel profile captures vocal-tract formant shape invariant to gain
        for (b in 0 until NUM_MEL_BANDS) {
            features[b] = ((bandSum[b] / voicedFrames) - bandMean).toFloat()
        }

        val zcrMean = zcrSum / voicedFrames
        val zcrVar = max(0.0, (zcrSqSum / voicedFrames) - zcrMean * zcrMean)
        features[16] = zcrMean.toFloat()
        features[17] = sqrt(zcrVar).toFloat()
        features[18] = (centroidSum / voicedFrames).toFloat()
        features[19] = (rolloffSum / voicedFrames).toFloat()
        features[20] = (voicedFrames.toDouble() / max(1, totalFrames)).toFloat()
        features[21] = (pitchPeriodSum / voicedFrames).toFloat()
        features[22] = (pitchStrengthSum / voicedFrames).toFloat()
        features[23] = (features[0] + features[1] - features[14] - features[15]) * 0.25f

        return VoiceprintMath.l2Normalize(features)
    }

    override fun isNeuralModelLoaded(): Boolean = false

    override fun modelDescription(): String =
        "Acoustic spectral fallback (no neural speaker_embedding.tflite asset bundled)"

    override fun close() = Unit

    private fun hzToMel(hz: Double): Double = 2595.0 * kotlin.math.log10(1.0 + hz / 700.0)

    private fun melToHz(mel: Double): Double = 700.0 * (Math.pow(10.0, mel / 2595.0) - 1.0)

    private fun goertzelPower(samples: FloatArray, targetHz: Double, sampleRate: Int): Double {
        val omega = 2.0 * PI * targetHz / sampleRate
        val coeff = 2.0 * cos(omega)
        var q0 = 0.0
        var q1 = 0.0
        var q2 = 0.0
        for (s in samples) {
            q0 = coeff * q1 - q2 + s
            q2 = q1
            q1 = q0
        }
        val real = q1 - q2 * cos(omega)
        val imag = q2 * sin(omega)
        return (real * real + imag * imag) / samples.size
    }
}

/**
 * Isolated TFLite speaker-embedding adapter that loads `assets/speaker_embedding.tflite`
 * when supplied, and cleanly falls back to [AcousticVoiceprintExtractor] otherwise.
 */
class TfliteSpeakerEmbeddingExtractor(
    private val assetManager: AssetManager
) : SpeakerEmbeddingExtractor {

    companion object {
        private const val MODEL_FILENAME = "speaker_embedding.tflite"
    }

    private val fallback = AcousticVoiceprintExtractor()
    private var interpreter: Interpreter? = null
    private var inputSize = 0
    private var outputDim = 0
    private var neuralLoaded = false

    init {
        loadOptionalNeuralModel()
    }

    private fun loadOptionalNeuralModel() {
        try {
            assetManager.openFd(MODEL_FILENAME).use { fd ->
                FileInputStream(fd.fileDescriptor).use { input ->
                    val buffer = input.channel.map(
                        FileChannel.MapMode.READ_ONLY,
                        fd.startOffset,
                        fd.declaredLength
                    )
                    val interp = Interpreter(buffer)
                    val inShape = interp.getInputTensor(0).shape()
                    val outShape = interp.getOutputTensor(0).shape()
                    require(inShape.size == 2 && inShape[0] == 1 && inShape[1] > 0)
                    require(outShape.size == 2 && outShape[0] == 1 && outShape[1] > 0)
                    interpreter = interp
                    inputSize = inShape[1]
                    outputDim = outShape[1]
                    neuralLoaded = true
                }
            }
        } catch (_: Exception) {
            interpreter?.close()
            interpreter = null
            neuralLoaded = false
        }
    }

    @Synchronized
    override fun extractEmbedding(pcmData: ShortArray, sampleRate: Int): FloatArray? {
        val model = interpreter ?: return fallback.extractEmbedding(pcmData, sampleRate)
        if (pcmData.isEmpty() || inputSize <= 0 || outputDim <= 0) return null

        val inputBuffer = FloatArray(inputSize)
        val copyCount = min(pcmData.size, inputSize)
        for (i in 0 until copyCount) {
            inputBuffer[i] = pcmData[i] / 32768.0f
        }
        val input = arrayOf(inputBuffer)
        val output = Array(1) { FloatArray(outputDim) }
        return try {
            model.run(input, output)
            VoiceprintMath.l2Normalize(output[0])
        } catch (_: Exception) {
            fallback.extractEmbedding(pcmData, sampleRate)
        }
    }

    @Synchronized
    override fun isNeuralModelLoaded(): Boolean = neuralLoaded

    @Synchronized
    override fun modelDescription(): String {
        return if (neuralLoaded) {
            "On-device TFLite speaker embedding ($MODEL_FILENAME, dim=$outputDim)"
        } else {
            fallback.modelDescription()
        }
    }

    @Synchronized
    override fun close() {
        try {
            interpreter?.close()
        } catch (_: Exception) {
        }
        interpreter = null
        neuralLoaded = false
        fallback.close()
    }
}
