package com.manik.kanmani

import java.util.Locale
import kotlin.math.abs

enum class SettingsTarget {
    GENERAL,
    WIFI,
    BLUETOOTH,
    DISPLAY,
    SOUND,
    BATTERY
}

enum class MediaAction {
    PLAY_PAUSE,
    NEXT,
    PREVIOUS
}

sealed class ParsedIntent {
    data class OpenSettings(val target: SettingsTarget) : ParsedIntent()
    data class OpenApp(val appName: String) : ParsedIntent()
    data class SearchWeb(val query: String) : ParsedIntent()
    data class OpenWeb(val url: String) : ParsedIntent()
    data class CallPhone(val target: String) : ParsedIntent()
    data class SendSms(val target: String, val message: String?) : ParsedIntent()
    data class SetAlarm(val hour: Int?, val minute: Int?, val label: String?) : ParsedIntent()
    data class SetTimer(val durationSeconds: Int, val label: String?) : ParsedIntent()
    data class AddReminder(val title: String, val timeNote: String?) : ParsedIntent()
    data class ToggleFlashlight(val enable: Boolean?) : ParsedIntent()
    data class MediaControl(val action: MediaAction) : ParsedIntent()
    data object CheckBattery : ParsedIntent()
    data object GetTime : ParsedIntent()
    data object GetDate : ParsedIntent()
    data object Help : ParsedIntent()
    data class Calculate(val expression: String, val formattedResult: String) : ParsedIntent()
    data object None : ParsedIntent()
}

object IntentParser {

    private val CALL_REGEX = Regex("^(?:please\\s+)?(?:call|dial|ring)\\s+(.+)$", RegexOption.IGNORE_CASE)
    private val SMS_REGEX = Regex("^(?:please\\s+)?(?:send\\s+(?:an?\\s+)?(?:sms|text|message)|text|message)\\s+(?:to\\s+)?(.+)$", RegexOption.IGNORE_CASE)
    private val OPEN_APP_REGEX = Regex("^(?:please\\s+)?(?:open|launch|start)\\s+(?:the\\s+)?(?:app\\s+)?(.+)$", RegexOption.IGNORE_CASE)
    private val SEARCH_REGEX = Regex("^(?:please\\s+)?(?:search\\s+(?:the\\s+web\\s+)?(?:for\\s+)?|google\\s+)(.+)$", RegexOption.IGNORE_CASE)
    private val OPEN_WEB_REGEX = Regex("^(?:please\\s+)?(?:open\\s+website|open\\s+web|browse)\\s*(.*)$", RegexOption.IGNORE_CASE)
    private val REMINDER_REGEX = Regex("^(?:please\\s+)?(?:remind\\s+me\\s+to|add\\s+(?:a\\s+)?reminder(?:\\s+to)?|set\\s+(?:a\\s+)?reminder(?:\\s+to)?|create\\s+(?:a\\s+)?reminder(?:\\s+to)?)\\s+(.+)$", RegexOption.IGNORE_CASE)
    private val TIME_12H_REGEX = Regex("\\b(1[0-2]|0?[1-9])(?::([0-5][0-9]))?\\s*(am|pm|a\\.m\\.|p\\.m\\.)\\b")
    private val TIME_24H_REGEX = Regex("\\b([01]?[0-9]|2[0-3]):([0-5][0-9])\\b")
    private val TIMER_UNIT_REGEX = Regex("(\\d+)\\s*(hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)\\b")
    private val DOMAIN_REGEX = Regex("^[a-z0-9-]+(\\.[a-z0-9-]+)+(/.*)?$")

    fun parse(rawInput: String): ParsedIntent {
        val trimmed = rawInput.trim().trimEnd('.', '?', '!', ',')
        if (trimmed.isEmpty()) return ParsedIntent.None
        val lower = trimmed.lowercase(Locale.getDefault())

        // 0. Offline Help
        if (lower == "help" || lower == "commands" || lower.contains("what can you do")) {
            return ParsedIntent.Help
        }

        // 1. Specific Settings
        if (lower.contains("wifi settings") || lower.contains("wi-fi settings") ||
            lower == "open wifi" || lower == "open wi-fi"
        ) {
            return ParsedIntent.OpenSettings(SettingsTarget.WIFI)
        }
        if (lower.contains("bluetooth settings") || lower == "open bluetooth") {
            return ParsedIntent.OpenSettings(SettingsTarget.BLUETOOTH)
        }
        if (lower.contains("display settings") || lower.contains("brightness settings")) {
            return ParsedIntent.OpenSettings(SettingsTarget.DISPLAY)
        }
        if (lower.contains("sound settings") || lower.contains("volume settings")) {
            return ParsedIntent.OpenSettings(SettingsTarget.SOUND)
        }
        if (lower.contains("battery settings")) {
            return ParsedIntent.OpenSettings(SettingsTarget.BATTERY)
        }
        if (lower == "settings" || lower.contains("open settings") ||
            lower.contains("device settings") || lower.contains("phone settings")
        ) {
            return ParsedIntent.OpenSettings(SettingsTarget.GENERAL)
        }

        // 2. Flashlight / Torch
        if (lower.contains("flashlight") || lower.contains("torch")) {
            val enable = when {
                lower.contains("turn on") || lower.contains("switch on") ||
                    lower.endsWith(" on") || Regex("\\b(?:flashlight|torch)\\s+on\\b").containsMatchIn(lower) -> true
                lower.contains("turn off") || lower.contains("switch off") ||
                    lower.endsWith(" off") || Regex("\\b(?:flashlight|torch)\\s+off\\b").containsMatchIn(lower) -> false
                else -> null
            }
            return ParsedIntent.ToggleFlashlight(enable)
        }

        // 3. Battery status
        if (lower.contains("battery level") || lower.contains("battery percentage") ||
            lower.contains("check battery") || lower.contains("how much battery") ||
            lower == "battery"
        ) {
            return ParsedIntent.CheckBattery
        }

        // 4. Time & Date
        if (lower == "time" || lower.contains("what time is it") || lower.contains("what's the time") ||
            lower.contains("current time") || lower.contains("tell me the time")
        ) {
            return ParsedIntent.GetTime
        }
        if (lower == "date" || lower.contains("today's date") || lower.contains("what is the date") ||
            lower.contains("what's the date") || lower.contains("what day is today") || lower.contains("what day is it")
        ) {
            return ParsedIntent.GetDate
        }

        // 5. Media playback control
        if (lower in listOf("pause music", "play music", "pause", "resume music", "play pause", "stop music")) {
            return ParsedIntent.MediaControl(MediaAction.PLAY_PAUSE)
        }
        if (lower in listOf("next song", "next track", "skip song", "skip track")) {
            return ParsedIntent.MediaControl(MediaAction.NEXT)
        }
        if (lower in listOf("previous song", "previous track", "last song")) {
            return ParsedIntent.MediaControl(MediaAction.PREVIOUS)
        }

        // 6. Reminders
        REMINDER_REGEX.matchEntire(trimmed)?.let { match ->
            val rawReminder = match.groupValues[1].trim()
            if (rawReminder.isNotBlank()) {
                val atSplit = Regex("\\s+(?:at|on|in)\\s+(.+)$", RegexOption.IGNORE_CASE).find(rawReminder)
                return if (atSplit != null) {
                    val title = rawReminder.substring(0, atSplit.range.first).trim()
                    val timeNote = atSplit.groupValues[1].trim()
                    ParsedIntent.AddReminder(title.ifBlank { rawReminder }, timeNote)
                } else {
                    ParsedIntent.AddReminder(rawReminder, null)
                }
            }
        }

        // 7. Timer
        if (lower.contains("timer") || lower.startsWith("countdown")) {
            val seconds = parseTimerSeconds(lower)
            if (seconds > 0) {
                return ParsedIntent.SetTimer(seconds, "Jarvis Timer")
            }
        }

        // 8. Alarm
        if (lower.contains("set alarm") || lower.contains("set an alarm") || lower.startsWith("alarm ") ||
            lower == "alarm" || lower.startsWith("wake me up")
        ) {
            val (hour, minute) = parseAlarmTime(lower)
            return ParsedIntent.SetAlarm(hour, minute, "Jarvis Alarm")
        }

        // 9. Open website / Search web
        OPEN_WEB_REGEX.matchEntire(trimmed)?.let { match ->
            val rest = match.groupValues[1].trim()
            val url = if (rest.isBlank()) "https://www.google.com" else rest
            return ParsedIntent.OpenWeb(url)
        }

        SEARCH_REGEX.matchEntire(trimmed)?.let { match ->
            val query = match.groupValues[1].trim()
            if (query.isNotBlank()) {
                return ParsedIntent.SearchWeb(query)
            }
        }

        // 10. Call / SMS (command-anchored to avoid false positives)
        CALL_REGEX.matchEntire(trimmed)?.let { match ->
            val target = match.groupValues[1].trim()
            if (target.isNotBlank()) {
                return ParsedIntent.CallPhone(target)
            }
        }

        SMS_REGEX.matchEntire(trimmed)?.let { match ->
            val rest = match.groupValues[1].trim()
            if (rest.isNotBlank()) {
                val sayingSplit = Regex("\\s+(?:saying|message|text|:)\\s+(.+)$", RegexOption.IGNORE_CASE).find(rest)
                return if (sayingSplit != null) {
                    val target = rest.substring(0, sayingSplit.range.first).trim()
                    val msg = sayingSplit.groupValues[1].trim()
                    ParsedIntent.SendSms(target, msg)
                } else {
                    ParsedIntent.SendSms(rest, null)
                }
            }
        }

        // 11. Open App or domain
        OPEN_APP_REGEX.matchEntire(trimmed)?.let { match ->
            val target = match.groupValues[1].trim()
            if (target.isNotBlank()) {
                val targetLower = target.lowercase(Locale.getDefault())
                if (targetLower.startsWith("http://") || targetLower.startsWith("https://") || DOMAIN_REGEX.matches(targetLower)) {
                    return ParsedIntent.OpenWeb(target)
                }
                return ParsedIntent.OpenApp(target)
            }
        }

        // 12. Quick Math calculation
        val mathPrefixRemoved = lower
            .removePrefix("calculate ")
            .removePrefix("compute ")
            .removePrefix("evaluate ")
            .removePrefix("how much is ")
            .removePrefix("what is ")
            .removePrefix("what's ")
            .trim()
        if (mathPrefixRemoved.any { it in listOf('+', '-', '*', '/', 'x', '×', '÷') }) {
            val evaluated = evaluateMathExpression(mathPrefixRemoved)
            if (evaluated != null) {
                return ParsedIntent.Calculate(mathPrefixRemoved, evaluated)
            }
        }

        return ParsedIntent.None
    }

    internal fun parseAlarmTime(lower: String): Pair<Int?, Int?> {
        TIME_12H_REGEX.find(lower)?.let { match ->
            var hour = match.groupValues[1].toIntOrNull() ?: return null to null
            val minute = match.groupValues[2].toIntOrNull() ?: 0
            val amPm = match.groupValues[3]
            val isPm = amPm.startsWith("p")
            if (isPm && hour < 12) hour += 12
            if (!isPm && hour == 12) hour = 0
            return hour to minute
        }

        TIME_24H_REGEX.find(lower)?.let { match ->
            val hour = match.groupValues[1].toIntOrNull() ?: return null to null
            val minute = match.groupValues[2].toIntOrNull() ?: 0
            return hour to minute
        }

        return null to null
    }

    internal fun parseTimerSeconds(lower: String): Int {
        var totalSeconds = 0
        for (match in TIMER_UNIT_REGEX.findAll(lower)) {
            val value = match.groupValues[1].toIntOrNull() ?: continue
            val unit = match.groupValues[2]
            totalSeconds += when {
                unit.startsWith("h") -> value * 3600
                unit.startsWith("m") -> value * 60
                else -> value
            }
        }
        return totalSeconds
    }

    internal fun evaluateMathExpression(raw: String): String? {
        val cleaned = raw.lowercase(Locale.getDefault())
            .replace("plus", "+")
            .replace("minus", "-")
            .replace("times", "*")
            .replace("multiplied by", "*")
            .replace("divided by", "/")
            .replace("×", "*")
            .replace("÷", "/")
            .replace(Regex("(?<=\\d)\\s*x\\s*(?=\\d)"), "*")
            .replace("?", "")
            .trim()

        if (!cleaned.matches(Regex("[0-9.+\\-*/()%\\s]+"))) return null
        if (!cleaned.any { it in listOf('+', '-', '*', '/', '%') }) return null

        return runCatching {
            val result = MathParser(cleaned).parse()
            if (!result.isFinite()) return@runCatching null
            if (abs(result - result.toLong()) < 1e-9) {
                result.toLong().toString()
            } else {
                String.format(Locale.US, "%.4f", result).trimEnd('0').trimEnd('.')
            }
        }.getOrNull()
    }

    private class MathParser(private val expr: String) {
        private var pos = -1
        private var ch = 0

        private fun nextChar() {
            ch = if (++pos < expr.length) expr[pos].code else -1
        }

        private fun eat(charToEat: Int): Boolean {
            while (ch == ' '.code) nextChar()
            if (ch == charToEat) {
                nextChar()
                return true
            }
            return false
        }

        fun parse(): Double {
            nextChar()
            val x = parseExpression()
            if (pos < expr.length) throw IllegalArgumentException("Unexpected char")
            return x
        }

        private fun parseExpression(): Double {
            var x = parseTerm()
            while (true) {
                when {
                    eat('+'.code) -> x += parseTerm()
                    eat('-'.code) -> x -= parseTerm()
                    else -> return x
                }
            }
        }

        private fun parseTerm(): Double {
            var x = parseFactor()
            while (true) {
                when {
                    eat('*'.code) -> x *= parseFactor()
                    eat('/'.code) -> x /= parseFactor()
                    eat('%'.code) -> x %= parseFactor()
                    else -> return x
                }
            }
        }

        private fun parseFactor(): Double {
            if (eat('+'.code)) return parseFactor()
            if (eat('-'.code)) return -parseFactor()

            val x: Double
            val startPos = pos
            if (eat('('.code)) {
                x = parseExpression()
                require(eat(')'.code)) { "Missing ')'" }
            } else if ((ch in '0'.code..'9'.code) || ch == '.'.code) {
                while ((ch in '0'.code..'9'.code) || ch == '.'.code) nextChar()
                x = expr.substring(startPos, pos).toDouble()
            } else {
                throw IllegalArgumentException("Unexpected character")
            }
            return x
        }
    }
}
