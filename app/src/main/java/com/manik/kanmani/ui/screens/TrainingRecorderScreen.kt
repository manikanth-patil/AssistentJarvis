package com.manik.kanmani.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowBack
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ui.components.HudGlassPanel
import com.manik.kanmani.ui.components.HudPressScaleButton
import com.manik.kanmani.ui.components.StaticSampleWaveform
import com.manik.kanmani.ui.components.WaveformBars
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.FileOutputStream
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.abs

enum class RecordCategory(
    val folderName: String,
    val displayName: String,
    val targetCount: Int
) {
    JARVIS("jarvis", "JARVIS (Positive)", 30),
    UNKNOWN("unknown", "UNKNOWN (Other Words)", 15),
    NOISE("noise", "SILENCE / NOISE", 15)
}

private val POSITIVE_GUIDED_PROMPTS = listOf(
    "Normal voice at arm's length: say \"Jarvis\"",
    "Speak slightly softer / closer to the phone: say \"Jarvis\"",
    "Speak from 1-2 meters away: say \"Jarvis\"",
    "Say it quickly and casually: \"Jarvis\"",
    "Say it clearly with slight emphasis: \"Jarvis\"",
    "Try with ambient room noise: \"Jarvis\""
)

private val UNKNOWN_GUIDED_PROMPTS = listOf(
    "Say a similar word (\"Service\", \"Travis\", \"Office\")",
    "Read a short sentence without saying \"Jarvis\"",
    "Speak everyday numbers (\"One two three four\")"
)

private val NOISE_GUIDED_PROMPTS = listOf(
    "Stay silent and capture 1.5s of quiet room tone",
    "Capture ambient fan, taps, or background noise"
)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TrainingRecorderScreen(
    performanceMode: PerformanceMode = PerformanceMode.BALANCED,
    reducedMotion: Boolean = false,
    onBack: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current

    var selectedCategory by remember { mutableStateOf(RecordCategory.JARVIS) }
    var isRecording by remember { mutableStateOf(false) }
    var isPlaying by remember { mutableStateOf(false) }
    var recordingStatusText by remember { mutableStateOf("PRESS RECORD TO CAPTURE (~1.2S FOR JARVIS)") }
    var stagedFile by remember { mutableStateOf<File?>(null) }
    var stagedCategory by remember { mutableStateOf<RecordCategory?>(null) }
    var stagedWaveform by remember { mutableStateOf(FloatArray(0)) }
    var counts by remember { mutableStateOf(emptyMap<RecordCategory, Int>()) }
    var recordingJob by remember { mutableStateOf<Job?>(null) }
    var playbackJob by remember { mutableStateOf<Job?>(null) }

    val recordingActive = remember { AtomicBoolean(false) }
    val playbackActive = remember { AtomicBoolean(false) }
    val coroutineScope = rememberCoroutineScope()

    val jarvisCount = counts[RecordCategory.JARVIS] ?: 0
    val negativeCount = (counts[RecordCategory.UNKNOWN] ?: 0) + (counts[RecordCategory.NOISE] ?: 0)

    val jarvisRingProgress by animateFloatAsState(
        targetValue = (jarvisCount / 30f).coerceIn(0f, 1f),
        animationSpec = tween(durationMillis = if (reducedMotion) 0 else 450),
        label = "jarvisRing"
    )
    val negRingProgress by animateFloatAsState(
        targetValue = (negativeCount / 30f).coerceIn(0f, 1f),
        animationSpec = tween(durationMillis = if (reducedMotion) 0 else 450),
        label = "negRing"
    )

    val currentGuidedTip = remember(selectedCategory, counts) {
        val count = counts[selectedCategory] ?: 0
        when (selectedCategory) {
            RecordCategory.JARVIS -> POSITIVE_GUIDED_PROMPTS[count % POSITIVE_GUIDED_PROMPTS.size]
            RecordCategory.UNKNOWN -> UNKNOWN_GUIDED_PROMPTS[count % UNKNOWN_GUIDED_PROMPTS.size]
            RecordCategory.NOISE -> NOISE_GUIDED_PROMPTS[count % NOISE_GUIDED_PROMPTS.size]
        }
    }

    fun refreshCounts() {
        val root = context.getExternalFilesDir("training_data") ?: return
        val newCounts = mutableMapOf<RecordCategory, Int>()
        for (category in RecordCategory.entries) {
            val directory = File(root, category.folderName)
            val count = if (directory.exists()) {
                directory.listFiles()?.count { it.isFile && it.extension.equals("wav", true) } ?: 0
            } else {
                0
            }
            newCounts[category] = count
        }
        counts = newCounts
    }

    fun stopPlayback() {
        playbackActive.set(false)
        isPlaying = false
    }

    fun stopRecording() {
        recordingActive.set(false)
        isRecording = false
        recordingStatusText = "FINALIZING AUDIO..."
    }

    fun handleBack() {
        recordingActive.set(false)
        playbackActive.set(false)
        isRecording = false
        isPlaying = false
        onBack()
    }

    BackHandler(enabled = true) {
        handleBack()
    }

    LaunchedEffect(Unit) {
        refreshCounts()
    }

    fun startRecording() {
        if (isRecording) return
        stopPlayback()

        val permission = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO)
        if (permission != PackageManager.PERMISSION_GRANTED) {
            recordingStatusText = "MICROPHONE PERMISSION REQUIRED!"
            return
        }

        val recordingCategory = selectedCategory
        stagedFile?.delete()
        stagedFile = null
        stagedCategory = null
        stagedWaveform = FloatArray(0)

        recordingActive.set(true)
        isRecording = true
        recordingStatusText = "CAPTURING (${recordingCategory.displayName})..."

        recordingJob = coroutineScope.launch(Dispatchers.IO) {
            val sampleRate = 16_000
            val channelConfig = AudioFormat.CHANNEL_IN_MONO
            val audioFormat = AudioFormat.ENCODING_PCM_16BIT

            val minimumBufferSize = AudioRecord.getMinBufferSize(sampleRate, channelConfig, audioFormat)
            if (minimumBufferSize <= 0) {
                withContext(Dispatchers.Main) {
                    recordingActive.set(false)
                    isRecording = false
                    recordingStatusText = "UNABLE TO INITIALIZE AUDIO BUFFER."
                }
                return@launch
            }

            val bufferSize = maxOf(minimumBufferSize, sampleRate * 2)
            var audioRecord: AudioRecord? = null
            var outputStream: FileOutputStream? = null
            val rawPcmFile = File(context.cacheDir, "jarvis_training_temp.pcm")

            try {
                if (rawPcmFile.exists()) rawPcmFile.delete()

                audioRecord = AudioRecord(
                    MediaRecorder.AudioSource.MIC,
                    sampleRate,
                    channelConfig,
                    audioFormat,
                    bufferSize
                )

                if (audioRecord.state != AudioRecord.STATE_INITIALIZED) {
                    withContext(Dispatchers.Main) {
                        recordingActive.set(false)
                        isRecording = false
                        recordingStatusText = "AUDIORECORD INITIALIZATION FAILED."
                    }
                    return@launch
                }

                outputStream = FileOutputStream(rawPcmFile)
                audioRecord.startRecording()

                val shortBuffer = ShortArray(bufferSize / 2)
                val startTime = System.currentTimeMillis()

                while (recordingActive.get()) {
                    val readSize = audioRecord.read(shortBuffer, 0, shortBuffer.size)
                    if (readSize > 0) {
                        val byteBuffer = ByteArray(readSize * 2)
                        for (i in 0 until readSize) {
                            val sample = shortBuffer[i].toInt()
                            byteBuffer[i * 2] = (sample and 0xFF).toByte()
                            byteBuffer[i * 2 + 1] = ((sample shr 8) and 0xFF).toByte()
                        }
                        outputStream.write(byteBuffer)
                    }

                    if (recordingCategory == RecordCategory.JARVIS &&
                        System.currentTimeMillis() - startTime >= 1200
                    ) {
                        recordingActive.set(false)
                    }
                }

                outputStream.flush()
                outputStream.close()
                outputStream = null

                try {
                    audioRecord.stop()
                } catch (_: Exception) {
                }
                try {
                    audioRecord.release()
                } catch (_: Exception) {
                }
                audioRecord = null

                if (!rawPcmFile.exists() || rawPcmFile.length() <= 0) {
                    withContext(Dispatchers.Main) {
                        isRecording = false
                        recordingStatusText = "NO AUDIO CAPTURED."
                    }
                    return@launch
                }

                val stagedWav = File(context.cacheDir, "jarvis_staged_recording.wav")
                if (stagedWav.exists()) stagedWav.delete()

                rawPcmFile.rawPcmToWav(stagedWav, sampleRate = 16_000, channels = 1, bitRate = 16)
                val waveformBins = extractWaveformPreviewBins(stagedWav, barCount = 32)

                withContext(Dispatchers.Main) {
                    stagedFile = stagedWav
                    stagedCategory = recordingCategory
                    stagedWaveform = waveformBins
                    isRecording = false
                    recordingStatusText = "SAMPLE CAPTURED (${recordingCategory.displayName}). PREVIEW OR SAVE."
                }
            } catch (exception: Exception) {
                withContext(Dispatchers.Main) {
                    stagedFile = null
                    stagedCategory = null
                    stagedWaveform = FloatArray(0)
                    isRecording = false
                    recordingStatusText = "RECORDING ERROR: ${exception.localizedMessage}"
                }
            } finally {
                recordingActive.set(false)
                try {
                    outputStream?.close()
                } catch (_: Exception) {
                }
                try {
                    audioRecord?.stop()
                } catch (_: Exception) {
                }
                try {
                    audioRecord?.release()
                } catch (_: Exception) {
                }
                try {
                    if (rawPcmFile.exists()) rawPcmFile.delete()
                } catch (_: Exception) {
                }
                withContext(Dispatchers.Main) {
                    isRecording = false
                }
            }
        }
    }

    fun playStagedRecording() {
        val file = stagedFile ?: return
        if (!file.exists() || file.length() <= 44) return
        if (isPlaying) {
            stopPlayback()
            return
        }

        playbackActive.set(true)
        isPlaying = true

        playbackJob = coroutineScope.launch(Dispatchers.IO) {
            var track: AudioTrack? = null
            try {
                val allBytes = file.readBytes()
                val pcmBytes = allBytes.copyOfRange(44, allBytes.size)
                val sampleRate = 16_000
                val minBuf = AudioTrack.getMinBufferSize(
                    sampleRate,
                    AudioFormat.CHANNEL_OUT_MONO,
                    AudioFormat.ENCODING_PCM_16BIT
                )
                val bufSize = maxOf(minBuf, 4096)

                track = AudioTrack.Builder()
                    .setAudioAttributes(
                        AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_MEDIA)
                            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                            .build()
                    )
                    .setAudioFormat(
                        AudioFormat.Builder()
                            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                            .setSampleRate(sampleRate)
                            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                            .build()
                    )
                    .setBufferSizeInBytes(bufSize)
                    .setTransferMode(AudioTrack.MODE_STREAM)
                    .build()

                track.play()
                var offset = 0
                while (playbackActive.get() && offset < pcmBytes.size) {
                    val toWrite = minOf(bufSize, pcmBytes.size - offset)
                    val written = track.write(pcmBytes, offset, toWrite)
                    if (written <= 0) break
                    offset += written
                }
            } catch (_: Exception) {
            } finally {
                try {
                    track?.stop()
                } catch (_: Exception) {
                }
                try {
                    track?.release()
                } catch (_: Exception) {
                }
                playbackActive.set(false)
                withContext(Dispatchers.Main) {
                    isPlaying = false
                }
            }
        }
    }

    fun deleteStagedRecording() {
        stopPlayback()
        stagedFile?.let { file ->
            runCatching { file.delete() }
        }
        stagedFile = null
        stagedCategory = null
        stagedWaveform = FloatArray(0)
        recordingStatusText = "STAGED SAMPLE PURGED."
    }

    fun saveStagedRecording() {
        stopPlayback()
        val staged = stagedFile ?: return
        val category = stagedCategory ?: return

        if (!staged.exists()) {
            stagedFile = null
            stagedCategory = null
            stagedWaveform = FloatArray(0)
            recordingStatusText = "STAGED FILE MISSING."
            return
        }

        coroutineScope.launch(Dispatchers.IO) {
            try {
                val root = context.getExternalFilesDir("training_data")
                    ?: throw IllegalStateException("Training storage unavailable.")
                val categoryDirectory = File(root, category.folderName)
                if (!categoryDirectory.exists()) categoryDirectory.mkdirs()

                var index = 1
                var finalFile: File
                while (true) {
                    finalFile = File(
                        categoryDirectory,
                        "${category.folderName}_${String.format(Locale.US, "%03d", index)}.wav"
                    )
                    if (!finalFile.exists()) break
                    index++
                }

                staged.copyTo(finalFile, overwrite = false)
                staged.delete()

                withContext(Dispatchers.Main) {
                    stagedFile = null
                    stagedCategory = null
                    stagedWaveform = FloatArray(0)
                    recordingStatusText = "SAVED TO ${category.displayName}!"
                    refreshCounts()
                }
            } catch (exception: Exception) {
                withContext(Dispatchers.Main) {
                    recordingStatusText = "SAVE FAILED: ${exception.localizedMessage}"
                }
            }
        }
    }

    DisposableEffect(Unit) {
        onDispose {
            recordingActive.set(false)
            playbackActive.set(false)
            recordingJob = null
            playbackJob = null
        }
    }

    Scaffold(
        containerColor = hudColors.background,
        topBar = {
            TopAppBar(
                title = {
                    Text(
                        text = "WAKE-WORD TRAINER",
                        style = MaterialTheme.typography.headlineSmall,
                        color = hudColors.cyan
                    )
                },
                navigationIcon = {
                    IconButton(
                        onClick = ::handleBack,
                        modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Default.ArrowBack,
                            contentDescription = "Back to HUD",
                            tint = hudColors.cyan
                        )
                    }
                },
                colors = TopAppBarDefaults.topAppBarColors(containerColor = hudColors.background)
            )
        }
    ) { innerPadding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
                .padding(16.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween
        ) {
            Column(
                modifier = Modifier.fillMaxWidth(),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                HudGlassPanel(
                    accentColor = hudColors.cyan,
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceEvenly
                        ) {
                            TrainingRingCounter(
                                label = "JARVIS",
                                count = jarvisCount,
                                target = 30,
                                progress = jarvisRingProgress,
                                accentColor = hudColors.cyan
                            )
                            TrainingRingCounter(
                                label = "NEGATIVES",
                                count = negativeCount,
                                target = 30,
                                progress = negRingProgress,
                                accentColor = hudColors.electricBlue
                            )
                        }
                        Text(
                            text = if (jarvisCount >= 30 && negativeCount >= 30) {
                                "DATASET TARGET MET. FOLLOW TRAINING.MD TO EXPORT JARVIS_WAKE_WORD.TFLITE."
                            } else {
                                "NEXT PROMPT: $currentGuidedTip"
                            },
                            style = MaterialTheme.typography.bodyMedium,
                            color = hudColors.textPrimary
                        )
                        Text(
                            text = "DIR: Android/data/${context.packageName}/files/training_data/",
                            style = MaterialTheme.typography.labelSmall,
                            color = hudColors.textSecondary
                        )
                    }
                }

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    RecordCategory.entries.forEach { category ->
                        val selected = selectedCategory == category
                        Surface(
                            onClick = { if (!isRecording) selectedCategory = category },
                            modifier = Modifier
                                .weight(1f)
                                .defaultMinSize(minHeight = 48.dp),
                            shape = RoundedCornerShape(10.dp),
                            color = if (selected) hudColors.cyan.copy(alpha = 0.16f) else hudColors.solidSurface,
                            border = BorderStroke(
                                1.dp,
                                if (selected) hudColors.cyan else hudColors.surfaceVariant
                            )
                        ) {
                            Column(
                                modifier = Modifier.padding(8.dp),
                                horizontalAlignment = Alignment.CenterHorizontally
                            ) {
                                Text(
                                    text = category.name,
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (selected) hudColors.cyan else hudColors.textPrimary
                                )
                                Text(
                                    text = "${counts[category] ?: 0}/${category.targetCount}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = hudColors.textSecondary
                                )
                            }
                        }
                    }
                }

                Text(
                    text = recordingStatusText,
                    style = MaterialTheme.typography.labelMedium,
                    color = if (isRecording) hudColors.red else hudColors.textPrimary
                )
            }

            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.Center
            ) {
                Box(
                    modifier = Modifier
                        .size(110.dp)
                        .clip(CircleShape)
                        .background(
                            Brush.linearGradient(
                                colors = if (isRecording) {
                                    listOf(hudColors.red, hudColors.amber)
                                } else {
                                    listOf(hudColors.cyan, hudColors.electricBlue)
                                }
                            )
                        ),
                    contentAlignment = Alignment.Center
                ) {
                    IconButton(
                        onClick = { if (isRecording) stopRecording() else startRecording() },
                        modifier = Modifier.fillMaxSize()
                    ) {
                        Icon(
                            imageVector = Icons.Default.Mic,
                            contentDescription = if (isRecording) "Stop recording" else "Record sample",
                            tint = hudColors.background,
                            modifier = Modifier.size(46.dp)
                        )
                    }
                }

                Spacer(modifier = Modifier.height(10.dp))

                if (isRecording) {
                    WaveformBars(
                        amplitude = 0.65f,
                        isActive = true,
                        barColor = hudColors.red,
                        reducedMotion = reducedMotion,
                        modifier = Modifier.padding(horizontal = 24.dp)
                    )
                } else if (stagedWaveform.isNotEmpty()) {
                    StaticSampleWaveform(
                        samples = stagedWaveform,
                        barColor = if (isPlaying) hudColors.green else hudColors.cyan,
                        modifier = Modifier.padding(horizontal = 24.dp)
                    )
                }
            }

            if (stagedFile != null && !isRecording) {
                Column(
                    modifier = Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    HudPressScaleButton(
                        onClick = ::playStagedRecording,
                        accentColor = hudColors.cyan,
                        reducedMotion = reducedMotion,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(
                                imageVector = if (isPlaying) Icons.Default.Stop else Icons.Default.PlayArrow,
                                contentDescription = null,
                                tint = hudColors.cyan
                            )
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = if (isPlaying) "STOP PREVIEW" else "PREVIEW SAMPLE",
                                style = MaterialTheme.typography.labelMedium,
                                color = hudColors.cyan
                            )
                        }
                    }

                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        HudPressScaleButton(
                            onClick = ::deleteStagedRecording,
                            accentColor = hudColors.red,
                            reducedMotion = reducedMotion,
                            modifier = Modifier.weight(1f)
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Delete, contentDescription = null, tint = hudColors.red)
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("DELETE", style = MaterialTheme.typography.labelMedium, color = hudColors.red)
                            }
                        }

                        HudPressScaleButton(
                            onClick = ::saveStagedRecording,
                            accentColor = hudColors.green,
                            reducedMotion = reducedMotion,
                            modifier = Modifier.weight(1f)
                        ) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Default.Save, contentDescription = null, tint = hudColors.green)
                                Spacer(modifier = Modifier.width(6.dp))
                                Text("SAVE WAV", style = MaterialTheme.typography.labelMedium, color = hudColors.green)
                            }
                        }
                    }
                }
            } else {
                Spacer(modifier = Modifier.height(56.dp))
            }
        }
    }
}

@Composable
private fun TrainingRingCounter(
    label: String,
    count: Int,
    target: Int,
    progress: Float,
    accentColor: androidx.compose.ui.graphics.Color
) {
    val hudColors = LocalJarvisColors.current
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(
            modifier = Modifier.size(72.dp),
            contentAlignment = Alignment.Center
        ) {
            Canvas(modifier = Modifier.size(72.dp)) {
                val stroke = 5.dp.toPx()
                val d = this.size.minDimension - stroke
                drawArc(
                    color = hudColors.surfaceVariant,
                    startAngle = -90f,
                    sweepAngle = 360f,
                    useCenter = false,
                    topLeft = Offset(stroke / 2f, stroke / 2f),
                    size = Size(d, d),
                    style = Stroke(width = stroke, cap = StrokeCap.Round)
                )
                drawArc(
                    color = if (count >= target) hudColors.green else accentColor,
                    startAngle = -90f,
                    sweepAngle = 360f * progress,
                    useCenter = false,
                    topLeft = Offset(stroke / 2f, stroke / 2f),
                    size = Size(d, d),
                    style = Stroke(width = stroke, cap = StrokeCap.Round)
                )
            }
            Text(
                text = "$count/$target",
                style = MaterialTheme.typography.labelMedium,
                fontWeight = FontWeight.Bold,
                color = if (count >= target) hudColors.green else accentColor
            )
        }
        Spacer(modifier = Modifier.height(4.dp))
        Text(text = label, style = MaterialTheme.typography.labelSmall, color = hudColors.textSecondary)
    }
}

private fun extractWaveformPreviewBins(wavFile: File, barCount: Int): FloatArray {
    return runCatching {
        val bytes = wavFile.readBytes()
        if (bytes.size <= 46) return@runCatching FloatArray(0)
        val totalSamples = (bytes.size - 44) / 2
        val bins = FloatArray(barCount)
        val step = maxOf(1, totalSamples / barCount)
        for (b in 0 until barCount) {
            var peak = 0
            val start = b * step
            val end = minOf(totalSamples, start + step)
            for (s in start until end) {
                val idx = 44 + s * 2
                val sample = ((bytes[idx + 1].toInt() shl 8) or (bytes[idx].toInt() and 0xFF)).toShort().toInt()
                val mag = abs(sample)
                if (mag > peak) peak = mag
            }
            bins[b] = (peak / 32768f).coerceIn(0.06f, 1f)
        }
        bins
    }.getOrDefault(FloatArray(0))
}

private fun File.rawPcmToWav(
    wavFile: File,
    sampleRate: Int,
    channels: Int,
    bitRate: Int
) {
    val rawData = readBytes()
    require(rawData.isNotEmpty()) { "PCM data is empty." }
    require(channels == 1) { "Only mono audio is supported." }
    require(sampleRate == 16_000) { "Sample rate must be 16000 Hz." }
    require(bitRate == 16) { "Bit depth must be 16-bit." }

    val totalAudioLen = rawData.size.toLong()
    val totalDataLen = totalAudioLen + 36
    val byteRate = sampleRate.toLong() * channels * bitRate / 8
    val blockAlign = channels * bitRate / 8

    val header = ByteArray(44)
    header[0] = 'R'.code.toByte()
    header[1] = 'I'.code.toByte()
    header[2] = 'F'.code.toByte()
    header[3] = 'F'.code.toByte()
    header[4] = (totalDataLen and 0xff).toByte()
    header[5] = ((totalDataLen shr 8) and 0xff).toByte()
    header[6] = ((totalDataLen shr 16) and 0xff).toByte()
    header[7] = ((totalDataLen shr 24) and 0xff).toByte()
    header[8] = 'W'.code.toByte()
    header[9] = 'A'.code.toByte()
    header[10] = 'V'.code.toByte()
    header[11] = 'E'.code.toByte()
    header[12] = 'f'.code.toByte()
    header[13] = 'm'.code.toByte()
    header[14] = 't'.code.toByte()
    header[15] = ' '.code.toByte()
    header[16] = 16
    header[20] = 1
    header[22] = channels.toByte()
    header[24] = (sampleRate and 0xff).toByte()
    header[25] = ((sampleRate shr 8) and 0xff).toByte()
    header[26] = ((sampleRate shr 16) and 0xff).toByte()
    header[27] = ((sampleRate shr 24) and 0xff).toByte()
    header[28] = (byteRate and 0xff).toByte()
    header[29] = ((byteRate shr 8) and 0xff).toByte()
    header[30] = ((byteRate shr 16) and 0xff).toByte()
    header[31] = ((byteRate shr 24) and 0xff).toByte()
    header[32] = blockAlign.toByte()
    header[34] = bitRate.toByte()
    header[36] = 'd'.code.toByte()
    header[37] = 'a'.code.toByte()
    header[38] = 't'.code.toByte()
    header[39] = 'a'.code.toByte()
    header[40] = (totalAudioLen and 0xff).toByte()
    header[41] = ((totalAudioLen shr 8) and 0xff).toByte()
    header[42] = ((totalAudioLen shr 16) and 0xff).toByte()
    header[43] = ((totalAudioLen shr 24) and 0xff).toByte()

    try {
        FileOutputStream(wavFile).use { output ->
            output.write(header)
            output.write(rawData)
            output.flush()
        }
    } catch (exception: Exception) {
        try {
            wavFile.delete()
        } catch (_: Exception) {
        }
        throw exception
    }

    delete()
}
