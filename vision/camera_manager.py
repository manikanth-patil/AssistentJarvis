"""Windows 11 ARM64 camera discovery, start/stop, permission handling & local frame capture.

Uses PySide6.QtMultimedia (Windows Media Foundation native ARM64) as the primary camera backend
so zero x64-only OpenCV/MediaPipe wheels are required, with optional OpenCV fallback and
injectable frame providers for offline unit testing.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
import threading
import time
from typing import Callable, List, Optional, Tuple

import numpy as np

logger = logging.getLogger("jarvis.vision.camera")


@dataclass
class CameraDeviceInfo:
    """Available physical or virtual camera device."""

    index: int
    device_id: str
    name: str
    backend: str


class CameraManager:
    """Manages explicit camera activation, single latest-frame RAM retention, and clean teardown."""

    def __init__(
        self,
        device_enumerator: Optional[Callable[[], List[CameraDeviceInfo]]] = None,
        frame_provider: Optional[Callable[[str, int, threading.Event, Callable[[np.ndarray], None]], None]] = None,
    ) -> None:
        self._device_enumerator = device_enumerator
        self._frame_provider = frame_provider

        self._lock = threading.Lock()
        self._running = False
        self._selected_id: str = ""
        self._selected_name: str = ""
        self._backend: str = "stopped"
        self._last_error: str = ""
        self._latest_frame: Optional[np.ndarray] = None
        self._frame_seq: int = 0
        self._target_fps: int = 15

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._qt_camera = None
        self._qt_session = None
        self._qt_sink = None

    def is_running(self) -> bool:
        with self._lock:
            return self._running

    def get_active_device_name(self) -> str:
        with self._lock:
            return self._selected_name or "None"

    def get_last_error(self) -> str:
        with self._lock:
            return self._last_error

    def list_cameras(self) -> List[CameraDeviceInfo]:
        """Enumerate available local cameras without opening a persistent video stream."""
        if self._device_enumerator is not None:
            return self._device_enumerator()

        # Primary ARM64 backend: QtMultimedia when an active QCoreApplication exists (prevents Qt warnings in headless tests)
        try:
            from PySide6.QtCore import QCoreApplication

            if QCoreApplication.instance() is not None:
                from PySide6.QtMultimedia import QMediaDevices

                devs = QMediaDevices.videoInputs()
                if devs:
                    return [
                        CameraDeviceInfo(
                            index=idx,
                            device_id=bytes(d.id()).decode("utf-8", errors="ignore") or str(idx),
                            name=str(d.description() or f"Camera {idx}"),
                            backend="qt_multimedia",
                        )
                        for idx, d in enumerate(devs)
                    ]
        except Exception as exc:
            logger.debug("QtMultimedia camera enumeration unavailable: %s", exc)

        # Secondary optional OpenCV backend
        try:
            import cv2

            found: List[CameraDeviceInfo] = []
            for idx in range(4):
                cap = cv2.VideoCapture(idx)
                try:
                    if cap.isOpened():
                        found.append(CameraDeviceInfo(index=idx, device_id=str(idx), name=f"Camera {idx}", backend="opencv"))
                finally:
                    cap.release()
            if found:
                return found
        except Exception:
            pass

        # Headless Windows PnP registry enumeration (avoids Qt QCoreApplication warnings when Qt is not started)
        if os.name == "nt":
            return self._list_windows_pnp_cameras()
        return []

    @staticmethod
    def _list_windows_pnp_cameras() -> List[CameraDeviceInfo]:
        found: List[CameraDeviceInfo] = []
        try:
            import winreg

            guid_path = r"SYSTEM\CurrentControlSet\Control\DeviceClasses\{e5323777-f976-4f5b-9b55-b94699c46e44}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, guid_path) as root:
                idx = 0
                while True:
                    try:
                        subname = winreg.EnumKey(root, idx)
                        idx += 1
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(root, f"{subname}\\#\\Control") as ctrl:
                            linked, _ = winreg.QueryValueEx(ctrl, "Linked")
                            if not linked:
                                continue
                    except OSError:
                        continue
                    friendly = ""
                    try:
                        with winreg.OpenKey(root, f"{subname}\\#\\Device Parameters") as dp:
                            friendly, _ = winreg.QueryValueEx(dp, "FriendlyName")
                    except OSError:
                        friendly = f"Windows Camera {len(found)}"
                    found.append(
                        CameraDeviceInfo(
                            index=len(found),
                            device_id=subname,
                            name=str(friendly or f"Windows Camera {len(found)}"),
                            backend="qt_multimedia",
                        )
                    )
        except Exception:
            pass
        return found

    def select_camera(self, device_id_or_name: str) -> Tuple[bool, str]:
        """Select preferred camera by index, id, or partial name."""
        cameras = self.list_cameras()
        if not cameras:
            return False, "No camera devices were detected on this computer."
        needle = device_id_or_name.strip().lower()
        for cam in cameras:
            if needle in {str(cam.index), cam.device_id.lower()} or (needle and needle in cam.name.lower()):
                with self._lock:
                    self._selected_id = cam.device_id
                    self._selected_name = cam.name
                return True, f"Selected camera: {cam.name}."
        return False, f"No camera matched '{device_id_or_name}'."

    def start(self, camera_id: Optional[str] = None, fps: int = 15) -> Tuple[bool, str]:
        """Explicitly start local camera capture (never uploads or saves recordings)."""
        with self._lock:
            if self._running:
                return True, f"Camera already active ({self._selected_name})."

        cameras = self.list_cameras()
        if not cameras and self._frame_provider is None:
            err = "No local camera device found. Check that your webcam is connected and enabled in Windows Privacy Settings."
            with self._lock:
                self._last_error = err
            return False, err

        chosen: Optional[CameraDeviceInfo] = None
        target_key = (camera_id or self._selected_id or "").strip().lower()
        if target_key:
            for c in cameras:
                if target_key in {str(c.index), c.device_id.lower()} or target_key in c.name.lower():
                    chosen = c
                    break
        if chosen is None and cameras:
            chosen = cameras[0]

        dev_id = chosen.device_id if chosen else "mock"
        dev_name = chosen.name if chosen else "Mock Camera"
        backend = chosen.backend if chosen else "mock"

        with self._lock:
            self._selected_id = dev_id
            self._selected_name = dev_name
            self._target_fps = max(5, min(30, int(fps)))
            self._last_error = ""
            self._latest_frame = None

        if self._frame_provider is not None:
            self._stop_event.clear()
            with self._lock:
                self._running = True
                self._backend = "custom_provider"
            self._thread = threading.Thread(
                target=self._run_provider_loop,
                args=(dev_id,),
                name="JarvisCameraProvider",
                daemon=True,
            )
            self._thread.start()
            return True, f"Camera active ({dev_name}; local processing only)."

        if backend == "qt_multimedia":
            ok, msg = self._start_qt_camera(chosen)
            if ok:
                return True, msg
            # Fall back cleanly to OpenCV if available and Qt camera open failed cleanly
            try:
                import cv2  # noqa: F401
                backend = "opencv"
            except ImportError:
                return False, msg

        if backend == "opencv":
            return self._start_opencv_camera(chosen)

        return False, "No compatible Windows ARM64 camera backend is available."

    def stop(self) -> Tuple[bool, str]:
        """Stop camera capture immediately and discard any in-memory frame."""
        self._stop_event.set()
        if self._qt_camera is not None:
            try:
                self._qt_camera.stop()
            except Exception:
                pass
            self._qt_camera = None
            self._qt_session = None
            self._qt_sink = None

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

        with self._lock:
            self._running = False
            self._backend = "stopped"
            self._latest_frame = None
        return True, "Camera stopped and frame buffer cleared."

    def push_frame(self, rgb_frame: np.ndarray) -> None:
        """Store only the latest RGB frame (bounded constant RAM)."""
        if rgb_frame is None or rgb_frame.ndim != 3:
            return
        with self._lock:
            self._latest_frame = rgb_frame
            self._frame_seq += 1

    def get_latest_frame(self) -> Tuple[int, Optional[np.ndarray]]:
        with self._lock:
            return self._frame_seq, self._latest_frame

    def _run_provider_loop(self, dev_id: str) -> None:
        try:
            assert self._frame_provider is not None
            self._frame_provider(dev_id, self._target_fps, self._stop_event, self.push_frame)
        except PermissionError as exc:
            with self._lock:
                self._last_error = f"Camera permission denied: {exc}"
        except Exception as exc:
            with self._lock:
                self._last_error = f"Camera capture error: {exc}"
        finally:
            with self._lock:
                self._running = False

    def _start_qt_camera(self, cam: Optional[CameraDeviceInfo]) -> Tuple[bool, str]:
        try:
            from PySide6.QtCore import QCoreApplication
            from PySide6.QtGui import QImage
            from PySide6.QtMultimedia import QCamera, QMediaCaptureSession, QMediaDevices, QVideoSink

            if QCoreApplication.instance() is None:
                return False, "QtMultimedia camera capture requires an active Qt application loop."

            devices = QMediaDevices.videoInputs()
            if not devices:
                return False, "No cameras available in Windows Media Foundation."
            qt_dev = devices[cam.index] if cam and cam.index < len(devices) else devices[0]

            camera = QCamera(qt_dev)
            sink = QVideoSink()
            session = QMediaCaptureSession()
            session.setCamera(camera)
            session.setVideoOutput(sink)

            err_holder = {"msg": ""}

            def _on_err(_err_enum, err_str: str) -> None:
                msg = str(err_str or "Camera permission or hardware error.")
                err_holder["msg"] = msg
                with self._lock:
                    self._last_error = msg
                    self._running = False

            def _on_frame(frame) -> None:
                if not self.is_running() or not frame.isValid():
                    return
                img = frame.toImage()
                if img.isNull():
                    return
                rgb = img.convertToFormat(QImage.Format.Format_RGB888)
                w, h, stride = rgb.width(), rgb.height(), rgb.bytesPerLine()
                buf = rgb.constBits()
                arr = np.frombuffer(buf, dtype=np.uint8, count=stride * h).reshape((h, stride))
                clean_rgb = np.ascontiguousarray(arr[:, : w * 3].reshape((h, w, 3)))
                self.push_frame(clean_rgb)

            camera.errorOccurred.connect(_on_err)
            sink.videoFrameChanged.connect(_on_frame)
            camera.start()

            if err_holder["msg"]:
                camera.stop()
                return False, f"Camera error: {err_holder['msg']}"

            self._qt_camera = camera
            self._qt_sink = sink
            self._qt_session = session
            with self._lock:
                self._running = True
                self._backend = "qt_multimedia"
            return True, f"Camera active via Windows Media Foundation ({qt_dev.description()}); local processing only."
        except Exception as exc:
            msg = f"Could not start Windows camera: {exc}"
            with self._lock:
                self._last_error = msg
            return False, msg

    def _start_opencv_camera(self, cam: Optional[CameraDeviceInfo]) -> Tuple[bool, str]:
        try:
            import cv2

            idx = cam.index if cam else 0
            cap = cv2.VideoCapture(idx)
            if not cap.isOpened():
                cap.release()
                err = "Camera could not be opened (busy or permission denied in Windows Privacy Settings)."
                with self._lock:
                    self._last_error = err
                return False, err

            self._stop_event.clear()
            with self._lock:
                self._running = True
                self._backend = "opencv"

            def _loop() -> None:
                interval = 1.0 / max(5, self._target_fps)
                try:
                    while not self._stop_event.is_set():
                        ok, bgr = cap.read()
                        if ok and bgr is not None:
                            rgb = np.ascontiguousarray(bgr[:, :, ::-1])
                            self.push_frame(rgb)
                        time.sleep(interval)
                except Exception as exc:
                    with self._lock:
                        self._last_error = f"OpenCV camera loop error: {exc}"
                finally:
                    cap.release()
                    with self._lock:
                        self._running = False

            self._thread = threading.Thread(target=_loop, name="JarvisOpenCVCamera", daemon=True)
            self._thread.start()
            return True, f"Camera active ({self._selected_name}); local processing only."
        except Exception as exc:
            return False, f"OpenCV camera failed: {exc}"
