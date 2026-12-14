package com.manik.kanmani.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.manik.kanmani.AiProvider
import com.manik.kanmani.AssistantSettings
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.VoiceLockConfig
import com.manik.kanmani.ui.components.HudGlassPanel
import com.manik.kanmani.ui.components.HudPressScaleButton
import com.manik.kanmani.ui.components.WaveformBars
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.delay
import java.util.Locale

data class TtsVoiceOption(
    val name: String,
    val label: String,
    val isLikelyMale: Boolean
)

@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun SettingsBottomSheet(
    currentSettings: AssistantSettings,
    availableVoices: List<TtsVoiceOption>,
    hasEnrolledVoiceprint: Boolean,
    enrolledPhraseCount: Int,
    speakerModelDescription: String,
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onSave: (AssistantSettings) -> Unit,
    onPreviewVoice: (voiceName: String, pitch: Float, speechRate: Float) -> Unit,
    onStartVoiceEnrollment: () -> Unit,
    onDeleteVoiceprint: () -> Unit,
    onClearChat: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)

    var provider by remember { mutableStateOf(currentSettings.provider) }
    var geminiKey by remember { mutableStateOf(currentSettings.geminiApiKey) }
    var geminiModel by remember { mutableStateOf(currentSettings.geminiModel) }
    var userName by remember { mutableStateOf(currentSettings.userName) }
    var ttsEnabled by remember { mutableStateOf(currentSettings.ttsEnabled) }
    var keepListening by remember { mutableStateOf(currentSettings.keepListeningInBackground) }
    var wakeThreshold by remember { mutableFloatStateOf(currentSettings.wakeWordThreshold) }

    var voiceAuthEnabled by remember { mutableStateOf(currentSettings.voiceAuthEnabled) }
    var voiceThreshold by remember { mutableFloatStateOf(currentSettings.voiceSimilarityThreshold) }
    var maxFailedAttempts by remember { mutableIntStateOf(currentSettings.maxFailedVoiceAttempts) }

    var selectedVoiceName by remember { mutableStateOf(currentSettings.ttsVoiceName) }
    var ttsPitch by remember { mutableFloatStateOf(currentSettings.ttsPitch) }
    var ttsSpeechRate by remember { mutableFloatStateOf(currentSettings.ttsSpeechRate) }
    var performanceMode by remember { mutableStateOf(currentSettings.performanceMode) }

    var isPreviewPlaying by remember { mutableStateOf(false) }

    var expandAi by remember { mutableStateOf(true) }
    var expandVoice by remember { mutableStateOf(true) }
    var expandVoiceLock by remember { mutableStateOf(false) }
    var expandPerf by remember { mutableStateOf(true) }

    LaunchedEffect(isPreviewPlaying) {
        if (isPreviewPlaying) {
            delay(3200L)
            isPreviewPlaying = false
        }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 18.dp)
                .padding(bottom = 28.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Text(
                text = "KANMANI // SYSTEM CONFIG",
                style = MaterialTheme.typography.headlineSmall,
                color = hudColors.cyan
            )

            OutlinedTextField(
                value = userName,
                onValueChange = { userName = it },
                label = { Text("OPERATOR CALLSIGN") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            // 1. AI Link Section
            ExpandableHudSection(
                title = "AI CORE LINK",
                expanded = expandAi,
                accentColor = hudColors.cyan,
                reducedMotion = reducedMotion,
                onToggle = { expandAi = !expandAi }
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    AiProvider.entries.forEach { option ->
                        val selected = provider == option
                        Surface(
                            onClick = { provider = option },
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 48.dp),
                            shape = RoundedCornerShape(10.dp),
                            color = if (selected) hudColors.cyan.copy(alpha = 0.14f) else hudColors.background,
                            border = BorderStroke(
                                1.dp,
                                if (selected) hudColors.cyan else hudColors.surfaceVariant
                            )
                        ) {
                            Column(modifier = Modifier.padding(12.dp)) {
                                Text(
                                    text = option.displayName.uppercase(Locale.US),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (selected) hudColors.cyan else hudColors.textPrimary
                                )
                                Text(
                                    text = option.subtitle,
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = hudColors.textSecondary
                                )
                            }
                        }
                    }

                    if (provider == AiProvider.GEMINI) {
                        OutlinedTextField(
                            value = geminiKey,
                            onValueChange = { geminiKey = it },
                            label = { Text("USER GEMINI API KEY") },
                            placeholder = { Text("AIza...") },
                            visualTransformation = PasswordVisualTransformation(),
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        OutlinedTextField(
                            value = geminiModel,
                            onValueChange = { geminiModel = it },
                            label = { Text("MODEL ID") },
                            placeholder = { Text("gemini-2.5-flash") },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Text(
                            text = "Key stays on-device in SharedPreferences and is sent only over HTTPS.",
                            style = MaterialTheme.typography.labelSmall,
                            color = hudColors.textSecondary
                        )
                    }
                }
            }

            // 2. Voice & Hacker Tone Section
            ExpandableHudSection(
                title = "VOICE & HACKER TONE",
                expanded = expandVoice,
                accentColor = hudColors.cyan,
                reducedMotion = reducedMotion,
                onToggle = { expandVoice = !expandVoice }
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    HudSwitchRow(
                        title = "Voice Replies (TTS)",
                        subtitle = "Speak replies with UtteranceProgressListener sync",
                        checked = ttsEnabled,
                        accentColor = hudColors.cyan,
                        onCheckedChange = { ttsEnabled = it }
                    )

                    Text(
                        text = "INSTALLED ENGLISH VOICES",
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.textSecondary
                    )
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        FilterChip(
                            selected = selectedVoiceName.isBlank(),
                            onClick = { selectedVoiceName = "" },
                            label = { Text("AUTO (DEEP MALE)", fontSize = 11.sp) },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = hudColors.cyan.copy(alpha = 0.2f),
                                selectedLabelColor = hudColors.cyan
                            )
                        )
                        availableVoices.take(8).forEach { voice ->
                            FilterChip(
                                selected = selectedVoiceName == voice.name,
                                onClick = { selectedVoiceName = voice.name },
                                label = { Text(voice.label, fontSize = 11.sp) },
                                colors = FilterChipDefaults.filterChipColors(
                                    selectedContainerColor = hudColors.cyan.copy(alpha = 0.2f),
                                    selectedLabelColor = hudColors.cyan
                                )
                            )
                        }
                    }

                    HudSliderRow(
                        label = "PITCH (LOWER = DEEPER)",
                        valueText = String.format(Locale.US, "%.2f", ttsPitch),
                        value = ttsPitch,
                        range = 0.45f..1.20f,
                        accentColor = hudColors.cyan,
                        onValueChange = { ttsPitch = it }
                    )

                    HudSliderRow(
                        label = "SPEECH RATE",
                        valueText = String.format(Locale.US, "%.2fx", ttsSpeechRate),
                        value = ttsSpeechRate,
                        range = 0.60f..1.50f,
                        accentColor = hudColors.electricBlue,
                        onValueChange = { ttsSpeechRate = it }
                    )

                    WaveformBars(
                        amplitude = if (isPreviewPlaying) 0.72f else 0.1f,
                        isActive = isPreviewPlaying,
                        barColor = hudColors.cyan,
                        reducedMotion = reducedMotion
                    )

                    HudPressScaleButton(
                        onClick = {
                            isPreviewPlaying = true
                            onPreviewVoice(selectedVoiceName, ttsPitch, ttsSpeechRate)
                        },
                        accentColor = hudColors.cyan,
                        reducedMotion = reducedMotion,
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Icon(Icons.Default.PlayArrow, contentDescription = null, tint = hudColors.cyan)
                            Spacer(modifier = Modifier.width(6.dp))
                            Text(
                                text = if (isPreviewPlaying) "STREAMING VOICE PREVIEW..." else "PREVIEW VOICE",
                                style = MaterialTheme.typography.labelMedium,
                                color = hudColors.cyan
                            )
                        }
                    }
                }
            }

            if (VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) {
                // 3. Voice Lock Section
                ExpandableHudSection(
                    title = "VOICE LOCK // SPEAKER AUTH",
                    expanded = expandVoiceLock,
                    accentColor = hudColors.electricBlue,
                    reducedMotion = reducedMotion,
                    onToggle = { expandVoiceLock = !expandVoiceLock }
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                        HudGlassPanel(
                            accentColor = if (hasEnrolledVoiceprint) hudColors.green else hudColors.amber,
                            performanceMode = performanceMode,
                            reducedMotion = reducedMotion,
                            modifier = Modifier.fillMaxWidth()
                        ) {
                            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                                ) {
                                    Icon(
                                        Icons.Default.Lock,
                                        contentDescription = null,
                                        tint = if (hasEnrolledVoiceprint) hudColors.green else hudColors.amber
                                    )
                                    Text(
                                        text = if (hasEnrolledVoiceprint) {
                                            "VOICEPRINT ENROLLED ($enrolledPhraseCount PHRASES)"
                                        } else {
                                            "VOICEPRINT NOT ENROLLED"
                                        },
                                        style = MaterialTheme.typography.labelMedium,
                                        color = hudColors.textPrimary
                                    )
                                }
                                Text(
                                    text = speakerModelDescription,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = hudColors.textSecondary
                                )
                                Text(
                                    text = "Voice Lock is a convenience lock, not high-security auth — recordings can fool it. Sensitive actions also require fingerprint/PIN.",
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = hudColors.amber
                                )
                            }
                        }

                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            HudPressScaleButton(
                                onClick = {
                                    onDismiss()
                                    onStartVoiceEnrollment()
                                },
                                accentColor = hudColors.cyan,
                                reducedMotion = reducedMotion,
                                modifier = Modifier.weight(1f)
                            ) {
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Icon(Icons.Default.Mic, contentDescription = null, tint = hudColors.cyan)
                                    Spacer(modifier = Modifier.width(6.dp))
                                    Text(
                                        text = if (hasEnrolledVoiceprint) "RE-ENROLL" else "ENROLL",
                                        style = MaterialTheme.typography.labelMedium,
                                        color = hudColors.cyan
                                    )
                                }
                            }

                            if (hasEnrolledVoiceprint) {
                                HudPressScaleButton(
                                    onClick = {
                                        onDeleteVoiceprint()
                                        voiceAuthEnabled = false
                                    },
                                    accentColor = hudColors.red,
                                    reducedMotion = reducedMotion,
                                    modifier = Modifier.weight(1f)
                                ) {
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Icon(Icons.Default.Delete, contentDescription = null, tint = hudColors.red)
                                        Spacer(modifier = Modifier.width(6.dp))
                                        Text(
                                            text = "DELETE",
                                            style = MaterialTheme.typography.labelMedium,
                                            color = hudColors.red
                                        )
                                    }
                                }
                            }
                        }

                        HudSwitchRow(
                            title = "Only respond to my voice",
                            subtitle = if (hasEnrolledVoiceprint) "Verify speaker audio before commands" else "Enroll voiceprint first",
                            checked = voiceAuthEnabled && hasEnrolledVoiceprint,
                            enabled = hasEnrolledVoiceprint,
                            accentColor = hudColors.electricBlue,
                            onCheckedChange = { voiceAuthEnabled = it }
                        )

                        HudSliderRow(
                            label = "SIMILARITY THRESHOLD",
                            valueText = String.format(Locale.US, "%.2f", voiceThreshold),
                            value = voiceThreshold,
                            range = 0.45f..0.95f,
                            accentColor = hudColors.electricBlue,
                            onValueChange = { voiceThreshold = it }
                        )

                        HudSliderRow(
                            label = "MAX FAILURES BEFORE PIN/BIOMETRIC",
                            valueText = "$maxFailedAttempts",
                            value = maxFailedAttempts.toFloat(),
                            range = 1f..6f,
                            steps = 4,
                            accentColor = hudColors.red,
                            onValueChange = { maxFailedAttempts = it.toInt().coerceIn(1, 6) }
                        )
                    }
                }
            }

            // 4. Performance, Motion & Wake-Word Section
            ExpandableHudSection(
                title = "PERFORMANCE & WAKE ENGINE",
                expanded = expandPerf,
                accentColor = hudColors.green,
                reducedMotion = reducedMotion,
                onToggle = { expandPerf = !expandPerf }
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text(
                        text = "PERFORMANCE MODE",
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.textSecondary
                    )
                    PerformanceMode.entries.forEach { mode ->
                        val selected = performanceMode == mode
                        Surface(
                            onClick = { performanceMode = mode },
                            modifier = Modifier
                                .fillMaxWidth()
                                .defaultMinSize(minHeight = 48.dp),
                            shape = RoundedCornerShape(10.dp),
                            color = if (selected) hudColors.green.copy(alpha = 0.14f) else hudColors.background,
                            border = BorderStroke(
                                1.dp,
                                if (selected) hudColors.green else hudColors.surfaceVariant
                            )
                        ) {
                            Column(modifier = Modifier.padding(10.dp)) {
                                Text(
                                    text = mode.displayName.uppercase(Locale.US),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = if (selected) hudColors.green else hudColors.textPrimary
                                )
                                Text(
                                    text = mode.subtitle,
                                    style = MaterialTheme.typography.bodyMedium,
                                    color = hudColors.textSecondary
                                )
                            }
                        }
                    }

                    HudSwitchRow(
                        title = "Keep Listening in Background",
                        subtitle = "Foreground service stays active after exit (subject to OS limits)",
                        checked = keepListening,
                        accentColor = hudColors.cyan,
                        onCheckedChange = { keepListening = it }
                    )

                    HudSliderRow(
                        label = "WAKE-WORD THRESHOLD",
                        valueText = String.format(Locale.US, "%.2f", wakeThreshold),
                        value = wakeThreshold,
                        range = 0.15f..0.85f,
                        accentColor = hudColors.cyan,
                        onValueChange = { wakeThreshold = it }
                    )
                }
            }

            HudPressScaleButton(
                onClick = {
                    onClearChat()
                    onDismiss()
                },
                accentColor = hudColors.red,
                reducedMotion = reducedMotion,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = "PURGE CHAT LOG",
                    style = MaterialTheme.typography.labelMedium,
                    color = hudColors.red
                )
            }

            HudPressScaleButton(
                onClick = {
                    onSave(
                        AssistantSettings(
                            provider = provider,
                            geminiApiKey = geminiKey.trim(),
                            geminiModel = geminiModel.trim().ifBlank { "gemini-2.5-flash" },
                            userName = userName.trim().ifBlank { "Mani" },
                            ttsEnabled = ttsEnabled,
                            keepListeningInBackground = keepListening,
                            wakeWordThreshold = wakeThreshold,
                            voiceAuthEnabled = voiceAuthEnabled && hasEnrolledVoiceprint,
                            voiceSimilarityThreshold = voiceThreshold,
                            maxFailedVoiceAttempts = maxFailedAttempts,
                            ttsVoiceName = selectedVoiceName,
                            ttsPitch = ttsPitch,
                            ttsSpeechRate = ttsSpeechRate,
                            performanceMode = performanceMode
                        )
                    )
                    onDismiss()
                },
                accentColor = hudColors.green,
                reducedMotion = reducedMotion,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = "COMMIT CONFIGURATION",
                    style = MaterialTheme.typography.labelMedium,
                    fontWeight = FontWeight.Bold,
                    color = hudColors.green
                )
            }
        }
    }
}

@Composable
private fun ExpandableHudSection(
    title: String,
    expanded: Boolean,
    accentColor: androidx.compose.ui.graphics.Color,
    reducedMotion: Boolean,
    onToggle: () -> Unit,
    content: @Composable () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(12.dp),
        color = hudColors.background,
        border = BorderStroke(1.dp, accentColor.copy(alpha = 0.35f))
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .defaultMinSize(minHeight = 48.dp)
                    .clickable(onClick = onToggle),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = title,
                    style = MaterialTheme.typography.labelMedium,
                    color = accentColor
                )
                Icon(
                    imageVector = if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                    contentDescription = if (expanded) "Collapse $title" else "Expand $title",
                    tint = accentColor
                )
            }
            if (reducedMotion) {
                if (expanded) {
                    Spacer(modifier = Modifier.height(6.dp))
                    content()
                }
            } else {
                AnimatedVisibility(
                    visible = expanded,
                    enter = fadeIn() + expandVertically(),
                    exit = fadeOut() + shrinkVertically()
                ) {
                    Column {
                        Spacer(modifier = Modifier.height(6.dp))
                        content()
                    }
                }
            }
        }
    }
}

@Composable
private fun HudSwitchRow(
    title: String,
    subtitle: String,
    checked: Boolean,
    accentColor: androidx.compose.ui.graphics.Color,
    enabled: Boolean = true,
    onCheckedChange: (Boolean) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .defaultMinSize(minHeight = 48.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
            Text(
                text = title,
                style = MaterialTheme.typography.bodyLarge,
                color = hudColors.textPrimary
            )
            Text(
                text = subtitle,
                style = MaterialTheme.typography.labelSmall,
                color = hudColors.textSecondary
            )
        }
        Switch(
            checked = checked,
            enabled = enabled,
            onCheckedChange = onCheckedChange,
            colors = SwitchDefaults.colors(
                checkedThumbColor = accentColor,
                checkedTrackColor = accentColor.copy(alpha = 0.35f)
            )
        )
    }
}

@Composable
private fun HudSliderRow(
    label: String,
    valueText: String,
    value: Float,
    range: ClosedFloatingPointRange<Float>,
    accentColor: androidx.compose.ui.graphics.Color,
    steps: Int = 0,
    onValueChange: (Float) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    Column {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text(label, style = MaterialTheme.typography.labelSmall, color = hudColors.textSecondary)
            Text(valueText, style = MaterialTheme.typography.labelMedium, color = accentColor)
        }
        Slider(
            value = value,
            onValueChange = onValueChange,
            valueRange = range,
            steps = steps,
            colors = SliderDefaults.colors(
                thumbColor = accentColor,
                activeTrackColor = accentColor
            )
        )
    }
}
