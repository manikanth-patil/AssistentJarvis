"""Local Windows 11 ARM64 computer-vision, hand-tracking, gesture recognition & virtual mouse package."""

from vision.camera_manager import CameraDeviceInfo, CameraManager
from vision.gesture_controller import GestureController, GestureControllerStatus
from vision.gesture_recognition import CalibrationProfile, GestureEvent, GestureRecognizer, GestureType
from vision.hand_tracking import DetectedHand, HandTracker, LandmarkPoint
from vision.virtual_mouse import VirtualMouseController

__all__ = [
    "CameraDeviceInfo",
    "CameraManager",
    "DetectedHand",
    "HandTracker",
    "LandmarkPoint",
    "CalibrationProfile",
    "GestureEvent",
    "GestureRecognizer",
    "GestureType",
    "VirtualMouseController",
    "GestureController",
    "GestureControllerStatus",
]
