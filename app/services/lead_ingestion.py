"""Multi-source Lead Ingestion Engine.

Ingests leads from:
- Meta Ads (Facebook & Instagram Lead Ads webhooks + Graph API fetch)
- Google Ads Lead Form Extensions
- LinkedIn Lead Gen Forms
- Universal Social / Website / Typeform / Tally / WhatsApp forms
- Bulk CSV upload & Manual entry

Normalizes Indian phone numbers to E.164 (+91XXXXXXXXXX), deduplicates,
assigns active campaigns, and queues instant Outpero-style (<30s) callbacks.
"""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import re
from typing import Any

import httpx

from app.config import settings
from app.database import db

_NON_DIGIT_RE = re.compile(r"\D+")


def normalize_phone(raw_phone: str, default_country_code: str = "91") -> str:
    """Normalize phone numbers to E.164 (defaulting 10-digit Indian numbers to +91)."""
    if not raw_phone:
        return ""
    cleaned = raw_phone.strip()
    has_plus = cleaned.startswith("+")
    digits = _NON_DIGIT_RE.sub("", cleaned)
    if not digits:
        return ""
    if has_plus:
        return f"+{digits}"
    if len(digits) == 10:
        return f"+{default_country_code}{digits}"
    if len(digits) == 11 and digits.startswith("0"):
        return f"+{default_country_code}{digits[1:]}"
    if len(digits) == 12 and digits.startswith(default_country_code):
        return f"+{digits}"
    return f"+{digits}"


def verify_meta_signature(raw_body: bytes, signature_header: str | None) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC if META_APP_SECRET is configured."""
    secret = settings.meta_app_secret
    if not secret:
        return True  # Signature verification skipped in local dev when secret unset
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip())


def _extract_from_field_list(field_data: list[dict[str, Any]]) -> dict[str, Any]:
    """Flatten Meta/Typeform/Tally field arrays into a key->value dict."""
    flat: dict[str, Any] = {}
    for item in field_data:
        name = str(item.get("name") or item.get("column_id") or item.get("label") or item.get("key") or "").strip().lower()
        values = item.get("values")
        if isinstance(values, list) and values:
            val = values[0]
        else:
            val = item.get("string_value") or item.get("value") or item.get("text") or ""
        if name and val is not None and str(val).strip():
            flat[name] = str(val).strip()
    return flat


def _pick_first(mapping: dict[str, Any], keys: list[str], default: str = "") -> str:
    lower_map = {str(k).lower().strip(): v for k, v in mapping.items()}
    for k in keys:
        val = lower_map.get(k)
        if val is not None and str(val).strip():
            return str(val).strip()
    return default


def ingest_lead_record(
    *,
    full_name: str,
    phone: str,
    source: str,
    email: str | None = None,
    company: str | None = None,
    city: str | None = None,
    source_campaign: str | None = None,
    source_form_name: str | None = None,
    external_lead_id: str | None = None,
    preferred_language: str = "auto",
    notes: str | None = None,
    custom_fields: dict[str, Any] | None = None,
    campaign_id: str | None = None,
    auto_call: bool = True,
) -> tuple[dict[str, Any], bool]:
    """Validate, normalize, attach campaign, and persist a lead into SQLite."""
    norm = normalize_phone(phone)
    if not norm or len(_NON_DIGIT_RE.sub("", norm)) < 7:
        raise ValueError(f"Invalid phone number: {phone!r}")

    resolved_campaign_id = campaign_id
    should_queue = auto_call
    if not resolved_campaign_id:
        default_cmp = db.get_default_active_campaign()
        if default_cmp:
            resolved_campaign_id = default_cmp["id"]
            should_queue = auto_call and bool(default_cmp.get("auto_dial_new_leads", True))

    return db.create_or_upsert_lead(
        {
            "full_name": (full_name or "Social Lead").strip(),
            "phone": phone.strip(),
            "normalized_phone": norm,
            "email": email,
            "company": company,
            "city": city,
            "source": source,
            "source_campaign": source_campaign,
            "source_form_name": source_form_name,
            "external_lead_id": external_lead_id,
            "preferred_language": preferred_language or "auto",
            "notes": notes or "",
            "custom_fields": custom_fields or {},
            "campaign_id": resolved_campaign_id,
            "auto_call": should_queue,
        }
    )


async def fetch_meta_lead_details(leadgen_id: str) -> dict[str, Any] | None:
    """Fetch full lead fields from Meta Graph API using META_PAGE_ACCESS_TOKEN."""
    token = settings.meta_page_access_token
    if not token or not leadgen_id:
        return None
    url = f"https://graph.facebook.com/v22.0/{leadgen_id}"
    params = {
        "fields": "created_time,id,ad_id,ad_name,adset_name,campaign_name,form_id,platform,field_data",
        "access_token": token,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(url, params=params)
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        return None
    return None


async def parse_and_ingest_meta_webhook(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Handle both official Meta Leadgen webhook envelopes AND direct test payloads."""
    ingested: list[dict[str, Any]] = []

    # Case A: Official Meta webhook structure: { object: "page", entry: [{ changes: [{ field: "leadgen", value: {...} }] }] }
    entries = payload.get("entry")
    if isinstance(entries, list):
        for entry in entries:
            for change in entry.get("changes", []) or []:
                val = change.get("value") or {}
                leadgen_id = str(val.get("leadgen_id") or "")
                field_data = val.get("field_data")

                # If Meta only sent leadgen_id (standard production behavior), fetch from Graph API
                if not field_data and leadgen_id:
                    graph_data = await fetch_meta_lead_details(leadgen_id)
                    if graph_data:
                        val = {**val, **graph_data}
                        field_data = graph_data.get("field_data")

                flat = _extract_from_field_list(field_data) if isinstance(field_data, list) else val
                phone = _pick_first(flat, ["phone_number", "phone", "mobile", "whatsapp", "contact_number"])
                if not phone:
                    continue
                first = _pick_first(flat, ["first_name"])
                last = _pick_first(flat, ["last_name"])
                full_name = _pick_first(flat, ["full_name", "name"], default=f"{first} {last}".strip() or "Meta Lead")
                platform = str(val.get("platform") or "").lower()
                source = "instagram_ads" if "ig" in platform or "insta" in platform else "meta_ads"

                lead, _ = ingest_lead_record(
                    full_name=full_name,
                    phone=phone,
                    email=_pick_first(flat, ["email", "email_address"]) or None,
                    company=_pick_first(flat, ["company_name", "company", "business_name"]) or None,
                    city=_pick_first(flat, ["city", "location", "state"]) or None,
                    source=source,
                    source_campaign=str(val.get("campaign_name") or val.get("ad_name") or "Meta Lead Ad"),
                    source_form_name=str(val.get("form_name") or val.get("form_id") or "Meta Instant Form"),
                    external_lead_id=leadgen_id or None,
                    preferred_language=_pick_first(flat, ["preferred_language", "language"], default="auto"),
                    custom_fields=flat,
                )
                db.log_webhook_event(source, payload, event_type="meta_leadgen", lead_id=lead["id"])
                ingested.append(lead)
        if ingested:
            return ingested

    # Case B: Simplified / Direct Meta or Zapier payload
    flat = _extract_from_field_list(payload["field_data"]) if isinstance(payload.get("field_data"), list) else payload
    phone = _pick_first(flat, ["phone_number", "phone", "mobile", "whatsapp"])
    if phone:
        platform = str(payload.get("platform") or payload.get("source") or "meta_ads").lower()
        source = "instagram_ads" if "insta" in platform or "ig" in platform else "meta_ads"
        lead, _ = ingest_lead_record(
            full_name=_pick_first(flat, ["full_name", "name"], default="Meta Lead"),
            phone=phone,
            email=_pick_first(flat, ["email"]) or None,
            company=_pick_first(flat, ["company_name", "company"]) or None,
            city=_pick_first(flat, ["city", "location"]) or None,
            source=source,
            source_campaign=str(payload.get("campaign_name") or payload.get("ad_name") or "Meta Lead Ad"),
            source_form_name=str(payload.get("form_name") or "Meta Instant Form"),
            external_lead_id=str(payload.get("leadgen_id") or payload.get("id") or "") or None,
            preferred_language=_pick_first(flat, ["preferred_language", "language"], default="auto"),
            custom_fields=flat,
        )
        db.log_webhook_event(source, payload, event_type="meta_leadgen_direct", lead_id=lead["id"])
        ingested.append(lead)

    return ingested


def parse_and_ingest_google_ads_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse Google Ads Lead Form Extension webhook payload."""
    columns = payload.get("user_column_data")
    flat = _extract_from_field_list(columns) if isinstance(columns, list) else payload
    phone = _pick_first(flat, ["phone_number", "phone", "mobile"])
    if not phone:
        raise ValueError("Google Ads payload missing PHONE_NUMBER")

    full_name = _pick_first(flat, ["full_name", "name"], default="Google Ads Lead")
    lead, _ = ingest_lead_record(
        full_name=full_name,
        phone=phone,
        email=_pick_first(flat, ["email"]) or None,
        company=_pick_first(flat, ["company_name", "company"]) or None,
        city=_pick_first(flat, ["city", "region"]) or None,
        source="google_ads",
        source_campaign=str(payload.get("campaign_id") or payload.get("campaign_name") or "Google Lead Form"),
        source_form_name=str(payload.get("form_id") or "Google Ads Form"),
        external_lead_id=str(payload.get("lead_id") or "") or None,
        preferred_language=_pick_first(flat, ["preferred_language", "language"], default="auto"),
        custom_fields=flat,
    )
    db.log_webhook_event("google_ads", payload, event_type="google_lead_form", lead_id=lead["id"])
    return lead


def parse_and_ingest_linkedin_webhook(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse LinkedIn Lead Gen Form webhook or Zapier/Make payload."""
    answers = payload.get("answers") or (payload.get("formResponse") or {}).get("answers")
    if isinstance(answers, list):
        flat: dict[str, Any] = {}
        for ans in answers:
            q = str(ans.get("questionId") or ans.get("name") or ans.get("label") or "").lower()
            v = (ans.get("answerDetails") or {}).get("textQuestionAnswer", {}).get("answer") or ans.get("value") or ""
            if q and v:
                flat[q] = str(v).strip()
    else:
        flat = payload

    phone = _pick_first(flat, ["phone_number", "phone", "phonenumber", "mobile"])
    if not phone:
        raise ValueError("LinkedIn payload missing phone number")
    first = _pick_first(flat, ["first_name", "firstname"])
    last = _pick_first(flat, ["last_name", "lastname"])
    full_name = _pick_first(flat, ["full_name", "name"], default=f"{first} {last}".strip() or "LinkedIn Lead")

    lead, _ = ingest_lead_record(
        full_name=full_name,
        phone=phone,
        email=_pick_first(flat, ["email", "emailaddress", "work_email"]) or None,
        company=_pick_first(flat, ["company", "company_name", "companyname"]) or None,
        city=_pick_first(flat, ["city", "location"]) or None,
        source="linkedin_ads",
        source_campaign=str(payload.get("campaignName") or payload.get("campaign_name") or "LinkedIn Lead Gen"),
        source_form_name=str(payload.get("formName") or payload.get("form_name") or "LinkedIn Form"),
        external_lead_id=str(payload.get("id") or payload.get("leadId") or "") or None,
        preferred_language=_pick_first(flat, ["preferred_language", "language"], default="auto"),
        custom_fields=flat,
    )
    db.log_webhook_event("linkedin_ads", payload, event_type="linkedin_lead_gen", lead_id=lead["id"])
    return lead


def parse_and_ingest_universal_form(source: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Parse Typeform, Tally, Website HTML forms, WhatsApp forms, Zapier/Make JSON."""
    flat: dict[str, Any] = dict(payload)

    # Typeform format
    if isinstance(payload.get("form_response"), dict):
        fr = payload["form_response"]
        for ans in fr.get("answers", []) or []:
            ref = str((ans.get("field") or {}).get("ref") or (ans.get("field") or {}).get("id") or "").lower()
            val = ans.get("phone_number") or ans.get("email") or ans.get("text") or (ans.get("choice") or {}).get("label")
            if ref and val:
                flat[ref] = str(val)
            elif ans.get("phone_number"):
                flat["phone"] = str(ans["phone_number"])
            elif ans.get("email"):
                flat["email"] = str(ans["email"])

    # Tally format
    if isinstance(payload.get("data"), dict) and isinstance(payload["data"].get("fields"), list):
        flat.update(_extract_from_field_list(payload["data"]["fields"]))

    phone = _pick_first(flat, ["phone", "phone_number", "mobile", "whatsapp", "contact", "tel"])
    if not phone:
        raise ValueError("Form submission missing a phone/mobile number")

    full_name = _pick_first(flat, ["full_name", "name", "customer_name", "lead_name"], default="Form Lead")
    clean_source = source.strip().lower() or "website_form"

    lead, _ = ingest_lead_record(
        full_name=full_name,
        phone=phone,
        email=_pick_first(flat, ["email", "email_address"]) or None,
        company=_pick_first(flat, ["company", "company_name", "business"]) or None,
        city=_pick_first(flat, ["city", "location"]) or None,
        source=clean_source,
        source_campaign=_pick_first(flat, ["utm_campaign", "campaign_name", "source_campaign"], default=clean_source),
        source_form_name=_pick_first(flat, ["form_name", "form_title", "page_title"], default=f"{clean_source} form"),
        external_lead_id=_pick_first(flat, ["submission_id", "lead_id", "id"]) or None,
        preferred_language=_pick_first(flat, ["preferred_language", "language"], default="auto"),
        notes=_pick_first(flat, ["message", "notes", "requirement"]) or None,
        custom_fields=flat,
    )
    db.log_webhook_event(clean_source, payload, event_type="universal_form", lead_id=lead["id"])
    return lead


def import_leads_from_csv(csv_text: str, campaign_id: str | None = None, auto_call: bool = True) -> dict[str, Any]:
    """Bulk import leads from CSV string with flexible column headers."""
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    created_count = 0
    updated_count = 0
    errors: list[str] = []
    imported: list[dict[str, Any]] = []

    for idx, row in enumerate(reader, start=2):
        norm_row = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        phone = _pick_first(norm_row, ["phone", "phone_number", "mobile", "whatsapp", "contact"])
        name = _pick_first(norm_row, ["full_name", "name", "lead_name", "customer"])
        if not phone:
            errors.append(f"Row {idx}: missing phone")
            continue
        try:
            lead, created = ingest_lead_record(
                full_name=name or f"Lead {idx}",
                phone=phone,
                email=_pick_first(norm_row, ["email", "email_address"]) or None,
                company=_pick_first(norm_row, ["company", "company_name", "business"]) or None,
                city=_pick_first(norm_row, ["city", "location"]) or None,
                source=_pick_first(norm_row, ["source"], default="csv_import"),
                source_campaign=_pick_first(norm_row, ["campaign", "source_campaign"], default="CSV Bulk Import"),
                source_form_name="CSV Upload",
                preferred_language=_pick_first(norm_row, ["language", "preferred_language"], default="auto"),
                notes=_pick_first(norm_row, ["notes", "comments"]) or None,
                campaign_id=campaign_id,
                auto_call=auto_call,
            )
            if created:
                created_count += 1
            else:
                updated_count += 1
            imported.append(lead)
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")

    return {
        "created": created_count,
        "updated": updated_count,
        "errors": errors,
        "leads": imported,
    }
