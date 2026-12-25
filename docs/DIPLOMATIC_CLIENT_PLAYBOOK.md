# How Callora Handles "Diplomatic" Clients (Indian Telecalling Playbook)

In Indian B2B and B2C sales, **40%–60% of callers will NOT give a blunt "No"**. Instead, they are **diplomatic** (polite fence-sitters):

- **Tenglish**: *"Chusthaanu andi"*, *"WhatsApp lo details pettandi, maa partner tho discuss chesi chepthanu"*, *"Next week chuddam"*, *"Price konchem ekkuva undi, think chesthaanu"*
- **Hinglish**: *"Soch ke batata hoon"*, *"WhatsApp bhej do, dekh lenge"*, *"Boss/team se baat karke batata hoon"*, *"Abhi budget dekhna padega"*, *"Next month dekhte hain"*
- **English**: *"Send me the brochure on WhatsApp/email and I'll get back to you."*

Most naive voice bots fail here in one of two ways:
1. They mark them `NOT_INTERESTED` and throw away 30% of real revenue.
2. They mark them `INTERESTED` and waste human closers' time chasing polite brush-offs.

---

## Callora's Two-Stage Diplomatic Client System

### Stage 1: Live Call Handling (During the Voice Call)
In `prompts/voice_agent_prompt.txt`, Sravani is trained to:
1. **Stay zero-pressure** — acknowledge their request immediately so trust stays high.
2. **Ask ONE gentle clarifying question** to identify the real blocker:
   - Tenglish: *"Sure sir, WhatsApp lo details pampisthaanu — just oka small doubt, budget gurincha lekapothe timing gurincha meeru think chesthunnaru?"*
   - Hinglish: *"Bilkul ji, main WhatsApp kar deti hoon — bas yeh bataiye ki aapko pricing dekhna hai ya team se discuss karna hai?"*
3. **Create a micro-commitment** — trigger `send_whatsapp_brochure` AND lock a gentle follow-up window via `schedule_callback`.

### Stage 2: Post-Call Diplomatic Playbook (In Dashboard & Pushed to CRM)
Every `DIPLOMATIC` call automatically gets a structured `diplomatic_playbook` object with:
1. **`sub_type`**:
   - `needs_stakeholder_approval` (partner / boss / family decision)
   - `price_sensitivity` (budget concern or sticker shock)
   - `wants_whatsapp_details` (wants written proof first)
   - `comparing_competitors` (evaluating multiple vendors)
   - `timing_mismatch` (interested, but next month/quarter)
   - `polite_brush_off` (low urgency / polite deflection)
2. **`true_objection_hypothesis`**: Candid explanation of the underlying blocker.
3. **`strategy`**: Concrete workflow for your team (e.g., send a 1-page forwardable ROI sheet for their co-founder instead of a 20-page PDF, then follow up in 48 hours).
4. **`recommended_channel`**: `whatsapp_then_call` | `whatsapp_case_study` | `call_with_offer` | `email_proposal_then_call`.
5. **`talking_points`**: 3 tailored objection-handling lines for the next call.
6. **`whatsapp_followup_message`**: A ready-to-send, warm WhatsApp message written in the caller's exact detected language (**Tenglish**, **Hinglish**, or **Indian English**).
7. **Auto-Scheduled Follow-Up**: Callora automatically sets `lead.status = RETRY_SCHEDULED` with `next_call_at` based on `recommended_callback_hours` (typically 24–48h) so diplomatic leads never slip through the cracks!
