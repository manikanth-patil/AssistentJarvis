
from pathlib import Path
import numpy as np
import soundfile as sf

folder = Path("/mnt/d/kanmani/wakeword_dataset/kanmani")

for path in sorted(folder.glob("*.wav"))[:5]:
    audio, rate = sf.read(path, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)

    frame_size = int(rate * 0.1)
    rms_values = []

    for start in range(0, len(audio), frame_size):
        frame = audio[start:start + frame_size]
        if len(frame):
            rms = np.sqrt(np.mean(frame ** 2))
            rms_values.append(float(rms))

    print(f"\n{path.name} ({len(audio) / rate:.2f}s)")
    print("100 ms RMS levels:")
    print(np.round(rms_values, 3))
