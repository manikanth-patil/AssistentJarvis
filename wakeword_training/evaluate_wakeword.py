import numpy as np
import tensorflow as tf
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import confusion_matrix, classification_report

data = np.load("prepared_dataset.npz")
X, y, groups = data["X"], data["y"], data["groups"]

split1 = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
trainval_idx, test_idx = next(split1.split(X, y, groups))

split2 = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=43)
train_rel, val_rel = next(
    split2.split(X[trainval_idx], y[trainval_idx], groups[trainval_idx])
)

model = tf.keras.models.load_model("kanmani_wakeword.keras")
probabilities = model.predict(X[test_idx], verbose=0).ravel()
predictions = (probabilities >= 0.5).astype(int)

print("Test windows:", len(test_idx))
print("Test original recordings:", len(set(groups[test_idx])))
print("\nConfusion matrix (rows=true, columns=predicted):")
print(confusion_matrix(y[test_idx], predictions, labels=[0, 1]))
print("\nClassification report:")
print(classification_report(
    y[test_idx],
    predictions,
    labels=[0, 1],
    target_names=["NON-WAKE", "KANMANI"],
    zero_division=0,
))
