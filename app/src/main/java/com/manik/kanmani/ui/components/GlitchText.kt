package com.manik.kanmani.ui.components

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.offset
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Shadow
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.delay
import kotlin.math.roundToInt

private const val GLITCH_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/#$%"

@Composable
fun GlitchText(
    text: String,
    modifier: Modifier = Modifier,
    color: Color = LocalJarvisColors.current.cyan,
    glitchAccent: Color = LocalJarvisColors.current.red,
    style: TextStyle = MaterialTheme.typography.labelMedium,
    reducedMotion: Boolean = false
) {
    val hudColors = LocalJarvisColors.current
    var displayText by remember(text) { mutableStateOf(if (reducedMotion) text else "") }
    val jitterAnim = remember(text) { Animatable(0f) }

    LaunchedEffect(text, reducedMotion) {
        if (reducedMotion) {
            displayText = text
            jitterAnim.snapTo(0f)
            return@LaunchedEffect
        }

        val steps = 7
        for (step in 1..steps) {
            val revealed = (text.length * step) / steps
            displayText = buildString {
                for (i in text.indices) {
                    val ch = text[i]
                    if (ch == ' ' || i < revealed) {
                        append(ch)
                    } else {
                        append(GLITCH_CHARS[(i * 7 + step * 3) % GLITCH_CHARS.length])
                    }
                }
            }
            jitterAnim.snapTo(if (step % 2 == 0) 3f else -3f)
            delay(36L)
        }
        displayText = text
        jitterAnim.animateTo(0f, tween(90))
    }

    Box(modifier = modifier) {
        if (!reducedMotion && displayText != text) {
            Text(
                text = displayText,
                color = glitchAccent.copy(alpha = 0.65f),
                style = style,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.offset { IntOffset(jitterAnim.value.roundToInt(), 0) }
            )
            Text(
                text = displayText,
                color = hudColors.cyan.copy(alpha = 0.55f),
                style = style,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.offset { IntOffset((-jitterAnim.value).roundToInt(), 0) }
            )
        }
        Text(
            text = displayText,
            color = color,
            style = style.copy(
                shadow = Shadow(
                    color = color.copy(alpha = 0.6f),
                    offset = Offset.Zero,
                    blurRadius = 8f
                )
            ),
            fontWeight = FontWeight.Bold
        )
    }
}
