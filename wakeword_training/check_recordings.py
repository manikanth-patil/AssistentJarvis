from pathlib import Path
from collections import Counter

base = Path("/mnt/d/kanmani/wakeword_dataset")

for category in ("kanmani", "unknown", "noise"):
    files = sorted((base / category).glob("*.wav"))
    print(f"{category}: {len(files)} original recordings")

counts = Counter()
for category in ("kanmani", "unknown", "noise"):
    counts[category] = len(list((base / category).glob("*.wav")))

print("Total original recordings:", sum(counts.values()))
print("Positive recordings:", counts["kanmani"])
print("Negative recordings:", counts["unknown"] + counts["noise"])
