
from pathlib import Path
import soundfile as sf
import numpy as np

base = Path("/mnt/d/kanmani/wakeword_dataset")

for category in ("unknown", "noise"):
    folder = base / category
    print(f"\n=== {category.upper()} ===")

    for path in sorted(folder.glob("*.wav"))[:5]:
        audio, rate = sf.read(path, dtype="float32")

        if audio.ndim > 1:
            audio = audio.mean(axis=1)

        rms = np.sqrt(np.mean(audio ** 2)) if len(audio) else 0
        peak = np.max(np.abs(audio)) if len(audio) else 0

        print(
            f"{path.name}: duration={len(audio)/rate:.2f}s, "
            f"RMS={rms:.4f}, peak={peak:.4f}"
        )
