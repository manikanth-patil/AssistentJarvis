package com.manik.kanmani.ui.screens

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.EaseOutBack
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Alarm
import androidx.compose.material.icons.filled.Apps
import androidx.compose.material.icons.filled.BatteryFull
import androidx.compose.material.icons.filled.Bluetooth
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.FlashlightOff
import androidx.compose.material.icons.filled.FlashlightOn
import androidx.compose.material.icons.filled.Mic
import androidx.compose.material.icons.filled.Phone
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Timer
import androidx.compose.material.icons.filled.VolumeUp
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.manik.kanmani.PerformanceMode
import com.manik.kanmani.PhoneActionHandler
import com.manik.kanmani.ReminderItem
import com.manik.kanmani.SettingsTarget
import com.manik.kanmani.ui.components.HudGlassPanel
import com.manik.kanmani.ui.components.HudPressScaleButton
import com.manik.kanmani.ui.theme.LocalJarvisColors
import java.util.Locale

enum class QuickSheetType {
    OPEN_APPS,
    SEARCH_WEB,
    REMINDERS,
    PHONE_CONTROL
}

@Composable
private fun HudSheetContentContainer(
    title: String,
    reducedMotion: Boolean,
    content: @Composable () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val slideIn = remember { Animatable(if (reducedMotion) 0f else 48f) }

    LaunchedEffect(reducedMotion) {
        if (!reducedMotion) {
            slideIn.animateTo(0f, tween(durationMillis = 320, easing = EaseOutBack))
        }
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .graphicsLayer { translationY = slideIn.value }
            .padding(horizontal = 18.dp)
            .padding(bottom = 26.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text(
            text = title,
            style = MaterialTheme.typography.headlineSmall,
            color = hudColors.cyan
        )
        content()
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun OpenAppsBottomSheet(
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onActionFeedback: (String) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val installedApps = remember { PhoneActionHandler.getInstalledLaunchableApps(context) }
    var searchQuery by remember { mutableStateOf("") }

    val filteredApps = remember(searchQuery, installedApps) {
        val q = searchQuery.trim().lowercase(Locale.getDefault())
        if (q.isEmpty()) installedApps
        else installedApps.filter { it.label.lowercase(Locale.getDefault()).contains(q) }
    }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        HudSheetContentContainer(
            title = "APP LAUNCHER // ${filteredApps.size}",
            reducedMotion = reducedMotion
        ) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = { searchQuery = it },
                placeholder = { Text("Filter installed apps...") },
                leadingIcon = { Icon(Icons.Default.Search, contentDescription = null, tint = hudColors.cyan) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            LazyColumn(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(max = 360.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                items(filteredApps, key = { it.packageName }) { app ->
                    Surface(
                        onClick = {
                            val result = PhoneActionHandler.launchPackage(context, app.packageName, app.label)
                            onActionFeedback(result)
                            onDismiss()
                        },
                        modifier = Modifier
                            .fillMaxWidth()
                            .defaultMinSize(minHeight = 48.dp),
                        shape = RoundedCornerShape(10.dp),
                        color = hudColors.background,
                        border = BorderStroke(1.dp, hudColors.borderCyan)
                    ) {
                        Row(
                            modifier = Modifier.padding(horizontal = 14.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp)
                        ) {
                            Icon(Icons.Default.Apps, contentDescription = null, tint = hudColors.cyan)
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = app.label,
                                    style = MaterialTheme.typography.bodyLarge,
                                    color = hudColors.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                                Text(
                                    text = app.packageName,
                                    style = MaterialTheme.typography.labelSmall,
                                    color = hudColors.textSecondary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SearchWebBottomSheet(
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onSearchSubmitted: (String) -> Unit,
    onVoiceSearch: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var query by remember { mutableStateOf("") }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        HudSheetContentContainer(
            title = "NET SEARCH // BROWSER",
            reducedMotion = reducedMotion
        ) {
            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                placeholder = { Text("Enter search query...") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                HudPressScaleButton(
                    onClick = {
                        onDismiss()
                        onVoiceSearch()
                    },
                    accentColor = hudColors.electricBlue,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Mic, contentDescription = null, tint = hudColors.electricBlue)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("VOICE", style = MaterialTheme.typography.labelMedium, color = hudColors.electricBlue)
                    }
                }

                HudPressScaleButton(
                    onClick = {
                        val trimmed = query.trim()
                        if (trimmed.isNotEmpty()) {
                            onSearchSubmitted(trimmed)
                            onDismiss()
                        }
                    },
                    enabled = query.isNotBlank(),
                    accentColor = hudColors.cyan,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Search, contentDescription = null, tint = hudColors.cyan)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("EXECUTE", style = MaterialTheme.typography.labelMedium, color = hudColors.cyan)
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun RemindersBottomSheet(
    reminders: List<ReminderItem>,
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onAddReminder: (title: String, timeNote: String) -> Unit,
    onToggleReminder: (String) -> Unit,
    onDeleteReminder: (String) -> Unit,
    onActionFeedback: (String) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    var titleInput by remember { mutableStateOf("") }
    var timeInput by remember { mutableStateOf("") }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        HudSheetContentContainer(
            title = "REMINDERS & TIMERS",
            reducedMotion = reducedMotion
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                HudPressScaleButton(
                    onClick = {
                        onActionFeedback(PhoneActionHandler.setAlarm(context))
                        onDismiss()
                    },
                    accentColor = hudColors.cyan,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Alarm, contentDescription = null, tint = hudColors.cyan)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("SET ALARM", style = MaterialTheme.typography.labelMedium, color = hudColors.cyan)
                    }
                }

                HudPressScaleButton(
                    onClick = {
                        onActionFeedback(PhoneActionHandler.setTimer(context, 300, "5-min Jarvis Timer"))
                        onDismiss()
                    },
                    accentColor = hudColors.electricBlue,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Default.Timer, contentDescription = null, tint = hudColors.electricBlue)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text("5M TIMER", style = MaterialTheme.typography.labelMedium, color = hudColors.electricBlue)
                    }
                }
            }

            OutlinedTextField(
                value = titleInput,
                onValueChange = { titleInput = it },
                placeholder = { Text("Reminder title...") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                OutlinedTextField(
                    value = timeInput,
                    onValueChange = { timeInput = it },
                    placeholder = { Text("When? (optional)") },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                HudPressScaleButton(
                    onClick = {
                        val trimmed = titleInput.trim()
                        if (trimmed.isNotEmpty()) {
                            onAddReminder(trimmed, timeInput.trim())
                            titleInput = ""
                            timeInput = ""
                        }
                    },
                    enabled = titleInput.isNotBlank(),
                    accentColor = hudColors.green,
                    reducedMotion = reducedMotion
                ) {
                    Icon(Icons.Default.Add, contentDescription = "Add reminder", tint = hudColors.green)
                }
            }

            if (reminders.isEmpty()) {
                HudGlassPanel(
                    accentColor = hudColors.cyan,
                    performanceMode = performanceMode,
                    reducedMotion = reducedMotion,
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Text(
                        text = "NO ACTIVE REMINDERS. ADD ONE ABOVE OR SAY \"REMIND ME TO...\".",
                        style = MaterialTheme.typography.labelSmall,
                        color = hudColors.textSecondary
                    )
                }
            } else {
                LazyColumn(
                    modifier = Modifier
                        .fillMaxWidth()
                        .heightIn(max = 260.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    items(reminders, key = { it.id }) { item ->
                        Surface(
                            modifier = Modifier.fillMaxWidth(),
                            shape = RoundedCornerShape(10.dp),
                            color = hudColors.background,
                            border = BorderStroke(1.dp, hudColors.borderCyan)
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 8.dp, vertical = 4.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Checkbox(
                                    checked = item.isDone,
                                    onCheckedChange = { onToggleReminder(item.id) },
                                    colors = CheckboxDefaults.colors(checkedColor = hudColors.green)
                                )
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(
                                        text = item.title,
                                        style = MaterialTheme.typography.bodyLarge,
                                        color = hudColors.textPrimary,
                                        textDecoration = if (item.isDone) TextDecoration.LineThrough else TextDecoration.None
                                    )
                                    if (item.timeNote.isNotBlank()) {
                                        Text(
                                            text = item.timeNote,
                                            style = MaterialTheme.typography.labelSmall,
                                            color = hudColors.cyan
                                        )
                                    }
                                }
                                IconButton(
                                    onClick = { onDeleteReminder(item.id) },
                                    modifier = Modifier.defaultMinSize(minWidth = 48.dp, minHeight = 48.dp)
                                ) {
                                    Icon(
                                        imageVector = Icons.Default.Delete,
                                        contentDescription = "Delete reminder",
                                        tint = hudColors.red
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun PhoneControlBottomSheet(
    performanceMode: PerformanceMode,
    reducedMotion: Boolean,
    onDismiss: () -> Unit,
    onActionFeedback: (String) -> Unit,
    onRequestSensitiveSettings: (SettingsTarget) -> Unit
) {
    val hudColors = LocalJarvisColors.current
    val context = LocalContext.current
    val sheetState = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    val batteryStatus = remember { PhoneActionHandler.getBatteryStatus(context) }
    var torchOn by remember { mutableStateOf(PhoneActionHandler.currentTorchState()) }

    ModalBottomSheet(
        onDismissRequest = onDismiss,
        sheetState = sheetState,
        containerColor = hudColors.solidSurface
    ) {
        HudSheetContentContainer(
            title = "SYSTEM TELEMETRY & CONTROLS",
            reducedMotion = reducedMotion
        ) {
            HudGlassPanel(
                accentColor = hudColors.cyan,
                performanceMode = performanceMode,
                reducedMotion = reducedMotion,
                modifier = Modifier.fillMaxWidth()
            ) {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    Icon(Icons.Default.BatteryFull, contentDescription = null, tint = hudColors.green)
                    Text(
                        text = batteryStatus,
                        style = MaterialTheme.typography.bodyMedium,
                        color = hudColors.textPrimary
                    )
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                ControlTile(
                    icon = if (torchOn) Icons.Default.FlashlightOn else Icons.Default.FlashlightOff,
                    label = if (torchOn) "TORCH: ON" else "TORCH: OFF",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    val result = PhoneActionHandler.toggleFlashlight(context)
                    torchOn = PhoneActionHandler.currentTorchState()
                    onActionFeedback(result)
                }
                ControlTile(
                    icon = Icons.Default.Phone,
                    label = "DIALER",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    onActionFeedback(PhoneActionHandler.openDialer(context))
                    onDismiss()
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                ControlTile(
                    icon = Icons.Default.Wifi,
                    label = "WI-FI",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    onDismiss()
                    onRequestSensitiveSettings(SettingsTarget.WIFI)
                }
                ControlTile(
                    icon = Icons.Default.Bluetooth,
                    label = "BLUETOOTH",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    onDismiss()
                    onRequestSensitiveSettings(SettingsTarget.BLUETOOTH)
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(10.dp)
            ) {
                ControlTile(
                    icon = Icons.Default.VolumeUp,
                    label = "SOUND",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    onDismiss()
                    onRequestSensitiveSettings(SettingsTarget.SOUND)
                }
                ControlTile(
                    icon = Icons.Default.Settings,
                    label = "SETTINGS",
                    reducedMotion = reducedMotion,
                    modifier = Modifier.weight(1f)
                ) {
                    onDismiss()
                    onRequestSensitiveSettings(SettingsTarget.GENERAL)
                }
            }
        }
    }
}

@Composable
private fun ControlTile(
    icon: ImageVector,
    label: String,
    reducedMotion: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit
) {
    val hudColors = LocalJarvisColors.current
    HudPressScaleButton(
        onClick = onClick,
        accentColor = hudColors.cyan,
        reducedMotion = reducedMotion,
        modifier = modifier
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Icon(icon, contentDescription = null, tint = hudColors.cyan)
            Text(
                text = label,
                style = MaterialTheme.typography.labelMedium,
                color = hudColors.textPrimary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis
            )
        }
    }
}
