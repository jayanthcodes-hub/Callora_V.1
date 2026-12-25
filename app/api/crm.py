"""CRM Targets, Sync Audit Logs, Test Connection & Built-in Local Mock CRM Receiver."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException, Query

from app.database import db
from app.models import CRMTargetCreate, CRMTargetUpdate
from app.services.crm_sync import push_call_to_target

router = APIRouter(prefix="/api/crm", tags=["CRM Integration"])


@router.get("/targets")
async def list_crm_targets():
    return {"targets": db.list_crm_targets()}


@router.post("/targets", status_code=201)
async def create_crm_target(body: CRMTargetCreate):
    target = db.create_crm_target(body.model_dump())
    return {"target": target}


@router.patch("/targets/{target_id}")
async def update_crm_target(target_id: str, body: CRMTargetUpdate):
    target = db.update_crm_target(target_id, body.model_dump(exclude_none=True))
    if not target:
        raise HTTPException(status_code=404, detail="CRM target not found")
    return {"target": target}


@router.delete("/targets/{target_id}")
async def delete_crm_target(target_id: str):
    if not db.delete_crm_target(target_id):
        raise HTTPException(status_code=404, detail="CRM target not found")
    return {"deleted": True}


@router.post("/targets/{target_id}/test")
async def test_crm_target(target_id: str):
    target = db.get_crm_target(target_id, include_secrets=True)
    if not target:
        raise HTTPException(status_code=404, detail="CRM target not found")
    sample_call = {
        "id": "call_test_ping",
        "lead_id": "lead_test_ping",
        "campaign_id": None,
        "direction": "outbound",
        "provider": "test_ping",
        "started_at": "2026-12-24T10:00:00+00:00",
        "ended_at": "2026-12-24T10:01:15+00:00",
        "duration_seconds": 75,
        "category": "DIPLOMATIC",
        "sub_category": "wants_whatsapp_details",
        "willingness_score": 58,
        "sentiment": "hesitant",
        "detected_language": "Tenglish",
        "executive_summary": "Test CRM sync payload from Callora verifying transcript, summary, category, and recording delivery.",
        "buying_signals": ["Asked about pricing"],
        "key_objections": ["Wants to discuss with partner"],
        "next_action": "Send Tenglish WhatsApp overview and follow up in 24h.",
        "diplomatic_playbook": {"sub_type": "wants_whatsapp_details", "strategy": "Send crisp WhatsApp summary."},
        "extracted_fields": {"service_interest": "AI Telecalling"},
        "transcript": [{"role": "assistant", "text": "Hello sir!"}, {"role": "user", "text": "WhatsApp lo pettandi chusthaanu."}],
        "transcript_text": "SRAVANI (AI): Hello sir!\nCALLER: WhatsApp lo pettandi chusthaanu.",
        "recording_path": None,
        "recording_url": "http://127.0.0.1:8000/api/recordings/sample.wav",
    }
    sample_lead = {
        "full_name": "Callora Test Lead",
        "phone": "+919876543210",
        "normalized_phone": "+919876543210",
        "email": "test@callora.local",
        "company": "Demo Pvt Ltd",
        "city": "Hyderabad",
        "source": "meta_ads",
        "source_campaign": "Test Connection",
        "source_form_name": "Instant Form",
    }
    log = await push_call_to_target(sample_call, sample_lead, target)
    return {"ok": log["status"] == "SUCCESS", "sync_log": log}


@router.get("/logs")
async def list_crm_sync_logs(limit: int = Query(default=50, ge=1, le=200)):
    return {"logs": db.list_crm_sync_logs(limit=limit)}


@router.post("/mock-receiver")
async def mock_crm_receiver(
    payload: dict[str, Any],
    x_source: str | None = Header(default="http-webhook", alias="User-Agent"),
):
    """Built-in local Mock CRM endpoint so you can test real CRM pushes immediately."""
    saved = db.record_mock_crm_payload(payload, source_header=x_source)
    return {"ok": True, "received": saved["id"]}


@router.get("/mock-inbox")
async def list_mock_crm_inbox(limit: int = Query(default=30, ge=1, le=100)):
    return {"records": db.list_mock_crm_inbox(limit=limit)}
