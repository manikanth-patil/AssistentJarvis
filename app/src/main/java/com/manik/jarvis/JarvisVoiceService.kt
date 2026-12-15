package com.manik.jarvis

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import kotlin.concurrent.thread

class JarvisVoiceService : Service() {

    companion object {
        const val TAG = "JarvisVoiceService"
        const val CHANNEL_ID = "jarvis_voice_service_channel"
        const val NOTIFICATION_ID = 1001
        const val ACTION_WAKE_WORD_DETECTED = "com.manik.jarvis.ACTION_WAKE_WORD_DETECTED"
        const val ACTION_STOP_SERVICE = "com.manik.jarvis.ACTION_STOP_SERVICE"
        const val ACTION_SERVICE_STATUS = "com.manik.jarvis.ACTION_SERVICE_STATUS"
        const val EXTRA_THRESHOLD = "extra_threshold"
        const val EXTRA_IS_LISTENING = "extra_is_listening"
        const val EXTRA_MODEL_LOADED = "extra_model_loaded"
        const val EXTRA_USING_LEGACY_MODEL = "extra_using_legacy_model"

        private const val SAMPLE_RATE = 16000
        private const val CHANNEL_CONFIG = AudioFormat.CHANNEL_IN_MONO
        private const val AUDIO_FORMAT = AudioFormat.ENCODING_PCM_16BIT
        private const val DETECTION_COOLDOWN_MS = 3000L
    }

    private var audioRecord: AudioRecord? = null

    @Volatile
    private var isRecording = false

    private var recordingThread: Thread? = null
    private lateinit var wakeWordDetector: WakeWordDetector
    private var lastDetectionTime = 0L

    override fun onCreate() {
        super.onCreate()
        createNotificationChannel()
        val threshold = AssistantPreferences(this).loadSettings().wakeWordThreshold
        wakeWordDetector = TfliteWakeWordDetector(assets, threshold)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP_SERVICE) {
            stopAudioRecording()
            broadcastStatus(isListening = false)
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        val threshold = intent?.getFloatExtra(EXTRA_THRESHOLD, -1f)
            ?.takeIf { it > 0f }
            ?: AssistantPreferences(this).loadSettings().wakeWordThreshold
        wakeWordDetector.setThreshold(threshold)

        val modelLoaded = wakeWordDetector.isModelLoaded()
        val statusText = when {
            !modelLoaded -> "Wake-word model unavailable — tap to open Jarvis"
            wakeWordDetector.isUsingLegacyModel() -> "Wake word needs retraining for Jarvis - tap the orb to talk."
            else -> "Listening for 'Jarvis'..."
        }

        try {
            val notification = createNotification(statusText)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(
                    NOTIFICATION_ID,
                    notification,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
                )
            } else {
                startForeground(NOTIFICATION_ID, notification)
            }
        } catch (e: SecurityException) {
            Log.e(TAG, "Missing permission to start microphone foreground service", e)
            broadcastStatus(isListening = false)
            stopSelf()
            return START_NOT_STICKY
        }

        if (modelLoaded) {
            startAudioRecording()
        } else {
            Log.w(TAG, "Wake-word model failed to load; skipping AudioRecord startup.")
            broadcastStatus(isListening = false)
        }

        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        stopAudioRecording()
        wakeWordDetector.close()
        broadcastStatus(isListening = false)
        stopForeground(STOP_FOREGROUND_REMOVE)
        super.onDestroy()
    }

    private fun startAudioRecording() {
        if (isRecording) {
            broadcastStatus(isListening = true)
            return
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            Log.w(TAG, "RECORD_AUDIO permission not granted. Cannot start audio recording in service.")
            broadcastStatus(isListening = false)
            return
        }

        try {
            val minBufferSize = AudioRecord.getMinBufferSize(SAMPLE_RATE, CHANNEL_CONFIG, AUDIO_FORMAT)
            if (minBufferSize <= 0) {
                Log.e(TAG, "Invalid AudioRecord minBufferSize: $minBufferSize")
                broadcastStatus(isListening = false)
                return
            }
            val bufferSize = maxOf(minBufferSize, SAMPLE_RATE * 2)

            val recorder = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                SAMPLE_RATE,
                CHANNEL_CONFIG,
                AUDIO_FORMAT,
                bufferSize
            )

            if (recorder.state == AudioRecord.STATE_INITIALIZED) {
                audioRecord = recorder
                recorder.startRecording()
                isRecording = true
                broadcastStatus(isListening = true)
                Log.i(TAG, "AudioRecord started for wake-word detection.")

                recordingThread = thread(start = true, name = "JarvisWakeWordThread") {
                    val shortBuffer = ShortArray(1024)
                    while (isRecording) {
                        val readSize = recorder.read(shortBuffer, 0, shortBuffer.size)
                        if (readSize > 0) {
                            val chunk = shortBuffer.copyOfRange(0, readSize)
                            val detected = wakeWordDetector.processAudioChunk(chunk)
                            if (detected) {
                                val now = System.currentTimeMillis()
                                if (now - lastDetectionTime > DETECTION_COOLDOWN_MS) {
                                    lastDetectionTime = now
                                    Log.i(TAG, "Wake-word detected!")

                                    // Release microphone before launching verification or speech recognition
                                    stopAudioRecording()
                                    broadcastStatus(isListening = false)

                                    val broadcastIntent = Intent(ACTION_WAKE_WORD_DETECTED).apply {
                                        setPackage(packageName)
                                    }
                                    sendBroadcast(broadcastIntent)
                                }
                            }
                        } else if (readSize < 0) {
                            Log.w(TAG, "AudioRecord read error code: $readSize")
                            break
                        }
                    }
                }
            } else {
                recorder.release()
                Log.e(TAG, "AudioRecord failed to initialize.")
                broadcastStatus(isListening = false)
            }
        } catch (e: Exception) {
            Log.e(TAG, "Exception starting AudioRecord", e)
            broadcastStatus(isListening = false)
        }
    }

    private fun stopAudioRecording() {
        isRecording = false
        val recorder = audioRecord
        audioRecord = null
        try {
            recorder?.stop()
        } catch (e: Exception) {
            Log.d(TAG, "AudioRecord stop note: ${e.message}")
        }
        try {
            recorder?.release()
        } catch (e: Exception) {
            Log.e(TAG, "Error releasing AudioRecord", e)
        }
        val threadToJoin = recordingThread
        recordingThread = null
        if (threadToJoin != null && Thread.currentThread() !== threadToJoin) {
            try {
                threadToJoin.join(500)
            } catch (_: InterruptedException) {
            }
        }
        Log.i(TAG, "AudioRecord stopped and released.")
    }

    private fun broadcastStatus(isListening: Boolean) {
        val intent = Intent(ACTION_SERVICE_STATUS).apply {
            setPackage(packageName)
            putExtra(EXTRA_IS_LISTENING, isListening)
            putExtra(EXTRA_MODEL_LOADED, wakeWordDetector.isModelLoaded())
            putExtra(EXTRA_USING_LEGACY_MODEL, wakeWordDetector.isUsingLegacyModel())
        }
        sendBroadcast(intent)
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val name = "Jarvis Voice Service"
            val descriptionText = "Keeps Jarvis wake-word assistant active"
            val importance = NotificationManager.IMPORTANCE_LOW
            val channel = NotificationChannel(CHANNEL_ID, name, importance).apply {
                description = descriptionText
            }
            val notificationManager = getSystemService(NotificationManager::class.java)
            notificationManager?.createNotificationChannel(channel)
        }
    }

    private fun createNotification(contentText: String): Notification {
        val notificationIntent = Intent(this, MainActivity::class.java)
        val pendingIntent = PendingIntent.getActivity(
            this,
            0,
            notificationIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        val stopIntent = Intent(this, JarvisVoiceService::class.java).apply {
            action = ACTION_STOP_SERVICE
        }
        val stopPendingIntent = PendingIntent.getService(
            this,
            1,
            stopIntent,
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        )

        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setContentTitle("JARVIS Assistant")
            .setContentText(contentText)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentIntent(pendingIntent)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Stop", stopPendingIntent)
            .setOngoing(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .build()
    }
}
