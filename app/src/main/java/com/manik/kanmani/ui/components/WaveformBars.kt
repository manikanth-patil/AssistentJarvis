package com.manik.kanmani.ui.components

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

@Composable
fun WaveformBars(
    modifier: Modifier = Modifier,
    amplitude: Float = 0f,
    isActive: Boolean = false,
    barCount: Int = 24,
    barColor: Color = LocalJarvisColors.current.cyan,
    reducedMotion: Boolean = false
) {
    val isResumed = rememberIsAppResumed()
    val phaseState = if (isActive && isResumed && !reducedMotion) {
        val transition = rememberInfiniteTransition(label = "waveformPhase")
        transition.animateFloat(
            initialValue = 0f,
            targetValue = (2 * PI).toFloat(),
            animationSpec = infiniteRepeatable(
                animation = tween(900, easing = LinearEasing),
                repeatMode = RepeatMode.Restart
            ),
            label = "wavePhase"
        )
    } else {
        remember { androidx.compose.runtime.mutableFloatStateOf(0f) }
    }

    val safeBars = barCount.coerceIn(8, 48)

    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(36.dp)
    ) {
        val gap = size.width / safeBars
        val barWidth = (gap * 0.55f).coerceAtLeast(2.dp.toPx())
        val centerY = size.height / 2f
        val phase = phaseState.value
        val activeAmp = if (isActive) amplitude.coerceIn(0.15f, 1f) else 0.08f

        for (i in 0 until safeBars) {
            val env = sin(PI * (i + 0.5) / safeBars).toFloat()
            val mod = if (isActive && !reducedMotion) {
                0.35f + 0.65f * abs(sin(phase + i * 0.55f))
            } else {
                0.35f
            }
            val barH = (size.height * activeAmp * env * mod).coerceAtLeast(4.dp.toPx())
            val x = i * gap + (gap - barWidth) / 2f
            drawRoundRect(
                color = barColor.copy(alpha = if (isActive) 0.9f else 0.35f),
                topLeft = Offset(x, centerY - barH / 2f),
                size = Size(barWidth, barH),
                cornerRadius = CornerRadius(barWidth / 2f, barWidth / 2f)
            )
        }
    }
}

@Composable
fun StaticSampleWaveform(
    samples: FloatArray,
    modifier: Modifier = Modifier,
    barColor: Color = LocalJarvisColors.current.cyan
) {
    Canvas(
        modifier = modifier
            .fillMaxWidth()
            .height(44.dp)
    ) {
        if (samples.isEmpty()) return@Canvas
        val barCount = samples.size
        val gap = size.width / barCount
        val barWidth = (gap * 0.6f).coerceAtLeast(2.dp.toPx())
        val centerY = size.height / 2f

        for (i in samples.indices) {
            val amp = samples[i].coerceIn(0.05f, 1f)
            val barH = (size.height * amp).coerceAtLeast(4.dp.toPx())
            val x = i * gap + (gap - barWidth) / 2f
            drawRoundRect(
                color = barColor.copy(alpha = 0.85f),
                topLeft = Offset(x, centerY - barH / 2f),
                size = Size(barWidth, barH),
                cornerRadius = CornerRadius(barWidth / 2f, barWidth / 2f)
            )
        }
    }
}
