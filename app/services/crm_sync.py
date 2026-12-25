"""Outbound CRM Push & Synchronization Engine.

Pushes complete post-call intelligence to any configured CRM:
- Full Transcript (Romanized Tenglish/Hinglish + turn-by-turn JSON)
- AI Executive Summary
- Lead Category (WILLING / NOT_WILLING / DIPLOMATIC / CALLBACK_REQUESTED) + Score
- Diplomatic Client Playbook & WhatsApp Follow-Up Draft
- Recording URL & Call Metrics

Supported CRM adapters:
- generic_webhook (n8n, Make, Zapier, Custom REST CRM, or Callora Mock CRM Receiver)
- hubspot (HubSpot CRM v3 Contacts + Notes API)
- zoho (Zoho CRM v6 Leads API)
- leadsquared (LeadSquared India Lead Capture API)
- salesforce (Salesforce REST API)
- google_sheets (Apps Script / Webhook flat row)
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

import httpx

from app.config import settings
from app.database import db


def build_canonical_crm_payload(call: dict[str, Any], lead: dict[str, Any] | None) -> dict[str, Any]:
    """Construct the canonical Callora post-call payload pushed to CRMs."""
    recording_url = call.get("recording_url")
    if not recording_url and call.get("recording_path"):
        recording_url = f"{settings.public_base_url}/api/recordings/{call['recording_path']}"

    return {
        "event": "callora.call.completed",
        "call_id": call["id"],
        "lead_id": call.get("lead_id"),
        "campaign_id": call.get("campaign_id"),
        "direction": call.get("direction", "outbound"),
        "provider": call.get("provider", "browser_live"),
        "started_at": call.get("started_at"),
        "ended_at": call.get("ended_at"),
        "duration_seconds": call.get("duration_seconds", 0),
        "lead": {
            "full_name": (lead or {}).get("full_name", "Unknown Caller"),
            "phone": (lead or {}).get("normalized_phone") or (lead or {}).get("phone", ""),
            "email": (lead or {}).get("email"),
            "company": (lead or {}).get("company"),
            "city": (lead or {}).get("city"),
            "source": (lead or {}).get("source", "direct"),
            "source_campaign": (lead or {}).get("source_campaign"),
            "source_form_name": (lead or {}).get("source_form_name"),
        },
        "classification": {
            "category": call.get("category", "UNCONTACTED"),
            "sub_category": call.get("sub_category", ""),
            "willingness_score": call.get("willingness_score", 0),
            "sentiment": call.get("sentiment", "neutral"),
            "detected_language": call.get("detected_language", "Indian English"),
        },
        "summary": call.get("executive_summary", ""),
        "buying_signals": call.get("buying_signals", []),
        "key_objections": call.get("key_objections", []),
        "next_action": call.get("next_action", ""),
        "diplomatic_playbook": call.get("diplomatic_playbook"),
        "extracted_fields": call.get("extracted_fields", {}),
        "transcript": {
            "text": call.get("transcript_text", ""),
            "turns": call.get("transcript", []),
        },
        "recording": {
            "filename": call.get("recording_path"),
            "url": recording_url,
        },
    }


def _transform_for_provider(provider: str, canonical: dict[str, Any]) -> dict[str, Any]:
    """Adapt canonical payload into provider-specific CRM API schemas."""
    lead = canonical["lead"]
    cls = canonical["classification"]
    rec_url = canonical["recording"].get("url") or ""

    if provider == "hubspot":
        return {
            "properties": {
                "firstname": lead["full_name"].split(" ")[0],
                "lastname": " ".join(lead["full_name"].split(" ")[1:]),
                "phone": lead["phone"],
                "email": lead.get("email") or "",
                "company": lead.get("company") or "",
                "city": lead.get("city") or "",
                "hs_lead_status": cls["category"],
                "callora_category": cls["category"],
                "callora_score": str(cls["willingness_score"]),
                "callora_summary": canonical["summary"],
                "callora_transcript": canonical["transcript"]["text"][:65000],
                "callora_recording_url": rec_url,
                "callora_next_action": canonical["next_action"],
            }
        }

    if provider == "zoho":
        parts = lead["full_name"].split(" ", 1)
        return {
            "data": [
                {
                    "First_Name": parts[0],
                    "Last_Name": parts[1] if len(parts) > 1 else parts[0],
                    "Phone": lead["phone"],
                    "Email": lead.get("email") or "",
                    "Company": lead.get("company") or "Individual",
                    "City": lead.get("city") or "",
                    "Lead_Source": lead.get("source") or "Meta Ads",
                    "Lead_Status": cls["category"],
                    "Description": (
                        f"[Callora AI Summary]\n{canonical['summary']}\n\n"
                        f"Category: {cls['category']} (Score: {cls['willingness_score']}/100)\n"
                        f"Language: {cls['detected_language']}\n"
                        f"Next Action: {canonical['next_action']}\n"
                        f"Recording: {rec_url}\n\n"
                        f"Transcript:\n{canonical['transcript']['text']}"
                    ),
                }
            ]
        }

    if provider == "leadsquared":
        return [
            {"Attribute": "FirstName", "Value": lead["full_name"]},
            {"Attribute": "Phone", "Value": lead["phone"]},
            {"Attribute": "EmailAddress", "Value": lead.get("email") or ""},
            {"Attribute": "Source", "Value": lead.get("source") or "Meta Ads"},
            {"Attribute": "ProspectStage", "Value": cls["category"]},
            {"Attribute": "mx_Callora_Summary", "Value": canonical["summary"]},
            {"Attribute": "mx_Callora_Transcript", "Value": canonical["transcript"]["text"]},
            {"Attribute": "mx_Callora_Recording_URL", "Value": rec_url},
            {"Attribute": "mx_Callora_Score", "Value": str(cls["willingness_score"])},
        ]  # type: ignore[return-value]

    if provider == "salesforce":
        parts = lead["full_name"].split(" ", 1)
        return {
            "FirstName": parts[0],
            "LastName": parts[1] if len(parts) > 1 else parts[0],
            "Phone": lead["phone"],
            "Email": lead.get("email") or "",
            "Company": lead.get("company") or "Individual",
            "LeadSource": lead.get("source") or "Meta Ads",
            "Status": cls["category"],
            "Description": (
                f"Summary: {canonical['summary']}\n"
                f"Score: {cls['willingness_score']}/100 | Language: {cls['detected_language']}\n"
                f"Recording: {rec_url}\n\nTranscript:\n{canonical['transcript']['text']}"
            ),
        }

    if provider == "google_sheets":
        return {
            "call_id": canonical["call_id"],
            "timestamp": canonical["ended_at"] or canonical["started_at"],
            "lead_name": lead["full_name"],
            "phone": lead["phone"],
            "email": lead.get("email") or "",
            "source": lead["source"],
            "language": cls["detected_language"],
            "category": cls["category"],
            "willingness_score": cls["willingness_score"],
            "summary": canonical["summary"],
            "next_action": canonical["next_action"],
            "recording_url": rec_url,
            "transcript": canonical["transcript"]["text"],
        }

    return canonical


async def push_call_to_target(call: dict[str, Any], lead: dict[str, Any] | None, target: dict[str, Any]) -> dict[str, Any]:
    """Push one completed call to a single configured CRM target and log the delivery."""
    canonical = build_canonical_crm_payload(call, lead)
    provider = target.get("provider", "generic_webhook")
    payload = _transform_for_provider(provider, canonical)
    endpoint_url = str(target["endpoint_url"]).strip()

    # In-process fast-path for built-in local Mock CRM Receiver (prevents single-worker self-deadlock)
    if endpoint_url.endswith("/api/crm/mock-receiver"):
        saved = db.record_mock_crm_payload(payload, source_header=f"callora:{target['name']}")
        return db.log_crm_sync(
            {
                "call_id": call["id"],
                "lead_id": call.get("lead_id"),
                "target_id": target["id"],
                "target_name": target["name"],
                "provider": provider,
                "status": "SUCCESS",
                "http_status": 200,
                "payload": payload,
                "response_body": json.dumps({"ok": True, "mock_crm_id": saved["id"]}),
            }
        )

    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": "Callora-CRM-Sync/1.0"}
    headers.update(target.get("headers") or {})

    api_key = target.get("api_key")
    api_secret = target.get("api_secret")
    if api_key:
        if provider in {"hubspot", "salesforce"}:
            headers.setdefault("Authorization", f"Bearer {api_key}")
        elif provider == "zoho":
            headers.setdefault("Authorization", f"Zoho-oauthtoken {api_key}")
        elif provider == "generic_webhook":
            headers.setdefault("X-API-Key", api_key)

    body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if api_secret and provider == "generic_webhook":
        sig = hmac.new(api_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
        headers["X-Callora-Signature"] = f"sha256={sig}"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(endpoint_url, content=body_bytes, headers=headers)
            ok = 200 <= resp.status_code < 300
            return db.log_crm_sync(
                {
                    "call_id": call["id"],
                    "lead_id": call.get("lead_id"),
                    "target_id": target["id"],
                    "target_name": target["name"],
                    "provider": provider,
                    "status": "SUCCESS" if ok else "FAILED",
                    "http_status": resp.status_code,
                    "payload": payload,
                    "response_body": resp.text[:1500],
                    "error_message": None if ok else f"HTTP {resp.status_code}",
                }
            )
    except Exception as exc:
        return db.log_crm_sync(
            {
                "call_id": call["id"],
                "lead_id": call.get("lead_id"),
                "target_id": target["id"],
                "target_name": target["name"],
                "provider": provider,
                "status": "FAILED",
                "http_status": None,
                "payload": payload,
                "response_body": None,
                "error_message": f"{type(exc).__name__}: {exc}",
            }
        )


async def sync_call_to_all_crms(call_id: str) -> list[dict[str, Any]]:
    """Push a completed call to every enabled auto-push CRM target."""
    call = db.get_call(call_id)
    if not call:
        return []
    lead = db.get_lead(call["lead_id"]) if call.get("lead_id") else None
    targets = [
        t for t in db.list_crm_targets(enabled_only=True, include_secrets=True) if t.get("auto_push_on_call_end")
    ]
    if not targets:
        db.update_call(call_id, {"crm_sync_status": "SKIPPED_NO_TARGET"})
        return []

    logs: list[dict[str, Any]] = []
    any_success = False
    any_failed = False
    for target in targets:
        res = await push_call_to_target(call, lead, target)
        logs.append(res)
        if res["status"] == "SUCCESS":
            any_success = True
        else:
            any_failed = True

    final_status = "SYNCED" if (any_success and not any_failed) else ("PARTIAL" if any_success else "FAILED")
    db.update_call(call_id, {"crm_sync_status": final_status})
    return logs
