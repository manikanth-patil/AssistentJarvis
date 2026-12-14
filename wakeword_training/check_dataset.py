
from pathlib import Path
import soundfile as sf

DATASET = Path("/mnt/d/kanmani/wakeword_dataset")
EXPECTED_RATE = 16000
errors = 0

for label in ("kanmani", "unknown", "noise"):
    folder = DATASET / label
    files = sorted(folder.glob("*.wav"))

    print(f"\n{label.upper()}: {len(files)} files")

    for path in files:
        try:
            audio, rate = sf.read(path, dtype="float32")

            if rate != EXPECTED_RATE:
                print(f"CHECK SAMPLE RATE: {path.name} — {rate} Hz")
                errors += 1

            if audio.ndim != 1:
                print(f"CHECK CHANNELS: {path.name} — shape {audio.shape}")
                errors += 1

            if len(audio) == 0:
                print(f"EMPTY FILE: {path.name}")
                errors += 1

        except Exception as exc:
            print(f"INVALID FILE: {path.name} — {exc}")
            errors += 1

print(f"\nInspection complete. Issues found: {errors}")
