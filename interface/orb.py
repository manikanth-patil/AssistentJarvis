"""Cinematic 3D Holographic JARVIS Core, Particle System & Radial Telemetry HUD (GPU OpenGL + fallback)."""

from __future__ import annotations

import logging
import math
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QVBoxLayout, QWidget

from interface.holo_math import (
    DEFAULT_HOLO_RINGS,
    HoloParticleEngine,
    HoloQualityPreset,
    get_holo_quality_preset,
    project_point,
    rotate_xyz,
    build_hud_gauges,
)
from interface.theme import ORB_STATES, THEME, PerformanceProfile, get_performance_profile

logger = logging.getLogger("jarvis.interface.orb")


class _SoftwareHoloCanvas(QWidget):
    """High-DPI vector software renderer fallback executing the exact 3D holographic scene."""

    def __init__(self, owner: "JarvisOrbWidget") -> None:
        super().__init__(owner)
        self._owner = owner
        self.setMouseTracking(True)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self._owner._render_holo_scene(p, float(self.width()), float(self.height()))


def _create_gl_canvas_class():
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from PySide6.QtGui import QSurfaceFormat

    class _OpenGLHoloCanvas(QOpenGLWidget):
        """GPU-accelerated QOpenGLWidget viewport running Qt OpenGL2 painter + clean driver fallback."""

        def __init__(self, owner: "JarvisOrbWidget") -> None:
            super().__init__(owner)
            self._owner = owner
            self.setMouseTracking(True)
            fmt = QSurfaceFormat()
            fmt.setSamples(4)
            fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
            self.setFormat(fmt)

        def initializeGL(self) -> None:
            ctx = self.context()
            if ctx is None or not ctx.isValid():
                self._owner._on_gl_context_failed("Invalid OpenGL context")

        def paintGL(self) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            self._owner._render_holo_scene(p, float(self.width()), float(self.height()))
            p.end()

    return _OpenGLHoloCanvas


class JarvisOrbWidget(QWidget):
    """Central 3D Holographic JARVIS Core with depth-sorted rings, particles, audio reactivity & radial HUD."""

    clicked = Signal()
    frameTicked = Signal()

    def __init__(self, profile: Optional[PerformanceProfile] = None, parent: QWidget | None = None, *, use_opengl: bool = True) -> None:
        super().__init__(parent)
        self.setMinimumSize(240, 240)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

        self._profile: PerformanceProfile = profile or get_performance_profile("Balanced", reduce_motion=False)
        self._quality_name = "High"
        self._quality_preset: HoloQualityPreset = get_holo_quality_preset(
            self._quality_name, self._profile.name, self._profile.reduce_motion
        )
        self._use_opengl = bool(use_opengl)
        self._active_renderer = "software_fallback"

        self._state = "IDLE"
        self._rms = 0.0
        self._smooth_energy = 0.22
        self._phase = 0.0
        self._materialize_t = 0.0 if not self._profile.reduce_motion else 1.0
        self._animations_enabled = True
        self._immersive_mode = False

        # Live camera hover parallax angles (radians)
        self._cam_yaw = 0.0
        self._cam_pitch = 0.0
        self._target_yaw = 0.0
        self._target_pitch = 0.0

        # Real backend telemetry & status flags (never fabricated)
        self._telemetry: Optional[Dict[str, object]] = None
        self._task_progress: Optional[int] = None
        self._task_label = ""
        self._mic_live = True
        self._camera_live = False
        self._gesture_label = ""
        self._ai_status = "AI Ready"
        self._auth_unlocked = True
        self._conn_online = True

        self._particles = HoloParticleEngine(max_particles=520, max_stars=280)
        self._shockwaves: List[float] = []  # normalized radius 0..1.8

        self._state_styles: Dict[str, Tuple[QColor, QColor, QColor, str]] = {}
        self._init_styles()

        self._label_font = QFont("Segoe UI", 10, QFont.Weight.DemiBold)
        self._label_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
        self._hud_font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        self._mono_font = QFont("Cascadia Mono", 8, QFont.Weight.Normal)
        self._silver = QColor("#C6D6E8")

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._canvas: QWidget = QWidget(self)
        self._install_canvas(self._use_opengl)

        self._timer = QTimer(self)
        self._timer.setInterval(self._profile.interval_ms)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    @property
    def active_renderer_backend(self) -> str:
        return self._active_renderer

    def _install_canvas(self, try_gl: bool) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        if try_gl:
            try:
                gl_cls = _create_gl_canvas_class()
                canvas = gl_cls(self)
                canvas.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self._canvas = canvas
                self._layout.addWidget(canvas)
                self._active_renderer = "opengl_gpu"
                return
            except Exception as exc:
                logger.info("QOpenGLWidget unavailable (%s); falling back to software 3D holographic canvas.", exc)

        self._canvas = _SoftwareHoloCanvas(self)
        self._canvas.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._layout.addWidget(self._canvas)
        self._active_renderer = "software_fallback"

    def _on_gl_context_failed(self, reason: str) -> None:
        if self._active_renderer == "opengl_gpu":
            logger.warning("OpenGL context fallback triggered (%s).", reason)
            QTimer.singleShot(0, lambda: self._install_canvas(False))

    def _init_styles(self) -> None:
        defs = {
            "IDLE": (THEME.cyan, "#7AD7F0", THEME.electric_blue, "STANDBY"),
            "LISTENING": (THEME.green, THEME.cyan, "#60A5FA", "LISTENING"),
            "THINKING": (THEME.electric_blue, THEME.cyan, "#A5F3FC", "THINKING"),
            "EXECUTING": (THEME.cyan, "#93C5FD", THEME.green, "EXECUTING"),
            "SPEAKING": ("#38BDF8", THEME.cyan, "#E0F2FE", "SPEAKING"),
            "CAMERA_VISION": ("#A78BFA", THEME.cyan_soft, THEME.electric_blue, "VISION ACTIVE"),
            "GESTURE": (THEME.green, THEME.cyan, "#7DD3FC", "GESTURE CONTROL"),
            "CONFIRM": (THEME.amber, "#FDE68A", THEME.cyan_soft, "CONFIRMATION"),
            "ERROR": (THEME.amber, THEME.red, THEME.amber, "ATTENTION"),
            "LOCKED": (THEME.red, "#94A3B8", "#475569", "SECURITY LOCKED"),
            "EMERGENCY_STOP": (THEME.red, THEME.amber, THEME.red, "EMERGENCY STOP"),
        }
        for st in ORB_STATES:
            p, s, t, lbl = defs[st]
            self._state_styles[st] = (QColor(p), QColor(s), QColor(t), lbl)

    def set_state(self, state: str) -> None:
        norm = (state or "IDLE").strip().upper()
        new_st = norm if norm in self._state_styles else "IDLE"
        if new_st != self._state and new_st in {"LISTENING", "SPEAKING", "THINKING", "EXECUTING"}:
            self._shockwaves.append(0.32)
            if len(self._shockwaves) > 4:
                self._shockwaves.pop(0)
        self._state = new_st
        self._canvas.update()

    def set_rms(self, rms: float) -> None:
        scaled = max(0.0, min(1.0, float(rms) * 6.5))
        if scaled > 0.45 and self._state in {"LISTENING", "SPEAKING"} and (not self._shockwaves or self._shockwaves[-1] > 0.65):
            self._shockwaves.append(0.28)
            if len(self._shockwaves) > 4:
                self._shockwaves.pop(0)
        self._rms = scaled

    def set_performance_profile(self, profile: PerformanceProfile) -> None:
        self._profile = profile
        self._quality_preset = get_holo_quality_preset(
            self._quality_name, self._profile.name, self._profile.reduce_motion
        )
        self._timer.setInterval(profile.interval_ms)
        if profile.reduce_motion:
            self._materialize_t = 1.0
        self._canvas.update()

    def set_graphics_quality(self, quality: str) -> None:
        self._quality_name = quality or "High"
        self._quality_preset = get_holo_quality_preset(
            self._quality_name, self._profile.name, self._profile.reduce_motion
        )
        self._canvas.update()

    def set_use_opengl(self, enabled: bool) -> None:
        want = bool(enabled)
        if want != self._use_opengl:
            self._use_opengl = want
            self._install_canvas(want)

    def set_immersive_mode(self, immersive: bool) -> None:
        self._immersive_mode = bool(immersive)
        self._canvas.update()

    def set_task_progress(self, pct: Optional[int], label: str = "") -> None:
        self._task_progress = None if pct is None else max(0, min(100, int(pct)))
        self._task_label = label[:44]
        self._canvas.update()

    def set_system_telemetry(self, telemetry: Optional[Dict[str, object]]) -> None:
        self._telemetry = dict(telemetry) if telemetry else None
        self._canvas.update()

    def set_status_flags(
        self,
        *,
        mic_live: Optional[bool] = None,
        camera_live: Optional[bool] = None,
        gesture_label: Optional[str] = None,
        ai_status: Optional[str] = None,
        auth_unlocked: Optional[bool] = None,
        conn_online: Optional[bool] = None,
    ) -> None:
        if mic_live is not None:
            self._mic_live = bool(mic_live)
        if camera_live is not None:
            self._camera_live = bool(camera_live)
        if gesture_label is not None:
            self._gesture_label = gesture_label[:36]
        if ai_status is not None:
            self._ai_status = ai_status[:28]
        if auth_unlocked is not None:
            self._auth_unlocked = bool(auth_unlocked)
        if conn_online is not None:
            self._conn_online = bool(conn_online)
        self._canvas.update()

    def set_animations_active(self, active: bool) -> None:
        self._animations_enabled = bool(active)
        if active and not self._timer.isActive():
            self._timer.start()
        elif not active and self._timer.isActive():
            self._timer.stop()

    def cleanup(self) -> None:
        """Stop timers and release OpenGL/canvas resources cleanly on exit."""
        self._animations_enabled = False
        if self._timer.isActive():
            self._timer.stop()
        if hasattr(self._canvas, "makeCurrent"):
            try:
                self._canvas.makeCurrent()
                self._canvas.doneCurrent()
            except Exception:
                pass

    def mouseMoveEvent(self, event) -> None:
        if self.width() > 0 and self.height() > 0:
            nx = (event.position().x() / self.width()) * 2.0 - 1.0
            ny = (event.position().y() / self.height()) * 2.0 - 1.0
            self._target_yaw = nx * 0.28
            self._target_pitch = -ny * 0.22
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._target_yaw = 0.0
        self._target_pitch = 0.0
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def _tick(self) -> None:
        if not self._animations_enabled:
            return
        dt_scale = 30.0 / max(1, self._profile.fps)

        if self._materialize_t < 1.0:
            self._materialize_t = min(1.0, self._materialize_t + 0.045 * dt_scale)

        step = 1.45 * dt_scale
        if self._state in {"THINKING", "EXECUTING"}:
            step *= 2.4
        elif self._state in {"LISTENING", "SPEAKING", "GESTURE", "EMERGENCY_STOP"}:
            step *= 1.65
        elif self._state == "CAMERA_VISION":
            step *= 1.35
        elif self._state == "LOCKED":
            step *= 0.2

        if self._profile.reduce_motion:
            step = 0.0
        self._phase = (self._phase + step) % 36000.0

        # Smooth camera orbit parallax interpolation
        self._cam_yaw = self._cam_yaw * 0.88 + self._target_yaw * 0.12
        self._cam_pitch = self._cam_pitch * 0.88 + self._target_pitch * 0.12

        if self._state != "LISTENING":
            self._rms *= 0.86

        pulse = 0.5 + 0.5 * math.sin(math.radians(self._phase * 2.0))
        if self._state == "LOCKED":
            target_e = 0.14
        elif self._state == "EMERGENCY_STOP":
            target_e = 0.90 if int(self._phase / 15.0) % 2 == 0 else 0.30
        elif self._state == "ERROR":
            target_e = 0.70 if int(self._phase / 14.0) % 3 != 0 else 0.25
        elif self._state == "LISTENING":
            target_e = max(0.30, min(1.0, self._rms if self._rms > 0.05 else 0.32 + 0.35 * pulse))
        elif self._state == "SPEAKING":
            synth = 0.42 + 0.44 * abs(math.sin(math.radians(self._phase * 3.1)))
            target_e = max(synth, self._rms)
        elif self._state in {"THINKING", "EXECUTING"}:
            target_e = 0.48 + 0.34 * pulse
        elif self._state in {"CAMERA_VISION", "GESTURE"}:
            target_e = 0.42 + 0.30 * pulse
        else:
            target_e = 0.18 + 0.16 * pulse

        self._smooth_energy = self._smooth_energy * 0.78 + target_e * 0.22

        # Advance expanding sonic shockwaves
        next_waves: List[float] = []
        for wv in self._shockwaves:
            nw = wv + 0.045 * dt_scale
            if nw <= 1.85:
                next_waves.append(nw)
        self._shockwaves = next_waves

        self.frameTicked.emit()
        self._canvas.update()

    def _render_holo_scene(self, painter: QPainter, w: float, h: float) -> None:
        if w < 10 or h < 10:
            return
        preset = self._quality_preset
        primary, secondary, tertiary, state_label = self._state_styles.get(self._state, self._state_styles["IDLE"])
        energy = self._smooth_energy
        phase_rad = math.radians(self._phase)
        mat = 1.0 - (1.0 - self._materialize_t) ** 3

        cx, cy = w / 2.0, h / 2.0 - (10.0 if not self._immersive_mode else 4.0)
        center = QPointF(cx, cy)
        min_dim = min(w, h)
        sphere_r = max(46.0, min_dim * (0.195 if self._immersive_mode else 0.235) * mat * (1.0 + 0.05 * energy))

        # 1. Deep Obsidian Atmospheric Background (clean on QOpenGLWidget + frameless window)
        bg = QRadialGradient(center, max(w, h) * 0.75)
        bg.setColorAt(0.0, QColor(10, 22, 42, 255))
        bg.setColorAt(0.45, QColor(6, 11, 22, 255))
        bg.setColorAt(1.0, QColor(4, 7, 13, 255))
        painter.fillRect(QRectF(0.0, 0.0, w, h), bg)

        # Ambient camera motion sway
        idle_yaw = math.sin(phase_rad * 0.22) * 0.07 if not self._profile.reduce_motion else 0.0
        idle_pitch = math.cos(phase_rad * 0.17) * 0.05 if not self._profile.reduce_motion else 0.0
        cyaw = self._cam_yaw + idle_yaw
        cpitch = self._cam_pitch + idle_pitch

        # 2. Background Parallax Starfield
        stars = self._particles.compute_stars(w, h, preset.star_count, phase_rad, cyaw, cpitch)
        painter.setPen(Qt.PenStyle.NoPen)
        for sx, sy, ssz, salpha in stars:
            sc = QColor(195, 225, 255, salpha)
            painter.setBrush(sc)
            painter.drawEllipse(QPointF(sx, sy), ssz, ssz)

        # 3. Radial Ambient Glow Corona
        if preset.enable_bloom and self._profile.show_bloom:
            aura_r = sphere_r * (2.55 + 0.30 * energy)
            aura = QRadialGradient(center, aura_r)
            c1 = QColor(primary)
            c1.setAlpha(int(44 + 62 * energy))
            c2 = QColor(tertiary)
            c2.setAlpha(int(18 + 26 * energy))
            aura.setColorAt(0.0, c1)
            aura.setColorAt(0.42, c2)
            aura.setColorAt(1.0, QColor(0, 0, 0, 0))
            painter.setBrush(aura)
            painter.drawEllipse(center, aura_r, aura_r)

        # 4. Sample & Depth-Sort 3D Orbiting Particles + Energy Streams
        speed_boost = 2.1 if self._state in {"THINKING", "EXECUTING"} else (1.5 if self._state in {"LISTENING", "SPEAKING"} else 1.0)
        if self._profile.reduce_motion:
            speed_boost = 0.0
        orb_pts = self._particles.sample_orbit_particles(
            preset.particle_count,
            sphere_r,
            phase_rad,
            speed_boost,
            radial_offset=0.14 * energy,
            cx=cx,
            cy=cy,
            cam_yaw=cyaw,
            cam_pitch=cpitch,
        )
        back_pts = [item for item in orb_pts if item[0].z >= 0.0]
        front_pts = [item for item in orb_pts if item[0].z < 0.0]

        # Draw inward/outward energy streams behind/around core
        if not self._profile.reduce_motion and self._state != "LOCKED":
            inward = self._state in {"THINKING", "EXECUTING"}
            streams = self._particles.sample_energy_streams(
                preset.stream_particles, sphere_r, phase_rad, inward, cx, cy, cyaw, cpitch
            )
            for p0, p1 in streams:
                sc = QColor(primary if inward else secondary)
                sc.setAlpha(int(42 + 88 * p0.depth_alpha * energy))
                painter.setPen(QPen(sc, 1.3 * p0.scale))
                painter.drawLine(QPointF(p0.x, p0.y), QPointF(p1.x, p1.y))

        # Draw back-hemisphere particles
        self._draw_particle_batch(painter, back_pts, primary, secondary, preset.trail_steps, energy, phase_rad)

        # 5. Back-Hemisphere 3D Tilted Mechanical Rings (z >= 0)
        self._draw_3d_rings(painter, sphere_r, cx, cy, phase_rad, cyaw, cpitch, primary, secondary, energy, mat, hemisphere="back")

        # 6. Multi-Layer 3D Energy Sphere + Geodesic Wireframe + Core Plasma + Fresnel Glass
        self._draw_3d_sphere(painter, cx, cy, sphere_r, phase_rad, cyaw, cpitch, primary, secondary, tertiary, energy, preset.wireframe_steps)

        # 7. State Shockwaves & Specialized Holographic Core Reticles
        self._draw_state_reticles(painter, cx, cy, sphere_r, phase_rad, primary, secondary, energy)

        # 8. Front-Hemisphere 3D Mechanical Rings (z < 0)
        self._draw_3d_rings(painter, sphere_r, cx, cy, phase_rad, cyaw, cpitch, primary, secondary, energy, mat, hemisphere="front")

        # 9. Front Particles + Dynamic Energy Mesh Connecting Lines
        self._draw_particle_batch(painter, front_pts, primary, secondary, preset.trail_steps, energy, phase_rad)
        if preset.max_links > 0 and len(front_pts) > 4:
            self._draw_particle_links(painter, front_pts, primary, preset.max_links, sphere_r)

        # 10. Peripheral Circular Holographic HUD & Live System Gauges (always tied to real data)
        self._draw_radial_hud(painter, w, h, cx, cy, sphere_r, phase_rad, primary, secondary, state_label, mat)

    def _draw_particle_batch(
        self,
        painter: QPainter,
        pts: List[Tuple],
        primary: QColor,
        secondary: QColor,
        trail_steps: int,
        energy: float,
        phase_rad: float,
    ) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        for proj, sz, role in pts:
            col = QColor(primary if role == 0 else (secondary if role == 1 else self._silver))
            alpha = int(max(18, min(235, proj.depth_alpha * (115 + 115 * energy))))
            col.setAlpha(alpha)
            rad = max(0.8, sz * proj.scale * (0.9 + 0.3 * energy))
            if trail_steps > 1 and not self._profile.reduce_motion:
                col_t = QColor(col)
                col_t.setAlpha(alpha // 3)
                painter.setPen(QPen(col_t, max(0.8, rad * 0.85)))
                dx = math.cos(phase_rad) * rad * 1.4
                dy = math.sin(phase_rad) * rad * 1.4
                painter.drawLine(QPointF(proj.x, proj.y), QPointF(proj.x - dx, proj.y - dy))
                painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(col)
            painter.drawEllipse(QPointF(proj.x, proj.y), rad, rad)

    def _draw_particle_links(self, painter: QPainter, front_pts: List[Tuple], primary: QColor, max_links: int, sphere_r: float) -> None:
        link_col = QColor(primary)
        link_col.setAlpha(38)
        painter.setPen(QPen(link_col, 0.8))
        max_dist = sphere_r * 0.42
        max_d2 = max_dist * max_dist
        drawn = 0
        sample = front_pts[: min(48, len(front_pts))]
        n = len(sample)
        for i in range(n):
            p1 = sample[i][0]
            for j in range(i + 1, min(i + 8, n)):
                p2 = sample[j][0]
                dx = p1.x - p2.x
                dy = p1.y - p2.y
                if dx * dx + dy * dy <= max_d2:
                    painter.drawLine(QPointF(p1.x, p1.y), QPointF(p2.x, p2.y))
                    drawn += 1
                    if drawn >= max_links:
                        return

    def _draw_3d_rings(
        self,
        painter: QPainter,
        sphere_r: float,
        cx: float,
        cy: float,
        phase_rad: float,
        cyaw: float,
        cpitch: float,
        primary: QColor,
        secondary: QColor,
        energy: float,
        mat: float,
        hemisphere: str,
    ) -> None:
        speed_scale = 2.0 if self._state in {"THINKING", "EXECUTING"} else (0.15 if self._state == "LOCKED" else 1.0)
        if self._profile.reduce_motion:
            speed_scale = 0.0

        for idx, desc in enumerate(DEFAULT_HOLO_RINGS):
            rr = sphere_r * desc.radius_mult * (0.65 + 0.35 * mat) * (1.0 + 0.03 * energy)
            tx = desc.tilt_x + math.sin(phase_rad * desc.speed_precess + idx) * 0.14
            ty = desc.tilt_y + math.cos(phase_rad * desc.speed_precess * 0.8 + idx) * 0.12
            rz = phase_rad * desc.speed_z * speed_scale

            base_col = QColor(primary if desc.color_role == "primary" else (secondary if desc.color_role == "secondary" else self._silver))

            for start_deg, span_deg in desc.segments:
                steps = max(8, int(span_deg / 6))
                path = QPainterPath()
                prev_ok = False
                last_proj = None
                for s in range(steps + 1):
                    ang = math.radians(start_deg + (span_deg * s / steps))
                    x0, y0 = rr * math.cos(ang), rr * math.sin(ang)
                    rx, ry, rzz = rotate_xyz(x0, y0, 0.0, tx, ty, rz)
                    proj = project_point(rx, ry, rzz, cx, cy, cam_yaw=cyaw, cam_pitch=cpitch)
                    in_hemi = (proj.z >= 0.0) if hemisphere == "back" else (proj.z < 0.0)
                    if in_hemi:
                        pt = QPointF(proj.x, proj.y)
                        if not prev_ok:
                            path.moveTo(pt)
                            prev_ok = True
                        else:
                            path.lineTo(pt)
                        last_proj = proj
                    else:
                        prev_ok = False

                if last_proj is not None:
                    c_seg = QColor(base_col)
                    base_alpha = 72 if hemisphere == "back" else int(155 + 85 * energy)
                    c_seg.setAlpha(max(24, min(245, int(base_alpha * last_proj.depth_alpha))))
                    painter.setPen(QPen(c_seg, desc.stroke_width * last_proj.scale, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawPath(path)

                    # Caliper precision ticks along front rings
                    if desc.has_ticks and hemisphere == "front" and self._profile.show_ticks:
                        tick_ang = math.radians(start_deg + span_deg * 0.5)
                        p_in = rotate_xyz((rr - 5.0) * math.cos(tick_ang), (rr - 5.0) * math.sin(tick_ang), 0.0, tx, ty, rz)
                        p_out = rotate_xyz((rr + 6.0) * math.cos(tick_ang), (rr + 6.0) * math.sin(tick_ang), 0.0, tx, ty, rz)
                        pr_in = project_point(*p_in, cx=cx, cy=cy, cam_yaw=cyaw, cam_pitch=cpitch)
                        pr_out = project_point(*p_out, cx=cx, cy=cy, cam_yaw=cyaw, cam_pitch=cpitch)
                        painter.setPen(QPen(QColor(255, 255, 255, 165), 1.4))
                        painter.drawLine(QPointF(pr_in.x, pr_in.y), QPointF(pr_out.x, pr_out.y))

    def _draw_3d_sphere(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        sphere_r: float,
        phase_rad: float,
        cyaw: float,
        cpitch: float,
        primary: QColor,
        secondary: QColor,
        tertiary: QColor,
        energy: float,
        wire_steps: int,
    ) -> None:
        center = QPointF(cx, cy)

        # Outer translucent refractive glass shell
        shell = QRadialGradient(QPointF(cx - sphere_r * 0.28, cy - sphere_r * 0.30), sphere_r * 1.25)
        c_hi = QColor(secondary)
        c_hi.setAlpha(85)
        c_rim = QColor(primary)
        c_rim.setAlpha(int(65 + 75 * energy))
        shell.setColorAt(0.0, c_hi)
        shell.setColorAt(0.55, QColor(9, 18, 36, 215))
        shell.setColorAt(0.90, QColor(5, 10, 20, 235))
        shell.setColorAt(1.0, c_rim)

        painter.setPen(QPen(QColor(200, 235, 255, 78), 1.25))
        painter.setBrush(shell)
        painter.drawEllipse(center, sphere_r, sphere_r)

        # 3D Rotating Geodesic Wireframe Mesh inside the glass shell
        if wire_steps >= 10:
            wire_col = QColor(primary)
            wire_col.setAlpha(int(36 + 38 * energy))
            painter.setPen(QPen(wire_col, 0.9))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            spin_y = phase_rad * 0.55 if not self._profile.reduce_motion else 0.0
            for lat_deg in (-48, -16, 16, 48):
                lat = math.radians(lat_deg)
                r_lat = sphere_r * 0.92 * math.cos(lat)
                y_lat = sphere_r * 0.92 * math.sin(lat)
                path = QPainterPath()
                for k in range(wire_steps + 1):
                    lon = (k / wire_steps) * math.pi * 2.0 + spin_y
                    x0, z0 = r_lat * math.cos(lon), r_lat * math.sin(lon)
                    rx, ry, rz = rotate_xyz(x0, y_lat, z0, 0.25, 0.0, 0.15)
                    pr = project_point(rx, ry, rz, cx, cy, cam_yaw=cyaw, cam_pitch=cpitch)
                    if k == 0:
                        path.moveTo(pr.x, pr.y)
                    else:
                        path.lineTo(pr.x, pr.y)
                painter.drawPath(path)

        # Pulsating Multi-Lobe Inner Volumetric Plasma Core
        core_r = sphere_r * (0.43 + 0.21 * energy)
        lobes = 6 if self._state in {"LISTENING", "SPEAKING"} else 4
        morph = 0.0 if (self._profile.reduce_motion or self._state == "LOCKED") else (0.06 + 0.15 * energy)
        cpath = QPainterPath()
        pts_n = 36
        for i in range(pts_n + 1):
            ang = (i / pts_n) * math.pi * 2.0
            wave = math.sin(ang * lobes + phase_rad * 2.6) * math.cos(ang * 2.0 - phase_rad * 1.4)
            rr = core_r * (1.0 + morph * wave)
            pt = QPointF(cx + rr * math.cos(ang), cy + rr * math.sin(ang))
            if i == 0:
                cpath.moveTo(pt)
            else:
                cpath.lineTo(pt)

        plasma = QRadialGradient(center, core_r * 1.3)
        plasma.setColorAt(0.0, QColor(245, 253, 255, int(205 + 48 * energy)))
        cp = QColor(primary)
        cp.setAlpha(int(180 + 60 * energy))
        ct = QColor(tertiary)
        ct.setAlpha(0)
        plasma.setColorAt(0.45, cp)
        plasma.setColorAt(1.0, ct)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(plasma)
        painter.drawPath(cpath)

        # Fresnel specular glass reflection on upper-left lens quadrant
        sheen = QRadialGradient(QPointF(cx - sphere_r * 0.36, cy - sphere_r * 0.36), sphere_r * 0.56)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 72))
        sheen.setColorAt(0.55, QColor(255, 255, 255, 14))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setBrush(sheen)
        painter.drawEllipse(center, sphere_r * 0.96, sphere_r * 0.96)

    def _draw_state_reticles(
        self,
        painter: QPainter,
        cx: float,
        cy: float,
        sphere_r: float,
        phase_rad: float,
        primary: QColor,
        secondary: QColor,
        energy: float,
    ) -> None:
        center = QPointF(cx, cy)

        # Outward acoustic / state shockwaves
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for wv in self._shockwaves:
            wr = sphere_r * (1.0 + wv)
            wc = QColor(primary)
            wc.setAlpha(max(0, int(190 * (1.0 - wv / 1.85))))
            painter.setPen(QPen(wc, 1.8))
            painter.drawEllipse(center, wr, wr)

        # Listening / Speaking 3D radial audio frequency ring
        if self._state in {"LISTENING", "SPEAKING"}:
            bars = 44
            amp_base = max(0.18, self._rms if self._state == "LISTENING" else energy * 0.75)
            bar_col = QColor(primary)
            bar_col.setAlpha(185)
            painter.setPen(QPen(bar_col, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            for b in range(bars):
                ang = (b / bars) * math.pi * 2.0 + phase_rad * 0.4
                ripple = 0.35 + 0.65 * abs(math.sin(ang * 5.0 + phase_rad * 4.2))
                r0 = sphere_r * 1.07
                r1 = r0 + sphere_r * 0.22 * amp_base * ripple
                painter.drawLine(
                    QPointF(cx + r0 * math.cos(ang), cy + r0 * math.sin(ang)),
                    QPointF(cx + r1 * math.cos(ang), cy + r1 * math.sin(ang)),
                )

        # Executing real backend task progress arc
        if self._state == "EXECUTING" and self._task_progress is not None:
            arc_r = sphere_r * 1.16
            rect = QRectF(cx - arc_r, cy - arc_r, arc_r * 2.0, arc_r * 2.0)
            painter.setPen(QPen(QColor(255, 255, 255, 32), 3.0))
            painter.drawEllipse(rect)
            painter.setPen(QPen(QColor(THEME.cyan), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(rect, 90 * 16, -int((self._task_progress / 100.0) * 360 * 16))

        # Camera Vision optical iris blades + scan sweep
        if self._state == "CAMERA_VISION":
            scan_y = cy + math.sin(phase_rad * 2.0) * (sphere_r * 0.75)
            half_w = math.sqrt(max(0.0, (sphere_r * 0.92) ** 2 - (scan_y - cy) ** 2))
            painter.setPen(QPen(QColor("#C084FC"), 2.0))
            painter.drawLine(QPointF(cx - half_w, scan_y), QPointF(cx + half_w, scan_y))

        # Gesture hand-tracking crosshair
        if self._state == "GESTURE":
            gx = cx + math.cos(phase_rad * 1.3) * (sphere_r * 0.35)
            gy = cy + math.sin(phase_rad * 1.7) * (sphere_r * 0.25)
            painter.setPen(QPen(QColor(THEME.green), 1.6))
            painter.drawEllipse(QPointF(gx, gy), 9.0, 9.0)
            painter.drawLine(QPointF(gx - 14, gy), QPointF(gx + 14, gy))
            painter.drawLine(QPointF(gx, gy - 14), QPointF(gx, gy + 14))

        # Security Locked octagonal shield
        if self._state == "LOCKED":
            oct_path = QPainterPath()
            rr = sphere_r * 0.74
            for i in range(9):
                ang = math.radians(i * 45.0 + 22.5)
                pt = QPointF(cx + rr * math.cos(ang), cy + rr * math.sin(ang))
                oct_path.moveTo(pt) if i == 0 else oct_path.lineTo(pt)
            painter.setPen(QPen(QColor(THEME.red), 2.2))
            painter.setBrush(QColor(60, 10, 18, 95))
            painter.drawPath(oct_path)

    def _draw_radial_hud(
        self,
        painter: QPainter,
        w: float,
        h: float,
        cx: float,
        cy: float,
        sphere_r: float,
        phase_rad: float,
        primary: QColor,
        secondary: QColor,
        state_label: str,
        mat: float,
    ) -> None:
        # Outer radial calibration ring
        hud_r = sphere_r * (2.05 if self._immersive_mode else 1.88)
        ring_col = QColor(primary)
        ring_col.setAlpha(46)
        painter.setPen(QPen(ring_col, 1.0, Qt.PenStyle.DashLine))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), hud_r, hud_r)

        if self._profile.show_ticks and mat > 0.7:
            tick_col = QColor(self._silver)
            tick_col.setAlpha(75)
            painter.setPen(QPen(tick_col, 1.0))
            for deg in range(0, 360, 15):
                ang = math.radians(deg) + phase_rad * 0.05
                in_r = hud_r - (5.0 if deg % 45 == 0 else 2.5)
                painter.drawLine(
                    QPointF(cx + in_r * math.cos(ang), cy + in_r * math.sin(ang)),
                    QPointF(cx + hud_r * math.cos(ang), cy + hud_r * math.sin(ang)),
                )

        # Core state label cleanly positioned under sphere
        painter.setFont(self._label_font)
        lbl_col = QColor(primary)
        lbl_col.setAlpha(230)
        painter.setPen(lbl_col)
        label_txt = state_label
        if self._state == "EXECUTING" and self._task_progress is not None:
            label_txt = f"{state_label}  {self._task_progress}%"
        elif self._state == "GESTURE" and self._gesture_label:
            label_txt = self._gesture_label.upper()
        painter.drawText(QRectF(0.0, cy + sphere_r * 1.48, w, 24.0), Qt.AlignmentFlag.AlignCenter, label_txt)

        # Circular Holographic System Gauges driven by real SystemMonitorService data
        gauges = build_hud_gauges(self._telemetry)
        gauge_r = 30.0 if self._immersive_mode else 21.0
        if self._immersive_mode:
            offset_x = min(w * 0.36, sphere_r * 2.55)
            positions = [
                (cx - offset_x, cy - 95.0),
                (cx - offset_x, cy + 5.0),
                (cx - offset_x, cy + 105.0),
                (cx + offset_x, cy - 50.0),
                (cx + offset_x, cy + 55.0),
            ]
        else:
            dx = min(w * 0.38, sphere_r * 2.15)
            dy = min(h * 0.33, sphere_r * 1.48)
            positions = [
                (cx - dx, cy - dy),
                (cx + dx, cy - dy),
                (cx - dx, cy + dy * 0.86),
                (cx + dx, cy + dy * 0.86),
            ]
            gauges = gauges[:4]  # CPU, RAM, DISK, BATT cleanly tucked in corners without crowding

        role_colors = {
            "cyan": QColor(THEME.cyan),
            "blue": QColor(THEME.electric_blue),
            "green": QColor(THEME.green),
            "amber": QColor(THEME.amber),
            "red": QColor(THEME.red),
        }
        for datum, (gx, gy) in zip(gauges, positions):
            if gx - gauge_r < 8 or gx + gauge_r > w - 8 or gy - gauge_r < 8 or gy + gauge_r > h - 8:
                continue
            gcol = QColor(role_colors.get(datum.accent_role, primary))
            g_rect = QRectF(gx - gauge_r, gy - gauge_r, gauge_r * 2.0, gauge_r * 2.0)

            painter.setPen(QPen(QColor(255, 255, 255, 26), 2.2))
            painter.setBrush(QColor(8, 14, 24, 155))
            painter.drawEllipse(g_rect)

            g_arc = QColor(gcol)
            g_arc.setAlpha(int(205 * mat))
            painter.setPen(QPen(g_arc, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(g_rect, 90 * 16, -int(datum.fraction * 360 * 16))

            painter.setFont(self._hud_font)
            painter.setPen(QColor(THEME.text_primary))
            painter.drawText(QRectF(gx - gauge_r, gy - 11.0, gauge_r * 2.0, 14.0), Qt.AlignmentFlag.AlignCenter, datum.value_text)
            painter.setFont(self._mono_font)
            painter.setPen(QColor(THEME.text_muted))
            painter.drawText(QRectF(gx - gauge_r, gy + 2.0, gauge_r * 2.0, 12.0), Qt.AlignmentFlag.AlignCenter, datum.label)

        # Top minimalist technical status indicators in Immersive Mode
        if self._immersive_mode:
            painter.setFont(self._mono_font)
            badges = [
                ("CONN: ONLINE" if self._conn_online else "CONN: OFFLINE", THEME.cyan if self._conn_online else THEME.amber),
                (f"AI: {self._ai_status.upper()}", THEME.cyan_soft),
                ("MIC: LIVE" if self._mic_live else "MIC: PAUSED", THEME.green if self._mic_live else THEME.amber),
                ("CAM: LIVE" if self._camera_live else "CAM: STANDBY", "#C084FC" if self._camera_live else THEME.text_muted),
                ("AUTH: UNLOCKED" if self._auth_unlocked else "AUTH: LOCKED", THEME.green if self._auth_unlocked else THEME.red),
            ]
            bx0 = max(24.0, cx - 310.0)
            bw = 120.0
            for idx, (txt, hex_c) in enumerate(badges):
                bx = bx0 + idx * (bw + 6.0)
                if bx + bw > w - 20.0:
                    break
                painter.setPen(QColor(hex_c))
                painter.drawText(QRectF(bx, 12.0, bw, 18.0), Qt.AlignmentFlag.AlignCenter, txt)


HoloCore3DWidget = JarvisOrbWidget
