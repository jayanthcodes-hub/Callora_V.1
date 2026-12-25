"""Background Async Auto-Dialer Worker (Outpero-style instant & scheduled calling).

Continuously polls SQLite for QUEUED / RETRY_SCHEDULED leads (e.g. fresh Meta Ads
submissions), verifies TRAI India calling hours (Asia/Kolkata), respects DND and
retry caps, and automatically dispatches calls.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import settings
from app.database import db
from app.services.telephony import initiate_pstn_call

IST = timezone(timedelta(hours=5, minutes=30))


class AutoDialerWorker:
    def __init__(self) -> None:
        self.running = False
        self.paused = not settings.auto_dialer_enabled
        self._task: asyncio.Task | None = None
        self.total_dispatched = 0
        self.last_tick_at: str | None = None
        self.last_error: str | None = None

    def is_within_calling_window(self, campaign: dict[str, Any] | None = None) -> bool:
        if not settings.respect_trai_hours:
            return True
        now_ist = datetime.now(IST)
        start_h = int((campaign or {}).get("calling_start_hour", 9))
        end_h = int((campaign or {}).get("calling_end_hour", 21))
        return start_h <= now_ist.hour < end_h

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self.running = True
        self._task = asyncio.create_task(self._loop(), name="callora-auto-dialer")

    async def stop(self) -> None:
        self.running = False
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def set_paused(self, paused: bool) -> None:
        self.paused = paused

    async def tick_once(self) -> int:
        """Process one batch of due leads immediately (also callable manually from API)."""
        self.last_tick_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        due_leads = db.get_due_leads_for_dialer(limit=3)
        dispatched = 0
        for lead in due_leads:
            campaign = db.get_campaign(lead["campaign_id"]) if lead.get("campaign_id") else db.get_default_active_campaign()
            max_retries = int((campaign or {}).get("max_retries", 3))
            if int(lead.get("attempts", 0)) >= max_retries:
                db.update_lead(lead["id"], {"status": "COMPLETED", "next_call_at": None})
                continue
            if not self.is_within_calling_window(campaign):
                continue
            try:
                db.update_lead(lead["id"], {"status": "DIALING"})
                await initiate_pstn_call(lead, campaign)
                self.total_dispatched += 1
                dispatched += 1
            except Exception as exc:
                self.last_error = f"{type(exc).__name__}: {exc}"
                delay_m = int((campaign or {}).get("retry_delay_minutes", 60))
                retry_at = (datetime.now(timezone.utc) + timedelta(minutes=delay_m)).replace(microsecond=0).isoformat()
                db.update_lead(
                    lead["id"],
                    {
                        "status": "RETRY_SCHEDULED",
                        "next_call_at": retry_at,
                        "attempts": int(lead.get("attempts", 0)) + 1,
                    },
                )
        return dispatched

    async def _loop(self) -> None:
        while self.running:
            if not self.paused:
                with contextlib.suppress(Exception):
                    await self.tick_once()
            await asyncio.sleep(settings.auto_dialer_poll_seconds)

    def status(self) -> dict[str, Any]:
        return {
            "running": self.running,
            "paused": self.paused,
            "provider": settings.telephony_provider,
            "poll_seconds": settings.auto_dialer_poll_seconds,
            "respect_trai_hours": settings.respect_trai_hours,
            "total_dispatched": self.total_dispatched,
            "last_tick_at": self.last_tick_at,
            "last_error": self.last_error,
        }


auto_dialer = AutoDialerWorker()
