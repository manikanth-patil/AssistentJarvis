"""Local hand-landmark detection supporting ONNX Runtime (ARM64), optional MediaPipe, & numpy motion fallback."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from pathlib import Path
from typing import Callable, List, Optional

import numpy as np

from config.settings import DATA_DIR

logger = logging.getLogger("jarvis.vision.hand_tracking")

DEFAULT_LANDMARK_MODEL = DATA_DIR / "models" / "hand_landmark.onnx"


@dataclass
class LandmarkPoint:
    """Single normalized 3D hand landmark (x, y in [0, 1] frame coordinates)."""

    x: float
    y: float
    z: float = 0.0


@dataclass
class DetectedHand:
    """Detected hand with handedness, confidence, and optional 21-point skeleton."""

    handedness: str  # "Right" | "Left" | "Unknown"
    confidence: float
    landmarks: List[LandmarkPoint] = field(default_factory=list)
    center_x: float = 0.5
    center_y: float = 0.5
    has_full_landmarks: bool = True
    backend: str = "onnx"


class HandTracker:
    """Detects hands locally on Windows 11 ARM64 without cloud footage uploads."""

    def __init__(
        self,
        model_path: Path = DEFAULT_LANDMARK_MODEL,
        detector: Optional[Callable[[np.ndarray], List[DetectedHand]]] = None,
        prefer_backend: str = "auto",
        prefer_onnx: Optional[bool] = None,
    ) -> None:
        self._model_path = Path(model_path)
        self._custom_detector = detector
        self._prefer_backend = prefer_backend
        self._prefer_onnx = prefer_onnx
        self._onnx_session = None
        self._mp_hands = None
        self.active_backend, self.supports_full_landmarks = self._init_backend()

    @property
    def backend_name(self) -> str:
        """Truthful active backend identifier."""
        return self.active_backend

    def _init_backend(self) -> tuple[str, bool]:
        if self._custom_detector is not None:
            return "custom", True

        allow_onnx = (self._prefer_backend in {"auto", "onnx"}) and (self._prefer_onnx is not False)
        if allow_onnx and self._model_path.exists():
            try:
                import onnxruntime as ort

                self._onnx_session = ort.InferenceSession(str(self._model_path), providers=["CPUExecutionProvider"])
                logger.info("HandTracker initialized with native ARM64 ONNX Runtime (%s)", self._model_path.name)
                return "onnx_hand_landmark", True
            except Exception as exc:
                logger.warning("ONNX hand model load failed (%s): %s", self._model_path, exc)

        if self._prefer_backend in {"auto", "mediapipe"}:
            try:
                import mediapipe as mp

                self._mp_hands = mp.solutions.hands.Hands(
                    static_image_mode=False,
                    max_num_hands=1,
                    min_detection_confidence=0.65,
                    min_tracking_confidence=0.60,
                )
                logger.info("HandTracker initialized with MediaPipe Hands.")
                return "mediapipe_hands", True
            except Exception as exc:
                logger.debug("MediaPipe unavailable (%s); using local numpy ARM64 fallback.", exc)

        return "numpy_contour_fallback", False

    def close(self) -> None:
        if self._mp_hands is not None:
            try:
                self._mp_hands.close()
            except Exception:
                pass
            self._mp_hands = None
        self._onnx_session = None

    def process_frame(self, rgb_frame: np.ndarray) -> List[DetectedHand]:
        """Extract hand detections/landmarks strictly in-memory on CPU."""
        if rgb_frame is None or rgb_frame.ndim != 3:
            return []

        if self._custom_detector is not None:
            return self._custom_detector(rgb_frame)
        if self._onnx_session is not None:
            return self._run_onnx(rgb_frame)
        if self._mp_hands is not None:
            return self._run_mediapipe(rgb_frame)
        return self._run_numpy_skin_fallback(rgb_frame)

    def _run_onnx(self, rgb_frame: np.ndarray) -> List[DetectedHand]:
        """Run 21-keypoint hand_landmark.onnx via ONNX Runtime CPUExecutionProvider."""
        try:
            inp = self._onnx_session.get_inputs()[0]
            shape = inp.shape
            # Support common [1, 224, 224, 3] (NHWC) or [1, 3, 224, 224] (NCHW) exports
            nchw = len(shape) == 4 and shape[1] == 3
            target_sz = int(shape[2] if nchw and isinstance(shape[2], int) else (shape[1] if not nchw and isinstance(shape[1], int) else 224))
            resized = self._bilinear_resize_rgb(rgb_frame, target_sz, target_sz).astype(np.float32) / 255.0
            tensor = np.transpose(resized, (2, 0, 1))[None, ...] if nchw else resized[None, ...]
            outputs = self._onnx_session.run(None, {inp.name: tensor})

            pts_raw = np.asarray(outputs[0]).reshape(-1)
            if pts_raw.size < 63:
                return []
            coords = pts_raw[:63].reshape(21, 3)
            # Normalize pixel-scale (0..224) outputs into [0, 1] cleanly
            if float(np.max(np.abs(coords[:, :2]))) > 2.0:
                coords[:, 0] /= float(target_sz)
                coords[:, 1] /= float(target_sz)
                coords[:, 2] /= float(target_sz)

            conf = float(np.asarray(outputs[1]).reshape(-1)[0]) if len(outputs) > 1 else 0.85
            if conf > 1.0 or conf < 0.0:
                conf = 1.0 / (1.0 + float(np.exp(-np.clip(conf, -20.0, 20.0))))
            handed_val = float(np.asarray(outputs[2]).reshape(-1)[0]) if len(outputs) > 2 else 0.8
            handedness = "Right" if handed_val >= 0.5 else "Left"

            landmarks = [LandmarkPoint(float(x), float(y), float(z)) for x, y, z in coords]
            cx = float(np.mean([p.x for p in landmarks]))
            cy = float(np.mean([p.y for p in landmarks]))
            return [
                DetectedHand(
                    handedness=handedness,
                    confidence=round(conf, 3),
                    landmarks=landmarks,
                    center_x=cx,
                    center_y=cy,
                    has_full_landmarks=True,
                    backend="onnx_hand_landmark",
                )
            ]
        except Exception as exc:
            logger.debug("ONNX inference frame skipped: %s", exc)
            return []

    def _run_mediapipe(self, rgb_frame: np.ndarray) -> List[DetectedHand]:
        res = self._mp_hands.process(rgb_frame)
        if not res.multi_hand_landmarks:
            return []
        hands_out: List[DetectedHand] = []
        for idx, hl in enumerate(res.multi_hand_landmarks):
            pts = [LandmarkPoint(float(lm.x), float(lm.y), float(lm.z)) for lm in hl.landmark]
            handed = "Unknown"
            conf = 0.85
            if res.multi_handedness and idx < len(res.multi_handedness):
                cls = res.multi_handedness[idx].classification[0]
                handed = str(cls.label)
                conf = float(cls.score)
            hands_out.append(
                DetectedHand(
                    handedness=handed,
                    confidence=round(conf, 3),
                    landmarks=pts,
                    center_x=float(np.mean([p.x for p in pts])),
                    center_y=float(np.mean([p.y for p in pts])),
                    has_full_landmarks=True,
                    backend="mediapipe_hands",
                )
            )
        return hands_out

    @staticmethod
    def _bilinear_resize_rgb(img: np.ndarray, out_h: int, out_w: int) -> np.ndarray:
        h, w, _ = img.shape
        if h == out_h and w == out_w:
            return img
        y_idx = np.linspace(0, h - 1, out_h).astype(np.int32)
        x_idx = np.linspace(0, w - 1, out_w).astype(np.int32)
        return img[y_idx[:, None], x_idx[None, :]]

    def _run_numpy_skin_fallback(self, rgb_frame: np.ndarray) -> List[DetectedHand]:
        """Lightweight pure-numpy ARM64 skin-region presence & motion tracker (no skeletal finger claims)."""
        small = self._bilinear_resize_rgb(rgb_frame, 64, 80).astype(np.float32)
        r, g, b = small[:, :, 0], small[:, :, 1], small[:, :, 2]
        # Standard YCbCr skin-chrominance gate (coarse presence/swipe fallback only)
        cb = 128.0 - 0.168736 * r - 0.331264 * g + 0.5 * b
        cr = 128.0 + 0.5 * r - 0.418688 * g - 0.081312 * b
        mask = (cb >= 77.0) & (cb <= 127.0) & (cr >= 133.0) & (cr <= 173.0)
        count = int(np.sum(mask))
        ratio = count / float(mask.size)
        if ratio < 0.035 or ratio > 0.72:
            return []

        ys, xs = np.where(mask)
        cx = float(np.mean(xs) / 80.0)
        cy = float(np.mean(ys) / 64.0)
        # Never invent 21 skeletal landmarks from a coarse contour; mark has_full_landmarks=False
        return [
            DetectedHand(
                handedness="Unknown",
                confidence=round(min(0.85, 0.55 + ratio), 3),
                landmarks=[],
                center_x=cx,
                center_y=cy,
                has_full_landmarks=False,
                backend="numpy_contour_fallback",
            )
        ]
