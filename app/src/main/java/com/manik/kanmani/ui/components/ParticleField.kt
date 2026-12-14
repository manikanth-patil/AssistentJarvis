package com.manik.kanmani.ui.components

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawWithCache
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.manik.kanmani.MotionPolicy
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin
import kotlin.random.Random

@Composable
fun ParticleField(
    modifier: Modifier = Modifier,
    performanceMode: PerformanceMode = PerformanceMode.BALANCED,
    reducedMotion: Boolean = false
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val isResumed = rememberIsAppResumed()
    val particleCount = MotionPolicy.effectiveParticleCount(performanceMode, reducedMotion)
    val parallaxEnabled = MotionPolicy.allowParallax(performanceMode, reducedMotion) && isResumed

    // Pre-allocated particle buffers (normalized 0..1 coordinates)
    val particleData = remember(particleCount) {
        val rng = Random(42)
        FloatArray(particleCount * 5) { idx ->
            when (idx % 5) {
                0 -> rng.nextFloat() // x
                1 -> rng.nextFloat() // y
                2 -> (rng.nextFloat() - 0.5f) * 0.08f // vx
                3 -> -0.02f - rng.nextFloat() * 0.06f // vy upward drift
                else -> 0.15f + rng.nextFloat() * 0.55f // alpha
            }
        }
    }

    val tiltX = remember { mutableFloatStateOf(0f) }
    val tiltY = remember { mutableFloatStateOf(0f) }

    DisposableEffect(parallaxEnabled, context) {
        if (!parallaxEnabled) {
            tiltX.floatValue = 0f
            tiltY.floatValue = 0f
            return@DisposableEffect onDispose {}
        }
        val sensorManager = context.getSystemService(Context.SENSOR_SERVICE) as? SensorManager
        val accel = sensorManager?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)
        if (sensorManager == null || accel == null) {
            return@DisposableEffect onDispose {}
        }
        val listener = object : SensorEventListener {
            override fun onSensorChanged(event: SensorEvent) {
                // Smooth low-pass tilt clamping in [-12, 12] px range
                val targetX = (event.values[0] / 9.8f).coerceIn(-1f, 1f) * 14f
                val targetY = (event.values[1] / 9.8f).coerceIn(-1f, 1f) * 14f
                tiltX.floatValue = tiltX.floatValue * 0.85f + targetX * 0.15f
                tiltY.floatValue = tiltY.floatValue * 0.85f + targetY * 0.15f
            }

            override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit
        }
        sensorManager.registerListener(listener, accel, SensorManager.SENSOR_DELAY_UI)
        onDispose { sensorManager.unregisterListener(listener) }
    }

    val driftClock = if (particleCount > 0 && isResumed && !reducedMotion) {
        val transition = rememberInfiniteTransition(label = "particleDrift")
        transition.animateFloat(
            initialValue = 0f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(durationMillis = 12_000, easing = LinearEasing),
                repeatMode = RepeatMode.Restart
            ),
            label = "driftT"
        )
    } else {
        remember { mutableFloatStateOf(0f) }
    }

    val gridColor = hudColors.cyan.copy(alpha = 0.045f)
    val particleColor = hudColors.cyan
    val secondaryColor = hudColors.electricBlue

    Canvas(
        modifier = modifier
            .fillMaxSize()
            .drawWithCache {
                val hexRadius = 36.dp.toPx()
                val hexW = hexRadius * 1.732f
                val hexH = hexRadius * 1.5f
                val hexPath = Path()
                val stroke = Stroke(width = 1f)

                var row = 0
                var y = 0f
                while (y < size.height + hexRadius) {
                    val xOffset = if (row % 2 == 1) hexW / 2f else 0f
                    var x = -hexW + xOffset
                    while (x < size.width + hexW) {
                        for (corner in 0 until 6) {
                            val angle = (PI / 3.0 * corner + PI / 6.0)
                            val cx = x + (hexRadius * cos(angle)).toFloat()
                            val cy = y + (hexRadius * sin(angle)).toFloat()
                            if (corner == 0) hexPath.moveTo(cx, cy) else hexPath.lineTo(cx, cy)
                        }
                        hexPath.close()
                        x += hexW
                    }
                    y += hexH
                    row++
                }

                onDrawBehind {
                    drawPath(path = hexPath, color = gridColor, style = stroke)
                }
            }
    ) {
        if (particleCount <= 0) return@Canvas

        val t = driftClock.value
        val ox = tiltX.floatValue
        val oy = tiltY.floatValue
        val baseRadius = 1.6.dp.toPx()

        for (i in 0 until particleCount) {
            val base = i * 5
            val x0 = particleData[base]
            val y0 = particleData[base + 1]
            val vx = particleData[base + 2]
            val vy = particleData[base + 3]
            val alpha = particleData[base + 4]

            val nx = ((x0 + vx * t * 10f) % 1f + 1f) % 1f
            val ny = ((y0 + vy * t * 10f) % 1f + 1f) % 1f

            val px = nx * size.width + ox * (0.4f + (i % 3) * 0.3f)
            val py = ny * size.height + oy * (0.4f + (i % 3) * 0.3f)

            drawCircle(
                color = (if (i % 3 == 0) secondaryColor else particleColor).copy(alpha = alpha * 0.45f),
                radius = baseRadius * (0.7f + (i % 3) * 0.35f),
                center = Offset(px, py)
            )
        }
    }
}
