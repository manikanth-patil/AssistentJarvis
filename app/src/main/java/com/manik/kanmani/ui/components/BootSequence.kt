package com.manik.kanmani.ui.components

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.manik.kanmani.AiProvider
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.delay

@Composable
fun BootSequenceOverlay(
    wakeModelLoaded: Boolean,
    usingLegacyWakeModel: Boolean,
    hasVoiceprint: Boolean,
    voiceLockEnabled: Boolean,
    aiProvider: AiProvider,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onBootComplete: () -> Unit
) {
    val hudColors = LocalJarvisColors.current

    val bootLines = remember(wakeModelLoaded, usingLegacyWakeModel, hasVoiceprint, voiceLockEnabled, aiProvider) {
        listOf(
            "INITIALIZING JARVIS CORE v2.4...",
            "WAKE ENGINE: " + when {
                !wakeModelLoaded -> "OFFLINE (MODEL MISSING)"
                usingLegacyWakeModel -> "ACTIVE (LEGACY WAKE MODEL)"
                else -> "ARMED ('JARVIS')"
            },
            "VOICE LOCK: " + when {
                voiceLockEnabled && hasVoiceprint -> "ENFORCED (AES-GCM KEYSTORE)"
                hasVoiceprint -> "ENROLLED // STANDBY"
                else -> "NOT ENROLLED"
            },
            "AI LINK: ${aiProvider.displayName.uppercase()}"
        )
    }

    var visibleLineCount by remember { mutableIntStateOf(if (reducedMotion) bootLines.size else 0) }
    val ringIgnition = remember { Animatable(if (reducedMotion) 1f else 0f) }

    LaunchedEffect(reducedMotion) {
        if (reducedMotion) {
            onBootComplete()
            return@LaunchedEffect
        }
        for (i in 1..bootLines.size) {
            visibleLineCount = i
            delay(360L)
        }
        ringIgnition.animateTo(
            targetValue = 1f,
            animationSpec = tween(durationMillis = 850, easing = FastOutSlowInEasing)
        )
        delay(220L)
        onBootComplete()
    }

    val interactionSource = remember { MutableInteractionSource() }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(hudColors.background)
            .clickable(
                interactionSource = interactionSource,
                indication = null,
                onClick = onBootComplete
            )
            .semantics {
                contentDescription = "Jarvis boot sequence. Tap anywhere to skip."
            }
            .padding(24.dp),
        contentAlignment = Alignment.Center
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(20.dp)
        ) {
            // Ring-by-ring arc-reactor ignition preview
            Canvas(modifier = Modifier.size(136.dp)) {
                val progress = ringIgnition.value
                val cx = size.width / 2f
                val cy = size.height / 2f
                val maxR = size.minDimension / 2f - 8.dp.toPx()

                val ring1 = (progress * 3f).coerceIn(0f, 1f)
                val ring2 = ((progress - 0.25f) * 3f).coerceIn(0f, 1f)
                val ring3 = ((progress - 0.50f) * 2.5f).coerceIn(0f, 1f)

                if (ring1 > 0f) {
                    drawArc(
                        color = hudColors.cyan,
                        startAngle = -90f,
                        sweepAngle = 360f * ring1,
                        useCenter = false,
                        topLeft = Offset(cx - maxR, cy - maxR),
                        size = Size(maxR * 2f, maxR * 2f),
                        style = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round)
                    )
                }
                if (ring2 > 0f) {
                    val r2 = maxR * 0.72f
                    drawArc(
                        color = hudColors.electricBlue,
                        startAngle = 90f,
                        sweepAngle = -360f * ring2,
                        useCenter = false,
                        topLeft = Offset(cx - r2, cy - r2),
                        size = Size(r2 * 2f, r2 * 2f),
                        style = Stroke(width = 2.5.dp.toPx(), cap = StrokeCap.Round)
                    )
                }
                if (ring3 > 0f) {
                    drawCircle(
                        color = hudColors.cyan.copy(alpha = 0.7f * ring3),
                        radius = maxR * 0.28f * ring3,
                        center = Offset(cx, cy)
                    )
                }
            }

            HudGlassPanel(
                modifier = Modifier.fillMaxWidth(),
                accentColor = hudColors.cyan,
                performanceMode = performanceMode,
                reducedMotion = reducedMotion
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    GlitchText(
                        text = "J.A.R.V.I.S. // TERMINAL BOOT",
                        color = hudColors.cyan,
                        style = MaterialTheme.typography.titleMedium,
                        reducedMotion = reducedMotion
                    )
                    bootLines.take(visibleLineCount).forEachIndexed { idx, line ->
                        TypewriterText(
                            fullText = "> $line",
                            color = if (idx == bootLines.lastIndex) hudColors.green else hudColors.textPrimary,
                            style = MaterialTheme.typography.bodyMedium,
                            reducedMotion = reducedMotion,
                            showCursor = idx == visibleLineCount - 1,
                            selectable = false
                        )
                    }
                    Spacer(modifier = Modifier.height(4.dp))
                    Text(
                        text = "[ TAP ANYWHERE TO SKIP ]",
                        color = hudColors.textSecondary,
                        style = MaterialTheme.typography.labelSmall,
                        fontWeight = FontWeight.Medium,
                        fontSize = 10.sp
                    )
                }
            }
        }
    }
}
