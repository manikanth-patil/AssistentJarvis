"""Local RFC 5545 .ics calendar connector confined to user-approved folders."""

from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path
import re
from typing import List, Optional
import uuid

from automation.files import FileManager


@dataclass
class CalendarEvent:
    """Single parsed calendar entry."""

    uid: str
    summary: str
    start: datetime.datetime
    end: datetime.datetime


class LocalCalendarManager:
    """Reads and writes standard .ics calendar events strictly inside approved directories."""

    def __init__(self, file_manager: FileManager) -> None:
        self._files = file_manager

    def _default_ics_path(self) -> Optional[Path]:
        roots = self._files._get_approved_roots()
        if not roots:
            return None
        preferred = next((r for r in roots if r.name.lower() == "documents"), roots[0])
        candidate = preferred / "Calendar" / "jarvis_schedule.ics"
        ok, resolved, _ = self._files.validate_path(str(candidate))
        return resolved if ok else None

    def list_events(self, target_date: Optional[datetime.date] = None) -> tuple[bool, str, List[CalendarEvent]]:
        """List events from approved jarvis_schedule.ics, optionally filtered by date."""
        path = self._default_ics_path()
        if path is None:
            return False, "No approved directory is configured for calendar storage.", []
        if not path.exists():
            return True, "No calendar events scheduled yet.", []

        raw = path.read_text(encoding="utf-8", errors="replace")
        events: List[CalendarEvent] = []
        blocks = re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", raw, flags=re.DOTALL)
        for blk in blocks:
            uid_m = re.search(r"^UID:(.+)$", blk, flags=re.MULTILINE)
            sum_m = re.search(r"^SUMMARY:(.+)$", blk, flags=re.MULTILINE)
            dt_s_m = re.search(r"^DTSTART(?:;[^:]*)?:(\d{8}T\d{6}Z?)$", blk, flags=re.MULTILINE)
            dt_e_m = re.search(r"^DTEND(?:;[^:]*)?:(\d{8}T\d{6}Z?)$", blk, flags=re.MULTILINE)
            if not (sum_m and dt_s_m):
                continue
            start_dt = datetime.datetime.strptime(dt_s_m.group(1).rstrip("Z"), "%Y%m%dT%H%M%S")
            end_dt = (
                datetime.datetime.strptime(dt_e_m.group(1).rstrip("Z"), "%Y%m%dT%H%M%S")
                if dt_e_m
                else (start_dt + datetime.timedelta(minutes=30))
            )
            if target_date is not None and start_dt.date() != target_date:
                continue
            events.append(
                CalendarEvent(
                    uid=(uid_m.group(1).strip() if uid_m else ""),
                    summary=sum_m.group(1).strip(),
                    start=start_dt,
                    end=end_dt,
                )
            )
        events.sort(key=lambda e: e.start)
        if not events:
            label = target_date.strftime("%Y-%m-%d") if target_date else "schedule"
            return True, f"No calendar events found for {label}.", []
        lines = [f"- {e.start.strftime('%Y-%m-%d %I:%M %p').lstrip('0')}: {e.summary}" for e in events[:15]]
        return True, "Upcoming calendar events:\n" + "\n".join(lines), events

    def find_available_slots(self, target_date_text: str = "today", duration_minutes: int = 30) -> tuple[bool, str, List[str]]:
        """Identify conflict-free workday slots (09:00-18:00) around existing calendar events."""
        raw = target_date_text.strip().lower()
        today = datetime.date.today()
        if raw in {"", "today"}:
            day = today
        elif raw == "tomorrow":
            day = today + datetime.timedelta(days=1)
        else:
            parsed = self._parse_event_datetime(target_date_text)
            day = parsed.date() if parsed is not None else today

        ok, msg, events = self.list_events(target_date=day)
        if not ok:
            return False, msg, []

        dur = datetime.timedelta(minutes=max(15, min(240, int(duration_minutes))))
        cursor = datetime.datetime.combine(day, datetime.time(9, 0))
        end_of_day = datetime.datetime.combine(day, datetime.time(18, 0))
        slots: List[str] = []

        for ev in sorted(events, key=lambda e: e.start):
            if ev.start > cursor and (ev.start - cursor) >= dur:
                slots.append(f"{cursor.strftime('%I:%M %p').lstrip('0')} - {ev.start.strftime('%I:%M %p').lstrip('0')}")
            if ev.end > cursor:
                cursor = ev.end
        if end_of_day > cursor and (end_of_day - cursor) >= dur:
            slots.append(f"{cursor.strftime('%I:%M %p').lstrip('0')} - {end_of_day.strftime('%I:%M %p').lstrip('0')}")

        if not slots:
            return True, f"No free {int(dur.total_seconds() // 60)}-minute slots available between 9:00 AM and 6:00 PM on {day}.", []
        return True, f"Available slots on {day.strftime('%A, %b %d')}:\n" + "\n".join(f"- {s}" for s in slots), slots

    def add_event(self, summary: str, start_time_text: str, duration_minutes: int = 30) -> tuple[bool, str]:
        """Append a verified VEVENT to jarvis_schedule.ics after confirmation."""
        cleaned = " ".join(summary.strip().split())
        if not cleaned:
            return False, "Specify an event summary or meeting title."
        start_dt = self._parse_event_datetime(start_time_text)
        if start_dt is None:
            return False, f"Could not parse event time '{start_time_text}'. Use e.g. '2026-12-23 15:00' or 'tomorrow 10:00 AM'."
        end_dt = start_dt + datetime.timedelta(minutes=max(5, min(480, int(duration_minutes))))

        path = self._default_ics_path()
        if path is None:
            return False, "No approved directory is configured for calendar storage."
        path.parent.mkdir(parents=True, exist_ok=True)
        uid = f"{uuid.uuid4().hex}@jarvis.local"
        vevent = (
            "BEGIN:VEVENT\n"
            f"UID:{uid}\n"
            f"DTSTART:{start_dt.strftime('%Y%m%dT%H%M%S')}\n"
            f"DTEND:{end_dt.strftime('%Y%m%dT%H%M%S')}\n"
            f"SUMMARY:{cleaned}\n"
            "END:VEVENT\n"
        )
        if not path.exists():
            content = "BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:-//JARVIS Desktop//EN\n" + vevent + "END:VCALENDAR\n"
        else:
            existing = path.read_text(encoding="utf-8", errors="replace")
            if "END:VCALENDAR" in existing:
                content = existing.replace("END:VCALENDAR", vevent + "END:VCALENDAR", 1)
            else:
                content = existing + "\n" + vevent
        path.write_text(content, encoding="utf-8")
        return True, f"Scheduled '{cleaned}' on {start_dt.strftime('%A, %b %d at %I:%M %p').replace(' 0', ' ')}."

    @staticmethod
    def _parse_event_datetime(raw: str) -> Optional[datetime.datetime]:
        text = " ".join(raw.strip().lower().split())
        now = datetime.datetime.now()
        base_date = now.date()
        if "tomorrow" in text:
            base_date = (now + datetime.timedelta(days=1)).date()
            text = text.replace("tomorrow", "").strip()
        elif "today" in text:
            text = text.replace("today", "").strip()
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %I:%M %p", "%Y-%m-%dT%H:%M"):
            try:
                return datetime.datetime.strptime(raw.strip(), fmt)
            except ValueError:
                pass
        for t_fmt in ("%H:%M", "%I:%M %p", "%I %p"):
            try:
                tm = datetime.datetime.strptime(text.replace("at ", "").strip(), t_fmt).time()
                return datetime.datetime.combine(base_date, tm)
            except ValueError:
                pass
        return None
