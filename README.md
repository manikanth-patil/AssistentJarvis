# JARVIS – Personal AI Assistant

A self-contained Android (Kotlin + Jetpack Compose) voice assistant featuring a sci-fi HUD, local-first device commands, direct HTTPS Google Gemini integration, on-device TFLite wake-word detection, deep male TTS controls, and a guided wake-word trainer.

## Build & Test (Android).

```cmd
gradlew.bat clean assembleDebug testDebugUnitTest lintDebug
```

See [TRAINING.md](TRAINING.md) for instructions on recording samples and retraining `app/src/main/assets/jarvis_wake_word.tflite`.
