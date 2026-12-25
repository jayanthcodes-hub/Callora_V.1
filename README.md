# Callora — Open-Source Outpero-Style AI Telecalling OS (Pan-Indian Multilingual)

> **Meta & Social Lead Ingestion → Instant Automated AI Calling (Tenglish, Hinglish & 14+ Indian Languages) → Post-Call Categorization (Willing / Diplomatic / Not Willing) → Recording, Transcript & Summary Push to Your CRM.**

Callora is a full-stack, locally runnable, GitHub-ready AI telecalling platform inspired by **Outpero** and powered by a Pan-Indian upgrade of **[sravani-voice-agent](https://github.com/anirudhjanjirala/sravani-voice-agent)** on **Gemini Live 1 (`gemini-live-1`, `v1beta`)** and **Gemini Helium (`gemini-helium`)**.

---

## Why Callora? (Complete Outpero Breakdown Implemented)

| Layer | What Makes Outpero Work | How Callora Implements It |
| :--- | :--- | :--- |
| **1. Lead Capture (<30s Speed-to-Lead)** | Pulls leads from Meta Ads & social forms instantly before they go cold | Dedicated webhooks for **Meta Lead Ads (FB/IG)** (+ Graph API fetch & HMAC verification), **Google Ads Lead Forms**, **LinkedIn Lead Gen**, **Universal Forms (Typeform/Tally/Website/Zapier/Make)**, plus **CSV Bulk Import** & E.164 `+91` deduplication |
| **2. Automated Dialing Engine** | Campaign queues, calling hours, automatic retries, DND protection | Async background **`AutoDialerWorker`** with `Asia/Kolkata` TRAI window (9 AM–9 PM IST), retry backoff, DND suppression, and pluggable providers (**Simulator**, **Browser Live Studio**, **Twilio Media Streams**, **Exotel**, **Plivo**) |
| **3. Pan-Indian Speech-to-Speech AI** | Natural Indian accents, instant barge-in, code-mixing without robotic pauses | Upgraded **`sravani-voice-agent`** engine on **`gemini-live-1` (`v1beta`)** — auto-switches mid-call across **Tenglish, Hinglish**, Telugu, Hindi, Tamil/Tanglish, Kannada/Kanglish, Malayalam/Manglish, Marathi, Bengali, Gujarati, Punjabi, Odia, Assamese, Urdu & Indian English. Includes `AudioHealthMonitor`, `CallRecorder`, `IndicTransliterator`, and `SessionResumption` |
| **4. Live Autonomous Actions** | Books demos, sends WhatsApp brochures, schedules callbacks mid-call | 7 live Gemini Live function-calling tools: `book_demo_meeting`, `schedule_callback`, `send_whatsapp_brochure`, `mark_lead_qualification`, `mark_dnd`, `transfer_to_human`, `end_call` |
| **5. Post-Call Categorization & Diplomatic Playbook** | Separates Hot leads from Rejections & Indian polite stalls | **`gemini-helium`** structured JSON classifier (with offline Tenglish/Hinglish fallback) categorizing into **`WILLING`**, **`NOT_WILLING`**, **`DIPLOMATIC`** (with true-objection hypothesis, sales strategy, talking points & ready-to-send Tenglish/Hinglish WhatsApp follow-up), **`CALLBACK_REQUESTED`**, and **`NO_ANSWER_OR_VOICEMAIL`** |
| **6. Full Recording & CRM Push** | Pushes transcript, summary, category & recording URL straight to CRM | Dual-track 24 kHz MP3/WAV recorder + outbound CRM Sync Engine with adapters for **Generic Webhook (n8n/Zapier/Make)**, **HubSpot**, **Zoho CRM**, **LeadSquared**, **Salesforce**, **Google Sheets**, plus a built-in **Local Mock CRM Inbox** |

Read the full deep dive in [docs/OUTPERO_ARCHITECTURE_BREAKDOWN.md](docs/OUTPERO_ARCHITECTURE_BREAKDOWN.md) and [docs/DIPLOMATIC_CLIENT_PLAYBOOK.md](docs/DIPLOMATIC_CLIENT_PLAYBOOK.md).

---

## Architecture

```text
Meta Ads / Instagram / Google Ads / LinkedIn / Typeform / Website / CSV
                             │
                             ▼
             [ Lead Ingestion & E.164 Dedup Engine ]
                             │
                             ▼
         [ SQLite Queue + Background Auto-Dialer Worker ]
                 │                         │
                 ▼                         ▼
   [ Live Browser Voice Studio ]   [ PSTN Telephony Bridge ]
     (WebSocket + AudioWorklet)    (Twilio μ-law / Exotel / Plivo / Simulator)
                 │                         │
                 └───────────┬─────────────┘
                             ▼
     [ Sravani Pan-Indian Voice Agent (gemini-live-1, v1beta) ]
     • Tenglish + Hinglish + 14 Indian Languages (auto code-switching)
     • AudioHealthMonitor + Jitter-Free CallRecorder (MP3/WAV)
     • Live Function Calls (Book Demo, Callback, WhatsApp, DND, End Call)
                             │
                             ▼
     [ Post-Call AI Intelligence Engine (gemini-helium) ]
     • Category: WILLING | DIPLOMATIC | NOT_WILLING | CALLBACK
     • Executive Summary + Willingness Score (0-100) + Diplomatic Playbook
                             │
                             ▼
           [ CRM Sync Engine (Retry + Audit Logs) ]
     HubSpot · Zoho · LeadSquared · Salesforce · Google Sheets · Webhooks
```

---

## Quick Start (Run Locally in 2 Minutes)

### 1. Create Virtual Environment & Install Dependencies

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure `.env`

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set your free Gemini API key (get one at [Google AI Studio](https://aistudio.google.com/apikey)):
```env
GEMINI_API_KEY=your_real_gemini_api_key
```
> **Note:** Even without `GEMINI_API_KEY` or Twilio credentials, you can immediately test the entire platform locally — including webhooks, CSV import, simulated Tenglish/Hinglish calls, **🗣️ Free Mic Mode (No Key)** in Live Voice Studio, playable recordings, post-call classification, Diplomatic Playbook, and Mock CRM push! You can also paste your `GEMINI_API_KEY` directly inside the **Live Voice Studio UI** (no restart required) to unlock native speech-to-speech **Gemini Live 1**.

### 3. Verify Setup & Seed Sample Data (Optional)

```powershell
python check_setup.py
python seed_demo.py
```

### 4. Start Callora Locally

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)** in your browser!
- Click **⚡ Demo: Meta Lead → AI Call → CRM** in the top bar to watch the entire pipeline execute end-to-end.
- Switch to **🎙️ Live Voice Studio** to talk directly to Sravani in **Tenglish**, **Hinglish**, or any Indian language using your mic (use headphones to avoid speaker echo).

---

## Repository Structure

```text
Callora/
├── app/
│   ├── main.py                  # FastAPI app, /ws/voice live mic bridge, /ws/telephony/twilio bridge
│   ├── config.py                # Env + YAML configuration loader
│   ├── database.py              # Thread-safe SQLite repository (leads, campaigns, calls, CRM sync)
│   ├── models.py                # Pydantic schemas (CallClassificationResult, DiplomaticPlaybook, etc.)
│   ├── api/                     # REST routers (leads, webhooks, campaigns, calls, crm)
│   ├── services/                # lead_ingestion, classifier, crm_sync, telephony, dialer
│   └── voice/                   # gemini_live, prompt_builder, indic_transliterator, call_state,
│                                # audio_health, recorder, tools, g711_codec
├── config/callora.yaml          # Company persona, services, Indian voice presets, VAD, TRAI hours
├── prompts/                     # Voice agent & post-call classification prompts
├── web/                         # Zero-build-step Mission Control & Live Voice Studio SPA
├── docs/                        # Outpero architecture breakdown, webhook setup, diplomatic playbook
├── tests/                       # Automated Pytest unit & end-to-end API suite
├── check_setup.py               # Environment diagnostics
├── seed_demo.py                 # Realistic Indian demo dataset seeder
├── Dockerfile & docker-compose.yml
└── requirements.txt
```

---

## Running Automated Tests

```powershell
pytest -v
```

---

## Connecting Real Meta Ads, Telephony & Your CRM

- **Meta Lead Ads / Google Ads / LinkedIn / Website Forms**: See [docs/WEBHOOK_SETUP_GUIDE.md](docs/WEBHOOK_SETUP_GUIDE.md) (includes `ngrok` local tunnel instructions for testing live Meta webhooks on localhost).
- **Real PSTN Phone Calls (Twilio / Exotel / Plivo)**: Set `TELEPHONY_PROVIDER=twilio` (or `exotel`/`plivo`), set `PUBLIC_BASE_URL` to your HTTPS tunnel/domain, and fill in provider keys in `.env`. Callora automatically serves TwiML at `/api/webhooks/twilio/twiml` and bridges 8 kHz G.711 μ-law audio to Gemini Live via `/ws/telephony/twilio/{call_id}`.
- **Your CRM**: Open **🔗 CRM & Webhooks** in the dashboard to add HubSpot, Zoho CRM, LeadSquared, Salesforce, Google Sheets, or any custom webhook URL.

---

## License

MIT License — see [LICENSE](LICENSE).
