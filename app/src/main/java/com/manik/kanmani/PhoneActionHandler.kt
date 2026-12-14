package com.manik.kanmani

import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.os.Build
import android.provider.AlarmClock
import android.provider.ContactsContract
import android.provider.MediaStore
import android.provider.Settings
import android.util.Log
import android.view.KeyEvent
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Locale
import java.util.TimeZone

data class AppShortcut(
    val label: String,
    val packageName: String
)

object PhoneActionHandler {
    private const val TAG = "PhoneActionHandler"

    @Volatile
    private var isTorchOn = false

    private val KNOWN_APP_PACKAGES = mapOf(
        "whatsapp" to listOf("com.whatsapp", "com.whatsapp.w4b"),
        "youtube" to listOf("com.google.android.youtube"),
        "chrome" to listOf("com.android.chrome"),
        "gmail" to listOf("com.google.android.gm"),
        "maps" to listOf("com.google.android.apps.maps"),
        "google maps" to listOf("com.google.android.apps.maps")
    )

    fun executeParsedIntent(
        context: Context,
        intent: ParsedIntent,
        onAddReminder: ((title: String, timeNote: String?) -> Unit)? = null
    ): String? {
        return when (intent) {
            is ParsedIntent.OpenSettings -> openSettings(context, intent.target)
            is ParsedIntent.OpenApp -> openAppByName(context, intent.appName)
            is ParsedIntent.SearchWeb -> searchWeb(context, intent.query)
            is ParsedIntent.OpenWeb -> openWebsite(context, intent.url)
            is ParsedIntent.CallPhone -> callPhone(context, intent.target)
            is ParsedIntent.SendSms -> sendSms(context, intent.target, intent.message)
            is ParsedIntent.SetAlarm -> setAlarm(context, intent.hour, intent.minute, intent.label)
            is ParsedIntent.SetTimer -> setTimer(context, intent.durationSeconds, intent.label)
            is ParsedIntent.AddReminder -> {
                onAddReminder?.invoke(intent.title, intent.timeNote)
                val whenSuffix = if (!intent.timeNote.isNullOrBlank()) " (${intent.timeNote})" else ""
                "Saved reminder: \"${intent.title}\"$whenSuffix."
            }
            is ParsedIntent.ToggleFlashlight -> toggleFlashlight(context, intent.enable)
            is ParsedIntent.MediaControl -> controlMedia(context, intent.action)
            is ParsedIntent.CheckBattery -> getBatteryStatus(context)
            is ParsedIntent.GetTime -> getCurrentTimeString()
            is ParsedIntent.GetDate -> getCurrentDateString()
            is ParsedIntent.Help -> buildHelpMessage()
            is ParsedIntent.Calculate -> "${intent.expression} = ${intent.formattedResult}"
            ParsedIntent.None -> null
        }
    }

    fun getCurrentTimeString(): String {
        val tz = TimeZone.getDefault()
        val calendar = Calendar.getInstance(tz)
        val formatter = SimpleDateFormat("h:mm a", Locale.getDefault()).apply {
            timeZone = tz
        }
        val tzShort = tz.getDisplayName(tz.inDaylightTime(calendar.time), TimeZone.SHORT, Locale.getDefault())
        return "The current time is ${formatter.format(calendar.time)} ($tzShort)."
    }

    fun getCurrentDateString(): String {
        val tz = TimeZone.getDefault()
        val calendar = Calendar.getInstance(tz)
        val formatter = SimpleDateFormat("EEEE, MMMM d, yyyy", Locale.getDefault()).apply {
            timeZone = tz
        }
        return "Today is ${formatter.format(calendar.time)}."
    }

    fun buildHelpMessage(): String {
        return "Offline commands I can run right away: \"What is today's date?\", \"What time is it?\", \"Open WhatsApp\", \"Open YouTube\", \"Open Camera\", \"Open Settings\", \"Open Wi-Fi settings\", \"Check battery\", \"Turn flashlight on/off\", \"Set alarm for 7 AM\", \"Remind me to...\", and math like \"25 * 4\". Add your Gemini API key in Settings for general AI questions."
    }

    fun openSettings(context: Context, target: SettingsTarget = SettingsTarget.GENERAL): String {
        val action = when (target) {
            SettingsTarget.GENERAL -> Settings.ACTION_SETTINGS
            SettingsTarget.WIFI -> Settings.ACTION_WIFI_SETTINGS
            SettingsTarget.BLUETOOTH -> Settings.ACTION_BLUETOOTH_SETTINGS
            SettingsTarget.DISPLAY -> Settings.ACTION_DISPLAY_SETTINGS
            SettingsTarget.SOUND -> Settings.ACTION_SOUND_SETTINGS
            SettingsTarget.BATTERY -> Intent.ACTION_POWER_USAGE_SUMMARY
        }
        return try {
            val intent = Intent(action).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
            context.startActivity(intent)
            when (target) {
                SettingsTarget.GENERAL -> "Opening device settings."
                SettingsTarget.WIFI -> "Opening Wi-Fi settings."
                SettingsTarget.BLUETOOTH -> "Opening Bluetooth settings."
                SettingsTarget.DISPLAY -> "Opening display settings."
                SettingsTarget.SOUND -> "Opening sound settings."
                SettingsTarget.BATTERY -> "Opening battery settings."
            }
        } catch (e: Exception) {
            Log.w(TAG, "Specific settings action $action failed, falling back to general settings", e)
            try {
                context.startActivity(Intent(Settings.ACTION_SETTINGS).apply { addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) })
                "Opening device settings."
            } catch (ex: Exception) {
                Log.e(TAG, "Failed to open settings", ex)
                "Unable to open device settings."
            }
        }
    }

    fun getInstalledLaunchableApps(context: Context): List<AppShortcut> {
        val pm = context.packageManager
        val mainIntent = Intent(Intent.ACTION_MAIN, null).apply {
            addCategory(Intent.CATEGORY_LAUNCHER)
        }
        val resolveInfos = try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                pm.queryIntentActivities(mainIntent, PackageManager.ResolveInfoFlags.of(0L))
            } else {
                @Suppress("DEPRECATION")
                pm.queryIntentActivities(mainIntent, 0)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to query launchable apps", e)
            emptyList()
        }

        return resolveInfos
            .asSequence()
            .filter { it.activityInfo.packageName != context.packageName }
            .map {
                AppShortcut(
                    label = it.loadLabel(pm).toString().trim(),
                    packageName = it.activityInfo.packageName
                )
            }
            .distinctBy { it.packageName }
            .sortedBy { it.label.lowercase(Locale.getDefault()) }
            .toList()
    }

    fun launchPackage(context: Context, packageName: String, label: String): String {
        return try {
            val launchIntent = context.packageManager.getLaunchIntentForPackage(packageName)?.apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            if (launchIntent != null) {
                context.startActivity(launchIntent)
                "Opening $label."
            } else {
                "$label is not installed or cannot be launched directly."
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to launch $packageName", e)
            "Failed to open $label."
        }
    }

    fun openAppByName(context: Context, appName: String): String {
        val cleanName = appName.trim().trimEnd('.', '?', '!')
        val query = cleanName.lowercase(Locale.getDefault())
        if (query.isEmpty()) return "Please tell me which app to open."

        if (query == "settings") {
            return openSettings(context, SettingsTarget.GENERAL)
        }

        val apps = getInstalledLaunchableApps(context)
        val match = apps.firstOrNull { it.label.lowercase(Locale.getDefault()) == query }
            ?: apps.firstOrNull { it.label.lowercase(Locale.getDefault()).startsWith(query) }
            ?: apps.firstOrNull { it.label.lowercase(Locale.getDefault()).contains(query) }

        if (match != null) {
            return launchPackage(context, match.packageName, match.label)
        }

        // Check known package IDs safely via PackageManager
        KNOWN_APP_PACKAGES[query]?.forEach { pkg ->
            val launchIntent = context.packageManager.getLaunchIntentForPackage(pkg)?.apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            if (launchIntent != null) {
                return try {
                    context.startActivity(launchIntent)
                    "Opening $cleanName."
                } catch (_: Exception) {
                    "Failed to open $cleanName."
                }
            }
        }

        // Camera hardware/app fallback
        if (query == "camera") {
            return try {
                val cameraIntent = Intent(MediaStore.INTENT_ACTION_STILL_IMAGE_CAMERA).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                if (cameraIntent.resolveActivity(context.packageManager) != null) {
                    context.startActivity(cameraIntent)
                    "Opening Camera."
                } else {
                    "No Camera app was found on this device."
                }
            } catch (e: Exception) {
                Log.e(TAG, "Camera intent failed", e)
                "Unable to open Camera on this device."
            }
        }

        return "$cleanName is not installed on this device. You can check installed apps using the Open Apps button."
    }

    fun searchWeb(context: Context, query: String): String {
        return try {
            val encoded = URLEncoder.encode(query.trim(), "UTF-8")
            val url = "https://www.google.com/search?q=$encoded"
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            "Searching the web for \"$query\"."
        } catch (e: Exception) {
            Log.e(TAG, "Web search failed", e)
            "Unable to open browser for web search."
        }
    }

    fun openWebsite(context: Context, rawUrl: String): String {
        val trimmed = rawUrl.trim()
        val url = when {
            trimmed.isBlank() -> "https://www.google.com"
            trimmed.startsWith("http://") || trimmed.startsWith("https://") -> trimmed
            else -> "https://$trimmed"
        }
        return try {
            val intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            "Opening $url."
        } catch (e: Exception) {
            Log.e(TAG, "Failed to open website $url", e)
            "Unable to open $url."
        }
    }

    fun callPhone(context: Context, target: String?): String {
        val cleaned = target?.trim().orEmpty()
        if (cleaned.isEmpty()) {
            return openDialer(context)
        }
        val digitsOnly = cleaned.filter { it.isDigit() || it == '+' }
        return try {
            if (digitsOnly.count { it.isDigit() } >= 3) {
                val intent = Intent(Intent.ACTION_DIAL, Uri.parse("tel:$digitsOnly")).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(intent)
                "Opening dialer for $digitsOnly."
            } else {
                val intent = Intent(Intent.ACTION_VIEW, ContactsContract.Contacts.CONTENT_URI).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                context.startActivity(intent)
                "Opening Contacts so you can call $cleaned."
            }
        } catch (e: Exception) {
            Log.e(TAG, "Call failed", e)
            openDialer(context)
        }
    }

    fun openDialer(context: Context): String {
        return try {
            val intent = Intent(Intent.ACTION_DIAL).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            "Opening phone dialer."
        } catch (e: Exception) {
            Log.e(TAG, "Failed to open dialer", e)
            "Unable to open phone dialer."
        }
    }

    fun sendSms(context: Context, target: String, message: String?): String {
        return try {
            val digitsOnly = target.filter { it.isDigit() || it == '+' }
            val uri = if (digitsOnly.count { it.isDigit() } >= 3) {
                Uri.parse("smsto:$digitsOnly")
            } else {
                Uri.parse("smsto:")
            }
            val intent = Intent(Intent.ACTION_SENDTO, uri).apply {
                if (!message.isNullOrBlank()) {
                    putExtra("sms_body", message)
                }
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            if (digitsOnly.count { it.isDigit() } >= 3) {
                "Opening Messages for $digitsOnly."
            } else {
                "Opening Messages so you can text $target."
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to open SMS", e)
            "Unable to open Messages app."
        }
    }

    fun setAlarm(context: Context, hour: Int? = null, minute: Int? = null, label: String? = "Jarvis Alarm"): String {
        return try {
            val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
                putExtra(AlarmClock.EXTRA_MESSAGE, label ?: "Jarvis Alarm")
                if (hour != null) {
                    putExtra(AlarmClock.EXTRA_HOUR, hour.coerceIn(0, 23))
                    putExtra(AlarmClock.EXTRA_MINUTES, (minute ?: 0).coerceIn(0, 59))
                }
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            if (hour != null) {
                val formatted = String.format(Locale.getDefault(), "%02d:%02d", hour, minute ?: 0)
                "Opening Clock to set an alarm for $formatted."
            } else {
                "Opening alarm setup."
            }
        } catch (e: Exception) {
            Log.e(TAG, "Failed to set alarm", e)
            "No compatible Clock app found for setting alarms."
        }
    }

    fun setTimer(context: Context, durationSeconds: Int, label: String? = "Jarvis Timer"): String {
        if (durationSeconds <= 0) return "Please specify a valid timer duration."
        return try {
            val intent = Intent(AlarmClock.ACTION_SET_TIMER).apply {
                putExtra(AlarmClock.EXTRA_LENGTH, durationSeconds)
                putExtra(AlarmClock.EXTRA_MESSAGE, label ?: "Jarvis Timer")
                putExtra(AlarmClock.EXTRA_SKIP_UI, false)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            context.startActivity(intent)
            "Opening Clock to start a ${formatDuration(durationSeconds)} timer."
        } catch (e: Exception) {
            Log.e(TAG, "Failed to set timer", e)
            "No compatible Clock app found for timers."
        }
    }

    fun toggleFlashlight(context: Context, enable: Boolean? = null): String {
        if (!context.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_FLASH)) {
            return "This device does not support a camera flashlight."
        }
        return try {
            val cameraManager = context.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val cameraId = cameraManager.cameraIdList.firstOrNull { id ->
                val chars = cameraManager.getCameraCharacteristics(id)
                val hasFlash = chars.get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
                val lensFacing = chars.get(CameraCharacteristics.LENS_FACING)
                hasFlash && lensFacing == CameraCharacteristics.LENS_FACING_BACK
            } ?: cameraManager.cameraIdList.firstOrNull { id ->
                cameraManager.getCameraCharacteristics(id).get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            }

            if (cameraId == null) {
                return "No flashlight hardware found on this device."
            }

            val nextState = enable ?: !isTorchOn
            cameraManager.setTorchMode(cameraId, nextState)
            isTorchOn = nextState
            if (nextState) "Flashlight turned on." else "Flashlight turned off."
        } catch (e: CameraAccessException) {
            Log.e(TAG, "CameraAccessException toggling flashlight", e)
            "Flashlight is currently unavailable because the camera is in use."
        } catch (e: SecurityException) {
            Log.e(TAG, "SecurityException toggling flashlight", e)
            "Flashlight permission was restricted by the system."
        } catch (e: Exception) {
            Log.e(TAG, "Failed to toggle flashlight", e)
            "Could not control the flashlight on this device."
        }
    }

    fun currentTorchState(): Boolean = isTorchOn

    fun getBatteryStatus(context: Context): String {
        return try {
            val batteryManager = context.getSystemService(Context.BATTERY_SERVICE) as BatteryManager
            val level = batteryManager.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)
            val intent = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val status = intent?.getIntExtra(BatteryManager.EXTRA_STATUS, -1) ?: -1
            val isCharging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
                status == BatteryManager.BATTERY_STATUS_FULL
            val chargingText = if (isCharging) "and charging" else "and on battery power"
            "Your battery is at $level% $chargingText."
        } catch (e: Exception) {
            Log.e(TAG, "Failed to read battery", e)
            "Unable to read battery status."
        }
    }

    fun controlMedia(context: Context, action: MediaAction): String {
        return try {
            val audioManager = context.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            val keyCode = when (action) {
                MediaAction.PLAY_PAUSE -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
                MediaAction.NEXT -> KeyEvent.KEYCODE_MEDIA_NEXT
                MediaAction.PREVIOUS -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            }
            audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, keyCode))
            audioManager.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, keyCode))
            when (action) {
                MediaAction.PLAY_PAUSE -> "Toggled media playback."
                MediaAction.NEXT -> "Skipped to the next track."
                MediaAction.PREVIOUS -> "Returned to the previous track."
            }
        } catch (e: Exception) {
            Log.e(TAG, "Media control failed", e)
            "Could not send media control command."
        }
    }

    private fun formatDuration(totalSeconds: Int): String {
        val hours = totalSeconds / 3600
        val minutes = (totalSeconds % 3600) / 60
        val seconds = totalSeconds % 60
        return buildList {
            if (hours > 0) add("$hours ${if (hours == 1) "hour" else "hours"}")
            if (minutes > 0) add("$minutes ${if (minutes == 1) "minute" else "minutes"}")
            if (seconds > 0) add("$seconds ${if (seconds == 1) "second" else "seconds"}")
        }.joinToString(" ")
    }
}
