"""Inbound Webhooks Router: Meta Lead Ads, Google Ads, LinkedIn, Universal Forms, Twilio TwiML."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response

from app.config import settings
from app.database import db
from app.services.lead_ingestion import (
    parse_and_ingest_google_ads_webhook,
    parse_and_ingest_linkedin_webhook,
    parse_and_ingest_meta_webhook,
    parse_and_ingest_universal_form,
    verify_meta_signature,
)

router = APIRouter(prefix="/api/webhooks", tags=["Webhooks"])


@router.get("/meta")
async def meta_webhook_verify(
    hub_mode: str = Query(default="", alias="hub.mode"),
    hub_verify_token: str = Query(default="", alias="hub.verify_token"),
    hub_challenge: str = Query(default="", alias="hub.challenge"),
):
    """Meta Lead Ads Webhook Verification Handshake."""
    if hub_mode == "subscribe" and hub_verify_token == settings.meta_verify_token:
        return PlainTextResponse(content=hub_challenge, status_code=200)
    raise HTTPException(status_code=403, detail="Meta webhook verification token mismatch")


@router.post("/meta")
async def meta_webhook_receive(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
):
    """Receive Facebook / Instagram Lead Ads webhooks & queue instant AI calling."""
    raw_body = await request.body()
    if not verify_meta_signature(raw_body, x_hub_signature_256):
        raise HTTPException(status_code=403, detail="Invalid Meta X-Hub-Signature-256")
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON payload") from exc

    leads = await parse_and_ingest_meta_webhook(payload)
    return {"ok": True, "source": "meta_ads", "ingested_count": len(leads), "leads": leads}


@router.post("/google-ads")
async def google_ads_webhook_receive(payload: dict[str, Any]):
    """Receive Google Ads Lead Form Extension webhooks."""
    expected_key = settings.google_ads_webhook_key
    incoming_key = str(payload.get("google_key") or "").strip()
    if expected_key and incoming_key and incoming_key != expected_key:
        raise HTTPException(status_code=403, detail="Invalid google_key")
    try:
        lead = parse_and_ingest_google_ads_webhook(payload)
        return {"ok": True, "source": "google_ads", "lead": lead}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/linkedin")
async def linkedin_webhook_receive(payload: dict[str, Any]):
    """Receive LinkedIn Lead Gen Form submissions."""
    try:
        lead = parse_and_ingest_linkedin_webhook(payload)
        return {"ok": True, "source": "linkedin_ads", "lead": lead}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/forms/{source}")
async def universal_form_webhook(
    source: str,
    payload: dict[str, Any],
    x_callora_token: str | None = Header(default=None, alias="X-Callora-Token"),
):
    """Universal webhook for Typeform, Tally, Website forms, WhatsApp forms, Zapier/Make."""
    if settings.universal_webhook_token and x_callora_token != settings.universal_webhook_token:
        raise HTTPException(status_code=403, detail="Invalid X-Callora-Token")
    try:
        lead = parse_and_ingest_universal_form(source, payload)
        return {"ok": True, "source": source, "lead": lead}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/events")
async def list_webhook_events(limit: int = Query(default=40, ge=1, le=200)):
    return {"events": db.list_webhook_events(limit=limit)}


@router.api_route("/twilio/twiml", methods=["GET", "POST"])
async def twilio_twiml_connect(call_id: str = Query(...)):
    """Return TwiML XML that streams live PSTN audio bidirectionally into Callora's Gemini Live bridge."""
    ws_base = settings.public_base_url.replace("https://", "wss://").replace("http://", "ws://")
    stream_url = f"{ws_base}/ws/telephony/twilio/{call_id}"
    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="{stream_url}" />
  </Connect>
</Response>"""
    return Response(content=twiml, media_type="application/xml")


@router.post("/twilio/status")
async def twilio_status_callback(request: Request, call_id: str = Query(...)):
    """Receive Twilio call status updates & recording URLs."""
    form = dict(await request.form())
    status = str(form.get("CallStatus") or "").upper()
    updates: dict[str, Any] = {}
    if status in {"COMPLETED", "BUSY", "NO-ANSWER", "FAILED", "CANCELED"}:
        updates["status"] = "COMPLETED" if status == "COMPLETED" else status.replace("-", "_")
    if form.get("CallDuration"):
        updates["duration_seconds"] = int(form["CallDuration"])
    if form.get("RecordingUrl"):
        updates["recording_url"] = f"{form['RecordingUrl']}.mp3"
    if updates:
        db.update_call(call_id, updates)
    return {"ok": True}
