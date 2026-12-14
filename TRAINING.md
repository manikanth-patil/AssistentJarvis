# Retraining the Jarvis Wake-Word Model (`jarvis_wake_word.tflite`)

Until `app/src/main/assets/jarvis_wake_word.tflite` is trained and placed in `app/src/main/assets/`, `TfliteWakeWordDetector` automatically falls back to the legacy `kanmani_wake_word.tflite` asset. Once you add `jarvis_wake_word.tflite`, the app loads it automatically and you can delete `kanmani_wake_word.tflite`.

---

## 1. Model Contract Required by Android (`WakeWordDetector.kt`)

Your exported TFLite model **must** match the tensor contract used by `TfliteWakeWordDetector`:

- **Input tensor 0**: `float32[1, 16000]` — 1.0 second of mono 16 kHz audio normalized to `[-1.0, 1.0]` (`sample_int16 / 32768.0f`), fed with a 0.5-second (8000-sample) sliding hop.
- **Output tensor 0**: `float32[1, 1]` — wake-word probability score in `[0.0, 1.0]`.

---

## 2. Record Guided Samples in the App

1. Open Jarvis on your phone and tap the **Waveform** icon in the top bar to open **Jarvis Wake-Word Trainer**.
2. Record at least **30 positive samples** under **JARVIS** (`jarvis_001.wav` .. `jarvis_030.wav`):
   - Vary distance (close, arm's length, across desk), volume (whisper, normal, loud), and speaking speed.
3. Record at least **30 negative samples** split across:
   - **UNKNOWN** (15+ clips): similar-sounding words (`"service"`, `"travis"`, `"office"`), normal speech, and commands without `"Jarvis"`.
   - **NOISE** (15+ clips): quiet room tone, fan noise, keyboard taps, TV/ambient background.
4. All clips are saved as **16 kHz, 16-bit mono PCM WAV** under:
   ```text
   /sdcard/Android/data/com.manik.kanmani/files/training_data/
     ├── jarvis/
     ├── unknown/
     └── noise/
   ```

---

## 3. Pull Recordings to Your PC

With USB debugging enabled:

```powershell
adb pull /sdcard/Android/data/com.manik.kanmani/files/training_data .\jarvis_dataset
```

---

## 4. Prepare & Augment the Dataset (Python)

Install training dependencies in a dedicated Python environment:

```bash
pip install tensorflow numpy scipy librosa soundfile
```

Recommended preparation steps:
1. **Normalize length to 1.0s (16,000 samples)**:
   - Pad shorter clips with low-amplitude background noise or zeros; randomly crop/center-align longer clips around peak energy.
2. **Train / Validation / Test split**:
   - Split **by recording session/file** (70% train / 15% val / 15% test) before augmenting so augmented variants never leak across splits.
3. **Augment training clips** (especially important with 30 positive clips):
   - Mix `noise/` clips into `jarvis/` at random SNRs (`5 dB` to `20 dB`).
   - Apply small time shifts (`±100 ms`), random gain (`0.5x`–`1.4x`), and slight speed/pitch perturbation (`0.95x`–`1.05x`).
   - Add public negative speech/noise datasets (e.g., SpeechCommands non-target words) if false positives occur in real life.

---

## 5. Train & Export to TFLite

Build a compact model whose **input layer** accepts `float32[None, 16000]` directly (for example by placing a Keras STFT / log-mel preprocessing layer inside the exported graph, followed by a small Conv1D / DS-CNN / GRU classifier ending in `Dense(1, activation="sigmoid")`):

```python
import tensorflow as tf

# Example skeleton (raw 16kHz float32 input -> Conv1D/DS-CNN -> sigmoid probability)
inputs = tf.keras.Input(shape=(16000,), dtype=tf.float32, name="audio")
x = tf.keras.layers.Reshape((16000, 1))(inputs)
x = tf.keras.layers.Conv1D(16, kernel_size=400, strides=160, activation="relu")(x)
x = tf.keras.layers.BatchNormalization()(x)
x = tf.keras.layers.SeparableConv1D(32, kernel_size=5, padding="same", activation="relu")(x)
x = tf.keras.layers.MaxPooling1D(2)(x)
x = tf.keras.layers.SeparableConv1D(48, kernel_size=5, padding="same", activation="relu")(x)
x = tf.keras.layers.GlobalAveragePooling1D()(x)
x = tf.keras.layers.Dropout(0.3)(x)
outputs = tf.keras.layers.Dense(1, activation="sigmoid")(x)

model = tf.keras.Model(inputs, outputs)
model.compile(optimizer="adam", loss="binary_crossentropy", metrics=["accuracy", tf.keras.metrics.AUC()])
```

Convert to TFLite after training:

```python
converter = tf.lite.TFLiteConverter.from_keras_model(model)
converter.optimizations = [tf.lite.Optimize.DEFAULT]
tflite_model = converter.convert()

with open("jarvis_wake_word.tflite", "wb") as f:
    f.write(tflite_model)
```

Verify the exported tensor shapes:

```python
interpreter = tf.lite.Interpreter(model_path="jarvis_wake_word.tflite")
interpreter.allocate_tensors()
print("Input:", interpreter.get_input_details()[0]["shape"], interpreter.get_input_details()[0]["dtype"])
print("Output:", interpreter.get_output_details()[0]["shape"], interpreter.get_output_details()[0]["dtype"])
# Expect: Input [1, 16000] float32, Output [1, 1] float32
```

---

## 6. Deploy & Tune Threshold

1. Copy `jarvis_wake_word.tflite` into `app/src/main/assets/jarvis_wake_word.tflite`.
2. Delete the legacy `app/src/main/assets/kanmani_wake_word.tflite` once verified.
3. Rebuild and install the app (`gradlew.bat assembleDebug`).
4. Tune **Wake-Word Threshold** in **Settings** (`0.15`–`0.85`) against real background noise on your device.
