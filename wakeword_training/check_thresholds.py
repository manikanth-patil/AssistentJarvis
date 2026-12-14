import numpy as np
import tensorflow as tf
from sklearn.model_selection import GroupShuffleSplit

data = np.load("prepared_dataset.npz")
X, y, groups = data["X"], data["y"], data["groups"]

split1 = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
trainval_idx, test_idx = next(split1.split(X, y, groups))

model = tf.keras.models.load_model("kanmani_wakeword.keras")
scores = model.predict(X[test_idx], verbose=0).ravel()
truth = y[test_idx]

print("Threshold | Recall | False positives | True positives")
for threshold in [0.05, 0.10, 0.20, 0.30, 0.40, 0.50]:
    pred = (scores >= threshold).astype(int)
    positives = int(np.sum((truth == 1) & (pred == 1)))
    misses = int(np.sum((truth == 1) & (pred == 0)))
    false_pos = int(np.sum((truth == 0) & (pred == 1)))
    recall = positives / max(1, positives + misses)

    print(
        f"{threshold:9.2f} | {recall:6.1%} | "
        f"{false_pos:15d} | {positives:14d}"
    )
