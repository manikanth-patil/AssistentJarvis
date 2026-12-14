package com.manik.kanmani.ui.screens

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ApplicationInfo
import android.content.res.Configuration
import android.os.BatteryManager
import android.widget.Toast
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.EaseOutBack
import androidx.compose.animation.core.tween
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
import androidx.compose.animation.slideInHorizontally
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.BatteryFull
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.GraphicEq
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.LockOpen
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.MicOff
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.PowerSettingsNew
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Send
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.manik.kanmani.AiProvider
import com.manik.kanmani.AssistantSettings
import com.manik.kanmani.ChatMessageRecord
import com.manik.kanmani.OrbState
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.ReminderItem
import com.manik.kanmani.VoiceLockConfig
import com.manik.kanmani.ui.components.ArcReactorOrb
import com.manik.kanmani.ui.components.BootSequenceOverlay
import com.manik.kanmani.ui.components.GlitchText
import com.manik.kanmani.ui.components.HudGlassPanel
import com.manik.kanmani.ui.components.HudPressScaleButton
import com.manik.kanmani.ui.components.ParticleField
import com.manik.kanmani.ui.components.TypewriterText
import com.manik.kanmani.ui.components.rememberIsAppResumed
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.delay
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

@Composable
fun HudHomeScreen(
    orbState: OrbState,
    settings: AssistantSettings,
    chatMessages: List<ChatMessageRecord>,
    reminders: List<ReminderItem>,
    hasAudioPermission: Boolean,
    isAssistantActive: Boolean,
    hasEnrolledVoiceprint: Boolean,
    isVoiceLockedOut: Boolean,
    wakeWordModelLoaded: Boolean,
    usingLegacyWakeModel: Boolean,
    messageText: String,
    reducedMotion: Boolean,
    showBootSequence: Boolean,
    onBootDismissed: () -> Unit,
    onMessageTextChange: (String) -> Unit,
    onSendMessage: () -> Unit,
    onOrbClick: () -> Unit,
    onToggleAssistant: () -> Unit,
    onOpenTrainer: () -> Unit,
    onOpenSettings: () -> Unit,
    onOpenQuickSheet: (QuickSheetType) -> Unit,
    onRequestAudioPermission: () -> Unit,
    onSpeakMessage: (String) -> Unit,
    onSimulateOrbState: (OrbState?) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val isResumed = rememberIsAppResumed()
    val isLandscape = LocalConfiguration.current.orientation == Configuration.ORIENTATION_LANDSCAPE
    val isDebugBuild = remember(context) {
        (context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
    }

    var liveClockText by remember { mutableStateOf("--:--:--") }
    var batteryPct by remember { mutableIntStateOf(readBatteryPercent(context)) }
    var quickRingExpanded by remember { mutableStateOf(true) }
    var simulatorOpen by remember { mutableStateOf(false) }
    var autoSimulate by remember { mutableStateOf(false) }

    val chatListState = rememberLazyListState()

    // Live clock & battery telemetry (only ticks while resumed)
    LaunchedEffect(isResumed) {
        if (!isResumed) return@LaunchedEffect
        val fmt = SimpleDateFormat("HH:mm:ss", Locale.getDefault())
        while (true) {
            liveClockText = fmt.format(Date())
            batteryPct = readBatteryPercent(context)
            delay(1000L)
        }
    }

    // Debug-only State Simulator auto-cycler
    LaunchedEffect(autoSimulate, isDebugBuild) {
        if (!isDebugBuild || !autoSimulate) return@LaunchedEffect
        val states = listOf(
            OrbState.Idle(isWakeWordActive = true),
            OrbState.WakeWordDetected,
            OrbState.Listening(0.75f),
            OrbState.VoiceVerifying(0.5f),
            OrbState.VoiceMatched(0.92f),
            OrbState.Thinking,
            OrbState.Speaking(true),
            OrbState.VoiceRejected(attempts = 2, lockedOut = false),
            OrbState.ErrorOffline("LINK OFFLINE")
        )
        var idx = 0
        while (autoSimulate) {
            onSimulateOrbState(states[idx % states.size])
            idx++
            delay(1800L)
        }
    }

    LaunchedEffect(chatMessages.size, orbState) {
        if (chatMessages.isNotEmpty()) {
            chatListState.animateScrollToItem(chatMessages.lastIndex)
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(hudColors.background)
    ) {
        ParticleField(
            performanceMode = settings.performanceMode,
            reducedMotion = reducedMotion
        )

        Scaffold(
            modifier = Modifier.imePadding(),
            containerColor = Color.Transparent,
            topBar = {
                HudTopBar(
                    clockText = liveClockText,
                    batteryPct = batteryPct,
                    settings = settings,
                    isAssistantActive = isAssistantActive,
                    hasAudioPermission = hasAudioPermission,
                    hasEnrolledVoiceprint = hasEnrolledVoiceprint,
                    isVoiceLockedOut = isVoiceLockedOut,
                    isDebugBuild = isDebugBuild,
                    simulatorOpen = simulatorOpen,
                    onToggleSimulator = {
                        simulatorOpen = !simulatorOpen
                        if (!simulatorOpen) {
                            autoSimulate = false
                            onSimulateOrbState(null)
                        }
                    },
                    onToggleAssistant = onToggleAssistant,
                    onOpenTrainer = onOpenTrainer,
                    onOpenSettings = onOpenSettings
                )
            },
            bottomBar = {
                HudInputBar(
                    messageText = messageText,
                    isThinking = orbState is OrbState.Thinking,
                    performanceMode = settings.performanceMode,
                    reducedMotion = reducedMotion,
                    onMessageTextChange = onMessageTextChange,
                    onSendMessage = onSendMessage
                )
            }
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
                    .padding(horizontal = 12.dp)
            ) {
                if (isDebugBuild && simulatorOpen) {
                    DebugStateSimulatorBar(
                        autoSimulate = autoSimulate,
                        onToggleAuto = { autoSimulate = !autoSimulate },
                        onSelectState = { state ->
                            autoSimulate = false
                            onSimulateOrbState(state)
                        }
                    )
                }

                if (!hasAudioPermission) {
                    HudGlassPanel(
                        accentColor = hudColors.red,
                        performanceMode = settings.performanceMode,
                        reducedMotion = reducedMotion,
                        onClick = onRequestAudioPermission,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 6.dp)
                    ) {
                        Text(
                            text = "MIC PERMISSION DENIED // TAP TO GRANT AUDIO ACCESS",
                            style = MaterialTheme.typography.labelMedium,
                            color = hudColors.red
                        )
                    }
                }

                if (usingLegacyWakeModel) {
                    HudGlassPanel(
                        accentColor = hudColors.amber,
                        performanceMode = settings.performanceMode,
                        reducedMotion = reducedMotion,
                        onClick = onOpenTrainer,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(bottom = 6.dp)
                    ) {
                        Text(
                            text = "LEGACY WAKE MODEL ACTIVE // TAP TO TRAIN 'JARVIS' (30+ CLIPS)",
                            style = MaterialTheme.typography.labelSmall,
                            color = hudColors.amber
                        )
                    }
                }

                if (isLandscape) {
                    Row(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(12.dp)
                    ) {
                        Column(
                            modifier = Modifier
                                .weight(0.45f)
                                .fillMaxHeight(),
                            horizontalAlignment = Alignment.CenterHorizontally,
                            verticalArrangement = Arrangement.Center
                        ) {
                            ArcReactorOrb(
                                orbState = orbState,
                                size = 152.dp,
                                performanceMode = settings.performanceMode,
                                reducedMotion = reducedMotion,
                                enabled = orbState !is OrbState.Thinking && orbState !is OrbState.VoiceVerifying,
                                onClick = onOrbClick
                            )
                            Spacer(modifier = Modifier.height(6.dp))
                            QuickActionArcBar(
                                expanded = quickRingExpanded,
                                reminders = reminders,
                                performanceMode = settings.performanceMode,
                                reducedMotion = reducedMotion,
                                onToggleExpand = { quickRingExpanded = !quickRingExpanded },
                                onOpenQuickSheet = onOpenQuickSheet
                            )
                        }

                        ChatFeedColumn(
                            modifier = Modifier
                                .weight(0.55f)
                                .fillMaxHeight(),
                            chatListState = chatListState,
                            chatMessages = chatMessages,
                            orbState = orbState,
                            settings = settings,
                            reducedMotion = reducedMotion,
                            onOpenSettings = onOpenSettings,
                            onSpeakMessage = onSpeakMessage,
                            onCopyMessage = { copyToClipboard(context, it) }
                        )
                    }
                } else {
                    Column(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth(),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        ArcReactorOrb(
                            orbState = orbState,
                            size = 164.dp,
                            performanceMode = settings.performanceMode,
                            reducedMotion = reducedMotion,
                            enabled = orbState !is OrbState.Thinking && orbState !is OrbState.VoiceVerifying,
                            onClick = onOrbClick
                        )

                        Spacer(modifier = Modifier.height(6.dp))

                        QuickActionArcBar(
                            expanded = quickRingExpanded,
                            reminders = reminders,
                            performanceMode = settings.performanceMode,
                            reducedMotion = reducedMotion,
                            onToggleExpand = { quickRingExpanded = !quickRingExpanded },
                            onOpenQuickSheet = onOpenQuickSheet
                        )

                        Spacer(modifier = Modifier.height(8.dp))

                        ChatFeedColumn(
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxWidth(),
                            chatListState = chatListState,
                            chatMessages = chatMessages,
                            orbState = orbState,
                            settings = settings,
                            reducedMotion = reducedMotion,
                            onOpenSettings = onOpenSettings,
                            onSpeakMessage = onSpeakMessage,
                            onCopyMessage = { copyToClipboard(context, it) }
                        )
                    }
                }
            }
        }

        if (showBootSequence) {
            BootSequenceOverlay(
                wakeModelLoaded = wakeWordModelLoaded,
                usingLegacyWakeModel = usingLegacyWakeModel,
                hasVoiceprint = hasEnrolledVoiceprint,
                voiceLockEnabled = settings.voiceAuthEnabled,
                aiProvider = settings.provider,
                performanceMode = settings.performanceMode,
                reducedMotion = reducedMotion,
                onBootComplete = onBootDismissed
            )
        }
    }
}

@Composable
private fun HudTopBar(
    clockText: String,
    batteryPct: Int,
    settings: AssistantSettings,
    isAssistantActive: Boolean,
    hasAudioPermission: Boolean,
    hasEnrolledVoiceprint: Boolean,
    isVoiceLockedOut: Boolean,
    isDebugBuild: Boolean,
    simulatorOpen: Boolean,
    onToggleSimulator: () -> Unit,
    onToggleAssistant: () -> Unit,
    onOpenTrainer: () -> Unit,
    onOpenSettings: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val providerChipText = when (settings.provider) {
        AiProvider.GEMINI -> if (settings.geminiApiKey.isNotBlank()) "GEMINI" else "GEMINI (NO KEY)"
        AiProvider.OFFLINE_SMART -> "OFFLINE"
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 6.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = "KANMANI // HUD",
                    style = MaterialTheme.typography.headlineSmall,
                    color = hudColors.cyan,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    Text(
                        text = clockText,
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.textPrimary
                    )
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(
                            imageVector = Icons.Default.BatteryFull,
                            contentDescription = "Battery",
                            tint = if (batteryPct > 20) hudColors.green else hudColors.amber,
                            modifier = Modifier.size(13.dp)
                        )
                        Text(
                            text = "$batteryPct%",
                            style = MaterialTheme.typography.labelSmall,
                            color = hudColors.textSecondary
                        )
                    }
                    Text(
                        text = providerChipText,
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.cyan
                    )
                }
            }

            Row(verticalAlignment = Alignment.CenterVertically) {
                IconButton(
                    onClick = onToggleAssistant,
                    modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.PowerSettingsNew,
                        contentDescription = if (isAssistantActive) "Pause wake word" else "Resume wake word",
                        tint = if (isAssistantActive) hudColors.green else hudColors.red
                    )
                }
                IconButton(
                    onClick = onOpenTrainer,
                    modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.GraphicEq,
                        contentDescription = "Wake-word trainer",
                        tint = hudColors.cyan
                    )
                }
                IconButton(
                    onClick = onOpenSettings,
                    modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                ) {
                    Icon(
                        imageVector = Icons.Default.Settings,
                        contentDescription = "Settings",
                        tint = hudColors.textPrimary
                    )
                }
            }
        }

        // Status chips row: Voice Lock + Mic + Debug Simulator toggle
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) {
                val lockClosed = settings.voiceAuthEnabled && hasEnrolledVoiceprint
                val lockColor = when {
                    isVoiceLockedOut -> hudColors.red
                    lockClosed -> hudColors.green
                    else -> hudColors.textSecondary
                }
                Surface(
                    shape = RoundedCornerShape(8.dp),
                    color = lockColor.copy(alpha = 0.12f),
                    border = BorderStroke(1.dp, lockColor.copy(alpha = 0.5f))
                ) {
                    Row(
                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                    ) {
                        Icon(
                            imageVector = if (lockClosed) Icons.Default.Lock else Icons.Default.LockOpen,
                            contentDescription = null,
                            tint = lockColor,
                            modifier = Modifier.size(12.dp)
                        )
                        Text(
                            text = when {
                                isVoiceLockedOut -> "LOCKOUT"
                                lockClosed -> "VOICE LOCK: ARMED"
                                hasEnrolledVoiceprint -> "VOICE LOCK: STANDBY"
                                else -> "VOICE LOCK: OFF"
                            },
                            style = MaterialTheme.typography.labelSmall,
                            color = lockColor
                        )
                    }
                }
            }

            val micColor = if (hasAudioPermission && isAssistantActive) hudColors.cyan else hudColors.amber
            Surface(
                shape = RoundedCornerShape(8.dp),
                color = micColor.copy(alpha = 0.12f),
                border = BorderStroke(1.dp, micColor.copy(alpha = 0.5f))
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
                ) {
                    Icon(
                        imageVector = if (hasAudioPermission) Icons.Default.Mic else Icons.Default.MicOff,
                        contentDescription = null,
                        tint = micColor,
                        modifier = Modifier.size(12.dp)
                    )
                    Text(
                        text = if (hasAudioPermission && isAssistantActive) "MIC: ARMED" else "MIC: PAUSED",
                        style = MaterialTheme.typography.labelSmall,
                        color = micColor
                    )
                }
            }

            if (isDebugBuild) {
                FilterChip(
                    selected = simulatorOpen,
                    onClick = onToggleSimulator,
                    label = { Text("SIMULATOR", style = MaterialTheme.typography.labelSmall) },
                    colors = FilterChipDefaults.filterChipColors(
                        selectedContainerColor = hudColors.amber.copy(alpha = 0.22f),
                        selectedLabelColor = hudColors.amber
                    )
                )
            }
        }
    }
}

@Composable
private fun QuickActionArcBar(
    expanded: Boolean,
    reminders: List<ReminderItem>,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onToggleExpand: () -> Unit,
    onOpenQuickSheet: (QuickSheetType) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val activeReminders = reminders.count { !it.isDone }

    Column(
        modifier = Modifier.fillMaxWidth(),
        horizontalAlignment = Alignment.CenterHorizontally
    ) {
        Surface(
            onClick = onToggleExpand,
            modifier = Modifier.defaultMinSize(minHeight = 48.dp),
            shape = RoundedCornerShape(20.dp),
            color = hudColors.glassSurface,
            border = BorderStroke(1.dp, hudColors.borderCyan)
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text(
                    text = "COMMAND RING",
                    style = MaterialTheme.typography.labelSmall,
                    color = hudColors.cyan
                )
                Icon(
                    imageVector = if (expanded) Icons.Default.ExpandLess else Icons.Default.ExpandMore,
                    contentDescription = if (expanded) "Collapse quick actions" else "Expand quick actions",
                    tint = hudColors.cyan,
                    modifier = Modifier.size(16.dp)
                )
            }
        }

        AnimatedVisibility(
            visible = expanded,
            enter = if (reducedMotion) fadeIn(tween(0)) else fadeIn() + expandVertically(),
            exit = if (reducedMotion) fadeOut(tween(0)) else fadeOut() + shrinkVertically()
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 6.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                ArcQuickActionTile(
                    icon = Icons.Default.Apps,
                    label = "APPS",
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f),
                    onClick = { onOpenQuickSheet(QuickSheetType.OPEN_APPS) }
                )
                ArcQuickActionTile(
                    icon = Icons.Default.Search,
                    label = "SEARCH",
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f),
                    onClick = { onOpenQuickSheet(QuickSheetType.SEARCH_WEB) }
                )
                ArcQuickActionTile(
                    icon = Icons.Default.Notifications,
                    label = if (activeReminders > 0) "REM ($activeReminders)" else "REMIND",
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f),
                    onClick = { onOpenQuickSheet(QuickSheetType.REMINDERS) }
                )
                ArcQuickActionTile(
                    icon = Icons.Default.Phone,
                    label = "CTRL",
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f),
                    onClick = { onOpenQuickSheet(QuickSheetType.PHONE_CONTROL) }
                )
            }
        }
    }
}

@Composable
private fun ArcQuickActionTile(
    icon: ImageVector,
    label: String,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    HudGlassPanel(
        modifier = modifier,
        accentColor = hudColors.cyan,
        performanceMode = performanceMode,
        reducedMotion = reducedMotion,
        contentPadding = PaddingValues(horizontal = 6.dp, vertical = 8.dp),
        onClick = onClick
    ) {
        Column(
            modifier = Modifier.fillMaxWidth(),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(3.dp)
        ) {
            Icon(
                imageVector = icon,
                contentDescription = label,
                tint = hudColors.cyan,
                modifier = Modifier.size(16.dp)
            )
            Text(
                text = label,
                style = MaterialTheme.typography.labelSmall,
                color = hudColors.textPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}

@Composable
private fun ChatFeedColumn(
    modifier: Modifier,
    chatListState: androidx.compose.foundation.lazy.LazyListState,
    chatMessages: List<ChatMessageRecord>,
    orbState: OrbState,
    settings: AssistantSettings,
    reducedMotion: Boolean,
    onOpenSettings: () -> Unit,
    onSpeakMessage: (String) -> Unit,
    onCopyMessage: (String) -> Unit
) {
    val hudColors = LocalJarvisColors.current

    LazyColumn(
        state = chatListState,
        modifier = modifier,
        contentPadding = PaddingValues(vertical = 4.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        if (chatMessages.isEmpty()) {
            item {
                HudGlassPanel(
                    accentColor = hudColors.cyan,
                    performanceMode = settings.performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        GlitchText(
                            text = "WELCOME, ${settings.userName.uppercase(Locale.US)}",
                            color = hudColors.cyan,
                            style = MaterialTheme.typography.titleMedium,
                            reducedMotion = reducedMotion
                        )
                        Text(
                            text = "Local commands active offline: \"What is today's date?\", \"Open WhatsApp\", \"Open Camera\", \"Check battery\", \"Turn flashlight on\", \"25 * 4\".",
                            style = MaterialTheme.typography.bodyMedium,
                            color = hudColors.textSecondary
                        )
                        if (settings.provider == AiProvider.GEMINI && settings.geminiApiKey.isBlank()) {
                            HudPressScaleButton(
                                onClick = onOpenSettings,
                                accentColor = hudColors.amber,
                                reducedMotion = reducedMotion,
                                modifier = Modifier.fillMaxWidth()
                            ) {
                                Text(
                                    text = "SET GEMINI API KEY IN CONFIG",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = hudColors.amber
                                )
                            }
                        }
                    }
                }
            }
        } else {
            itemsIndexed(chatMessages) { idx, msg ->
                val isNewest = idx == chatMessages.lastIndex
                HudChatBubble(
                    record = msg,
                    animateLatest = isNewest,
                    performanceMode = settings.performanceMode,
                    reducedMotion = reducedMotion,
                    onSpeakClick = { onSpeakMessage(msg.content) },
                    onCopyClick = { onCopyMessage(msg.content) }
                )
            }
        }

        if (orbState is OrbState.Thinking) {
            item {
                HudGlassPanel(
                    accentColor = hudColors.electricBlue,
                    performanceMode = settings.performanceMode,
                    reducedMotion = reducedMotion
                ) {
                    Text(
                        text = "PROCESSING QUERY...",
                        style = MaterialTheme.typography.labelMedium,
                        color = hudColors.electricBlue
                    )
                }
            }
        }
    }
}

@Composable
private fun HudChatBubble(
    record: ChatMessageRecord,
    animateLatest: Boolean,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onSpeakClick: () -> Unit,
    onCopyClick: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val isUser = record.role == "user"
    val underlineProgress = remember(record.timestamp) {
        Animatable(if (reducedMotion || !animateLatest) 1f else 0f)
    }

    LaunchedEffect(record.timestamp, reducedMotion) {
        if (!reducedMotion && animateLatest && isUser) {
            underlineProgress.animateTo(1f, tween(340, easing = EaseOutBack))
        }
    }

    val accent = if (isUser) hudColors.cyan else if (record.isAction) hudColors.green else hudColors.electricBlue

    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
    ) {
        AnimatedVisibility(
            visible = true,
            enter = if (reducedMotion) fadeIn(tween(0)) else slideInHorizontally(initialOffsetX = { if (isUser) it / 3 else -it / 3 }) + fadeIn()
        ) {
            HudGlassPanel(
                accentColor = accent,
                performanceMode = performanceMode,
                reducedMotion = reducedMotion,
                modifier = Modifier.widthIn(max = 320.dp),
                contentPadding = PaddingValues(horizontal = 12.dp, vertical = 10.dp)
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    if (isUser) {
                        Text(
                            text = record.content,
                            style = MaterialTheme.typography.bodyLarge,
                            color = hudColors.textPrimary
                        )
                        Box(
                            modifier = Modifier
                                .fillMaxWidth(underlineProgress.value.coerceIn(0f, 1f))
                                .height(1.5.dp)
                                .background(hudColors.cyan)
                        )
                    } else {
                        GlitchText(
                            text = if (record.isAction) "SYS // ACTION" else "JARVIS // REPLY",
                            color = accent,
                            style = MaterialTheme.typography.labelSmall,
                            reducedMotion = reducedMotion || !animateLatest
                        )
                        TypewriterText(
                            fullText = record.content,
                            color = hudColors.textPrimary,
                            style = MaterialTheme.typography.bodyLarge,
                            reducedMotion = reducedMotion,
                            animateOnMount = animateLatest,
                            selectable = true
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.End
                        ) {
                            IconButton(
                                onClick = onSpeakClick,
                                modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                            ) {
                                Icon(
                                    imageVector = Icons.Default.VolumeUp,
                                    contentDescription = "Speak reply",
                                    tint = hudColors.cyan,
                                    modifier = Modifier.size(18.dp)
                                )
                            }
                            IconButton(
                                onClick = onCopyClick,
                                modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                            ) {
                                Icon(
                                    imageVector = Icons.Default.ContentCopy,
                                    contentDescription = "Copy reply",
                                    tint = hudColors.textSecondary,
                                    modifier = Modifier.size(18.dp)
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun HudInputBar(
    messageText: String,
    isThinking: Boolean,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onMessageTextChange: (String) -> Unit,
    onSendMessage: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    HudGlassPanel(
        accentColor = hudColors.cyan,
        performanceMode = performanceMode,
        reducedMotion = reducedMotion,
        cornerRadius = 20.dp,
        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 8.dp)
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OutlinedTextField(
                value = messageText,
                onValueChange = onMessageTextChange,
                placeholder = {
                    Text(
                        text = "> ENTER COMMAND OR QUERY...",
                        style = MaterialTheme.typography.bodyMedium,
                        color = hudColors.textSecondary
                    )
                },
                modifier = Modifier.weight(1f),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = Color.Transparent,
                    unfocusedBorderColor = Color.Transparent,
                    disabledBorderColor = Color.Transparent,
                    focusedTextColor = hudColors.textPrimary,
                    unfocusedTextColor = hudColors.textPrimary
                ),
                singleLine = true,
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = { onSendMessage() })
            )

            HudPressScaleButton(
                onClick = onSendMessage,
                enabled = !isThinking && messageText.isNotBlank(),
                accentColor = hudColors.cyan,
                reducedMotion = reducedMotion
            ) {
                Icon(
                    imageVector = Icons.Default.Send,
                    contentDescription = "Send command",
                    tint = hudColors.cyan,
                    modifier = Modifier.size(18.dp)
                )
            }
        }
    }
}

@Composable
private fun DebugStateSimulatorBar(
    autoSimulate: Boolean,
    onToggleAuto: () -> Unit,
    onSelectState: (OrbState?) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val presets: List<Pair<String, OrbState?>> = listOf(
        "LIVE" to null,
        "IDLE" to OrbState.Idle(true),
        "WAKE" to OrbState.WakeWordDetected,
        "LISTEN" to OrbState.Listening(0.78f),
        "VERIFY" to OrbState.VoiceVerifying(0.6f),
        "MATCH" to OrbState.VoiceMatched(0.91f),
        "REJECT" to OrbState.VoiceRejected(2, false),
        "THINK" to OrbState.Thinking,
        "SPEAK" to OrbState.Speaking(true),
        "OFFLINE" to OrbState.ErrorOffline("LINK OFFLINE")
    )
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .horizontalScroll(rememberScrollState())
            .padding(bottom = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalAlignment = Alignment.CenterVertically
    ) {
        FilterChip(
            selected = autoSimulate,
            onClick = onToggleAuto,
            label = { Text(if (autoSimulate) "AUTO: ON" else "AUTO CYCLE", fontSize = 10.sp) },
            colors = FilterChipDefaults.filterChipColors(
                selectedContainerColor = hudColors.green.copy(alpha = 0.25f),
                selectedLabelColor = hudColors.green
            )
        )
        presets.forEach { (label, state) ->
            FilterChip(
                selected = false,
                onClick = { onSelectState(state) },
                label = { Text(label, fontSize = 10.sp) }
            )
        }
    }
}

private fun readBatteryPercent(context: Context): Int {
    return runCatching {
        val bm = context.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
        val cap = bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
        if (cap in 0..100) cap else {
            val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val lvl = intent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
            val scale = intent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
            if (lvl >= 0 && scale > 0) (lvl * 100) / scale else 100
        }
    }.getOrDefault(100)
}

private fun copyToClipboard(context: Context, text: String) {
    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
    clipboard.setPrimaryClip(ClipData.newPlainText("Jarvis Reply", text))
    Toast.makeText(context, "Copied to clipboard", Toast.LENGTH_SHORT).show()
}
