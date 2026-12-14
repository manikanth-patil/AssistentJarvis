package com.manik.kanmani.ui.components

import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.delay

@Composable
fun TypewriterText(
    fullText: String,
    modifier: Modifier = Modifier,
    color: Color = LocalJarvisColors.current.textPrimary,
    style: TextStyle = MaterialTheme.typography.bodyLarge,
    reducedMotion: Boolean = false,
    animateOnMount: Boolean = true,
    showCursor: Boolean = true,
    selectable: Boolean = true
) {
    var visibleCount by remember(fullText) {
        mutableIntStateOf(if (reducedMotion || !animateOnMount) fullText.length else 0)
    }
    var cursorVisible by remember { mutableStateOf(true) }

    LaunchedEffect(fullText, reducedMotion, animateOnMount) {
        if (reducedMotion || !animateOnMount) {
            visibleCount = fullText.length
            return@LaunchedEffect
        }
        visibleCount = 0
        val stepSize = when {
            fullText.length > 260 -> 6
            fullText.length > 100 -> 3
            else -> 1
        }
        while (visibleCount < fullText.length) {
            visibleCount = (visibleCount + stepSize).coerceAtMost(fullText.length)
            delay(14L)
        }
    }

    LaunchedEffect(visibleCount, fullText.length, reducedMotion, showCursor) {
        if (reducedMotion || !showCursor || visibleCount >= fullText.length) {
            cursorVisible = false
            return@LaunchedEffect
        }
        while (visibleCount < fullText.length) {
            cursorVisible = !cursorVisible
            delay(280L)
        }
        cursorVisible = false
    }

    val rendered = buildString {
        append(fullText.take(visibleCount))
        if (showCursor && !reducedMotion && visibleCount < fullText.length && cursorVisible) {
            append(" █")
        }
    }

    if (selectable) {
        SelectionContainer(modifier = modifier) {
            Text(
                text = rendered,
                color = color,
                style = style
            )
        }
    } else {
        Text(
            text = rendered,
            modifier = modifier,
            color = color,
            style = style
        )
    }
}
