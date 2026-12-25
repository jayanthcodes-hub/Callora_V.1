"""Callora FastAPI Application — REST APIs, Live Multilingual Voice WebSocket,
Twilio Media Streams Telephony WebSocket, Auto-Dialer Lifespan, and Local Dashboard.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import time
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from google.genai import types
from pydantic import BaseModel

from app.api import calls, campaigns, crm, leads, webhooks
from app.config import LOGS_DIR, RECORDINGS_DIR, ROOT_DIR, WEB_DIR, load_yaml_config, settings
from app.database import db
from app.services.dialer import auto_dialer
from app.services.telephony import finalize_and_process_call
from app.voice.audio_health import AudioHealthMonitor
from app.voice.call_state import TelecallState, is_short_acknowledgement
from app.voice.g711_codec import pcm16_to_ulaw, resample_pcm16, ulaw_to_pcm16
from app.voice.gemini_live import build_live_connect_config, create_gemini_live_client
from app.voice.indic_transliterator import detect_indian_language, romanize_indic_text
from app.voice.recorder import CallRecorder, generate_simulated_recording
from app.voice.tools import execute_live_tool

PHONE_MASK_RE = re.compile(r"\b\d{6,}\b")
MAX_RECONNECTS = 3


def _mask_phones(text: str) -> str:
    return PHONE_MASK_RE.sub(lambda m: m.group(0)[:2] + "****" + m.group(0)[-2:], text)


def _percentile(samples: list[int], pct: float) -> int | None:
    if not samples:
        return None
    s = sorted(samples)
    idx = min(len(s) - 1, max(0, int(round((pct / 100.0) * (len(s) - 1)))))
    return s[idx]


def _friendly_live_error(exc: Exception) -> str:
    msg = str(exc)
    if "401" in msg or "API_KEY_INVALID" in msg or "API key" in msg:
        return "Invalid GEMINI_API_KEY. Update Callora/.env and restart the server."
    if "429" in msg or "RESOURCE_EXHAUSTED" in msg or "quota" in msg.lower():
        return "Gemini Live rate limit reached (429). Wait a few seconds and retry."
    if "404" in msg:
        return "Model not found on v1beta. Verify GEMINI_LIVE_MODEL=gemini-live-1 in .env."
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return "Timed out connecting to Gemini Live API. Check internet access and retry."
    return f"Voice session error: {type(exc).__name__}: {msg[:140]}"


def _bootstrap_defaults() -> None:
    """Ensure a ready-to-use default campaign & local Mock CRM target exist on first boot."""
    cfg = load_yaml_config()
    company_cfg = cfg.get("company", {})
    if not db.list_campaigns():
        db.create_campaign(
            {
                "name": "Meta & Social Leads — Instant Pan-Indian AI Callback",
                "description": "Calls fresh Facebook, Instagram, Google, and LinkedIn leads in Tenglish, Hinglish, and all Indian languages within 30 seconds.",
                "company_name": company_cfg.get("name", "Callora Growth Solutions"),
                "agent_name": company_cfg.get("agent_name", "Sravani"),
                "voice_name": cfg.get("voice", {}).get("default", "te-in-csagent-5"),
                "primary_language": "auto",
                "offer_summary": "AI Telecalling & CRM Automation starting at INR 14,999/month.",
                "script_instructions": (
                    "1. Greet lead warmly referencing the Meta/social form they just submitted.\n"
                    "2. Match their language automatically (prioritize natural Tenglish and Hinglish).\n"
                    "3. Qualify into WILLING (book demo), DIPLOMATIC (handle polite stall + WhatsApp brochure + soft callback), or NOT_WILLING (respect DND)."
                ),
                "auto_dial_new_leads": True,
                "status": "ACTIVE",
            }
        )
    if not db.list_crm_targets():
        db.create_crm_target(
            {
                "name": "Built-in Local Test CRM (Mock Receiver)",
                "provider": "generic_webhook",
                "endpoint_url": settings.default_crm_webhook_url,
                "enabled": True,
                "auto_push_on_call_end": True,
            }
        )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _bootstrap_defaults()
    await auto_dialer.start()
    try:
        yield
    finally:
        await auto_dialer.stop()


app = FastAPI(
    title="Callora — AI Telecalling & Pan-Indian Voice Agent Platform",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(leads.router)
app.include_router(webhooks.router)
app.include_router(campaigns.router)
app.include_router(calls.router)
app.include_router(crm.router)


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "app": "Callora",
        "gemini_configured": bool(settings.gemini_api_key),
        "live_model": settings.gemini_live_model,
        "analysis_model": settings.gemini_analysis_model,
        "telephony_provider": settings.telephony_provider,
        "dialer": auto_dialer.status(),
    }


@app.get("/api/config")
async def get_platform_config():
    cfg = load_yaml_config()
    company = cfg.get("company", {})
    voice = cfg.get("voice", {})
    return {
        "company_name": company.get("name", "Callora Growth Solutions"),
        "agent_name": company.get("agent_name", "Sravani"),
        "default_voice": voice.get("default", "te-in-csagent-5"),
        "voices": voice.get("options", []),
        "supported_languages": cfg.get("supported_languages", []),
        "services": cfg.get("services", []),
        "gemini_configured": bool(settings.gemini_api_key),
        "live_model": settings.gemini_live_model,
        "analysis_model": settings.gemini_analysis_model,
        "telephony_provider": settings.telephony_provider,
        "public_base_url": settings.public_base_url,
        "webhook_urls": {
            "meta_ads": f"{settings.public_base_url}/api/webhooks/meta",
            "google_ads": f"{settings.public_base_url}/api/webhooks/google-ads",
            "linkedin": f"{settings.public_base_url}/api/webhooks/linkedin",
            "universal_form": f"{settings.public_base_url}/api/webhooks/forms/website_form",
            "meta_verify_token": settings.meta_verify_token,
            "google_ads_key": settings.google_ads_webhook_key,
        },
    }


@app.get("/api/dashboard/stats")
async def dashboard_stats():
    stats = db.get_dashboard_stats()
    stats["dialer"] = auto_dialer.status()
    stats["gemini_configured"] = bool(settings.gemini_api_key)
    return stats


class GeminiKeyRequest(BaseModel):
    api_key: str


@app.post("/api/settings/gemini-key")
async def save_gemini_api_key(body: GeminiKeyRequest):
    """Save GEMINI_API_KEY to local .env and activate immediately without restarting the server."""
    key = body.api_key.strip()
    if len(key) < 12 or key == "your_gemini_api_key_here":
        raise HTTPException(status_code=400, detail="Please enter a valid Gemini API key from Google AI Studio.")

    env_path = ROOT_DIR / ".env"
    if not env_path.exists() and (ROOT_DIR / ".env.example").exists():
        env_path.write_text((ROOT_DIR / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    replaced = False
    new_lines: list[str] = []
    for line in lines:
        if line.strip().startswith("GEMINI_API_KEY="):
            new_lines.append(f"GEMINI_API_KEY={key}")
            replaced = True
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"GEMINI_API_KEY={key}")
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    os.environ["GEMINI_API_KEY"] = key
    return {"ok": True, "gemini_configured": True, "live_model": settings.gemini_live_model}


class LocalVoiceTurnRequest(BaseModel):
    user_text: str
    language: str = "tenglish"
    lead_id: str | None = None
    history: list[dict[str, str]] = []


@app.post("/api/voice/local-reply")
async def local_voice_reply(body: LocalVoiceTurnRequest):
    """Conversational Tenglish/Hinglish/English reply endpoint for No-API-Key Browser Speech Mode."""
    text = body.user_text.strip()
    low = text.lower()
    detected = detect_indian_language(text) if text else body.language
    lang = "hinglish" if (body.language == "hinglish" or detected in {"Hinglish", "Hindi"}) else (
        "english" if body.language == "english_in" else "tenglish"
    )
    lead = db.get_lead(body.lead_id) if body.lead_id else None
    name = (lead or {}).get("full_name", "").split(" ")[0] or ("sir" if lang != "hinglish" else "ji")

    should_end = False
    if any(k in low for k in ("bye", "cut", "disconnect", "hang up", "rakho", "vaddu", "not interested", "nahi chahiye")):
        should_end = True
        replies = {
            "tenglish": f"Sare {name} garu, mee time ichinanduku thank you so much! Have a great day, bye!",
            "hinglish": f"Bilkul {name} ji, aapke time ke liye shukriya! Have a great day, bye!",
            "english": f"Understood {name}, thank you for your time! Have a wonderful day, goodbye!",
        }
    elif any(k in low for k in ("whatsapp", "partner", "boss", "think", "chusthaanu", "chepthanu", "soch", "later", "next week", "budget", "high", "ekkuva")):
        replies = {
            "tenglish": f"Sure {name} garu, zero pressure! Ippude mee WhatsApp ki short pricing & ROI summary pampisthaanu. Mee partner tho chusaka 2 days tarvaatha quick follow-up cheyacha?",
            "hinglish": f"Bilkul {name} ji, koi pressure nahi! Main abhi WhatsApp pe crisp pricing aur ROI summary bhej deti hoon. Team se discuss karne ke baad 2 din mein follow-up kar loon?",
            "english": f"Absolutely no rush {name}! I'll send a concise 1-page overview on WhatsApp right now. Would a quick check-in in 48 hours work for you?",
        }
    elif any(k in low for k in ("demo", "book", "interested", "yes", "sure", "start", "tomorrow", "repu", "kal", "schedule")):
        replies = {
            "tenglish": f"Super {name} garu! Repu morning 11 AM IST ki live demo lock cheddama? Mee WhatsApp ki calendar invite pampisthaanu!",
            "hinglish": f"Awesome {name} ji! Kal subah 11 baje IST pe live demo fix kar doon? Main WhatsApp pe invite share kar rahi hoon!",
            "english": f"Fantastic {name}! Shall I lock in a 15-minute live demo for tomorrow at 11 AM IST and send you the invite?",
        }
    elif any(k in low for k in ("price", "cost", "fee", "entha", "kitna", "plan", "charge")):
        replies = {
            "tenglish": f"Maa AI telecalling & CRM automation starter plan INR 14,999 per month nunchi start avuthundi {name} garu. Meeku daily approximately enni Meta leads vasthunnayi?",
            "hinglish": f"Hamara AI telecalling aur CRM automation plan INR 14,999 per month se start hota hai {name} ji. Aapke paas daily roughly kitni Meta ya social leads aati hain?",
            "english": f"Our starter plan starts at INR 14,999 per month including 24/7 multilingual calling and CRM sync. Roughly how many leads do you get daily?",
        }
    else:
        replies = {
            "tenglish": f"Got it {name} garu! Callora mee Meta & Instagram leads vachina 30 seconds lo Tenglish & Hinglish lo call chesi CRM ki transcript, summary & recording push chesthundi. Oka quick demo chuddaama?",
            "hinglish": f"Samajh gayi {name} ji! Callora aapke Meta aur Instagram leads ko 30 seconds mein Hinglish aur sabhi Indian languages mein call karke CRM mein transcript aur recording sync kar deta hai. Kya aap ek quick demo dekhna chahenge?",
            "english": f"Thanks {name}! Callora calls your Meta and social leads within 30 seconds in any Indian language and pushes transcripts, summaries, and recordings straight to your CRM. Would you like a quick demo?",
        }

    return {"reply": replies[lang], "detected_language": detected, "should_end": should_end}


class LocalVoiceFinishRequest(BaseModel):
    lead_id: str | None = None
    language: str = "tenglish"
    direction: str = "outbound"
    duration_seconds: int = 30
    transcript: list[dict[str, Any]]


@app.post("/api/voice/local-finish")
async def local_voice_finish(body: LocalVoiceFinishRequest):
    """Finalize a Free Browser Mic Mode call: save recording, classify, and push to CRM."""
    lead = db.get_lead(body.lead_id) if body.lead_id else None
    campaign = db.get_default_active_campaign()
    call = db.create_call(
        {
            "lead_id": lead["id"] if lead else None,
            "campaign_id": campaign["id"] if campaign else None,
            "direction": body.direction,
            "provider": "browser_speech_free",
            "status": "IN_PROGRESS",
            "voice_name": "browser-speech-tts",
        }
    )
    rec_file = generate_simulated_recording(call["id"], RECORDINGS_DIR, turns_count=max(2, len(body.transcript)))
    return await finalize_and_process_call(
        call_id=call["id"],
        transcript=body.transcript,
        duration_seconds=max(5, body.duration_seconds),
        recording_filename=rec_file,
        metrics={"mode": "browser_speech_free"},
        push_to_crm=True,
    )


# =============================================================================
# LIVE BROWSER VOICE STUDIO WEBSOCKET (Sravani Multilingual Agent + Gemini Live)
# =============================================================================
@app.websocket("/ws/voice")
async def ws_live_voice(ws: WebSocket):
    await ws.accept()
    api_key = settings.gemini_api_key
    if not api_key:
        await ws.send_json(
            {
                "type": "error",
                "message": (
                    "GEMINI_API_KEY is not configured in .env yet. "
                    "Add your free key from https://aistudio.google.com/apikey to use the Live Microphone Voice Studio "
                    "(or use the 'Simulate Call' buttons to test the full pipeline offline!)."
                ),
            }
        )
        await ws.close()
        return

    lead_id = ws.query_params.get("lead_id") or None
    campaign_id = ws.query_params.get("campaign_id") or None
    voice = ws.query_params.get("voice") or None
    language_mode = ws.query_params.get("language") or "auto"
    direction = "inbound" if ws.query_params.get("direction", "outbound").lower() == "inbound" else "outbound"

    lead = db.get_lead(lead_id) if lead_id else None
    campaign = (
        db.get_campaign(campaign_id)
        if campaign_id
        else (db.get_campaign(lead["campaign_id"]) if lead and lead.get("campaign_id") else db.get_default_active_campaign())
    )

    call_record = db.create_call(
        {
            "lead_id": lead["id"] if lead else None,
            "campaign_id": campaign["id"] if campaign else None,
            "direction": direction,
            "provider": "browser_live",
            "status": "IN_PROGRESS",
            "voice_name": voice or (campaign or {}).get("voice_name") or "te-in-csagent-5",
        }
    )
    call_id = call_record["id"]
    if lead:
        db.update_lead(lead["id"], {"status": "IN_CALL", "last_call_id": call_id})

    started_mono = time.monotonic()
    state = TelecallState(
        call_id=call_id,
        lead_id=lead["id"] if lead else None,
        campaign_id=campaign["id"] if campaign else None,
        call_direction=direction,  # type: ignore[arg-type]
    )
    recorder = CallRecorder(call_id=call_id, recordings_dir=RECORDINGS_DIR)
    health = AudioHealthMonitor(expected_sr=24000)

    transcript_log: list[dict[str, Any]] = []
    latency_samples: list[int] = []
    interruption_stop_samples: list[int] = []
    recovery_events: list[dict[str, Any]] = []
    current_turn: dict[str, Any] = {"role": None, "text": "", "raw": ""}
    resumption_handle: str | None = None
    reconnect_count = 0
    caller_ended = False
    greeted = False
    end_after_turn = False
    turn_id = 0

    def _flush_turn(interrupted: bool = False) -> None:
        if current_turn["role"] and current_turn["text"].strip():
            entry: dict[str, Any] = {
                "role": current_turn["role"],
                "text": current_turn["text"].strip(),
                "raw": current_turn["raw"].strip(),
            }
            if interrupted:
                entry["interrupted"] = True
                if current_turn["role"] == "assistant":
                    state.record_interruption()
            elif current_turn["role"] == "assistant":
                state.last_audible_agent_response = current_turn["text"].strip()
            transcript_log.append(entry)
        current_turn["role"] = None
        current_turn["text"] = ""
        current_turn["raw"] = ""

    def _append_log(role: str, raw_text: str, roman_text: str) -> None:
        if current_turn["role"] == role:
            sep = "" if raw_text.startswith((".", ",", "!", "?")) else " "
            current_turn["text"] += sep + roman_text
            current_turn["raw"] += sep + raw_text
        else:
            _flush_turn()
            current_turn["role"] = role
            current_turn["text"] = roman_text
            current_turn["raw"] = raw_text

    async def safe_send_json(payload: dict[str, Any]) -> None:
        with contextlib.suppress(Exception):
            await ws.send_json(payload)

    async def safe_send_bytes(data: bytes) -> None:
        with contextlib.suppress(Exception):
            await ws.send_bytes(data)

    client = create_gemini_live_client(api_key)
    model = settings.gemini_live_model
    await safe_send_json({"type": "call_started", "call_id": call_id})
    await safe_send_json({"type": "status", "state": "connecting"})

    try:
        while not caller_ended:
            live_config = build_live_connect_config(
                voice_name=voice,
                resumption_handle=resumption_handle,
                lead=lead,
                campaign=campaign,
                call_direction=direction,
                language_mode=language_mode,
            )
            awaiting_new_model_audio = False
            user_last_speech_at: float | None = None
            model_audio_started_in_turn = False
            needs_reconnect = False

            async with client.aio.live.connect(model=model, config=live_config) as session:
                state.call_status = "ACTIVE"
                await safe_send_json({"type": "status", "state": "listening"})

                if not greeted:
                    greeted = True
                    lead_name = lead["full_name"] if lead else ""
                    source_label = (lead or {}).get("source", "social media").replace("_", " ")
                    lang_hint = (
                        "in warm natural Tenglish"
                        if language_mode == "tenglish"
                        else (
                            "in warm natural Hinglish"
                            if language_mode == "hinglish"
                            else (
                                f"in natural {language_mode}"
                                if language_mode != "auto"
                                else "in warm natural Tenglish or Hinglish (match caller's language immediately when they speak)"
                            )
                        )
                    )
                    if direction == "outbound":
                        greeting_prompt = (
                            f"Outbound telecall just connected to {lead_name or 'a fresh lead'} from {source_label}. "
                            f"Greet warmly {lang_hint} in 1-2 short natural sentences: introduce yourself, mention their recent enquiry, and ask if they have 2 minutes."
                        )
                    else:
                        greeting_prompt = (
                            f"Inbound call just connected. Greet warmly {lang_hint} in one short sentence and ask how you can help."
                        )
                    await session.send_realtime_input(text=greeting_prompt)

                async def recv_from_gemini() -> None:
                    nonlocal awaiting_new_model_audio, user_last_speech_at, model_audio_started_in_turn
                    nonlocal resumption_handle, needs_reconnect, caller_ended, end_after_turn, turn_id
                    while True:
                        async for response in session.receive():
                            if response.session_resumption_update and response.session_resumption_update.new_handle:
                                resumption_handle = response.session_resumption_update.new_handle

                            if response.go_away:
                                needs_reconnect = True
                                await safe_send_json({"type": "info", "message": "Refreshing voice session seamlessly..."})
                                return

                            if response.tool_call and response.tool_call.function_calls:
                                await safe_send_json({"type": "tool_busy", "busy": True})
                                func_responses = []
                                for fc in response.tool_call.function_calls:
                                    args = dict(fc.args or {})
                                    t_tool = time.perf_counter()
                                    result = execute_live_tool(fc.name, args, lead_id=state.lead_id)
                                    tool_ms = round((time.perf_counter() - t_tool) * 1000, 2)
                                    state.observe_tool(fc.name, args, result)
                                    transcript_log.append(
                                        {"role": "tool", "name": fc.name, "args": args, "tool_ms": tool_ms, "result": result}
                                    )
                                    await safe_send_json(
                                        {"type": "tool_event", "name": fc.name, "args": args, "result": result, "ms": tool_ms}
                                    )
                                    if fc.name == "end_call":
                                        end_after_turn = True
                                        state.termination_requested = True
                                    func_responses.append(
                                        types.FunctionResponse(id=fc.id, name=fc.name, response={"result": result})
                                    )
                                await session.send_tool_response(function_responses=func_responses)
                                await safe_send_json({"type": "tool_busy", "busy": False})
                                continue

                            sc = response.server_content
                            if not sc:
                                continue

                            if sc.interrupted:
                                model_audio_started_in_turn = False
                                recorder.truncate_agent_on_interrupt()
                                _flush_turn(interrupted=True)
                                await safe_send_json({"type": "interrupted"})
                                await safe_send_json({"type": "status", "state": "listening"})

                            if sc.input_transcription and sc.input_transcription.text:
                                raw = _mask_phones(sc.input_transcription.text.strip())
                                if raw:
                                    roman = romanize_indic_text(raw)
                                    state.detected_language = detect_indian_language(raw)
                                    state.observe_user_utterance(roman)
                                    _append_log("user", raw, roman)
                                    if not is_short_acknowledgement(roman):
                                        user_last_speech_at = time.perf_counter()
                                        awaiting_new_model_audio = True
                                    await safe_send_json(
                                        {
                                            "type": "user_transcript",
                                            "text": roman,
                                            "detected_language": state.detected_language,
                                            "wait_requested": state.silence_state == "WAITING_CALLER",
                                            "termination_requested": state.termination_requested,
                                        }
                                    )
                                    if state.termination_requested and not end_after_turn:
                                        end_after_turn = True

                            if sc.output_transcription and sc.output_transcription.text:
                                raw = _mask_phones(sc.output_transcription.text.strip())
                                if raw:
                                    roman = romanize_indic_text(raw)
                                    glitch_reason = health.inspect_transcript(roman, turn_id)
                                    if glitch_reason:
                                        model_audio_started_in_turn = False
                                        recorder.truncate_agent_on_interrupt()
                                        _flush_turn(interrupted=True)
                                        await safe_send_json({"type": "interrupted"})
                                        await safe_send_json({"type": "info", "message": "Audio glitch detected — recovering..."})
                                        recovery_events.append({"turn_id": turn_id, "reason": glitch_reason})
                                        await session.send_realtime_input(
                                            text="Your previous audio glitched. Respond briefly and calmly to the caller's last point."
                                        )
                                        continue
                                    _append_log("assistant", raw, roman)
                                    await safe_send_json({"type": "assistant_transcript", "text": roman})

                            if sc.model_turn and sc.model_turn.parts:
                                for part in sc.model_turn.parts:
                                    if part.inline_data and part.inline_data.data:
                                        audio_bytes = part.inline_data.data
                                        if not model_audio_started_in_turn and len(audio_bytes) <= 4 and all(b == 0 for b in audio_bytes):
                                            continue
                                        health.inspect_pcm24k(audio_bytes)
                                        if not model_audio_started_in_turn:
                                            model_audio_started_in_turn = True
                                            latency_ms = None
                                            if awaiting_new_model_audio and user_last_speech_at is not None:
                                                raw_ms = round((time.perf_counter() - user_last_speech_at) * 1000)
                                                if raw_ms >= 50:
                                                    latency_ms = raw_ms
                                                    latency_samples.append(latency_ms)
                                                awaiting_new_model_audio = False
                                                user_last_speech_at = None
                                            await safe_send_json({"type": "status", "state": "speaking"})
                                            if latency_ms is not None:
                                                await safe_send_json({"type": "latency", "ms": latency_ms})
                                        recorder.add_agent_pcm16(audio_bytes)
                                        await safe_send_bytes(audio_bytes)

                            if sc.turn_complete:
                                turn_id += 1
                                model_audio_started_in_turn = False
                                _flush_turn()
                                if end_after_turn:
                                    state.call_status = "ENDED"
                                    caller_ended = True
                                    await safe_send_json({"type": "call_ended", "reason": "caller_requested"})
                                    return
                                await safe_send_json({"type": "turn_complete"})
                                await safe_send_json({"type": "status", "state": "listening"})

                async def recv_from_browser() -> None:
                    nonlocal caller_ended
                    while True:
                        message = await ws.receive()
                        if message.get("type") == "websocket.disconnect":
                            caller_ended = True
                            break
                        if message.get("bytes") is not None:
                            pcm = message["bytes"]
                            if pcm and not end_after_turn:
                                recorder.add_user_pcm16(pcm)
                                await session.send_realtime_input(
                                    audio=types.Blob(data=pcm, mime_type="audio/pcm;rate=16000")
                                )
                        elif message.get("text"):
                            event = json.loads(message["text"])
                            kind = event.get("type")
                            if kind == "mute":
                                await session.send_realtime_input(audio_stream_end=True)
                            elif kind == "end":
                                state.call_status = "ENDED"
                                caller_ended = True
                                break
                            elif kind == "interruption_metric":
                                ms = event.get("stop_ms")
                                if isinstance(ms, (int, float)) and 0 <= ms <= 5000:
                                    interruption_stop_samples.append(round(ms))
                            elif kind == "prompt" and not state.termination_requested and not end_after_turn:
                                txt = str(event.get("text", "")).strip()
                                if txt:
                                    await session.send_realtime_input(text=txt)

                t_gemini = asyncio.create_task(recv_from_gemini())
                t_browser = asyncio.create_task(recv_from_browser())
                done, pending = await asyncio.wait({t_gemini, t_browser}, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task
                for task in done:
                    exc = task.exception()
                    if exc and not isinstance(exc, (WebSocketDisconnect, asyncio.CancelledError)):
                        if isinstance(exc, (TypeError, NameError, UnboundLocalError, AttributeError, KeyError)):
                            raise exc
                        if resumption_handle and reconnect_count < MAX_RECONNECTS and not caller_ended:
                            needs_reconnect = True
                        else:
                            raise exc

            if needs_reconnect and not caller_ended and resumption_handle and reconnect_count < MAX_RECONNECTS:
                reconnect_count += 1
                await asyncio.sleep(0.3)
                continue
            break

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        await safe_send_json({"type": "error", "message": _friendly_live_error(exc)})
    finally:
        _flush_turn()
        duration_s = max(1, int(round(time.monotonic() - started_mono)))
        recording_filename: str | None = None
        with contextlib.suppress(Exception):
            recording_filename = await asyncio.to_thread(recorder.save_audio)

        metrics = {
            "avg_response_ms": round(sum(latency_samples) / len(latency_samples)) if latency_samples else None,
            "p50_response_ms": _percentile(latency_samples, 50),
            "p95_response_ms": _percentile(latency_samples, 95),
            "interruption_stop_ms": interruption_stop_samples,
            "reconnect_count": reconnect_count,
            "audio_health": health.summary(),
            "recovery_events": recovery_events,
            "call_state": state.snapshot(),
        }

        post_call_summary = None
        with contextlib.suppress(Exception):
            post_call_summary = await finalize_and_process_call(
                call_id=call_id,
                transcript=transcript_log,
                duration_seconds=duration_s,
                recording_filename=recording_filename,
                metrics=metrics,
                push_to_crm=True,
            )
            # Save detailed JSON audit artifact to logs/
            (LOGS_DIR / f"{call_id}.json").write_text(
                json.dumps(post_call_summary, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        if post_call_summary:
            await safe_send_json({"type": "post_call_complete", "result": post_call_summary})
        with contextlib.suppress(Exception):
            await ws.close()


# =============================================================================
# TWILIO MEDIA STREAMS WEBSOCKET (Real PSTN 8 kHz μ-law <-> Gemini Live Bridge)
# =============================================================================
@app.websocket("/ws/telephony/twilio/{call_id}")
async def ws_twilio_media_stream(ws: WebSocket, call_id: str):
    """Bidirectional Twilio Media Streams bridge: 8 kHz μ-law <-> Gemini Live 1."""
    await ws.accept()
    api_key = settings.gemini_api_key
    if not api_key:
        await ws.close()
        return

    call_rec = db.get_call(call_id)
    lead = db.get_lead(call_rec["lead_id"]) if call_rec and call_rec.get("lead_id") else None
    campaign = db.get_campaign(call_rec["campaign_id"]) if call_rec and call_rec.get("campaign_id") else db.get_default_active_campaign()

    recorder = CallRecorder(call_id=call_id, recordings_dir=RECORDINGS_DIR)
    transcript_log: list[dict[str, Any]] = []
    stream_sid: str | None = None
    started_mono = time.monotonic()

    client = create_gemini_live_client(api_key)
    live_config = build_live_connect_config(lead=lead, campaign=campaign, call_direction="outbound")

    try:
        async with client.aio.live.connect(model=settings.gemini_live_model, config=live_config) as session:
            lead_name = lead["full_name"] if lead else ""
            await session.send_realtime_input(
                text=f"Outbound phone call answered by {lead_name or 'lead'}. Greet naturally in Tenglish/Hinglish in 1 short sentence."
            )

            async def from_twilio() -> None:
                nonlocal stream_sid
                while True:
                    raw = await ws.receive_text()
                    evt = json.loads(raw)
                    ev_type = evt.get("event")
                    if ev_type == "start":
                        stream_sid = (evt.get("start") or {}).get("streamSid")
                    elif ev_type == "media":
                        payload_b64 = (evt.get("media") or {}).get("payload")
                        if payload_b64:
                            ulaw = base64.b64decode(payload_b64)
                            pcm8k = ulaw_to_pcm16(ulaw)
                            pcm16k = resample_pcm16(pcm8k, 8000, 16000)
                            recorder.add_user_pcm16(pcm16k)
                            await session.send_realtime_input(
                                audio=types.Blob(data=pcm16k, mime_type="audio/pcm;rate=16000")
                            )
                    elif ev_type == "stop":
                        break

            async def from_gemini() -> None:
                while True:
                    async for resp in session.receive():
                        if resp.tool_call and resp.tool_call.function_calls:
                            responses = []
                            for fc in resp.tool_call.function_calls:
                                res = execute_live_tool(fc.name, dict(fc.args or {}), lead_id=lead["id"] if lead else None)
                                transcript_log.append({"role": "tool", "name": fc.name, "args": dict(fc.args or {}), "result": res})
                                responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": res}))
                            await session.send_tool_response(function_responses=responses)
                            continue
                        sc = resp.server_content
                        if not sc:
                            continue
                        if sc.input_transcription and sc.input_transcription.text:
                            t = romanize_indic_text(sc.input_transcription.text.strip())
                            if t:
                                transcript_log.append({"role": "user", "text": t, "raw": sc.input_transcription.text.strip()})
                        if sc.output_transcription and sc.output_transcription.text:
                            t = romanize_indic_text(sc.output_transcription.text.strip())
                            if t:
                                transcript_log.append({"role": "assistant", "text": t, "raw": sc.output_transcription.text.strip()})
                        if sc.model_turn and sc.model_turn.parts and stream_sid:
                            for p in sc.model_turn.parts:
                                if p.inline_data and p.inline_data.data:
                                    pcm24k = p.inline_data.data
                                    recorder.add_agent_pcm16(pcm24k)
                                    pcm8k = resample_pcm16(pcm24k, 24000, 8000)
                                    ulaw = pcm16_to_ulaw(pcm8k)
                                    await ws.send_json(
                                        {
                                            "event": "media",
                                            "streamSid": stream_sid,
                                            "media": {"payload": base64.b64encode(ulaw).decode("ascii")},
                                        }
                                    )

            t1 = asyncio.create_task(from_twilio())
            t2 = asyncio.create_task(from_gemini())
            _, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await p
    except WebSocketDisconnect:
        pass
    finally:
        duration_s = max(1, int(round(time.monotonic() - started_mono)))
        rec_file = None
        with contextlib.suppress(Exception):
            rec_file = await asyncio.to_thread(recorder.save_audio)
        with contextlib.suppress(Exception):
            await finalize_and_process_call(
                call_id=call_id,
                transcript=transcript_log,
                duration_seconds=duration_s,
                recording_filename=rec_file,
                push_to_crm=True,
            )


# =============================================================================
# STATIC WEB COMMAND-CENTER SPA
# =============================================================================
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/")
async def serve_dashboard():
    return FileResponse(str(WEB_DIR / "index.html"))
