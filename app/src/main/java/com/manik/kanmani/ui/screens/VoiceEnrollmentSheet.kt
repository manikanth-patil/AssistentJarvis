package com.manik.kanmani.ui.screens

import android.Manifest
import android.content.pm.PackageManager
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Save
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.SpeakerEmbeddingExtractor
import com.manik.kanmani.VoiceprintMath
import com.manik.kanmani.VoiceprintStore
import com.manik.kanmani.capturePcmSample
import com.manik.kanmani.ui.components.GlitchText
import com.manik.kanmani.ui.components.HudGlassPanel
import com.manik.kanmani.ui.components.HudPressScaleButton
import com.manik.kanmani.ui.components.WaveformBars
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

private val ENROLLMENT_PHRASES = listOf(
    "Jarvis, open my settings",
    "Jarvis, what time is it",
    "Jarvis, check my battery",
    "Jarvis, turn on the flashlight",
    "Jarvis, set a five minute timer",
    "Jarvis, what is today's date",
    "Jarvis, search the web",
    "Jarvis, remind me to take a break"
)

private const val MIN_ENROLL_PHRASES = 5
private const val MAX_ENROLL_PHRASES = 8

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun VoiceEnrollmentBottomSheet(
    extractor: SpeakerEmbeddingExtractor,
    voiceprintStore: VoiceprintStore,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onEnrolled: (phraseCount: Int) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val coroutineScope = rememberCoroutineScope()

    val collectedEmbeddings = remember { mutableStateListOf<FloatArray>() }
    var isCapturing by remember { mutableStateOf(false) }
    var liveRms by remember { mutableFloatStateOf(0f) }
    var phraseLockedFlash by remember { mutableStateOf(false) }
    var finalEncryptedBanner by remember { mutableStateOf(false) }
    var statusMessage by remember { mutableStateOf("Record 5 to 8 short phrases in your natural voice.") }

    val progressTarget = (collectedEmbeddings.size / MIN_ENROLL_PHRASES.toFloat()).coerceIn(0f, 1f)
    val animatedProgress by animateFloatAsState(
        targetValue = progressTarget,
        animationSpec = tween(durationMillis = if (reducedMotion) 0 else 450),
        label = "enrollRing"
    )

    val currentPhraseIndex = collectedEmbeddings.size.coerceAtMost(ENROLLMENT_PHRASES.lastIndex)
    val currentPhrase = ENROLLMENT_PHRASES[currentPhraseIndex]

    fun recordOnePhrase() {
        if (isCapturing || collectedEmbeddings.size >= MAX_ENROLL_PHRASES) return
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            statusMessage = "Microphone permission is required to enroll your voice."
            return
        }

        isCapturing = true
        phraseLockedFlash = false
        statusMessage = "CAPTURING (2.5s)... SAY: \"$currentPhrase\""

        coroutineScope.launch(Dispatchers.IO) {
            val pcm = capturePcmSample(durationMs = 2500L) { rms ->
                liveRms = rms
            }
            val embedding = if (pcm != null) extractor.extractEmbedding(pcm, 16_000) else null
            withContext(Dispatchers.Main) {
                isCapturing = false
                liveRms = 0f
                if (embedding != null) {
                    collectedEmbeddings.add(embedding)
                    phraseLockedFlash = true
                    val count = collectedEmbeddings.size
                    statusMessage = if (count >= MIN_ENROLL_PHRASES) {
                        "PHRASE $count LOCKED IN. READY TO SAVE VOICEPRINT OR ADD MORE."
                    } else {
                        "PHRASE $count / $MIN_ENROLL_PHRASES LOCKED IN."
                    }
                } else {
                    statusMessage = "AUDIO TOO QUIET OR SHORT. TRY SPEAKING CLEARLY."
                }
            }
        }
    }

    ModalBottomSheet(
        onDismissRequest = { if (!isCapturing) onDismiss() },
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 18.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            Text(
                text = "VOICE LOCK // ENROLLMENT",
                style = MaterialTheme.typography.headlineSmall,
                color = hudColors.cyan,
                modifier = Modifier.fillMaxWidth()
            )

            HudGlassPanel(
                accentColor = hudColors.amber,
                performanceMode = performanceMode,
                reducedMotion = reducedMotion,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    verticalAlignment = Alignment.Top,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Icon(Icons.Default.Warning, contentDescription = null, tint = hudColors.amber)
                    Text(
                        text = "Voice Lock is a convenience lock, not security — recordings can fool it. Your averaged voiceprint is encrypted via Android Keystore and never leaves this device.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = hudColors.textPrimary
                    )
                }
            }

            // Circular enrollment progress ring
            Box(
                modifier = Modifier.size(110.dp),
                contentAlignment = Alignment.Center
            ) {
                Canvas(modifier = Modifier.size(110.dp)) {
                    val stroke = 6.dp.toPx()
                    val diameter = this.size.minDimension - stroke
                    drawArc(
                        color = hudColors.surfaceVariant,
                        startAngle = -90f,
                        sweepAngle = 360f,
                        useCenter = false,
                        topLeft = Offset(stroke / 2f, stroke / 2f),
                        size = Size(diameter, diameter),
                        style = Stroke(width = stroke, cap = StrokeCap.Round)
                    )
                    drawArc(
                        color = if (collectedEmbeddings.size >= MIN_ENROLL_PHRASES) hudColors.green else hudColors.cyan,
                        startAngle = -90f,
                        sweepAngle = 360f * animatedProgress,
                        useCenter = false,
                        topLeft = Offset(stroke / 2f, stroke / 2f),
                        size = Size(diameter, diameter),
                        style = Stroke(width = stroke, cap = StrokeCap.Round)
                    )
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(
                        text = "${collectedEmbeddings.size}/$MIN_ENROLL_PHRASES",
                        style = MaterialTheme.typography.titleMedium,
                        fontWeight = FontWeight.Bold,
                        color = hudColors.cyan
                    )
                    Text(
                        text = "PHRASES",
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.textSecondary
                    )
                }
            }

            WaveformBars(
                amplitude = liveRms,
                isActive = isCapturing,
                barColor = if (isCapturing) hudColors.cyan else hudColors.electricBlue,
                reducedMotion = reducedMotion
            )

            AnimatedVisibility(
                visible = phraseLockedFlash && !finalEncryptedBanner,
                enter = fadeIn(),
                exit = fadeOut()
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    Icon(Icons.Default.CheckCircle, contentDescription = null, tint = hudColors.green)
                    GlitchText(
                        text = "PHRASE LOCKED IN",
                        color = hudColors.green,
                        reducedMotion = reducedMotion
                    )
                }
            }

            if (finalEncryptedBanner) {
                GlitchText(
                    text = "VOICEPRINT ENCRYPTED",
                    color = hudColors.green,
                    style = MaterialTheme.typography.titleMedium,
                    reducedMotion = reducedMotion
                )
            }

            HudGlassPanel(
                accentColor = hudColors.electricBlue,
                performanceMode = performanceMode,
                reducedMotion = reducedMotion,
                modifier = Modifier.fillMaxWidth()
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Text(
                        text = "PROMPT #${collectedEmbeddings.size + 1} (${extractor.modelDescription()})",
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.electricBlue
                    )
                    Text(
                        text = "\"$currentPhrase\"",
                        style = MaterialTheme.typography.titleMedium,
                        color = hudColors.textPrimary
                    )
                }
            }

            Text(
                text = statusMessage,
                style = MaterialTheme.typography.labelSmall,
                color = if (isCapturing) hudColors.cyan else hudColors.textSecondary,
                modifier = Modifier.fillMaxWidth()
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                HudPressScaleButton(
                    onClick = ::recordOnePhrase,
                    enabled = !isCapturing && !finalEncryptedBanner && collectedEmbeddings.size < MAX_ENROLL_PHRASES,
                    accentColor = hudColors.cyan,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Mic, contentDescription = null, tint = hudColors.cyan)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text(
                            text = if (isCapturing) "LISTENING..." else "CAPTURE",
                            style = MaterialTheme.typography.labelMedium,
                            color = hudColors.cyan
                        )
                    }
                }

                HudPressScaleButton(
                    onClick = {
                        val avg = VoiceprintMath.averageAndNormalize(collectedEmbeddings.toList())
                        if (avg != null && voiceprintStore.saveVoiceprint(avg, collectedEmbeddings.size)) {
                            finalEncryptedBanner = true
                            coroutineScope.launch {
                                if (!reducedMotion) delay(750L)
                                onEnrolled(collectedEmbeddings.size)
                                onDismiss()
                            }
                        } else {
                            statusMessage = "FAILED TO ENCRYPT VOICEPRINT."
                        }
                    },
                    enabled = !isCapturing && !finalEncryptedBanner && collectedEmbeddings.size >= MIN_ENROLL_PHRASES,
                    accentColor = hudColors.green,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Save, contentDescription = null, tint = hudColors.green)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("SAVE PRINT", style = MaterialTheme.typography.labelMedium, color = hudColors.green)
                    }
                }
            }
        }
    }
}
