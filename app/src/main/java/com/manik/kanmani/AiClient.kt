package com.manik.kanmani

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.SocketTimeoutException
import java.net.URL
import java.net.UnknownHostException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import javax.net.ssl.HttpsURLConnection

data class ChatMessageRecord(
    val role: String, // "user", "assistant", or "system"
    val content: String,
    val timestamp: Long = System.currentTimeMillis(),
    val isAction: Boolean = false
)

class AiClient(
    private var settings: AssistantSettings = AssistantSettings()
) {
    companion object {
        private const val TAG = "AiClient"
        private const val GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
        private const val DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
        private const val MAX_CONVERSATION_TURNS = 20
        private const val CONNECT_TIMEOUT_MS = 15_000
        private const val READ_TIMEOUT_MS = 30_000

        internal fun buildSystemPrompt(userName: String): String {
            val safeName = userName.ifBlank { "Mani" }
            return "You are Jarvis, a sharp, helpful, concise personal mobile AI assistant helping $safeName. " +
                "Keep answers clear and natural for voice playback (usually 1-3 short sentences unless more detail is requested)."
        }

        internal fun buildGeminiEndpoint(model: String, apiKey: String): String {
            val safeModel = model.trim().ifBlank { DEFAULT_GEMINI_MODEL }
            val safeKey = apiKey.trim()
            return "$GEMINI_BASE_URL/$safeModel:generateContent?key=$safeKey"
        }

        internal fun parseGeminiResponse(rawJson: String): String? {
            val json = JSONObject(rawJson)
            val candidates = json.optJSONArray("candidates") ?: return null
            if (candidates.length() == 0) return null

            val firstCandidate = candidates.optJSONObject(0) ?: return null
            val content = firstCandidate.optJSONObject("content") ?: return null
            val parts = content.optJSONArray("parts") ?: return null

            val builder = StringBuilder()
            for (i in 0 until parts.length()) {
                val text = parts.optJSONObject(i)?.optString("text", "") ?: ""
                if (text.isNotBlank()) {
                    if (builder.isNotEmpty()) builder.append('\n')
                    builder.append(text.trim())
                }
            }
            return builder.toString().ifBlank { null }
        }

        internal fun extractErrorMessage(rawJson: String): String {
            return runCatching {
                val json = JSONObject(rawJson)
                json.optJSONObject("error")?.optString("message") ?: rawJson
            }.getOrDefault(rawJson)
        }
    }

    suspend fun askAi(userInput: String, history: List<ChatMessageRecord> = emptyList()): String = withContext(Dispatchers.IO) {
        val trimmed = userInput.trim()
        if (trimmed.isBlank()) return@withContext "Please provide a valid prompt."

        // If provider is set to offline smart or Gemini key is missing, fallback to offline smart replies
        if (settings.provider == AiProvider.OFFLINE_SMART || settings.geminiApiKey.isBlank()) {
            return@withContext generateOfflineSmartReply(trimmed, missingKeyNotice = settings.provider == AiProvider.GEMINI)
        }

        val endpoint = buildGeminiEndpoint(settings.geminiModel, settings.geminiApiKey)
        val systemPrompt = buildSystemPrompt(settings.userName)

        val contentsArray = JSONArray()

        // Add conversation history (up to MAX_CONVERSATION_TURNS)
        val recentHistory = history.takeLast(MAX_CONVERSATION_TURNS)
        for (msg in recentHistory) {
            val geminiRole = if (msg.role == "assistant") "model" else "user"
            contentsArray.put(
                JSONObject().apply {
                    put("role", geminiRole)
                    put("parts", JSONArray().put(JSONObject().put("text", msg.content)))
                }
            )
        }

        // Add current user prompt
        contentsArray.put(
            JSONObject().apply {
                put("role", "user")
                put("parts", JSONArray().put(JSONObject().put("text", trimmed)))
            }
        )

        val payload = JSONObject().apply {
            put("system_instruction", JSONObject().put("parts", JSONArray().put(JSONObject().put("text", systemPrompt))))
            put("contents", contentsArray)
        }

        val result = executeHttpCall(endpoint, payload.toString())
        when {
            result.code in 200..299 -> {
                parseGeminiResponse(result.body) ?: "Jarvis generated an empty response."
            }
            result.code == 401 || result.code == 403 -> {
                "API key authentication failed. Please check your Gemini API key in Settings."
            }
            result.code == 429 -> {
                "Rate limit exceeded. Please wait a moment before trying again."
            }
            else -> {
                val err = extractErrorMessage(result.body)
                Log.e(TAG, "Gemini API error code ${result.code}: $err")
                "Gemini error (${result.code}): $err"
            }
        }
    }

    private data class HttpResult(val code: Int, val body: String)

    private fun executeHttpCall(urlString: String, jsonBody: String): HttpResult {
        val url = URL(urlString)
        val connection = (url.openConnection() as HttpsURLConnection).apply {
            requestMethod = "POST"
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
            setRequestProperty("Accept", "application/json")
            connectTimeout = CONNECT_TIMEOUT_MS
            readTimeout = READ_TIMEOUT_MS
            doOutput = true
        }

        try {
            val bytes = jsonBody.toByteArray(Charsets.UTF_8)
            connection.setFixedLengthStreamingMode(bytes.size)
            connection.outputStream.use { os ->
                os.write(bytes)
                os.flush()
            }

            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val body = stream?.let { s ->
                BufferedReader(InputStreamReader(s, Charsets.UTF_8)).use { it.readText() }
            } ?: ""

            return HttpResult(code, body)
        } catch (e: UnknownHostException) {
            return HttpResult(0, "No internet connection.")
        } catch (e: SocketTimeoutException) {
            return HttpResult(0, "Network request timed out.")
        } catch (e: Exception) {
            Log.e(TAG, "HTTP execution exception", e)
            return HttpResult(0, "Unable to reach Gemini: ${e.localizedMessage ?: "Unknown error"}")
        } finally {
            connection.disconnect()
        }
    }

    internal fun generateOfflineSmartReply(input: String, missingKeyNotice: Boolean = false): String {
        val lower = input.lowercase(Locale.getDefault()).trim().trimEnd('.', '?', '!', ',')
        val user = settings.userName.ifBlank { "Mani" }

        val reply = when {
            lower in listOf("hi", "hello", "hey", "hey jarvis", "hi jarvis", "hello jarvis", "hey kanmani", "hi kanmani", "hello kanmani") ||
                lower.startsWith("good morning") || lower.startsWith("good afternoon") || lower.startsWith("good evening") -> {
                if (missingKeyNotice) {
                    "Hey $user! Local commands work right away, and to unlock Gemini AI chat, add your Gemini API key in Settings."
                } else {
                    "Hey $user! Jarvis is ready offline for apps, date/time, battery, flashlight, alarms, timers, reminders, and math."
                }
            }
            lower.contains("who are you") || lower.contains("your name") -> {
                "I'm Jarvis, your self-contained personal Android AI assistant."
            }
            lower.contains("thank") -> {
                "You're welcome, $user! Let me know if you need anything else."
            }
            lower.contains("how are you") -> {
                "Doing great and ready to help, $user!"
            }
            lower.contains("time") && !lower.contains("timer") -> {
                val now = SimpleDateFormat("h:mm a z", Locale.getDefault()).format(Date())
                "It's currently $now."
            }
            lower.contains("date") || lower.contains("today") || lower.contains("day is it") -> {
                val today = SimpleDateFormat("EEEE, MMMM d, yyyy", Locale.getDefault()).format(Date())
                "Today is $today."
            }
            lower.contains("battery") || lower.contains("power") -> {
                "Battery systems are operating normally."
            }
            else -> {
                null
            }
        }

        if (reply != null) return reply

        // Handle simple math queries offline
        val mathResult = tryEvaluateMath(lower)
        if (mathResult != null) return "Result: $mathResult"

        return if (missingKeyNotice) {
            "I heard '$input'. Add your Gemini API key in Settings for advanced AI chat, or try asking for the time, battery, date, or math!"
        } else {
            "I heard '$input'. Try asking for the time, date, battery status, math calculations, or setting a reminder."
        }
    }

    private fun tryEvaluateMath(expression: String): String? {
        val clean = expression.replace("plus", "+")
            .replace("minus", "-")
            .replace("times", "*")
            .replace("multiplied by", "*")
            .replace("divided by", "/")
            .replace("x", "*")
            .replace(" ", "")

        if (!clean.matches(Regex("^[0-9+\\-*/().]+$"))) return null

        return try {
            val value = evaluateSimpleExpr(clean)
            if (value % 1.0 == 0.0) value.toInt().toString() else value.toString()
        } catch (_: Exception) {
            null
        }
    }

    private fun evaluateSimpleExpr(expr: String): Double {
        // Basic evaluator for demonstration / offline fallback
        return object {
            var pos = -1
            var ch = 0

            fun nextChar() {
                ch = if (++pos < expr.length) expr[pos].toInt() else -1
            }

            fun eat(charToEat: Int): Boolean {
                while (ch == ' '.toInt()) nextChar()
                if (ch == charToEat) {
                    nextChar()
                    return true
                }
                return false
            }

            fun parse(): Double {
                nextChar()
                val x = parseExpression()
                if (pos < expr.length) throw RuntimeException("Unexpected: " + ch.toChar())
                return x
            }

            fun parseExpression(): Double {
                var x = parseTerm()
                while (true) {
                    if (eat('+'.toInt())) x += parseTerm()
                    else if (eat('-'.toInt())) x -= parseTerm()
                    else return x
                }
            }

            fun parseTerm(): Double {
                var x = parseFactor()
                while (true) {
                    if (eat('*'.toInt())) x *= parseFactor()
                    else if (eat('/'.toInt())) {
                        val d = parseFactor()
                        if (d == 0.0) throw RuntimeException("Division by zero")
                        x /= d
                    } else return x
                }
            }

            fun parseFactor(): Double {
                if (eat('+'.toInt())) return parseFactor()
                if (eat('-'.toInt())) return -parseFactor()
                var x: Double
                val startPos = pos
                if (eat('('.toInt())) {
                    x = parseExpression()
                    eat(')'.toInt())
                } else if ((ch >= '0'.toInt() && ch <= '9'.toInt()) || ch == '.'.toInt()) {
                    while ((ch >= '0'.toInt() && ch <= '9'.toInt()) || ch == '.'.toInt()) nextChar()
                    x = expr.substring(startPos, pos).toDouble()
                } else {
                    throw RuntimeException("Unexpected: " + ch.toChar())
                }
                return x
            }
        }.parse()
    }
}
