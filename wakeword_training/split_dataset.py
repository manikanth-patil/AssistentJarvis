import numpy as np
from sklearn.model_selection import GroupShuffleSplit

data = np.load("prepared_dataset.npz")
X, y, groups = data["X"], data["y"], data["groups"]

# First split: 20% of original recordings for testing.
split1 = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
trainval_idx, test_idx = next(split1.split(X, y, groups))

# Second split: reserve 20% of the remaining recordings for validation.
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

def report(name, idx):
    print(f"\n{name}:")
    print("  Windows:", len(idx))
    print("  Original recordings:", len(set(groups[idx])))
    print("  KANMANI windows:", int(np.sum(y[idx] == 1)))
    print("  Non-wake windows:", int(np.sum(y[idx] == 0)))

report("TRAIN", train_idx)
report("VALIDATION", val_idx)
report("TEST", test_idx)

# Ensure no original recording occurs in multiple splits.
train_groups = set(groups[train_idx])
val_groups = set(groups[val_idx])
test_groups = set(groups[test_idx])

assert not (train_groups & val_groups)
assert not (train_groups & test_groups)
assert not (val_groups & test_groups)

print("\nPASS: No original recording leaks between splits.")
