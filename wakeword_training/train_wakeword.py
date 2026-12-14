from pathlib import Path
import numpy as np
import tensorflow as tf
from sklearn.model_selection import GroupShuffleSplit

data = np.load("prepared_dataset.npz")
X, y, groups = data["X"], data["y"], data["groups"]

# Split by original recording, not by overlapping audio window.
split1 = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
trainval_idx, test_idx = next(split1.split(X, y, groups))

split2 = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=43)
train_rel, val_rel = next(
    split2.split(
        X[trainval_idx],
        y[trainval_idx],
        groups[trainval_idx],
    )
)

train_idx = trainval_idx[train_rel]
val_idx = trainval_idx[val_rel]

# Compact baseline model operating on one-second waveforms.
normalizer = tf.keras.layers.Normalization(axis=-1)
normalizer.adapt(X[train_idx])

model = tf.keras.Sequential([
    tf.keras.layers.Input(shape=(16000,), dtype=tf.float32),
    normalizer,
    tf.keras.layers.Reshape((16000, 1)),
    tf.keras.layers.Conv1D(8, 81, strides=8, activation="relu"),
    tf.keras.layers.MaxPooling1D(4),
    tf.keras.layers.Conv1D(16, 5, activation="relu"),
    tf.keras.layers.GlobalAveragePooling1D(),
    tf.keras.layers.Dense(16, activation="relu"),
    tf.keras.layers.Dense(1, activation="sigmoid"),
])

model.compile(
    optimizer=tf.keras.optimizers.Adam(learning_rate=0.001),
    loss="binary_crossentropy",
    metrics=[
        tf.keras.metrics.BinaryAccuracy(name="accuracy"),
        tf.keras.metrics.Precision(name="precision"),
        tf.keras.metrics.Recall(name="recall"),
    ],
)

callbacks = [
    tf.keras.callbacks.EarlyStopping(
        monitor="val_loss",
        patience=5,
        restore_best_weights=True,
    )
]

print("Training windows:", len(train_idx))
print("Validation windows:", len(val_idx))
print("Test windows reserved:", len(test_idx))

model.fit(
    X[train_idx],
    y[train_idx],
    validation_data=(X[val_idx], y[val_idx]),
    epochs=30,
    batch_size=16,
    callbacks=callbacks,
    verbose=2,
)

model.save("kanmani_wakeword.keras")
print("Saved prototype: kanmani_wakeword.keras")
print("Test recordings remain reserved for a later evaluation.")
