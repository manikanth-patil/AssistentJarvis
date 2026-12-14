
from pathlib import Path
import numpy as np
import soundfile as sf

DATASET = Path("/mnt/d/kanmani/wakeword_dataset")
SAMPLE_RATE = 16000
DURATION = 1.0
SAMPLES = int(SAMPLE_RATE * DURATION)

LABELS = {"kanmani": 1, "unknown": 0, "noise": 0}


def load_audio(path):
    audio, rate = sf.read(path, dtype="float32")

    if rate != SAMPLE_RATE:
        raise ValueError(f"{path.name}: expected 16000 Hz, got {rate}")

    if audio.ndim != 1:
        raise ValueError(f"{path.name}: expected mono audio")

    # Fit each recording into a one-second window.
    if len(audio) > SAMPLES:
        start = (len(audio) - SAMPLES) // 2
        audio = audio[start:start + SAMPLES]
    elif len(audio) < SAMPLES:
        padding = SAMPLES - len(audio)
        left = padding // 2
        audio = np.pad(audio, (left, padding - left))

    return audio


features = []
labels = []
files_seen = 0

for folder, label in LABELS.items():
    paths = sorted((DATASET / folder).glob("*.wav"))

    for path in paths:
        audio = load_audio(path)
        features.append(audio)
        labels.append(label)
        files_seen += 1

X = np.asarray(features, dtype=np.float32)
y = np.asarray(labels, dtype=np.int32)

output = Path("prepared_dataset.npz")
np.savez_compressed(output, X=X, y=y)

print("Files processed:", files_seen)
print("Audio array shape:", X.shape)
print("Labels shape:", y.shape)
print("KANMANI examples:", int(np.sum(y == 1)))
print("NON-WAKE examples:", int(np.sum(y == 0)))
print("Saved to:", output.resolve())
