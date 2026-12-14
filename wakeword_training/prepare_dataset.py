from pathlib import Path
import numpy as np
import soundfile as sf

DATASET = Path("/mnt/d/kanmani/wakeword_dataset")
RATE = 16000
WINDOW = RATE
STEP = WINDOW // 2

LABELS = {"kanmani": 1, "unknown": 0, "noise": 0}
features, labels, groups = [], [], []

for folder, label in LABELS.items():
    for path in sorted((DATASET / folder).glob("*.wav")):
        audio, rate = sf.read(path, dtype="float32")

        if rate != RATE or audio.ndim != 1:
            raise ValueError(f"Unexpected audio format: {path}")

        starts = [0] if len(audio) <= WINDOW else list(
            range(0, len(audio) - WINDOW + 1, STEP)
        )

        if len(audio) > WINDOW and starts[-1] != len(audio) - WINDOW:
            starts.append(len(audio) - WINDOW)

        for start in starts:
            segment = audio[start:start + WINDOW]
            if len(segment) < WINDOW:
                segment = np.pad(segment, (0, WINDOW - len(segment)))

            features.append(segment)
            labels.append(label)
            groups.append(f"{folder}/{path.name}")

np.savez_compressed(
    "prepared_dataset.npz",
    X=np.asarray(features, dtype=np.float32),
    y=np.asarray(labels, dtype=np.int32),
    groups=np.asarray(groups),
)

print("Prepared windows:", len(features))
print("Original recordings represented:", len(set(groups)))
print("KANMANI windows:", sum(label == 1 for label in labels))
print("Non-wake windows:", sum(label == 0 for label in labels))
print("Saved recording IDs in prepared_dataset.npz")
