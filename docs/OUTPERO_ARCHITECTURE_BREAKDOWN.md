# Outpero Functional Breakdown & Callora Architecture Blueprint

This document breaks down **every functional component** that makes platforms like **Outpero** effective for Indian AI telecalling — and maps each layer directly to Callora's open-source implementation.

---

## 1. Speed-to-Lead Ingestion Layer (<30 Seconds)

**Why Outpero converts well:** When a prospect submits a Meta (Facebook/Instagram) Instant Form, conversion probability drops by >80% after 5 minutes. Outpero eliminates manual spreadsheet downloads by listening directly to ad webhooks.

**How Callora implements it (`app/services/lead_ingestion.py` & `app/api/webhooks.py`):**
- **Meta Lead Ads (`GET/POST /api/webhooks/meta`)**: Supports official Meta verification challenges (`hub.challenge`), `X-Hub-Signature-256` HMAC validation, and automatic Meta Graph API `v22.0` lookup using `leadgen_id` + `META_PAGE_ACCESS_TOKEN`. Also supports direct/Zapier `field_data` payloads.
- **Google Ads Lead Form Extensions (`POST /api/webhooks/google-ads`)**: Validates `google_key` and extracts `user_column_data`.
- **LinkedIn Lead Gen Forms (`POST /api/webhooks/linkedin`)**: Extracts structured LinkedIn answers and B2B fields (company, title).
- **Universal Social & Website Forms (`POST /api/webhooks/forms/{source}`)**: Automatically detects Typeform, Tally, Elementor, Webflow, WhatsApp forms, and custom JSON structures.
- **CSV Bulk Lists (`POST /api/leads/import-csv`)**: Flexible column mapping for cold/reactivation dialing lists.
- **Normalization & Deduplication**: Normalizes all Indian phone formats (`9876543210`, `09876543210`, `91...`, `+91...`) into E.164 `+91XXXXXXXXXX` so duplicate ad clicks enrich the existing lead instead of double-dialing.

---

## 2. Campaign Orchestrator & Automated Dialer

**Why Outpero scales:** Businesses need hands-free dialing with Indian regulatory hygiene (TRAI hours, DND respect, polite retries) rather than blasting everyone blindly.

**How Callora implements it (`app/services/dialer.py` & `app/api/campaigns.py`):**
- Background async `AutoDialerWorker` polls due `QUEUED` and `RETRY_SCHEDULED` leads automatically.
- **Campaign-level controls**: Persona name, company brand, offer pricing, voice preset, primary language mode, `auto_dial_new_leads` toggle, `max_retries`, `retry_delay_minutes`, and `Asia/Kolkata` calling window (`calling_start_hour`–`calling_end_hour`).
- **DND Protection**: Once `dnd=true` is triggered (either manually or by the AI calling `mark_dnd`), the lead is permanently suppressed from future dialing.

---

## 3. Telephony & Real-Time Audio Transport

**Why Outpero feels human:** Low round-trip latency (<600 ms), natural barge-in (stopping immediately when the caller interrupts), and clean 8 kHz telephony handling.

**How Callora implements it (`app/main.py`, `app/services/telephony.py`, `app/voice/g711_codec.py`):**
1. **Browser Live Voice Studio (`/ws/voice` + `web/mic-worklet.js`)**: Captures 16 kHz mono PCM16 from browser mic via AudioWorklet and streams 24 kHz PCM16 back with a 40 ms jitter pre-roll and 3 ms fade-out on barge-in.
2. **Real PSTN Telephony (`/ws/telephony/twilio/{call_id}` + `app/services/telephony.py`)**: Pure-Python G.711 μ-law codec (`g711_codec.py`) transcodes 8 kHz Twilio Media Streams <-> 16 kHz / 24 kHz PCM16 for Gemini Live — plus outbound dispatchers for **Twilio**, **Exotel** (popular in India), and **Plivo**.
3. **Zero-Cost Local Simulator**: Lets you run full end-to-end automated campaigns locally (including audio recordings and CRM sync) before paying for telephony minutes.

---

## 4. Pan-Indian Multilingual Voice AI (Upgraded from `sravani-voice-agent`)

**Why Outpero beats Western voice bots in India:** Indian callers rarely speak pure textbook Telugu or Hindi — they naturally code-mix (**Tenglish**, **Hinglish**, **Tanglish**, **Kanglish**) and switch languages mid-call.

**How Callora implements it (`app/voice/`):**
- **Native Speech-to-Speech on `gemini-live-1` (`v1beta`)**: No slow ASR → LLM → TTS waterfall. Audio goes straight in and natural Indian speech comes straight out.
- **No Single-Language Pinning**: Intentionally omits `language_code` in `LiveConnectConfig` so Gemini Live dynamically mirrors whichever Indian language the caller speaks.
- **Production Safeguards Preserved from `sravani-voice-agent`**:
  - `AudioHealthMonitor`: Validates 24 kHz PCM alignment, detects clipping, and auto-recovers from rare non-speech/music glitches.
  - `CallRecorder`: Mixes caller (16 kHz) + agent (24 kHz) into a clean single-track `.mp3` (or `.wav`) with interruption tail trimming.
  - `IndicTransliterator`: Converts Telugu Unicode → Roman Tenglish and Devanagari → Roman Hinglish so CRM managers can read transcripts effortlessly.
  - `TelecallState`: Authoritative backend state tracking termination phrases across Tenglish/Hinglish/English, wait requests, backchannels, and tool outcomes.
  - `SessionResumptionConfig` + `ContextWindowCompressionConfig`: Seamless automatic reconnects on `GoAway` or long calls.

---

## 5. Mid-Call Autonomous Tool Execution

While speaking live, Sravani can invoke 7 structured backend tools (`app/voice/tools.py`):
- `mark_lead_qualification`
- `book_demo_meeting`
- `schedule_callback`
- `send_whatsapp_brochure`
- `mark_dnd`
- `transfer_to_human`
- `end_call`

---

## 6. Post-Call AI Categorization & Diplomatic Client Engine

The moment any call ends, `app/services/classifier.py` runs structured analysis via **`gemini-helium`** (with an offline Tenglish/Hinglish heuristic fallback) to produce:
- **Category**: `WILLING` | `DIPLOMATIC` | `NOT_WILLING` | `CALLBACK_REQUESTED` | `NO_ANSWER_OR_VOICEMAIL`
- **Willingness Score (0–100)** & **Sentiment**
- **Detected Language**
- **Executive Summary**, **Buying Signals**, **Key Objections**, and **Next Action**
- **Diplomatic Client Playbook** (whenever a caller gives a polite Indian stall — see [DIPLOMATIC_CLIENT_PLAYBOOK.md](DIPLOMATIC_CLIENT_PLAYBOOK.md))

---

## 7. CRM Push & Auditability

`app/services/crm_sync.py` automatically pushes the **complete package** (Lead metadata, Full Transcript, AI Summary, Category & Score, Diplomatic Playbook, and Playable Recording URL) to any combination of:
- **Generic REST Webhook** (n8n, Zapier, Make, custom backend — with optional HMAC-SHA256 signing)
- **HubSpot CRM**
- **Zoho CRM (India)**
- **LeadSquared (India)**
- **Salesforce**
- **Google Sheets Webhook**
- **Built-in Local Mock CRM Receiver** (`/api/crm/mock-receiver`) for instant local testing.
