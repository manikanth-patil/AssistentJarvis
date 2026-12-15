package com.manik.jarvis

import android.content.res.AssetManager
import android.util.Log
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.nio.channels.FileChannel

interface WakeWordDetector {
    fun isModelLoaded(): Boolean
    fun isUsingLegacyModel(): Boolean
    fun setThreshold(threshold: Float)
    fun processAudioChunk(pcmData: ShortArray): Boolean
    fun close()
}

class TfliteWakeWordDetector(
    private val assetManager: AssetManager,
    initialThreshold: Float = DEFAULT_THRESHOLD
) : WakeWordDetector {

    companion object {
        private const val TAG = "TfliteWakeWordDetector"
        private const val PRIMARY_MODEL_FILENAME = "jarvis_wake_word.tflite"
        private const val SAMPLE_RATE = 16000
        private const val WINDOW_SIZE = SAMPLE_RATE
        const val DEFAULT_THRESHOLD = 0.35f
    }

    private var interpreter: Interpreter? = null
    private var modelLoaded = false
    private var usingLegacyModel = false
    private val audioWindow = FloatArray(WINDOW_SIZE)
    private var samplesWritten = 0
    private var detectionThreshold = initialThreshold.coerceIn(0.10f, 0.95f)

    init {
        loadModel()
    }

    private fun openFirstAvailableModel(): Pair<String, android.content.res.AssetFileDescriptor> {
        return try {
            PRIMARY_MODEL_FILENAME to assetManager.openFd(PRIMARY_MODEL_FILENAME)
        } catch (_: Exception) {
            val fallbackName = assetManager.list("")
                ?.firstOrNull { it.endsWith(".tflite", ignoreCase = true) }
                ?: throw java.io.FileNotFoundException("No wake-word .tflite asset found")
            fallbackName to assetManager.openFd(fallbackName)
        }
    }

    private fun loadModel() {
        try {
            val (loadedName, descriptor) = openFirstAvailableModel()
            descriptor.use { fd ->
                FileInputStream(fd.fileDescriptor).use { input ->
                    val buffer = input.channel.map(
                        FileChannel.MapMode.READ_ONLY,
                        fd.startOffset,
                        fd.declaredLength
                    )
                    interpreter = Interpreter(buffer)
                }
            }

            val inputShape = interpreter!!.getInputTensor(0).shape()
            val outputShape = interpreter!!.getOutputTensor(0).shape()

            require(inputShape.contentEquals(intArrayOf(1, WINDOW_SIZE))) {
                "Unexpected model input shape: ${inputShape.contentToString()}"
            }
            require(outputShape.contentEquals(intArrayOf(1, 1))) {
                "Unexpected model output shape: ${outputShape.contentToString()}"
            }

            modelLoaded = true
            usingLegacyModel = (loadedName != PRIMARY_MODEL_FILENAME)
            Log.i(TAG, "Loaded wake-word model: $loadedName (legacy=$usingLegacyModel)")
        } catch (e: Exception) {
            interpreter?.close()
            interpreter = null
            modelLoaded = false
            usingLegacyModel = false
            Log.e(TAG, "Could not load wake-word model", e)
        }
    }

    @Synchronized
    override fun isModelLoaded(): Boolean = modelLoaded

    @Synchronized
    override fun isUsingLegacyModel(): Boolean = usingLegacyModel

    @Synchronized
    override fun setThreshold(threshold: Float) {
        detectionThreshold = threshold.coerceIn(0.10f, 0.95f)
    }

    @Synchronized
    override fun processAudioChunk(pcmData: ShortArray): Boolean {
        val model = interpreter ?: return false
        if (pcmData.isEmpty()) return false

        var detected = false

        for (sample in pcmData) {
            audioWindow[samplesWritten++] = sample / 32768.0f

            if (samplesWritten == WINDOW_SIZE) {
                val input = arrayOf(audioWindow.copyOf())
                val output = Array(1) { FloatArray(1) }

                try {
                    model.run(input, output)
                    val score = output[0][0]

                    if (score.isFinite() && score >= detectionThreshold) {
                        detected = true
                    }
                } catch (e: Exception) {
                    Log.e(TAG, "Inference failed", e)
                }

                // Retain half the window to provide 0.5-second hop size.
                System.arraycopy(
                    audioWindow,
                    WINDOW_SIZE / 2,
                    audioWindow,
                    0,
                    WINDOW_SIZE / 2
                )
                samplesWritten = WINDOW_SIZE / 2
            }
        }

        return detected
    }

    @Synchronized
    override fun close() {
        try {
            interpreter?.close()
        } catch (e: Exception) {
            Log.e(TAG, "Error closing interpreter", e)
        }

        interpreter = null
        modelLoaded = false
        usingLegacyModel = false
        samplesWritten = 0
        audioWindow.fill(0f)
    }
}
