"""Calls, Recordings, Post-Call AI Classification & Simulator API router."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse

from app.config import RECORDINGS_DIR
from app.database import db
from app.models import SimulateCallRequest
from app.services.crm_sync import sync_call_to_all_crms
from app.services.telephony import finalize_and_process_call, run_simulated_call

router = APIRouter(prefix="/api", tags=["Calls & Recordings"])


@router.get("/calls")
async def list_calls(
    category: str | None = Query(default=None),
    lead_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
):
    return {"calls": db.list_calls(category=category, lead_id=lead_id, limit=limit)}


@router.get("/calls/{call_id}")
async def get_call(call_id: str):
    call = db.get_call(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    lead = db.get_lead(call["lead_id"]) if call.get("lead_id") else None
    return {"call": call, "lead": lead}


@router.post("/calls/simulate")
async def simulate_call(body: SimulateCallRequest):
    """Run a realistic end-to-end multilingual telecall locally (Tenglish/Hinglish/English + WAV + AI classify + CRM push)."""
    try:
        return await run_simulated_call(
            lead_id=body.lead_id,
            campaign_id=body.campaign_id,
            scenario=body.scenario,
            language=body.language,
            push_to_crm=body.push_to_crm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/calls/{call_id}/reclassify")
async def reclassify_call(call_id: str, push_to_crm: bool = Query(default=True)):
    call = db.get_call(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    return await finalize_and_process_call(
        call_id=call_id,
        transcript=call.get("transcript", []),
        duration_seconds=int(call.get("duration_seconds", 0)),
        recording_filename=call.get("recording_path"),
        metrics=call.get("metrics"),
        push_to_crm=push_to_crm,
    )


@router.post("/calls/{call_id}/push-crm")
async def push_call_crm(call_id: str):
    call = db.get_call(call_id)
    if not call:
        raise HTTPException(status_code=404, detail="Call not found")
    logs = await sync_call_to_all_crms(call_id)
    return {"ok": True, "call": db.get_call(call_id), "sync_logs": logs}


@router.get("/recordings/{filename}")
async def serve_recording(filename: str):
    """Stream saved MP3/WAV call recordings for browser playback & CRM links."""
    safe_name = filename.replace("\\", "/").split("/")[-1]
    file_path = RECORDINGS_DIR / safe_name
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Recording not found")
    media_type = "audio/mpeg" if safe_name.endswith(".mp3") else "audio/wav"
    return FileResponse(str(file_path), media_type=media_type, filename=safe_name)
