package com.manik.kanmani

import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import kotlin.math.sqrt

/**
 * Captures 16 kHz mono PCM16 audio in memory for [durationMs] milliseconds.
 * Emits normalized RMS amplitude [0f..1f] via [onRmsUpdate] for live HUD visualizations.
 * Audio stays solely in memory and is discarded after embedding extraction.
 */
internal fun capturePcmSample(
    durationMs: Long = 2000L,
    sampleRate: Int = 16_000,
    onRmsUpdate: ((Float) -> Unit)? = null
): ShortArray? {
    val minBuf = AudioRecord.getMinBufferSize(
        sampleRate,
        AudioFormat.CHANNEL_IN_MONO,
        AudioFormat.ENCODING_PCM_16BIT
    )
    if (minBuf <= 0) return null
    val bufferSize = maxOf(minBuf, sampleRate / 2)
    var recorder: AudioRecord? = null

    return try {
        recorder = AudioRecord(
            MediaRecorder.AudioSource.MIC,
            sampleRate,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
            bufferSize
        )
        if (recorder.state != AudioRecord.STATE_INITIALIZED) return null

        val targetSamples = ((sampleRate * durationMs) / 1000L).toInt()
        val captured = ShortArray(targetSamples)
        val chunk = ShortArray(1024)
        var offset = 0
        val deadline = System.currentTimeMillis() + durationMs + 300L

        recorder.startRecording()
        while (offset < targetSamples && System.currentTimeMillis() < deadline) {
            val toRead = minOf(chunk.size, targetSamples - offset)
            val read = recorder.read(chunk, 0, toRead)
            if (read > 0) {
                System.arraycopy(chunk, 0, captured, offset, read)
                offset += read

                if (onRmsUpdate != null) {
                    var sumSq = 0.0
                    for (i in 0 until read) {
                        val norm = chunk[i] / 32768.0
                        sumSq += norm * norm
                    }
                    val rms = sqrt(sumSq / read).toFloat()
                    // Boost speech RMS slightly into [0, 1] visual range
                    onRmsUpdate((rms * 4.5f).coerceIn(0f, 1f))
                }
            } else if (read < 0) {
                break
            }
        }
        onRmsUpdate?.invoke(0f)
        if (offset < sampleRate / 3) null else captured.copyOf(offset)
    } catch (_: SecurityException) {
        null
    } catch (_: Exception) {
        null
    } finally {
        try {
            recorder?.stop()
        } catch (_: Exception) {
        }
        try {
            recorder?.release()
        } catch (_: Exception) {
        }
    }
}
