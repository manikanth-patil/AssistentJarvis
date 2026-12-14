package com.manik.kanmani.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color

@Immutable
data class JarvisHudColors(
    val background: Color = HudBackground,
    val glassSurface: Color = HudSurface,
    val solidSurface: Color = HudSurfaceSolid,
    val surfaceVariant: Color = HudSurfaceVariant,
    val cyan: Color = HudCyan,
    val electricBlue: Color = HudElectricBlue,
    val amber: Color = HudAmber,
    val red: Color = HudRed,
    val green: Color = HudGreen,
    val textPrimary: Color = HudTextPrimary,
    val textSecondary: Color = HudTextSecondary,
    val borderCyan: Color = HudBorderCyan,
    val scanline: Color = HudScanline
)

val LocalJarvisColors = staticCompositionLocalOf { JarvisHudColors() }

private val HudDarkColorScheme = darkColorScheme(
    primary = HudCyan,
    secondary = HudElectricBlue,
    tertiary = HudGreen,
    error = HudRed,
    background = HudBackground,
    surface = HudSurfaceSolid,
    surfaceVariant = HudSurfaceVariant,
    onPrimary = HudBackground,
    onSecondary = HudTextPrimary,
    onTertiary = HudBackground,
    onError = HudTextPrimary,
    onBackground = HudTextPrimary,
    onSurface = HudTextPrimary,
    onSurfaceVariant = HudTextSecondary
)

@Composable
fun JarvisTheme(
    content: @Composable () -> Unit
) {
    val hudColors = JarvisHudColors()
    CompositionLocalProvider(LocalJarvisColors provides hudColors) {
        MaterialTheme(
            colorScheme = HudDarkColorScheme,
            typography = Typography,
            content = content
        )
    }
}
