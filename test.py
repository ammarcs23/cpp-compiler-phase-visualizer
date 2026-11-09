import numpy as np
from sklearn.metrics import roc_curve
import matplotlib.pyplot as plt

y_true = np.array([1, 1, 1, 1, 1, 0, 0, 0, 0, 0])
y_score = np.array([0.95, 0.85, 0.80, 0.65, 0.45,
                    0.70, 0.40, 0.30, 0.20, 0.10])

fpr, tpr, thresholds = roc_curve(y_true, y_score)

# Har point ke saath uska threshold print karo
for f, t, th in zip(fpr, tpr, thresholds):
    print(f"FPR = {f:.1f}, TPR = {t:.1f}, threshold = {th}")

# Best point (TPR - FPR sab se bara)
best = np.argmax(tpr - fpr)
print(f"\nBest threshold = {thresholds[best]}")

# Graph par best point ko alag nishan se dikhao
plt.plot(fpr, tpr, marker="o")
plt.scatter(fpr[best], tpr[best], color="red", s=120, label="Best point")
plt.annotate(f"threshold = {thresholds[best]}",
             (fpr[best], tpr[best]),
             textcoords="offset points", xytext=(15, -15))
plt.xlabel("FPR")
plt.ylabel("TPR")
plt.legend()
plt.show()