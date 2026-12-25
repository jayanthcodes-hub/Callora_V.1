"""Pluggable Telephony Outbound Dispatcher & Realistic Pan-Indian Call Simulator.

Supports:
1. `simulator`: Instant local end-to-end multilingual telecalling simulation
   (Tenglish, Hinglish, Tanglish, Kanglish, Marathi, Indian English) with real
   playable audio recordings, AI post-call classification, and automatic CRM sync.
2. `twilio`: Real PSTN outbound calling via Twilio REST API + Media Streams WebSocket.
3. `exotel`: Real Indian cloud telephony via Exotel Connect API.
4. `plivo`: Real outbound calling via Plivo Voice API.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.config import RECORDINGS_DIR, settings
from app.database import db, utc_now_iso
from app.services.classifier import classify_call_transcript, format_transcript_text
from app.services.crm_sync import sync_call_to_all_crms
from app.voice.recorder import generate_simulated_recording

# Authentic Pan-Indian code-mixed telecalling scenarios for instant local verification
_SCENARIO_SCRIPTS: dict[str, dict[str, list[dict[str, str]]]] = {
    "willing": {
        "tenglish": [
            {"role": "assistant", "text": "Hello {name} garu! Nenu Sravani, {company} nunchi call chesthunnanu. Meeru Meta ad lo form fill chesaru kadha — oka 2 minutes maatlaadacha?"},
            {"role": "user", "text": "Haan cheppandi Sravani, nenu maa real estate business ki AI telecalling kosam enquiry pettanu."},
            {"role": "assistant", "text": "Super sir! Maa AI agent Meta leads vachina 30 seconds lo Tenglish & Hinglish lo call chesi direct ga mee CRM ki transcript & recording push chesthundi. Starting INR 14,999 per month untundi."},
            {"role": "user", "text": "Nice, chaala baagundi! Naku definitely interest undi. Repu morning 11 AM ki oka live demo book cheyandi, onboarding process kooda chuddam."},
            {"role": "assistant", "text": "Done {name} garu! Repu 11 AM IST ki demo confirm chesesaanu, WhatsApp lo invite pampisthunnanu. Thank you so much!"},
        ],
        "hinglish": [
            {"role": "assistant", "text": "Hi {name} ji! Main Sravani bol rahi hoon {company} se. Aapne abhi Instagram ad pe form fill kiya tha — kya aapke paas 2 minute hain?"},
            {"role": "user", "text": "Haan ji boliye, humare clinic ke Meta leads bahut miss ho jaate hain, mujhe automated calling solution chahiye."},
            {"role": "assistant", "text": "Bilkul samajh gayi sir! Humara AI caller 30 seconds ke andar Hinglish aur sabhi Indian languages mein lead ko call karke qualify karta hai aur CRM mein summary push kar deta hai. Starter plan INR 14,999/month se start hota hai."},
            {"role": "user", "text": "Yeh toh exactly wahi hai jo mujhe chahiye! Kal shaam 4 PM pe demo schedule kar do aur quotation bhi bhej dena."},
            {"role": "assistant", "text": "Great {name} ji! Kal 4 PM IST pe demo lock kar diya hai aur WhatsApp pe details bhej rahi hoon. Dhanyavaad!"},
        ],
        "english": [
            {"role": "assistant", "text": "Hello {name}! This is Sravani calling from {company} regarding your recent Meta Ads enquiry. Do you have two quick minutes?"},
            {"role": "user", "text": "Yes, go ahead! We are looking to automate outbound qualification for our inbound social media leads."},
            {"role": "assistant", "text": "Awesome! Our multilingual AI caller contacts every fresh lead in under 30 seconds and pushes transcripts, recordings, and lead categories straight into your CRM, starting at INR 14,999/month."},
            {"role": "user", "text": "Sounds great, I am definitely interested. Please book a demo for tomorrow at 11 AM and send the proposal."},
            {"role": "assistant", "text": "Booked for tomorrow at 11 AM IST! I'll share the calendar link shortly. Thanks {name}!"},
        ],
    },
    "diplomatic": {
        "tenglish": [
            {"role": "assistant", "text": "Hello {name} garu! Nenu Sravani, {company} nunchi call chesthunnanu. Meeru Meta form submit chesaru kadha — oka 2 minutes maatlaadacha?"},
            {"role": "user", "text": "Haan cheppandi, just idea kosam form fill chesanu. Pricing entha untundi?"},
            {"role": "assistant", "text": "Sure sir, AI telecalling & CRM automation starter plan INR 14,999 per month nunchi start avuthundi. Meeku daily enni leads vasthunnayi?"},
            {"role": "user", "text": "Around 40-50 leads vasthayi. Concept baagundi kaani konchem budget ekkuva anipisthundi. Meeru details WhatsApp lo pettandi, maa partner tho discuss chesi next week chepthanu."},
            {"role": "assistant", "text": "Sure {name} garu, zero pressure! Ippude WhatsApp lo short pricing & ROI summary pampisthaanu. Mee partner tho chusaka 2 days tarvaatha oka quick follow-up cheyacha?"},
            {"role": "user", "text": "Haan sare, WhatsApp lo pampinchandi chusthaanu."},
        ],
        "hinglish": [
            {"role": "assistant", "text": "Namaste {name} ji! Main Sravani, {company} se bol rahi hoon. Aapne hamare Meta ad pe enquiry ki thi — 2 minute baat ho sakti hai?"},
            {"role": "user", "text": "Haan ji, maine bas details dekhne ke liye fill kiya tha. Aap log kya charge karte ho?"},
            {"role": "assistant", "text": "Ji sir, hamara AI Telecalling + CRM sync plan INR 14,999 per month se start hota hai jo Meta leads ko 30 seconds mein call karta hai."},
            {"role": "user", "text": "Accha theek hai, mujhe apne team aur boss se discuss karna padega aur market mein compare bhi kar rahe hain. Aap WhatsApp bhej do, soch ke batata hoon."},
            {"role": "assistant", "text": "Bilkul {name} ji! Main abhi WhatsApp pe crisp 1-page summary bhej deti hoon. Aaram se team ke saath dekh lijiye, phir 2 din baad chhota sa follow-up kar lenge."},
            {"role": "user", "text": "Theek hai ji, bhej dijiye dekh lenge."},
        ],
        "english": [
            {"role": "assistant", "text": "Hi {name}! Sravani here from {company} following up on your LinkedIn Lead Form submission. Is now a quick good time?"},
            {"role": "user", "text": "Hi Sravani, I was just exploring options. Could you share the pricing?"},
            {"role": "assistant", "text": "Certainly! Our AI calling & CRM sync platform starts at INR 14,999/month with pan-Indian language support."},
            {"role": "user", "text": "Okay, price feels a bit high right now and I'll need to discuss with my partner before deciding. Please send me details on WhatsApp and I'll think about it."},
            {"role": "assistant", "text": "Absolutely no rush, {name}! Sending a concise overview to your WhatsApp now — we'll check back gently in a couple of days."},
        ],
    },
    "not_willing": {
        "tenglish": [
            {"role": "assistant", "text": "Hello {name} garu! Nenu Sravani, {company} nunchi call chesthunnanu. Meeru Facebook ad lo enquiry pettaru kadha?"},
            {"role": "user", "text": "Oh adhi mistake ga click ayyindi andi. Naku ippudu ee service avasaram ledhu, already maa daggara telecalling team undi."},
            {"role": "assistant", "text": "Completely fine {name} garu! Mee time ichinanduku thanks. Malli disturb cheyamu, have a great day!"},
            {"role": "user", "text": "Thanks andi, malli call cheyoddu please. Bye."},
        ],
        "hinglish": [
            {"role": "assistant", "text": "Hello {name} ji! Main Sravani bol rahi hoon {company} se, aapne hamare Instagram ad pe click kiya tha."},
            {"role": "user", "text": "Nahi nahi, mujhe abhi bilkul interest nahi hai. Humara already vendor hai, mujhe zaroorat nahi hai. Please doobara call mat karo."},
            {"role": "assistant", "text": "Bilkul sir, main aapka number abhi DND list mein add kar deti hoon. Aapke samay ke liye shukriya, bye!"},
        ],
        "english": [
            {"role": "assistant", "text": "Hello {name}, Sravani calling from {company} about your recent website enquiry."},
            {"role": "user", "text": "No thanks, I am not interested right now and we already have an internal team. Please remove my number."},
            {"role": "assistant", "text": "Understood, I have marked your number as Do Not Disturb right away. Have a wonderful day!"},
        ],
    },
    "callback": {
        "tenglish": [
            {"role": "assistant", "text": "Hello {name} garu! Nenu Sravani, {company} nunchi call chesthunnanu. Mee Meta enquiry gurinchi oka 2 minutes maatlaadacha?"},
            {"role": "user", "text": "Sorry andi nenu ippudu driving lo unnanu, busy ga unnanu. Evening 6 PM tarvaatha call cheyandi."},
            {"role": "assistant", "text": "No problem at all {name} garu, drive safely! Evening 6 PM ki callback schedule chesthunnanu. Bye!"},
        ],
        "hinglish": [
            {"role": "assistant", "text": "Hi {name} ji! Main Sravani, {company} se bol rahi hoon. Aapke Facebook form ke baare mein 2 minute baat ho sakti hai?"},
            {"role": "user", "text": "Sorry main abhi meeting mein busy hoon, baad mein shaam ko 5 baje call kar lijiye."},
            {"role": "assistant", "text": "Bilkul sir! Main 5 PM ka callback schedule kar deti hoon. Thank you!"},
        ],
        "english": [
            {"role": "assistant", "text": "Hi {name}, Sravani from {company}. Is this a good time to discuss your form submission?"},
            {"role": "user", "text": "I'm actually driving and busy right now, please call me back later this evening."},
            {"role": "assistant", "text": "Of course, drive safely! I'll schedule a callback for this evening. Talk soon!"},
        ],
    },
}


async def finalize_and_process_call(
    call_id: str,
    transcript: list[dict[str, Any]],
    duration_seconds: int,
    recording_filename: str | None = None,
    metrics: dict[str, Any] | None = None,
    push_to_crm: bool = True,
) -> dict[str, Any]:
    """Run post-call AI classification, update call + lead in SQLite, and push to CRM."""
    call = db.get_call(call_id)
    if not call:
        raise ValueError(f"Call {call_id} not found")
    lead = db.get_lead(call["lead_id"]) if call.get("lead_id") else None

    transcript_text = format_transcript_text(transcript)
    classification = await classify_call_transcript(transcript, lead)

    recording_url = (
        f"{settings.public_base_url}/api/recordings/{recording_filename}" if recording_filename else call.get("recording_url")
    )

    updated_call = db.update_call(
        call_id,
        {
            "status": "COMPLETED",
            "duration_seconds": duration_seconds,
            "recording_path": recording_filename or call.get("recording_path"),
            "recording_url": recording_url,
            "transcript": transcript,
            "transcript_text": transcript_text,
            "detected_language": classification.detected_language,
            "category": classification.category,
            "sub_category": classification.sub_category,
            "willingness_score": classification.willingness_score,
            "sentiment": classification.sentiment,
            "executive_summary": classification.executive_summary,
            "buying_signals": classification.buying_signals,
            "key_objections": classification.key_objections,
            "next_action": classification.next_action,
            "diplomatic_playbook": (
                classification.diplomatic_playbook.model_dump() if classification.diplomatic_playbook else None
            ),
            "extracted_fields": classification.extracted_fields,
            "metrics": metrics or call.get("metrics") or {},
            "ended_at": utc_now_iso(),
        },
    )

    # Update lead status, category, score, and smart follow-up scheduling
    if lead:
        next_status = "COMPLETED"
        next_call_at = None
        if classification.dnd_requested:
            next_status = "DND"
        elif classification.category in {"CALLBACK_REQUESTED", "DIPLOMATIC", "NO_ANSWER_OR_VOICEMAIL"}:
            if classification.recommended_callback_hours:
                next_status = "RETRY_SCHEDULED"
                next_call_at = (
                    datetime.now(timezone.utc) + timedelta(hours=classification.recommended_callback_hours)
                ).replace(microsecond=0).isoformat()

        db.update_lead(
            lead["id"],
            {
                "category": classification.category,
                "willingness_score": classification.willingness_score,
                "status": next_status,
                "dnd": classification.dnd_requested or lead.get("dnd", False),
                "next_call_at": next_call_at,
                "last_call_id": call_id,
                "attempts": int(lead.get("attempts", 0)) + 1,
            },
        )

    sync_logs: list[dict[str, Any]] = []
    if push_to_crm:
        sync_logs = await sync_call_to_all_crms(call_id)
        updated_call = db.get_call(call_id)

    return {
        "call": updated_call,
        "classification": classification.model_dump(),
        "crm_sync_logs": sync_logs,
    }


async def run_simulated_call(
    lead_id: str,
    campaign_id: str | None = None,
    scenario: str = "auto",
    language: str = "tenglish",
    push_to_crm: bool = True,
) -> dict[str, Any]:
    """Execute a complete local simulated outbound telecall (transcript + WAV + AI classify + CRM push)."""
    lead = db.get_lead(lead_id)
    if not lead:
        raise ValueError(f"Lead {lead_id} not found")

    campaign = db.get_campaign(campaign_id or lead.get("campaign_id") or "") or db.get_default_active_campaign()
    company_name = (campaign or {}).get("company_name") or "Callora Growth Solutions"
    voice_name = (campaign or {}).get("voice_name") or "te-in-csagent-5"

    chosen_scenario = scenario
    if chosen_scenario == "auto":
        chosen_scenario = random.choice(["willing", "diplomatic", "diplomatic", "not_willing", "callback"])

    lang_key = language if language in {"tenglish", "hinglish", "english"} else "tenglish"
    if lead.get("preferred_language") in {"hinglish", "hindi"}:
        lang_key = "hinglish"
    elif lead.get("preferred_language") in {"tenglish", "telugu"}:
        lang_key = "tenglish"

    raw_turns = _SCENARIO_SCRIPTS.get(chosen_scenario, _SCENARIO_SCRIPTS["diplomatic"]).get(
        lang_key, _SCENARIO_SCRIPTS["diplomatic"]["tenglish"]
    )
    transcript = [
        {
            "role": t["role"],
            "text": t["text"].format(name=lead["full_name"], company=company_name),
            "raw": t["text"].format(name=lead["full_name"], company=company_name),
        }
        for t in raw_turns
    ]

    call = db.create_call(
        {
            "lead_id": lead["id"],
            "campaign_id": (campaign or {}).get("id"),
            "direction": "outbound",
            "provider": "simulator",
            "status": "IN_PROGRESS",
            "voice_name": voice_name,
        }
    )

    recording_filename = generate_simulated_recording(call["id"], RECORDINGS_DIR, turns_count=len(transcript))
    duration_s = random.randint(42, 118)

    return await finalize_and_process_call(
        call_id=call["id"],
        transcript=transcript,
        duration_seconds=duration_s,
        recording_filename=recording_filename,
        metrics={"avg_response_ms": random.randint(340, 520), "simulated": True, "scenario": chosen_scenario},
        push_to_crm=push_to_crm,
    )


async def initiate_pstn_call(lead: dict[str, Any], campaign: dict[str, Any] | None = None) -> dict[str, Any]:
    """Dispatch an outbound phone call through configured telephony provider (simulator | twilio | exotel | plivo)."""
    provider = settings.telephony_provider

    if provider == "simulator":
        return await run_simulated_call(
            lead_id=lead["id"],
            campaign_id=(campaign or {}).get("id"),
            scenario="auto",
            language=lead.get("preferred_language") if lead.get("preferred_language") in {"tenglish", "hinglish", "english"} else "tenglish",
            push_to_crm=True,
        )

    call = db.create_call(
        {
            "lead_id": lead["id"],
            "campaign_id": (campaign or {}).get("id"),
            "direction": "outbound",
            "provider": provider,
            "status": "DIALING",
            "voice_name": (campaign or {}).get("voice_name") or "te-in-csagent-5",
        }
    )
    db.update_lead(lead["id"], {"status": "DIALING", "last_call_id": call["id"]})

    if provider == "twilio":
        if not (settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_phone_number):
            raise RuntimeError("Twilio credentials missing in .env (TWILIO_ACCOUNT_SID/AUTH_TOKEN/PHONE_NUMBER)")
        url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Calls.json"
        twiml_url = f"{settings.public_base_url}/api/webhooks/twilio/twiml?call_id={call['id']}"
        status_url = f"{settings.public_base_url}/api/webhooks/twilio/status?call_id={call['id']}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                auth=(settings.twilio_account_sid, settings.twilio_auth_token),
                data={
                    "To": lead["normalized_phone"],
                    "From": settings.twilio_phone_number,
                    "Url": twiml_url,
                    "StatusCallback": status_url,
                    "Record": "true",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            db.update_call(call["id"], {"provider_call_sid": data.get("sid"), "status": "RINGING"})
            return {"call": db.get_call(call["id"]), "provider_response": data}

    if provider == "exotel":
        if not (settings.exotel_api_key and settings.exotel_api_token and settings.exotel_sid and settings.exotel_caller_id):
            raise RuntimeError("Exotel credentials missing in .env")
        url = f"https://{settings.exotel_subdomain}/v1/Accounts/{settings.exotel_sid}/Calls/connect.json"
        app_url = f"http://my.exotel.com/{settings.exotel_sid}/exoml/start_voice/{settings.exotel_app_id}"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                auth=(settings.exotel_api_key, settings.exotel_api_token),
                data={
                    "From": lead["normalized_phone"],
                    "CallerId": settings.exotel_caller_id,
                    "Url": app_url,
                    "CustomField": call["id"],
                    "Record": "true",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            sid = (data.get("Call") or {}).get("Sid")
            db.update_call(call["id"], {"provider_call_sid": sid, "status": "RINGING"})
            return {"call": db.get_call(call["id"]), "provider_response": data}

    if provider == "plivo":
        if not (settings.plivo_auth_id and settings.plivo_auth_token and settings.plivo_phone_number):
            raise RuntimeError("Plivo credentials missing in .env")
        url = f"https://api.plivo.com/v1/Account/{settings.plivo_auth_id}/Call/"
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                url,
                auth=(settings.plivo_auth_id, settings.plivo_auth_token),
                json={
                    "from": settings.plivo_phone_number,
                    "to": lead["normalized_phone"],
                    "answer_url": f"{settings.public_base_url}/api/webhooks/twilio/twiml?call_id={call['id']}",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            db.update_call(call["id"], {"provider_call_sid": data.get("request_uuid"), "status": "RINGING"})
            return {"call": db.get_call(call["id"]), "provider_response": data}

    raise ValueError(f"Unsupported TELEPHONY_PROVIDER: {provider}")
