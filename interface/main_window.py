"""Entry symbol exporting the compact floating JarvisFloatingWindow as JarvisMainWindow."""

from __future__ import annotations

from interface.assistant_window import JarvisFloatingWindow

JarvisMainWindow = JarvisFloatingWindow
JarvisNexusWindow = JarvisFloatingWindow  # Backwards compatibility alias

__all__ = ["JarvisMainWindow", "JarvisFloatingWindow", "JarvisNexusWindow"]
