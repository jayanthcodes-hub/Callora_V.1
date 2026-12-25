"""Post-Call AI Categorization, Summary & Diplomatic Client Playbook Engine.

Uses Gemini Helium (`gemini-helium`) with Interactions API structured JSON output
when GEMINI_API_KEY is configured, and falls back seamlessly to a rich Pan-Indian
multilingual heuristic classifier (Tenglish + Hinglish + English) when offline.
"""

from __future__ import annotations

import re
from typing import Any

from google import genai

from app.config import PROMPTS_DIR, settings
from app.models import CallClassificationResult, DiplomaticPlaybook
from app.voice.indic_transliterator import detect_indian_language

_WILLING_RE = re.compile(
    r"(?:interested|interest\s*(?:undi|undhi|hai)|book\s*(?:a\s*)?demo|live\s*demo|"
    r"schedule\s*(?:a\s*)?(?:demo|meeting|call)|demo\s*(?:schedule|book|fix|cheyandi|kar\s*do)|"
    r"ready\s*to\s*start|let'?s\s*(?:go|start|proceed|do\s*it)|send\s*(?:the\s*)?(?:invoice|quote|proposal|onboarding|quotation)|"
    r"quotation|onboarding|yes\s*(?:please|sure|definitely)|"
    r"start\s*(?:cheddam|karte\s*hain)|"
    r"kaavaali|chahiye|confirm\s*(?:cheyandi|kar\s*do)|tomorrow\s*(?:at\s*)?\d+|repu\s*(?:morning|evening)?\s*\d+|kal\s*(?:shaam|subah)?\s*\d+)",
    re.IGNORECASE,
)

_NOT_WILLING_RE = re.compile(
    r"(?:not\s*interested|no\s*thanks|don'?t\s*need|already\s*(?:have|using)|"
    r"don'?t\s*call|stop\s*calling|remove\s*my\s*number|wrong\s*number|"
    r"avasaram\s*(?:ledhu|ledu|ledandi)|vaddu|vaddhandi|malli\s*call\s*cheyoddu|"
    r"nahi\s*chahiye|interest\s*nahi|mat\s*call\s*karo|zaroorat\s*nahi|vendaam|beda)",
    re.IGNORECASE,
)

_DND_RE = re.compile(
    r"(?:don'?t\s*call|stop\s*calling|remove\s*my\s*number|dnd|do\s*not\s*disturb|"
    r"malli\s*call\s*cheyoddu|mat\s*call\s*karo|doobara\s*call\s*mat)",
    re.IGNORECASE,
)

_DIPLOMATIC_RE = re.compile(
    r"(?:chusthaanu|chepthanu|think\s*(?:about\s*it|chesthaanu)|soch\s*ke|batata\s*hoon|batati\s*hoon|"
    r"whatsapp\s*(?:lo|pe|par|bhej|pettandi|send)|send\s*(?:me\s*)?details|email\s*details|"
    r"partner|boss|team|family|wife|husband|manager|discuss|"
    r"next\s*(?:week|month)|maybe\s*later|dekh\s*lenge|dekhte\s*hain|baad\s*mein\s*dekhenge|"
    r"price\s*(?:high|zyada|ekkuva)|budget\s*(?:check|tight|dekhna|ekkuva)|compare)",
    re.IGNORECASE,
)

_CALLBACK_RE = re.compile(
    r"(?:\bbusy\b|driving|in\s*a\s*meeting|call\s*(?:me\s*)?(?:back|later)|"
    r"tarvaatha\s*call|ippudu\s*(?:busy|kaadhu)|abhi\s*busy|baad\s*mein\s*call)",
    re.IGNORECASE,
)


def format_transcript_text(transcript: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    for turn in transcript:
        role = str(turn.get("role", "")).lower()
        if role == "tool":
            lines.append(f"[TOOL {turn.get('name')}] args={turn.get('args')} -> {turn.get('result')}")
        else:
            speaker = "CALLER" if role == "user" else "SRAVANI (AI)"
            text = str(turn.get("text") or turn.get("tenglish") or turn.get("raw") or "").strip()
            if text:
                lines.append(f"{speaker}: {text}")
    return "\n".join(lines)


def _build_rule_based_classification(
    transcript: list[dict[str, Any]],
    lead: dict[str, Any] | None = None,
) -> CallClassificationResult:
    """Fast, accurate Pan-Indian fallback analyzer when offline or without GEMINI_API_KEY."""
    user_lines = [
        str(t.get("text") or t.get("tenglish") or t.get("raw") or "")
        for t in transcript
        if str(t.get("role", "")).lower() == "user"
    ]
    full_user_text = " ".join(user_lines).strip()
    full_text = format_transcript_text(transcript)
    detected_lang = detect_indian_language(full_user_text or full_text)
    lead_name = (lead or {}).get("full_name") or "the prospect"

    if not full_user_text:
        return CallClassificationResult(
            category="NO_ANSWER_OR_VOICEMAIL",
            sub_category="no_caller_speech",
            willingness_score=20,
            sentiment="neutral",
            detected_language=detected_lang,
            executive_summary=f"Call to {lead_name} ended with no recorded caller response. Scheduled for retry within calling hours.",
            buying_signals=[],
            key_objections=["No response / unanswered"],
            next_action="Retry outbound call after 60 minutes or send WhatsApp intro.",
            recommended_callback_hours=1,
            dnd_requested=False,
            diplomatic_playbook=None,
            extracted_fields={},
        )

    dnd = bool(_DND_RE.search(full_user_text))
    willing_hits = len(_WILLING_RE.findall(full_user_text))
    not_willing_hits = len(_NOT_WILLING_RE.findall(full_user_text))
    diplomatic_hits = len(_DIPLOMATIC_RE.findall(full_user_text))
    callback_hits = len(_CALLBACK_RE.findall(full_user_text))

    # Check tool calls too (authoritative signals from live call)
    for t in transcript:
        if t.get("role") == "tool":
            if t.get("name") == "book_demo_meeting":
                willing_hits += 3
            elif t.get("name") == "mark_dnd":
                dnd = True
                not_willing_hits += 3

    # Priority decision tree
    if dnd or (not_willing_hits > 0 and not_willing_hits >= willing_hits and diplomatic_hits == 0):
        return CallClassificationResult(
            category="NOT_WILLING",
            sub_category="dnd_opt_out" if dnd else "explicit_decline",
            willingness_score=5 if dnd else 15,
            sentiment="negative",
            detected_language=detected_lang,
            executive_summary=(
                f"{lead_name} spoke in {detected_lang} and clearly declined using our services"
                + (" and requested Do-Not-Disturb." if dnd else ".")
            ),
            buying_signals=[],
            key_objections=["Not interested / declined service"],
            next_action="Mark DND and suppress all future calls." if dnd else "Archive as Cold in CRM; do not re-dial in this campaign.",
            recommended_callback_hours=None,
            dnd_requested=dnd,
            diplomatic_playbook=None,
            extracted_fields={"opt_out": dnd},
        )

    if diplomatic_hits > 0 and diplomatic_hits >= willing_hits:
        lower = full_user_text.lower()
        if any(k in lower for k in ("partner", "boss", "team", "family", "manager", "discuss")):
            sub_type = "needs_stakeholder_approval"
            hypothesis = "Caller likes the concept but does not want to commit unilaterally without co-founder/team buy-in."
            strategy = (
                "Send a crisp 1-page shareable WhatsApp summary (pricing + 2 ROI bullets) they can forward to their stakeholder, "
                "then follow up softly in 48 hours asking if their team had any questions."
            )
            channel = "whatsapp_case_study"
        elif any(k in lower for k in ("price", "budget", "high", "ekkuva", "zyada", "compare")):
            sub_type = "price_sensitivity"
            hypothesis = "Caller sees value but feels the monthly fee is steep or is comparing cheaper alternatives."
            strategy = (
                "Avoid discounting immediately. Share an ROI breakdown on WhatsApp showing cost per converted lead vs manual telecallers, "
                "and offer a low-risk pilot/starter tier on a 10-minute callback in 36 hours."
            )
            channel = "call_with_offer"
        elif any(k in lower for k in ("whatsapp", "details", "email", "brochure")):
            sub_type = "wants_whatsapp_details"
            hypothesis = "Classic polite Indian deflection or cautious buyer wanting written proof before committing time."
            strategy = (
                "Deliver an ultra-short WhatsApp message within 5 minutes (no long PDF wall). Ask one easy binary question "
                "to keep micro-engagement alive, and schedule a gentle AI follow-up in 24 hours."
            )
            channel = "whatsapp_then_call"
        else:
            sub_type = "polite_brush_off"
            hypothesis = "Caller is being polite rather than saying a blunt 'no', or timing is not urgent right now."
            strategy = (
                "Respect their pace — zero hard selling. Drop a short relevant Indian client case study on WhatsApp and set a "
                "light 72-hour nurture callback."
            )
            channel = "whatsapp_then_call"

        if "Hinglish" in detected_lang or "Hindi" in detected_lang:
            wa_msg = (
                f"Namaste {lead_name} ji! Callora se Sravani bol rahi hoon — abhi hamari call hui thi. "
                "Jaisa aapne kaha, yahaan short overview aur pricing link share kar rahi hoon. "
                "Aap aaram se dekh lijiye, koi bhi sawal ho toh bas 'YES' reply kar dijiyega — bina kisi pressure ke 10-min demo rakh lenge!"
            )
        elif "Tenglish" in detected_lang or "Telugu" in detected_lang:
            wa_msg = (
                f"Hi {lead_name} garu! Callora nunchi Sravani — ippude mana call ayyindi. "
                "Meeru adiginattu short pricing & service overview ikkada share chesthunnanu. "
                "Free ga unnappudu oka look veyandi; meeku convenient ga unte 10-min quick demo plan cheddam!"
            )
        else:
            wa_msg = (
                f"Hi {lead_name}, Sravani from Callora here — great speaking with you! "
                "As promised, here is a crisp 1-minute overview and pricing snapshot. "
                "Whenever you've had a chance to review with your team, just reply here and we'll set up a quick 10-minute walkthrough."
            )

        playbook = DiplomaticPlaybook(
            sub_type=sub_type,  # type: ignore[arg-type]
            true_objection_hypothesis=hypothesis,
            strategy=strategy,
            recommended_channel=channel,  # type: ignore[arg-type]
            talking_points=[
                "Acknowledge their timeline first so they feel zero sales pressure.",
                "Highlight measurable ROI: calling Meta leads in under 30 seconds lifts conversions by 3x.",
                "Offer a low-commitment 10-minute live Tenglish/Hinglish voice demo instead of asking for an immediate annual contract.",
            ],
            whatsapp_followup_message=wa_msg,
        )

        return CallClassificationResult(
            category="DIPLOMATIC",
            sub_category=sub_type,
            willingness_score=54,
            sentiment="hesitant",
            detected_language=detected_lang,
            executive_summary=(
                f"{lead_name} engaged politely in {detected_lang} and gave a diplomatic response ({sub_type.replace('_', ' ')}). "
                "They requested details / time to evaluate rather than committing or rejecting outright."
            ),
            buying_signals=["Stayed on the call and engaged politely", "Open to receiving details"],
            key_objections=[sub_type.replace("_", " ").title()],
            next_action=f"Send personalized {detected_lang} WhatsApp follow-up now and schedule gentle callback in 24-48 hours.",
            recommended_callback_hours=24,
            dnd_requested=False,
            diplomatic_playbook=playbook,
            extracted_fields={"diplomatic_sub_type": sub_type},
        )

    if willing_hits > 0:
        return CallClassificationResult(
            category="WILLING",
            sub_category="hot_interested_lead",
            willingness_score=88,
            sentiment="positive",
            detected_language=detected_lang,
            executive_summary=(
                f"{lead_name} showed strong willingness to use our services during the {detected_lang} call. "
                "They asked about pricing/demo next steps and are ready for sales handoff."
            ),
            buying_signals=["Explicit interest in service/demo", "Engaged on pricing & timeline"],
            key_objections=[],
            next_action="Assign to human closer immediately, send calendar invite & onboarding proposal.",
            recommended_callback_hours=2,
            dnd_requested=False,
            diplomatic_playbook=None,
            extracted_fields={"ready_for_demo": True},
        )

    if callback_hits > 0:
        return CallClassificationResult(
            category="CALLBACK_REQUESTED",
            sub_category="busy_call_later",
            willingness_score=50,
            sentiment="neutral",
            detected_language=detected_lang,
            executive_summary=f"{lead_name} was currently busy ({detected_lang}) and asked for a callback later.",
            buying_signals=["Picked up and requested callback instead of rejecting"],
            key_objections=["Currently busy"],
            next_action="Auto-dial again at requested callback window (4 hours).",
            recommended_callback_hours=4,
            dnd_requested=False,
            diplomatic_playbook=None,
            extracted_fields={"busy": True},
        )

    return CallClassificationResult(
        category="DIPLOMATIC",
        sub_category="polite_brush_off",
        willingness_score=45,
        sentiment="neutral",
        detected_language=detected_lang,
        executive_summary=f"{lead_name} had a brief neutral conversation in {detected_lang} without a firm yes or no.",
        buying_signals=["Engaged briefly"],
        key_objections=["Unclear commitment"],
        next_action="Send concise WhatsApp intro and follow up in 48 hours.",
        recommended_callback_hours=48,
        dnd_requested=False,
        diplomatic_playbook=DiplomaticPlaybook(
            sub_type="polite_brush_off",
            true_objection_hypothesis="Lead has not yet felt strong urgency or clarity on how the service helps them.",
            strategy="Send a short value-first WhatsApp note with a real result metric and try one soft follow-up call.",
            recommended_channel="whatsapp_then_call",
            talking_points=[
                "Reference the exact ad form they filled so context is clear.",
                "Ask one quick discovery question about their current lead follow-up bottleneck.",
            ],
            whatsapp_followup_message=(
                f"Hi {lead_name}, Sravani from Callora! Thanks for taking my quick call. "
                "Sharing a 1-minute overview of how we automate instant follow-up calls for social leads — happy to chat whenever convenient."
            ),
        ),
        extracted_fields={},
    )


async def classify_call_transcript(
    transcript: list[dict[str, Any]],
    lead: dict[str, Any] | None = None,
) -> CallClassificationResult:
    """Analyze a completed call transcript using Gemini Helium structured output (with local fallback)."""
    transcript_text = format_transcript_text(transcript)
    if not transcript_text.strip():
        return _build_rule_based_classification(transcript, lead)

    api_key = settings.gemini_api_key
    if not api_key:
        return _build_rule_based_classification(transcript, lead)

    try:
        system_prompt = (PROMPTS_DIR / "post_call_classifier.txt").read_text(encoding="utf-8")
        lead_meta = ""
        if lead:
            lead_meta = (
                f"Lead Name: {lead.get('full_name')}\n"
                f"Source: {lead.get('source')} / Campaign: {lead.get('source_campaign')}\n"
                f"Company: {lead.get('company') or 'N/A'} | City: {lead.get('city') or 'N/A'}\n"
            )
        user_input = f"{lead_meta}\nTRANSCRIPT:\n{transcript_text}"

        client = genai.Client(api_key=api_key)
        interaction = client.interactions.create(
            model=settings.gemini_analysis_model,
            system_instruction=system_prompt,
            input=user_input,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": CallClassificationResult.model_json_schema(),
            },
        )
        if interaction.output_text:
            return CallClassificationResult.model_validate_json(interaction.output_text)
    except Exception as exc:
        print(f"[Classifier] Falling back to local multilingual analyzer: {type(exc).__name__}: {exc}", flush=True)

    return _build_rule_based_classification(transcript, lead)
