"""Leads API router: CRUD, CSV import, queue management, and instant dialing."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile

from app.database import db
from app.models import LeadCreate, LeadUpdate
from app.services.lead_ingestion import import_leads_from_csv, ingest_lead_record
from app.services.telephony import initiate_pstn_call

router = APIRouter(prefix="/api/leads", tags=["Leads"])


@router.get("")
async def list_leads(
    source: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    search: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
):
    return {"leads": db.list_leads(source=source, category=category, status=status, search=search, limit=limit)}


@router.post("", status_code=201)
async def create_lead(body: LeadCreate):
    try:
        lead, created = ingest_lead_record(
            full_name=body.full_name,
            phone=body.phone,
            email=body.email,
            company=body.company,
            city=body.city,
            source=body.source,
            source_campaign=body.source_campaign,
            source_form_name=body.source_form_name,
            external_lead_id=body.external_lead_id,
            preferred_language=body.preferred_language,
            notes=body.notes,
            custom_fields=body.custom_fields,
            campaign_id=body.campaign_id,
            auto_call=body.auto_call,
        )
        return {"lead": lead, "created": created}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{lead_id}")
async def get_lead(lead_id: str):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    calls = db.list_calls(lead_id=lead_id, limit=25)
    return {"lead": lead, "calls": calls}


@router.patch("/{lead_id}")
async def update_lead(lead_id: str, body: LeadUpdate):
    lead = db.update_lead(lead_id, body.model_dump(exclude_none=True))
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"lead": lead}


@router.delete("/{lead_id}")
async def delete_lead(lead_id: str):
    if not db.delete_lead(lead_id):
        raise HTTPException(status_code=404, detail="Lead not found")
    return {"deleted": True, "lead_id": lead_id}


@router.post("/{lead_id}/call-now")
async def call_lead_now(lead_id: str):
    lead = db.get_lead(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail="Lead not found")
    if lead.get("dnd"):
        raise HTTPException(status_code=400, detail="Lead is marked Do-Not-Disturb (DND)")
    campaign = db.get_campaign(lead["campaign_id"]) if lead.get("campaign_id") else db.get_default_active_campaign()
    try:
        result = await initiate_pstn_call(lead, campaign)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/import-csv")
async def import_csv_leads(
    file: UploadFile = File(...),
    campaign_id: str | None = Form(default=None),
    auto_call: bool = Form(default=True),
):
    raw = await file.read()
    text = raw.decode("utf-8-sig", errors="replace")
    return import_leads_from_csv(text, campaign_id=campaign_id or None, auto_call=auto_call)
