package com.manik.kanmani.ui.components

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import com.manik.kanmani.MotionPolicy
import com.manik.kanmani.OrbState
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ui.theme.JarvisTheme
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin

@Composable
fun ArcReactorOrb(
    orbState: OrbState,
    modifier: Modifier = Modifier,
    size: Dp = 200.dp,
    performanceMode: PerformanceMode = PerformanceMode.BALANCED,
    reducedMotion: Boolean = false,
    enabled: Boolean = true,
    onClick: () -> Unit = {}
) {
    val hudColors = LocalJarvisColors.current
    val isResumed = rememberIsAppResumed()
    val allowBloom = MotionPolicy.allowBloomAndScanlines(performanceMode, reducedMotion)
    val particleCount = when (performanceMode) {
        PerformanceMode.HIGH -> 16
        PerformanceMode.BALANCED -> 10
        PerformanceMode.BATTERY_SAVER -> 4
    }

    val targetAccent = when (orbState) {
        is OrbState.Idle -> if (orbState.isWakeWordActive) hudColors.cyan else hudColors.textSecondary
        OrbState.WakeWordDetected -> hudColors.cyan
        is OrbState.Listening -> hudColors.cyan
        is OrbState.VoiceVerifying -> hudColors.electricBlue
        is OrbState.VoiceMatched -> hudColors.green
        is OrbState.VoiceRejected -> hudColors.red
        OrbState.Thinking -> hudColors.electricBlue
        is OrbState.Speaking -> hudColors.cyan
        is OrbState.ErrorOffline -> hudColors.amber
    }

    val accentColor by animateColorAsState(
        targetValue = targetAccent,
        animationSpec = tween(durationMillis = 280),
        label = "orbAccent"
    )

    val animatedRms by animateFloatAsState(
        targetValue = when (orbState) {
            is OrbState.Listening -> orbState.amplitudeRms.coerceIn(0.15f, 1f)
            is OrbState.Speaking -> 0.55f
            OrbState.WakeWordDetected -> 0.9f
            else -> 0f
        },
        animationSpec = spring(stiffness = 500f, dampingRatio = 0.7f),
        label = "orbRms"
    )

    // One-shot shockwave / shudder / lock transitions driven by OrbState changes
    val shockwaveAnim = remember { Animatable(0f) }
    val shudderAnim = remember { Animatable(0f) }
    val ringBreakAnim = remember { Animatable(0f) }

    LaunchedEffect(orbState, reducedMotion) {
        if (reducedMotion) {
            shockwaveAnim.snapTo(0f)
            shudderAnim.snapTo(0f)
            ringBreakAnim.snapTo(0f)
            return@LaunchedEffect
        }
        when (orbState) {
            OrbState.WakeWordDetected, is OrbState.VoiceMatched -> {
                shockwaveAnim.snapTo(0f)
                shockwaveAnim.animateTo(1f, tween(620, easing = FastOutSlowInEasing))
            }
            is OrbState.VoiceRejected -> {
                ringBreakAnim.snapTo(1f)
                for (dx in listOf(-14f, 14f, -10f, 10f, -5f, 0f)) {
                    shudderAnim.animateTo(dx, tween(42))
                }
                ringBreakAnim.animateTo(0f, spring(stiffness = 280f, dampingRatio = 0.65f))
            }
            else -> {
                ringBreakAnim.animateTo(0f, tween(200))
                shudderAnim.snapTo(0f)
            }
        }
    }

    // Hoisted infinite phase clocks (paused automatically when not resumed or reducedMotion)
    val shouldSpin = isResumed && !reducedMotion
    val spinClock = if (shouldSpin) {
        val transition = rememberInfiniteTransition(label = "orbSpin")
        transition.animateFloat(
            initialValue = 0f,
            targetValue = 360f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 9000, easing = LinearEasing),
                repeatMode = RepeatMode.Restart
            ),
            label = "spinDeg"
        )
    } else {
        remember { mutableFloatStateOf(0f) }
    }

    val pulseClock = if (shouldSpin) {
        val transition = rememberInfiniteTransition(label = "orbPulse")
        transition.animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 1800, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse
            ),
            label = "pulse01"
        )
    } else {
        remember { mutableFloatStateOf(0.5f) }
    }

    val interactionSource = remember { MutableInteractionSource() }
    val isPressed by interactionSource.collectIsPressedAsState()
    val pressScale by animateFloatAsState(
        targetValue = if (isPressed && enabled && !reducedMotion) 0.94f else 1f,
        animationSpec = spring(stiffness = 750f, dampingRatio = 0.6f),
        label = "orbPressScale"
    )

    // Precomputed unit directions for 36 tick marks (avoids sin/cos allocations during draw)
    val tickCoords = remember {
        FloatArray(36 * 2) { idx ->
            val deg = (idx / 2) * 10.0 * PI / 180.0
            if (idx % 2 == 0) cos(deg).toFloat() else sin(deg).toFloat()
        }
    }

    Column(
        modifier = modifier,
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center
    ) {
        Box(
            modifier = Modifier
                .size(size)
                .graphicsLayer {
                    scaleX = pressScale
                    scaleY = pressScale
                    translationX = shudderAnim.value
                }
                .clip(CircleShape)
                .clickable(
                    enabled = enabled,
                    interactionSource = interactionSource,
                    indication = null,
                    role = Role.Button,
                    onClick = onClick
                )
                .semantics {
                    contentDescription = orbState.accessibilityDescription
                    liveRegion = LiveRegionMode.Polite
                },
            contentAlignment = Alignment.Center
        ) {
            Canvas(
                modifier = Modifier
                    .fillMaxSize()
                    .drawWithCache {
                        val thinStroke = Stroke(width = 1.6.dp.toPx(), cap = StrokeCap.Round)
                        val medStroke = Stroke(width = 3.dp.toPx(), cap = StrokeCap.Round)
                        val thickStroke = Stroke(width = 4.5.dp.toPx(), cap = StrokeCap.Round)
                        onDrawWithContent {
                            drawContent()
                            // Subtle static outer reticle ring
                            val r = this.size.minDimension / 2f - 4.dp.toPx()
                            drawCircle(
                                color = accentColor.copy(alpha = 0.14f),
                                radius = r,
                                style = thinStroke
                            )
                        }
                    }
            ) {
                val cx = this.size.width / 2f
                val cy = this.size.height / 2f
                val maxR = this.size.minDimension / 2f - 10.dp.toPx()
                val baseDeg = spinClock.value
                val pulse = pulseClock.value
                val breakOffset = ringBreakAnim.value * 14.dp.toPx()

                val speedMultiplier = when (orbState) {
                    OrbState.Thinking -> 2.6f
                    OrbState.WakeWordDetected -> 3.0f
                    is OrbState.VoiceVerifying -> 2.0f
                    is OrbState.VoiceMatched -> 0f // locked
                    else -> 1.0f
                }

                val flickerAlpha = if (orbState is OrbState.ErrorOffline && !reducedMotion) {
                    0.45f + 0.55f * abs(sin(pulse * PI * 3f)).toFloat()
                } else {
                    1f
                }

                // 1. Bloom core glow
                if (allowBloom) {
                    val glowRadius = maxR * (0.65f + 0.15f * pulse + 0.2f * animatedRms)
                    drawCircle(
                        brush = Brush.radialGradient(
                            colors = listOf(
                                accentColor.copy(alpha = 0.36f * flickerAlpha),
                                accentColor.copy(alpha = 0.08f * flickerAlpha),
                                Color.Transparent
                            ),
                            center = Offset(cx, cy),
                            radius = glowRadius
                        ),
                        radius = glowRadius,
                        center = Offset(cx, cy)
                    )
                }

                // 2. Shockwave / ripple rings (WakeWordDetected, VoiceMatched, Speaking)
                val waveP = shockwaveAnim.value
                if (waveP > 0.01f && waveP < 0.99f) {
                    val waveR = maxR * (0.35f + 0.72f * waveP)
                    drawCircle(
                        color = accentColor.copy(alpha = (1f - waveP) * 0.85f),
                        radius = waveR,
                        center = Offset(cx, cy),
                        style = Stroke(width = 3.dp.toPx() * (1f - waveP * 0.6f))
                    )
                }

                if (orbState is OrbState.Speaking && !reducedMotion) {
                    for (rIdx in 0..1) {
                        val rp = ((pulse + rIdx * 0.5f) % 1f)
                        drawCircle(
                            color = accentColor.copy(alpha = (1f - rp) * 0.45f),
                            radius = maxR * (0.35f + 0.6f * rp),
                            center = Offset(cx, cy),
                            style = Stroke(width = 1.8.dp.toPx())
                        )
                    }
                }

                // 3. Tick marks around outer ring
                val tickInner = maxR * 0.85f
                val tickOuter = maxR * 0.93f
                for (i in 0 until 36) {
                    val ux = tickCoords[i * 2]
                    val uy = tickCoords[i * 2 + 1]
                    val isMajor = i % 3 == 0
                    val inner = if (isMajor) tickInner - 4.dp.toPx() else tickInner
                    drawLine(
                        color = accentColor.copy(alpha = (if (isMajor) 0.75f else 0.32f) * flickerAlpha),
                        start = Offset(cx + ux * inner, cy + uy * inner),
                        end = Offset(cx + ux * tickOuter, cy + uy * tickOuter),
                        strokeWidth = if (isMajor) 2.dp.toPx() else 1.dp.toPx()
                    )
                }

                // 4. Outer segmented arcs
                val rOuter = maxR * 0.78f + breakOffset
                rotate(degrees = baseDeg * speedMultiplier, pivot = Offset(cx, cy)) {
                    for (seg in 0 until 4) {
                        val startAngle = seg * 90f + 12f
                        drawArc(
                            color = accentColor.copy(alpha = 0.88f * flickerAlpha),
                            startAngle = startAngle,
                            sweepAngle = 62f,
                            useCenter = false,
                            topLeft = Offset(cx - rOuter, cy - rOuter),
                            size = Size(rOuter * 2f, rOuter * 2f),
                            style = Stroke(width = 3.5.dp.toPx(), cap = StrokeCap.Round)
                        )
                    }
                }

                // 5. Middle counter-rotating arc ring
                val rMid = maxR * 0.58f - breakOffset * 0.5f
                val midColor = if (orbState is OrbState.Idle) hudColors.electricBlue else accentColor
                rotate(degrees = -baseDeg * 1.4f * speedMultiplier, pivot = Offset(cx, cy)) {
                    for (seg in 0 until 3) {
                        drawArc(
                            color = midColor.copy(alpha = 0.8f * flickerAlpha),
                            startAngle = seg * 120f + 18f,
                            sweepAngle = 82f,
                            useCenter = false,
                            topLeft = Offset(cx - rMid, cy - rMid),
                            size = Size(rMid * 2f, rMid * 2f),
                            style = Stroke(width = 2.6.dp.toPx(), cap = StrokeCap.Round)
                        )
                    }
                }

                // 6. State-specific overlays:
                when (orbState) {
                    is OrbState.Listening -> {
                        // Radial waveform bars & peak sparks
                        val barCount = 28
                        for (b in 0 until barCount) {
                            val angleRad = (2.0 * PI * b / barCount).toFloat()
                            val wave = 0.35f + 0.65f * abs(sin(pulse * 2f * PI.toFloat() + b * 0.7f))
                            val barLen = (maxR * 0.22f * animatedRms * wave).coerceAtLeast(3.dp.toPx())
                            val rStart = maxR * 0.80f
                            val rEnd = rStart + barLen
                            drawLine(
                                color = accentColor.copy(alpha = 0.85f),
                                start = Offset(cx + cos(angleRad) * rStart, cy + sin(angleRad) * rStart),
                                end = Offset(cx + cos(angleRad) * rEnd, cy + sin(angleRad) * rEnd),
                                strokeWidth = 2.2.dp.toPx(),
                                cap = StrokeCap.Round
                            )
                        }
                        if (animatedRms > 0.45f && !reducedMotion) {
                            for (p in 0 until minOf(particleCount, 8)) {
                                val ang = (baseDeg * 0.05f + p * (2f * PI.toFloat() / 8f))
                                val dist = maxR * (0.90f + 0.16f * pulse)
                                drawCircle(
                                    color = hudColors.green.copy(alpha = 0.8f),
                                    radius = 2.2.dp.toPx(),
                                    center = Offset(cx + cos(ang) * dist, cy + sin(ang) * dist)
                                )
                            }
                        }
                    }
                    is OrbState.VoiceVerifying -> {
                        // Sweeping scanner beam
                        rotate(degrees = baseDeg * 3.5f, pivot = Offset(cx, cy)) {
                            drawArc(
                                brush = Brush.sweepGradient(
                                    colors = listOf(Color.Transparent, accentColor.copy(alpha = 0.75f), Color.Transparent),
                                    center = Offset(cx, cy)
                                ),
                                startAngle = 0f,
                                sweepAngle = 80f,
                                useCenter = true,
                                topLeft = Offset(cx - maxR * 0.8f, cy - maxR * 0.8f),
                                size = Size(maxR * 1.6f, maxR * 1.6f)
                            )
                        }
                    }
                    OrbState.Thinking -> {
                        // Orbiting nodes + inward data-stream dots
                        for (i in 0 until minOf(particleCount, 12)) {
                            val ang = (baseDeg * 0.04f + i * (2f * PI.toFloat() / 12f))
                            val streamP = ((pulse + i * 0.17f) % 1f)
                            val dist = maxR * (0.95f - streamP * 0.65f)
                            drawCircle(
                                color = accentColor.copy(alpha = (1f - streamP) * 0.9f),
                                radius = 2.4.dp.toPx(),
                                center = Offset(cx + cos(ang) * dist, cy + sin(ang) * dist)
                            )
                        }
                    }
                    else -> Unit
                }

                // 7. Inner pulsing reactor core
                val speechMod = if (orbState is OrbState.Speaking && !reducedMotion) {
                    0.18f * abs(sin(pulse * PI.toFloat() * 4f))
                } else {
                    0f
                }
                val coreR = maxR * (0.28f + 0.05f * pulse + 0.09f * animatedRms + speechMod)
                drawCircle(
                    color = accentColor.copy(alpha = 0.25f * flickerAlpha),
                    radius = coreR * 1.25f,
                    center = Offset(cx, cy)
                )
                drawCircle(
                    color = accentColor.copy(alpha = 0.92f * flickerAlpha),
                    radius = coreR,
                    center = Offset(cx, cy),
                    style = Stroke(width = 3.dp.toPx())
                )
                drawCircle(
                    color = accentColor.copy(alpha = 0.55f * flickerAlpha),
                    radius = coreR * 0.58f,
                    center = Offset(cx, cy)
                )
            }
        }

        Spacer(modifier = Modifier.height(6.dp))

        when (orbState) {
            is OrbState.VoiceMatched -> {
                GlitchText(
                    text = orbState.statusLabel,
                    color = hudColors.green,
                    style = MaterialTheme.typography.labelMedium,
                    reducedMotion = reducedMotion
                )
            }
            is OrbState.VoiceRejected -> {
                GlitchText(
                    text = orbState.statusLabel,
                    color = hudColors.red,
                    style = MaterialTheme.typography.labelMedium,
                    reducedMotion = reducedMotion
                )
            }
            else -> {
                Text(
                    text = orbState.statusLabel,
                    color = accentColor,
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                    modifier = Modifier.padding(horizontal = 8.dp)
                )
            }
        }
    }
}

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbIdle() = JarvisTheme { ArcReactorOrb(OrbState.Idle()) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbWake() = JarvisTheme { ArcReactorOrb(OrbState.WakeWordDetected) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbListening() = JarvisTheme { ArcReactorOrb(OrbState.Listening(0.75f)) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbVerifying() = JarvisTheme { ArcReactorOrb(OrbState.VoiceVerifying(0.5f)) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbMatched() = JarvisTheme { ArcReactorOrb(OrbState.VoiceMatched(0.92f)) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbRejected() = JarvisTheme { ArcReactorOrb(OrbState.VoiceRejected(2, false)) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbThinking() = JarvisTheme { ArcReactorOrb(OrbState.Thinking) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbSpeaking() = JarvisTheme { ArcReactorOrb(OrbState.Speaking(true)) }

@Preview(showBackground = true, backgroundColor = 0xFF05080D)
@Composable
private fun PreviewOrbOffline() = JarvisTheme { ArcReactorOrb(OrbState.ErrorOffline("LINK OFFLINE")) }
