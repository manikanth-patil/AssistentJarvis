package com.manik.kanmani

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.util.Log
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import com.manik.kanmani.ui.components.BootSequenceOverlay
import com.manik.kanmani.ui.screens.HudHomeScreen
import com.manik.kanmani.ui.screens.OpenAppsBottomSheet
import com.manik.kanmani.ui.screens.PhoneControlBottomSheet
import com.manik.kanmani.ui.screens.QuickSheetType
import com.manik.kanmani.ui.screens.RemindersBottomSheet
import com.manik.kanmani.ui.screens.SearchWebBottomSheet
import com.manik.kanmani.ui.screens.SettingsBottomSheet
import com.manik.kanmani.ui.screens.TrainingRecorderScreen
import com.manik.kanmani.ui.screens.TtsVoiceOption
import com.manik.kanmani.ui.screens.VoiceEnrollmentBottomSheet
import com.manik.kanmani.ui.theme.JarvisTheme
import com.manik.kanmani.ui.theme.LocalJarvisColors
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.Locale

class MainActivity : FragmentActivity(), TextToSpeech.OnInitListener {

    private var textToSpeech: TextToSpeech? = null
    private var ttsInitialized = false
    private lateinit var prefs: AssistantPreferences

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        prefs = AssistantPreferences(this)
        textToSpeech = TextToSpeech(this, this)
        enableEdgeToEdge()

        setContent {
            val settings = prefs.loadSettings()
            JarvisTheme {
                KanmaniMainScreen(
                    prefs = prefs,
                    textToSpeech = textToSpeech,
                    ttsInitialized = ttsInitialized
                )
            }
        }
    }

    override fun onInit(status: Int) {
        if (status == TextToSpeech.SUCCESS) {
            val res = textToSpeech?.setLanguage(Locale.ENGLISH)
            if (res != TextToSpeech.LANG_MISSING_DATA && res != TextToSpeech.LANG_NOT_SUPPORTED) {
                ttsInitialized = true
            }
        }
    }

    override fun onDestroy() {
        textToSpeech?.stop()
        textToSpeech?.shutdown()
        val serviceIntent = Intent(this, JarvisVoiceService::class.java).apply {
            action = JarvisVoiceService.ACTION_STOP_SERVICE
        }
        startService(serviceIntent)
        super.onDestroy()
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun KanmaniMainScreen(
    prefs: AssistantPreferences,
    textToSpeech: TextToSpeech?,
    ttsInitialized: Boolean
) {
    val context = LocalContext.current
    val haptics = LocalHapticFeedback.current
    val hudColors = LocalJarvisColors.current
    val configuration = LocalConfiguration.current
    val reducedMotion = MotionPolicy.isReducedMotion(configuration.fontScale)

    var settings by remember { mutableStateOf(prefs.loadSettings()) }
    var reminders by remember { mutableStateOf(prefs.loadReminders()) }
    var chatMessages = remember {
        mutableStateListOf(
            ChatMessageRecord(
                role = "assistant",
                content = "Kanmani online. Voice systems ready, ${settings.userName}.",
                isAction = true
            )
        )
    }

    val orbStateHolder = remember { JarvisOrbStateHolder() }
    val orbState by orbStateHolder.orbState.collectAsState()

    var showBootSequence by remember { mutableStateOf(true) }
    var wakeWordModelLoaded by remember { mutableStateOf(true) }
    var usingLegacyWakeModel by remember { mutableStateOf(false) }
    var isAssistantActive by remember { mutableStateOf(true) }
    var hasAudioPermission by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        )
    }

    var messageText by remember { mutableStateOf("") }
    var showTrainingRecorder by remember { mutableStateOf(false) }
    var activeSheet by remember { mutableStateOf<ActiveSheet?>(null) }
    var activeQuickSheet by remember { mutableStateOf<QuickSheetType?>(null) }

    var hasEnrolledVoiceprint by remember { mutableStateOf(VoiceprintStore(context).hasVoiceprint()) }
    var enrolledPhraseCount by remember { mutableStateOf(VoiceprintStore(context).loadVoiceprint()?.let { 3 } ?: 0) }
    var speakerModelDescription by remember { mutableStateOf("Acoustic voiceprint active.") }

    var isVoiceLockedOut by remember { mutableStateOf(false) }
    var pendingVerifiedVoiceInput by remember { mutableStateOf(false) }

    val aiClient = remember(settings.provider, settings.geminiApiKey, settings.geminiModel) {
        AiClient(settings = settings)
    }
    val speakerExtractor = remember { AcousticVoiceprintExtractor() }
    val voiceprintStore = remember { VoiceprintStore(context) }
    val failedAttemptTracker = remember { FailedAttemptTracker(settings.maxFailedVoiceAttempts) }

    val coroutineScope = rememberCoroutineScope()

    val syncVoiceService = { start: Boolean ->
        if (start && isAssistantActive && hasAudioPermission && wakeWordModelLoaded) {
            val serviceIntent = Intent(context, JarvisVoiceService::class.java).apply {
                putExtra(JarvisVoiceService.EXTRA_THRESHOLD, settings.wakeWordThreshold)
            }
            ContextCompat.startForegroundService(context, serviceIntent)
        } else {
            val serviceIntent = Intent(context, JarvisVoiceService::class.java).apply {
                action = JarvisVoiceService.ACTION_STOP_SERVICE
            }
            context.startService(serviceIntent)
        }
    }

    val speakMessage = remember(textToSpeech, ttsInitialized, settings.ttsEnabled) {
        { text: String, voiceName: String, pitch: Float, speechRate: Float, onFinished: () -> Unit ->
            if (!settings.ttsEnabled || text.isBlank() || textToSpeech == null || !ttsInitialized) {
                onFinished()
                return@remember
            }
            try {
                if (voiceName.isNotBlank()) {
                    val voiceObj = textToSpeech.voices?.find { it.name == voiceName }
                    if (voiceObj != null) textToSpeech.voice = voiceObj
                }
                textToSpeech.setPitch(pitch)
                textToSpeech.setSpeechRate(speechRate)
                textToSpeech.speak(text, TextToSpeech.QUEUE_FLUSH, null, "KanmaniUtteranceId")
                coroutineScope.launch {
                    delay(300L)
                    while (textToSpeech.isSpeaking) {
                        delay(120L)
                    }
                    withContext(Dispatchers.Main) {
                        onFinished()
                    }
                }
            } catch (_: Exception) {
                onFinished()
            }
        }
    }

    val appendAssistantMessage: (String, Boolean, Boolean, (() -> Unit)?) -> Unit = { text, isAction, speak, onFinish ->
        chatMessages.add(ChatMessageRecord("assistant", text, isAction = isAction))
        val resumeAfter = {
            onFinish?.invoke()
            orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
            if (isAssistantActive) syncVoiceService(true)
        }
        if (speak && settings.ttsEnabled) {
            orbStateHolder.dispatch(OrbEvent.TtsStarted)
            speakMessage(text, settings.ttsVoiceName, settings.ttsPitch, settings.ttsSpeechRate, resumeAfter)
        } else {
            resumeAfter()
        }
    }

    val requestUnlockWithBiometrics: (String, String, () -> Unit, (String) -> Unit) -> Unit = { title, subtitle, onUnlocked, onDenied ->
        BiometricHelper.authenticate(
            context = context,
            title = title,
            subtitle = subtitle,
            legacyCredentialLauncher = null,
            onSuccess = { onUnlocked() },
            onFailure = { reason -> onDenied(reason) }
        )
    }

    suspend fun processUserQuery(query: String, resumeServiceAfter: Boolean, fromVerifiedVoice: Boolean) {
        val trimmed = query.trim()
        if (trimmed.isBlank()) {
            orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
            if (resumeServiceAfter && isAssistantActive) syncVoiceService(true)
            return
        }

        chatMessages.add(ChatMessageRecord("user", trimmed))
        orbStateHolder.dispatch(OrbEvent.QueryStarted)

        val onResponseSpoken = {
            if (resumeServiceAfter && isAssistantActive) {
                syncVoiceService(true)
            }
        }

        val parsedIntent = IntentParser.parse(trimmed)
        if (parsedIntent != ParsedIntent.None) {
            val requiresAuth = CommandGate.shouldRequireVoiceAuth(
                voiceAuthEnabled = settings.voiceAuthEnabled,
                isVoiceLockFeatureEnabled = VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED,
                hasEnrolledVoiceprint = hasEnrolledVoiceprint,
                fromVerifiedVoice = fromVerifiedVoice,
                isSensitive = isSensitiveIntent(parsedIntent)
            )

            if (requiresAuth) {
                requestUnlockWithBiometrics(
                    "Confirm Sensitive Action",
                    "Verify fingerprint or PIN to allow Kanmani to run this command",
                    {
                        val localResult = PhoneActionHandler.executeParsedIntent(
                            context = context,
                            intent = parsedIntent,
                            onAddReminder = { title, timeNote ->
                                val item = ReminderItem(title = title, timeNote = timeNote ?: "")
                                reminders = reminders + item
                                prefs.saveReminders(reminders)
                            }
                        ) ?: "Action completed."
                        appendAssistantMessage(localResult, true, true, onResponseSpoken)
                    },
                    { reason ->
                        appendAssistantMessage("Action blocked: $reason", true, true, onResponseSpoken)
                    }
                )
                return
            }

            val localResult = PhoneActionHandler.executeParsedIntent(
                context = context,
                intent = parsedIntent,
                onAddReminder = { title, timeNote ->
                    val item = ReminderItem(title = title, timeNote = timeNote ?: "")
                    reminders = reminders + item
                    prefs.saveReminders(reminders)
                }
            )
            if (localResult != null) {
                appendAssistantMessage(localResult, true, true, onResponseSpoken)
                return
            }
        }

        val answer = aiClient.askAi(trimmed)
        val looksOffline = answer.contains("No internet connection", ignoreCase = true) ||
            answer.contains("timed out", ignoreCase = true) ||
            answer.contains("Unable to reach Gemini", ignoreCase = true)
        if (looksOffline) {
            orbStateHolder.dispatch(OrbEvent.LinkError("LINK OFFLINE"))
            delay(750L)
        }
        appendAssistantMessage(answer, false, true, onResponseSpoken)
    }

    val speechRecognizerLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val wasVoiceVerified = pendingVerifiedVoiceInput
        pendingVerifiedVoiceInput = false
        if (result.resultCode == Activity.RESULT_OK) {
            val results = result.data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)
            val spokenText = results?.firstOrNull()
            if (!spokenText.isNullOrBlank()) {
                coroutineScope.launch {
                    processUserQuery(spokenText, true, wasVoiceVerified)
                }
            } else {
                orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
                if (isAssistantActive) syncVoiceService(true)
            }
        } else {
            orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
            if (isAssistantActive) syncVoiceService(true)
        }
    }

    fun launchSpeechPrompt(promptText: String, verifiedVoice: Boolean = false) {
        pendingVerifiedVoiceInput = verifiedVoice
        orbStateHolder.dispatch(OrbEvent.MicListening(0.45f))
        val speechIntent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, Locale.getDefault().toString())
            putExtra(RecognizerIntent.EXTRA_PROMPT, promptText)
        }
        try {
            speechRecognizerLauncher.launch(speechIntent)
        } catch (_: Exception) {
            pendingVerifiedVoiceInput = false
            orbStateHolder.dispatch(OrbEvent.LinkError("SPEECH UNAVAILABLE"))
            Toast.makeText(
                context,
                "Speech recognition is unavailable on this device. You can type your request below.",
                Toast.LENGTH_LONG
            ).show()
            if (isAssistantActive) syncVoiceService(true)
        }
    }

    fun verifySpeakerAndLaunchSpeech(promptText: String) {
        if (!VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) {
            launchSpeechPrompt(promptText, verifiedVoice = false)
            return
        }

        val voiceAuthRequired = settings.voiceAuthEnabled && hasEnrolledVoiceprint
        if (!voiceAuthRequired) {
            launchSpeechPrompt(promptText, verifiedVoice = false)
            return
        }

        if (failedAttemptTracker.isLockedOut()) {
            isVoiceLockedOut = true
            orbStateHolder.dispatch(
                OrbEvent.VoiceVerifyResult(
                    matched = false,
                    attempts = failedAttemptTracker.failureCount(),
                    lockedOut = true
                )
            )
            requestUnlockWithBiometrics(
                "Voice Lock Reset Required",
                "Too many unmatched voice attempts. Unlock with fingerprint or PIN.",
                {
                    failedAttemptTracker.recordSuccess()
                    isVoiceLockedOut = false
                    launchSpeechPrompt("Unlocked — speak your command", verifiedVoice = true)
                },
                {
                    orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
                    if (isAssistantActive) syncVoiceService(true)
                }
            )
            return
        }

        orbStateHolder.dispatch(OrbEvent.MicListening(0.25f))
        coroutineScope.launch(Dispatchers.IO) {
            val pcm = capturePcmSample(durationMs = 1800L) { rms ->
                orbStateHolder.dispatch(OrbEvent.MicListening(rms))
            }
            orbStateHolder.dispatch(OrbEvent.VoiceVerifyStarted(0.5f))
            val enrolled = voiceprintStore.loadVoiceprint()
            val candidate = if (pcm != null) speakerExtractor.extractEmbedding(pcm, 16_000) else null
            val similarity = if (enrolled != null && candidate != null) {
                VoiceprintMath.cosineSimilarity(candidate, enrolled)
            } else {
                0f
            }
            val matched = VoiceprintMath.isMatch(similarity, settings.voiceSimilarityThreshold)

            withContext(Dispatchers.Main) {
                if (matched) {
                    failedAttemptTracker.recordSuccess()
                    isVoiceLockedOut = false
                    haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                    orbStateHolder.dispatch(OrbEvent.VoiceVerifyResult(matched = true, similarity = similarity))
                    delay(520L)
                    launchSpeechPrompt("Voice verified — speak your command", verifiedVoice = true)
                } else {
                    haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                    val failures = failedAttemptTracker.recordFailure()
                    Log.w("KanmaniVoiceLock", "Speaker verification mismatch; attempt=$failures")
                    val locked = failedAttemptTracker.isLockedOut()
                    isVoiceLockedOut = locked
                    orbStateHolder.dispatch(
                        OrbEvent.VoiceVerifyResult(
                            matched = false,
                            similarity = similarity,
                            attempts = failures,
                            lockedOut = locked
                        )
                    )
                    if (locked) {
                        requestUnlockWithBiometrics(
                            "Voice Lock Locked Out",
                            "Verify fingerprint or PIN to unlock Kanmani voice commands.",
                            {
                                failedAttemptTracker.recordSuccess()
                                isVoiceLockedOut = false
                                orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
                                if (isAssistantActive) syncVoiceService(true)
                            },
                            {
                                if (isAssistantActive) syncVoiceService(true)
                            }
                        )
                    } else {
                        delay(1100L)
                        orbStateHolder.dispatch(OrbEvent.TtsFinished(isAssistantActive, usingLegacyWakeModel))
                        if (isAssistantActive) syncVoiceService(true)
                    }
                }
            }
        }
    }

    val currentAssistantActive by rememberUpdatedState(isAssistantActive)
    val currentSettings by rememberUpdatedState(settings)
    val currentTtsInitialized by rememberUpdatedState(ttsInitialized)
    val currentOnSpeak by rememberUpdatedState(speakMessage)
    val currentVerifyAndLaunch = if (VoiceLockConfig.VOICE_LOCK_FEATURE_ENABLED) {
        rememberUpdatedState(::verifySpeakerAndLaunchSpeech)
    } else {
        rememberUpdatedState { promptText: String ->
            launchSpeechPrompt(promptText, verifiedVoice = false)
        }
    }

    DisposableEffect(context) {
        val receiver = object : BroadcastReceiver() {
            override fun onReceive(ctx: Context, intent: Intent) {
                when (intent.action) {
                    JarvisVoiceService.ACTION_WAKE_WORD_DETECTED -> {
                        if (!currentAssistantActive) return
                        haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                        orbStateHolder.dispatch(OrbEvent.WakeDetected)

                        val greeting = "Yes ${currentSettings.userName}?"
                        chatMessages.add(ChatMessageRecord("assistant", greeting, isAction = true))

                        val onStartSpeech = {
                            currentVerifyAndLaunch.value("What can I help you with, ${currentSettings.userName}?")
                        }

                        if (currentSettings.ttsEnabled && currentTtsInitialized) {
                            currentOnSpeak(
                                greeting,
                                currentSettings.ttsVoiceName,
                                currentSettings.ttsPitch,
                                currentSettings.ttsSpeechRate
                            ) {
                                onStartSpeech()
                            }
                        } else {
                            onStartSpeech()
                        }
                    }
                    JarvisVoiceService.ACTION_SERVICE_STATUS -> {
                        val listening = intent.getBooleanExtra(JarvisVoiceService.EXTRA_IS_LISTENING, false)
                        val loaded = intent.getBooleanExtra(JarvisVoiceService.EXTRA_MODEL_LOADED, true)
                        val legacy = intent.getBooleanExtra(JarvisVoiceService.EXTRA_USING_LEGACY_MODEL, true)
                        wakeWordModelLoaded = loaded
                        usingLegacyWakeModel = legacy
                        orbStateHolder.dispatch(OrbEvent.ServiceStatus(listening, legacy, loaded))
                    }
                }
            }
        }

        val filter = IntentFilter().apply {
            addAction(JarvisVoiceService.ACTION_WAKE_WORD_DETECTED)
            addAction(JarvisVoiceService.ACTION_SERVICE_STATUS)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            context.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            @Suppress("UnspecifiedRegisterReceiverFlag")
            context.registerReceiver(receiver, filter)
        }

        onDispose {
            try {
                context.unregisterReceiver(receiver)
            } catch (_: Exception) {
            }
        }
    }

    val permissionsLauncher = rememberLauncherForActivityResult(
        contract = ActivityResultContracts.RequestMultiplePermissions()
    ) { results ->
        val audioGranted = results[Manifest.permission.RECORD_AUDIO]
            ?: (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED)
        hasAudioPermission = audioGranted
        if (audioGranted && isAssistantActive) {
            syncVoiceService(true)
        } else if (!audioGranted) {
            orbStateHolder.dispatch(OrbEvent.LinkError("MIC ACCESS DENIED"))
            Toast.makeText(
                context,
                "Microphone permission denied. Voice wake-word is disabled, but text chat and offline buttons still work.",
                Toast.LENGTH_LONG
            ).show()
        }
    }

    LaunchedEffect(Unit) {
        val needed = mutableListOf<String>()
        if (ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            needed.add(Manifest.permission.RECORD_AUDIO)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            needed.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (needed.isNotEmpty()) {
            permissionsLauncher.launch(needed.toTypedArray())
        } else {
            syncVoiceService(true)
        }
    }

    val onToggleAssistant = {
        isAssistantActive = !isAssistantActive
        syncVoiceService(isAssistantActive)
        orbStateHolder.dispatch(
            OrbEvent.AssistantToggled(
                active = isAssistantActive,
                usingLegacyModel = usingLegacyWakeModel
            )
        )
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(hudColors.background)
    ) {
        when {
            showTrainingRecorder -> {
                TrainingRecorderScreen(
                    onBack = {
                        showTrainingRecorder = false
                        refreshVoiceprintStatus(context, voiceprintStore) { enrolled, phrases, desc ->
                            hasEnrolledVoiceprint = enrolled
                            enrolledPhraseCount = phrases
                            speakerModelDescription = desc
                        }
                    }
                )
            }
            activeSheet is ActiveSheet.Settings -> {
                val availableVoices = remember(ttsInitialized, textToSpeech) {
                    if (!ttsInitialized || textToSpeech == null) emptyList()
                    else {
                        textToSpeech.voices
                            ?.filter { it.locale?.language?.equals("en", ignoreCase = true) == true }
                            ?.map { v ->
                                val nameLower = v.name.lowercase(Locale.getDefault())
                                val isMale = nameLower.contains("male") ||
                                    nameLower.contains("david") ||
                                    nameLower.contains("mark") ||
                                    nameLower.contains("guy") ||
                                    nameLower.contains("ryan") ||
                                    nameLower.contains("george") ||
                                    nameLower.contains("brian") ||
                                    nameLower.contains("en-us-x-sfg#male") ||
                                    nameLower.contains("en-gb-x-rjs#male") ||
                                    (!nameLower.contains("female") && !nameLower.contains("zira") && !nameLower.contains("sara") && !nameLower.contains("emma"))
                                TtsVoiceOption(
                                    name = v.name,
                                    label = "${v.name} (${v.locale?.displayName ?: "English"})",
                                    isLikelyMale = isMale
                                )
                            }
                            ?.sortedBy { it.name }
                            ?: emptyList()
                    }
                }

                SettingsBottomSheet(
                    currentSettings = settings,
                    availableVoices = availableVoices,
                    hasEnrolledVoiceprint = hasEnrolledVoiceprint,
                    enrolledPhraseCount = enrolledPhraseCount,
                    speakerModelDescription = speakerModelDescription,
                    reducedMotion = reducedMotion,
                    onDismiss = {
                        activeSheet = null
                        settings = prefs.loadSettings()
                        syncVoiceService(true)
                    },
                    onSave = { newSet ->
                        prefs.saveSettings(newSet)
                        settings = newSet
                        activeSheet = null
                        syncVoiceService(true)
                    },
                    onPreviewVoice = { vName, pitch, rate ->
                        speakMessage("Voice preview active.", vName, pitch, rate) {}
                    },
                    onStartVoiceEnrollment = {
                        activeSheet = ActiveSheet.VoiceEnrollment
                    },
                    onDeleteVoiceprint = {
                        voiceprintStore.deleteVoiceprint()
                        hasEnrolledVoiceprint = false
                        enrolledPhraseCount = 0
                    },
                    onClearChat = {
                        chatMessages.clear()
                        chatMessages.add(ChatMessageRecord("assistant", "Chat history cleared.", isAction = true))
                    }
                )
            }
            activeSheet is ActiveSheet.VoiceEnrollment -> {
                VoiceEnrollmentBottomSheet(
                    extractor = speakerExtractor,
                    voiceprintStore = voiceprintStore,
                    performanceMode = settings.performanceMode,
                    reducedMotion = reducedMotion,
                    onDismiss = { activeSheet = ActiveSheet.Settings },
                    onEnrolled = { count ->
                        hasEnrolledVoiceprint = true
                        enrolledPhraseCount = count
                        activeSheet = ActiveSheet.Settings
                    }
                )
            }
            else -> {
                HudHomeScreen(
                    orbState = orbState,
                    settings = settings,
                    chatMessages = chatMessages,
                    reminders = reminders,
                    hasAudioPermission = hasAudioPermission,
                    isAssistantActive = isAssistantActive,
                    hasEnrolledVoiceprint = hasEnrolledVoiceprint,
                    isVoiceLockedOut = isVoiceLockedOut,
                    wakeWordModelLoaded = wakeWordModelLoaded,
                    usingLegacyWakeModel = usingLegacyWakeModel,
                    messageText = messageText,
                    reducedMotion = reducedMotion,
                    showBootSequence = false,
                    onBootDismissed = { showBootSequence = false },
                    onMessageTextChange = { messageText = it },
                    onSendMessage = {
                        val txt = messageText
                        messageText = ""
                        coroutineScope.launch {
                            processUserQuery(txt, true, true)
                        }
                    },
                    onOrbClick = {
                        syncVoiceService(false)
                        launchSpeechPrompt("Speak now, ${settings.userName}...", verifiedVoice = true)
                    },
                    onToggleAssistant = onToggleAssistant,
                    onOpenTrainer = { showTrainingRecorder = true },
                    onOpenSettings = { activeSheet = ActiveSheet.Settings },
                    onOpenQuickSheet = { sheetType ->
                        activeQuickSheet = sheetType
                    },
                    onRequestAudioPermission = {
                        permissionsLauncher.launch(arrayOf(Manifest.permission.RECORD_AUDIO))
                    },
                    onSpeakMessage = { text ->
                        speakMessage(text, settings.ttsVoiceName, settings.ttsPitch, settings.ttsSpeechRate) {}
                    },
                    onSimulateOrbState = { state ->
                        if (state != null) orbStateHolder.setState(state)
                    }
                )
            }
        }

        when (activeQuickSheet) {
            QuickSheetType.OPEN_APPS -> OpenAppsBottomSheet(
                reducedMotion = reducedMotion,
                onDismiss = { activeQuickSheet = null },
                onActionFeedback = { feedback ->
                    activeQuickSheet = null
                    PhoneActionHandler.executeParsedIntent(context, ParsedIntent.None)
                    appendAssistantMessage(feedback, true, true, null)
                }
            )
            QuickSheetType.SEARCH_WEB -> SearchWebBottomSheet(
                reducedMotion = reducedMotion,
                onDismiss = { activeQuickSheet = null },
                onSearchSubmitted = { query ->
                    activeQuickSheet = null
                    val url = "https://www.google.com/search?q=${java.net.URLEncoder.encode(query, "UTF-8")}"
                    PhoneActionHandler.executeParsedIntent(context, ParsedIntent.OpenWeb(url))
                    appendAssistantMessage("Searching web for $query", true, true, null)
                },
                onVoiceSearch = {
                    activeQuickSheet = null
                    launchSpeechPrompt("What would you like to search for?", verifiedVoice = true)
                }
            )
            QuickSheetType.REMINDERS -> RemindersBottomSheet(
                reminders = reminders,
                performanceMode = settings.performanceMode,
                reducedMotion = reducedMotion,
                onDismiss = { activeQuickSheet = null },
                onAddReminder = { title, timeNote ->
                    val item = ReminderItem(title = title, timeNote = timeNote)
                    reminders = reminders + item
                    prefs.saveReminders(reminders)
                },
                onToggleReminder = { id ->
                    reminders = reminders.map { if (it.id == id) it.copy(isDone = !it.isDone) else it }
                    prefs.saveReminders(reminders)
                },
                onDeleteReminder = { id ->
                    reminders = reminders.filter { id != it.id }
                    prefs.saveReminders(reminders)
                },
                onActionFeedback = { feedback ->
                    appendAssistantMessage(feedback, true, true, null)
                }
            )
            QuickSheetType.PHONE_CONTROL -> PhoneControlBottomSheet(
                performanceMode = settings.performanceMode,
                reducedMotion = reducedMotion,
                onDismiss = { activeQuickSheet = null },
                onActionFeedback = { feedback ->
                    activeQuickSheet = null
                    appendAssistantMessage(feedback, true, true, null)
                },
                onRequestSensitiveSettings = { target ->
                    activeQuickSheet = null
                    PhoneActionHandler.executeParsedIntent(context, ParsedIntent.OpenSettings(target))
                }
            )
            null -> {}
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
                onBootComplete = { showBootSequence = false }
            )
        }
    }
}

private fun refreshVoiceprintStatus(
    context: Context,
    store: VoiceprintStore,
    onUpdated: (Boolean, Int, String) -> Unit
) {
    val enrolled = store.hasVoiceprint()
    val count = if (enrolled) 3 else 0
    val desc = if (enrolled) "Acoustic voiceprint active (3 phrase profile)." else "No voiceprint enrolled yet."
    onUpdated(enrolled, count, desc)
}

sealed class ActiveSheet {
    data object Settings : ActiveSheet()
    data object VoiceEnrollment : ActiveSheet()
}

fun isSensitiveIntent(intent: ParsedIntent): Boolean {
    return when (intent) {
        is ParsedIntent.CallPhone -> true
        is ParsedIntent.SendSms -> true
        is ParsedIntent.OpenSettings -> true
        else -> false
    }
}
