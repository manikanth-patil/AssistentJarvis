package com.manik.kanmani.ui.components

import android.provider.Settings
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.compose.LocalLifecycleOwner
import com.manik.kanmani.MotionPolicy
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ui.theme.LocalJarvisColors

@Composable
fun rememberIsAppResumed(): Boolean {
    val lifecycleOwner = LocalLifecycleOwner.current
    var isResumed by remember {
        mutableStateOf(lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED))
    }

    DisposableEffect(lifecycleOwner) {
        val observer = LifecycleEventObserver { _, _ ->
            isResumed = lifecycleOwner.lifecycle.currentState.isAtLeast(Lifecycle.State.RESUMED)
        }
        lifecycleOwner.lifecycle.addObserver(observer)
        onDispose { lifecycleOwner.lifecycle.removeObserver(observer) }
    }
    return isResumed
}

@Composable
fun rememberReducedMotion(): Boolean {
    val context = LocalContext.current
    return remember(context) {
        val scale = runCatching {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f
            )
        }.getOrDefault(1f)
        MotionPolicy.isReducedMotion(scale)
    }
}

@Composable
fun HudGlassPanel(
    modifier: Modifier = Modifier,
    accentColor: Color = LocalJarvisColors.current.cyan,
    performanceMode: PerformanceMode = PerformanceMode.BALANCED,
    reducedMotion: Boolean = false,
    cornerRadius: Dp = 14.dp,
    contentPadding: PaddingValues = PaddingValues(12.dp),
    onClick: (() -> Unit)? = null,
    content: @Composable BoxScope.() -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val showEffects = MotionPolicy.allowBloomAndScanlines(performanceMode, reducedMotion)
    val scanlineColor = hudColors.scanline

    val interactionSource = remember { MutableInteractionSource() }
    val isPressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (onClick != null && isPressed && !reducedMotion) 0.97f else 1f,
        animationSpec = spring(stiffness = 700f, dampingRatio = 0.7f),
        label = "panelPressScale"
    )

    val bracketModifier = Modifier.drawWithCache {
        val bracketLen = 10.dp.toPx()
        val strokePx = 1.5.dp.toPx()
        val pad = 3.dp.toPx()
        val w = size.width
        val h = size.height

        val path = Path().apply {
            // Top-left bracket
            moveTo(pad, pad + bracketLen)
            lineTo(pad, pad)
            lineTo(pad + bracketLen, pad)
            // Top-right bracket
            moveTo(w - pad - bracketLen, pad)
            lineTo(w - pad, pad)
            lineTo(w - pad, pad + bracketLen)
            // Bottom-left bracket
            moveTo(pad, h - pad - bracketLen)
            lineTo(pad, h - pad)
            lineTo(pad + bracketLen, h - pad)
            // Bottom-right bracket
            moveTo(w - pad - bracketLen, h - pad)
            lineTo(w - pad, h - pad)
            lineTo(w - pad, h - pad - bracketLen)
        }
        val glowBrush = if (showEffects) {
            Brush.verticalGradient(
                colors = listOf(
                    accentColor.copy(alpha = 0.08f),
                    Color.Transparent,
                    accentColor.copy(alpha = 0.05f)
                )
            )
        } else {
            null
        }
        val stepPx = 4.dp.toPx()

        onDrawBehind {
            if (glowBrush != null) {
                drawRect(brush = glowBrush)
                var y = 0f
                while (y < size.height) {
                    drawLine(
                        color = scanlineColor,
                        start = Offset(0f, y),
                        end = Offset(size.width, y),
                        strokeWidth = 1f
                    )
                    y += stepPx
                }
            }
            drawPath(
                path = path,
                color = accentColor.copy(alpha = 0.85f),
                style = Stroke(width = strokePx)
            )
        }
    }

    val surfaceModifier = modifier
        .graphicsLayer {
            scaleX = scale
            scaleY = scale
        }

    if (onClick != null) {
        Surface(
            onClick = onClick,
            interactionSource = interactionSource,
            modifier = surfaceModifier.defaultMinSize(minHeight = 48.dp),
            shape = RoundedCornerShape(cornerRadius),
            color = hudColors.glassSurface,
            border = BorderStroke(1.dp, accentColor.copy(alpha = 0.42f))
        ) {
            Box(
                modifier = bracketModifier.padding(contentPadding),
                content = content
            )
        }
    } else {
        Surface(
            modifier = surfaceModifier,
            shape = RoundedCornerShape(cornerRadius),
            color = hudColors.glassSurface,
            border = BorderStroke(1.dp, accentColor.copy(alpha = 0.35f))
        ) {
            Box(
                modifier = bracketModifier.padding(contentPadding),
                content = content
            )
        }
    }
}

@Composable
fun HudPressScaleButton(
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    accentColor: Color = LocalJarvisColors.current.cyan,
    enabled: Boolean = true,
    reducedMotion: Boolean = false,
    content: @Composable BoxScope.() -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val interactionSource = remember { MutableInteractionSource() }
    val isPressed by interactionSource.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (isPressed && enabled && !reducedMotion) 0.94f else 1f,
        animationSpec = spring(stiffness = 800f, dampingRatio = 0.65f),
        label = "hudBtnScale"
    )

    Surface(
        onClick = onClick,
        enabled = enabled,
        interactionSource = interactionSource,
        modifier = modifier
            .defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            },
        shape = RoundedCornerShape(12.dp),
        color = if (enabled) accentColor.copy(alpha = 0.14f) else hudColors.surfaceVariant,
        border = BorderStroke(
            1.dp,
            if (enabled) accentColor.copy(alpha = 0.75f) else hudColors.textSecondary.copy(alpha = 0.25f)
        )
    ) {
        Box(
            modifier = Modifier
                .background(
                    if (isPressed && enabled) accentColor.copy(alpha = 0.15f) else Color.Transparent
                )
                .padding(horizontal = 14.dp, vertical = 10.dp),
            contentAlignment = Alignment.Center,
            content = content
        )
    }
}
