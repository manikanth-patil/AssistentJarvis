"""Pure-Python 3D holographic projection, gimbal rings, particle dynamics & radial gauge math."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class HoloQualityPreset:
    """Graphics resource budget tuned for Windows 11 ARM64 (16 GB RAM)."""

    name: str
    particle_count: int
    star_count: int
    stream_particles: int
    max_links: int
    trail_steps: int
    wireframe_steps: int
    enable_bloom: bool


def get_holo_quality_preset(
    quality: str,
    performance_mode: str = "Balanced",
    reduce_motion: bool = False,
) -> HoloQualityPreset:
    """Resolve concrete 3D particle/shader detail limits from user preferences."""
    if reduce_motion:
        return HoloQualityPreset("Reduced", 32, 40, 8, 0, 1, 10, False)

    perf = (performance_mode or "Balanced").strip().lower()
    q = (quality or "High").strip().lower()

    if perf in {"battery", "battery saver", "low"} or q == "low":
        return HoloQualityPreset("Low", 72, 60, 16, 12, 2, 12, False)
    if q == "medium":
        return HoloQualityPreset("Medium", 180, 120, 28, 36, 3, 16, True)
    if q == "ultra" and perf == "high":
        return HoloQualityPreset("Ultra", 520, 280, 64, 96, 4, 24, True)
    return HoloQualityPreset("High", 320, 190, 44, 60, 3, 20, True)


@dataclass(frozen=True)
class ProjectedPoint:
    """Perspective-projected 3D point with depth scale and fog alpha factor."""

    x: float
    y: float
    z: float
    scale: float
    depth_alpha: float


def rotate_xyz(x: float, y: float, z: float, rx: float, ry: float, rz: float) -> Tuple[float, float, float]:
    """Apply intrinsic XYZ Euler rotation cleanly."""
    if rx:
        cx, sx = math.cos(rx), math.sin(rx)
        y, z = y * cx - z * sx, y * sx + z * cx
    if ry:
        cy, sy = math.cos(ry), math.sin(ry)
        x, z = x * cy + z * sy, -x * sy + z * cy
    if rz:
        cz, sz = math.cos(rz), math.sin(rz)
        x, y = x * cz - y * sz, x * sz + y * cz
    return x, y, z


def project_point(
    x: float,
    y: float,
    z: float,
    cx: float,
    cy: float,
    fov: float = 540.0,
    cam_dist: float = 540.0,
    cam_yaw: float = 0.0,
    cam_pitch: float = 0.0,
) -> ProjectedPoint:
    """Project 3D point into 2D screen space with camera orbit & perspective foreshortening."""
    if cam_pitch or cam_yaw:
        x, y, z = rotate_xyz(x, y, z, cam_pitch, cam_yaw, 0.0)
    denom = max(90.0, cam_dist + z)
    persp = fov / denom
    depth_norm = max(0.18, min(1.0, (cam_dist - z) / (cam_dist * 1.65)))
    return ProjectedPoint(
        x=cx + x * persp,
        y=cy + y * persp,
        z=z,
        scale=persp,
        depth_alpha=depth_norm,
    )


@dataclass
class RingDescriptor:
    """3D tilted mechanical arc-reactor ring specification."""

    radius_mult: float
    tilt_x: float
    tilt_y: float
    speed_z: float
    speed_precess: float
    segments: Tuple[Tuple[float, float], ...]  # (start_deg, span_deg)
    color_role: str  # "primary" | "secondary" | "silver"
    stroke_width: float
    has_ticks: bool = False


DEFAULT_HOLO_RINGS: Tuple[RingDescriptor, ...] = (
    RingDescriptor(
        radius_mult=1.28,
        tilt_x=1.08,
        tilt_y=-0.32,
        speed_z=1.15,
        speed_precess=0.18,
        segments=((0, 76), (92, 54), (168, 92), (274, 62)),
        color_role="primary",
        stroke_width=2.1,
        has_ticks=True,
    ),
    RingDescriptor(
        radius_mult=1.44,
        tilt_x=-0.92,
        tilt_y=0.58,
        speed_z=-0.85,
        speed_precess=-0.22,
        segments=((15, 68), (110, 78), (210, 58), (295, 45)),
        color_role="silver",
        stroke_width=1.7,
        has_ticks=True,
    ),
    RingDescriptor(
        radius_mult=1.60,
        tilt_x=0.45,
        tilt_y=1.04,
        speed_z=0.62,
        speed_precess=0.14,
        segments=((0, 110), (135, 85), (245, 90)),
        color_role="secondary",
        stroke_width=1.4,
        has_ticks=False,
    ),
    RingDescriptor(
        radius_mult=1.74,
        tilt_x=-0.38,
        tilt_y=-0.86,
        speed_z=-0.42,
        speed_precess=-0.10,
        segments=((22, 42), (88, 36), (154, 48), (228, 38), (294, 44)),
        color_role="silver",
        stroke_width=1.2,
        has_ticks=False,
    ),
)


class HoloParticleEngine:
    """Deterministic multi-shell 3D particle + background star + energy stream simulation."""

    def __init__(self, max_particles: int = 520, max_stars: int = 280) -> None:
        # Orbital particle specs: (radius_mult, incl_x, incl_y, base_theta, speed_mult, size, role_idx)
        self._orbit_specs: List[Tuple[float, float, float, float, float, float, int]] = []
        for i in range(max_particles):
            shell = i % 5
            r_mult = 1.06 + shell * 0.19 + ((i * 17) % 100) / 700.0
            ix = math.radians(-75 + (i * 37) % 150)
            iy = math.radians(-65 + (i * 53) % 130)
            theta = math.radians((i * 137.508) % 360.0)
            spd = (0.48 + (i % 7) * 0.16) * (1.0 if i % 2 == 0 else -0.82)
            sz = 1.0 + (i % 4) * 0.55
            role = i % 3
            self._orbit_specs.append((r_mult, ix, iy, theta, spd, sz, role))

        # Background parallax starfield: (nx in [-1, 1], ny in [-1, 1], nz in [0.1, 1.0], size, phase)
        self._stars: List[Tuple[float, float, float, float, float]] = []
        for i in range(max_stars):
            nx = (((i * 73 + 19) % 200) / 100.0) - 1.0
            ny = (((i * 139 + 43) % 200) / 100.0) - 1.0
            nz = 0.25 + ((i * 29) % 75) / 100.0
            sz = 0.8 + (i % 3) * 0.5
            ph = (i * 0.41) % (math.pi * 2.0)
            self._stars.append((nx, ny, nz, sz, ph))

    def compute_stars(self, width: float, height: float, count: int, phase_rad: float, cam_yaw: float, cam_pitch: float) -> List[Tuple[float, float, float, int]]:
        """Return visible 2D parallax star coordinates + radius + alpha."""
        out: List[Tuple[float, float, float, int]] = []
        ox = cam_yaw * 48.0
        oy = cam_pitch * 48.0
        for nx, ny, nz, sz, ph in self._stars[:count]:
            px = (nx * 0.5 + 0.5) * width + ox * (1.0 - nz)
            py = (ny * 0.5 + 0.5) * height + oy * (1.0 - nz)
            twinkle = 0.55 + 0.45 * math.sin(phase_rad * 0.9 + ph)
            alpha = int((28 + 75 * (1.0 - nz)) * twinkle)
            out.append((px, py, sz, alpha))
        return out

    def sample_orbit_particles(
        self,
        count: int,
        base_r: float,
        phase_rad: float,
        speed_boost: float,
        radial_offset: float,
        cx: float,
        cy: float,
        cam_yaw: float,
        cam_pitch: float,
    ) -> List[Tuple[ProjectedPoint, float, int]]:
        """Project active 3D orbiting energy particles around the central sphere."""
        pts: List[Tuple[ProjectedPoint, float, int]] = []
        for r_mult, ix, iy, base_th, spd, sz, role in self._orbit_specs[:count]:
            ang = base_th + phase_rad * spd * speed_boost
            r = base_r * (r_mult + radial_offset)
            x0 = r * math.cos(ang)
            y0 = r * math.sin(ang)
            rx, ry, rz = rotate_xyz(x0, y0, 0.0, ix, iy, 0.0)
            proj = project_point(rx, ry, rz, cx, cy, cam_yaw=cam_yaw, cam_pitch=cam_pitch)
            pts.append((proj, sz, role))
        return pts

    def sample_energy_streams(
        self,
        count: int,
        base_r: float,
        phase_rad: float,
        inward: bool,
        cx: float,
        cy: float,
        cam_yaw: float,
        cam_pitch: float,
    ) -> List[Tuple[ProjectedPoint, ProjectedPoint]]:
        """Return head+tail projected pairs for inward thinking / outward speaking energy streams."""
        streams: List[Tuple[ProjectedPoint, ProjectedPoint]] = []
        for i in range(min(count, len(self._orbit_specs))):
            _, ix, iy, base_th, spd, _, _ = self._orbit_specs[i]
            t = ((phase_rad * 0.55 + i * 0.13) % 1.0)
            u0 = (1.0 - t) if inward else t
            u1 = min(1.0, u0 + 0.12) if inward else max(0.0, u0 - 0.12)
            r0 = base_r * (0.45 + u0 * 1.45)
            r1 = base_r * (0.45 + u1 * 1.45)
            ang = base_th + phase_rad * 0.25 * (1.0 if spd >= 0 else -1.0)
            p0 = rotate_xyz(r0 * math.cos(ang), r0 * math.sin(ang), 0.0, ix, iy, 0.0)
            p1 = rotate_xyz(r1 * math.cos(ang), r1 * math.sin(ang), 0.0, ix, iy, 0.0)
            pr0 = project_point(*p0, cx=cx, cy=cy, cam_yaw=cam_yaw, cam_pitch=cam_pitch)
            pr1 = project_point(*p1, cx=cx, cy=cy, cam_yaw=cam_yaw, cam_pitch=cam_pitch)
            streams.append((pr0, pr1))
        return streams


@dataclass(frozen=True)
class HoloGaugeDatum:
    """Real telemetry datum rendered in circular holographic gauges (never fabricated)."""

    label: str
    value_text: str
    fraction: float  # 0.0 .. 1.0
    accent_role: str  # "cyan" | "blue" | "green" | "amber" | "red"


def build_hud_gauges(telemetry: Optional[Dict[str, object]]) -> List[HoloGaugeDatum]:
    """Convert real SystemMonitorService metrics dict into circular holographic gauge specs."""
    if not telemetry:
        return [
            HoloGaugeDatum("CPU", "N/A", 0.0, "cyan"),
            HoloGaugeDatum("RAM", "N/A", 0.0, "blue"),
            HoloGaugeDatum("DISK", "N/A", 0.0, "cyan"),
            HoloGaugeDatum("BATT", "N/A", 0.0, "green"),
            HoloGaugeDatum("NET", "N/A", 0.0, "blue"),
        ]

    cpu = telemetry.get("cpu_percent")
    ram = telemetry.get("ram_percent")
    disk = telemetry.get("disk_percent")
    batt = telemetry.get("battery_percent")
    net_down = telemetry.get("net_down_kbps")
    net_up = telemetry.get("net_up_kbps")

    def _frac(v: object) -> float:
        return max(0.0, min(1.0, float(v) / 100.0)) if isinstance(v, (int, float)) else 0.0

    cpu_role = "amber" if isinstance(cpu, (int, float)) and cpu >= 80 else "cyan"
    ram_role = "amber" if isinstance(ram, (int, float)) and ram >= 85 else "blue"
    disk_role = "red" if isinstance(disk, (int, float)) and disk >= 90 else "cyan"
    batt_role = "red" if isinstance(batt, (int, float)) and batt <= 20 else "green"

    net_total = (float(net_down or 0.0) + float(net_up or 0.0)) if (net_down is not None or net_up is not None) else None
    net_txt = f"{net_total:.0f} KB/s" if net_total is not None else "N/A"
    net_frac = min(1.0, (net_total / 2048.0)) if net_total is not None else 0.0

    return [
        HoloGaugeDatum("CPU", f"{float(cpu):.0f}%" if isinstance(cpu, (int, float)) else "N/A", _frac(cpu), cpu_role),
        HoloGaugeDatum("RAM", f"{float(ram):.0f}%" if isinstance(ram, (int, float)) else "N/A", _frac(ram), ram_role),
        HoloGaugeDatum("DISK", f"{float(disk):.0f}%" if isinstance(disk, (int, float)) else "N/A", _frac(disk), disk_role),
        HoloGaugeDatum("BATT", f"{float(batt):.0f}%" if isinstance(batt, (int, float)) else "N/A", _frac(batt), batt_role),
        HoloGaugeDatum("NET", net_txt, net_frac, "blue"),
    ]
