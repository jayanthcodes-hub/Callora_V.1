"""Campaigns & Auto-Dialer control API router."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from app.database import db
from app.models import CampaignCreate, CampaignUpdate
from app.services.dialer import auto_dialer

router = APIRouter(prefix="/api/campaigns", tags=["Campaigns & Dialer"])


@router.get("")
async def list_campaigns():
    return {"campaigns": db.list_campaigns(), "dialer": auto_dialer.status()}


@router.post("", status_code=201)
async def create_campaign(body: CampaignCreate):
    cmp = db.create_campaign(body.model_dump())
    return {"campaign": cmp}


@router.patch("/{campaign_id}")
async def update_campaign(campaign_id: str, body: CampaignUpdate):
    cmp = db.update_campaign(campaign_id, body.model_dump(exclude_none=True))
    if not cmp:
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"campaign": cmp}


@router.delete("/{campaign_id}")
async def delete_campaign(campaign_id: str):
    if not db.delete_campaign(campaign_id):
        raise HTTPException(status_code=404, detail="Campaign not found")
    return {"deleted": True}


@router.get("/dialer/status")
async def get_dialer_status():
    return auto_dialer.status()


@router.post("/dialer/pause")
async def pause_dialer():
    auto_dialer.set_paused(True)
    return auto_dialer.status()


@router.post("/dialer/resume")
async def resume_dialer():
    auto_dialer.set_paused(False)
    return auto_dialer.status()


@router.post("/dialer/tick")
async def trigger_dialer_tick():
    dispatched = await auto_dialer.tick_once()
    return {"dispatched": dispatched, "dialer": auto_dialer.status()}
