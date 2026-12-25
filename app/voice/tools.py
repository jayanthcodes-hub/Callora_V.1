"""Live mid-call function-calling tools for Callora's Sravani Voice Agent."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from google.genai import types

from app.database import db

IST = timezone(timedelta(hours=5, minutes=30))


def get_live_tool_declarations() -> list[types.Tool]:
    """Return Gemini Live function declarations for autonomous telecalling actions."""
    return [
        types.Tool(
            function_declarations=[
                types.FunctionDeclaration(
                    name="mark_lead_qualification",
                    description=(
                        "Record the caller's live qualification category during the call: "
                        "WILLING (interested in working/using services), NOT_WILLING (declines), "
                        "DIPLOMATIC (polite stall / wants WhatsApp / will check with partner / thinking about it), "
                        "or CALLBACK_REQUESTED."
                    ),
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "category": types.Schema(
                                type=types.Type.STRING,
                                enum=["WILLING", "NOT_WILLING", "DIPLOMATIC", "CALLBACK_REQUESTED"],
                            ),
                            "sub_category": types.Schema(
                                type=types.Type.STRING,
                                description="Short tag e.g. hot_demo, price_sensitive, stakeholder_approval, competitor_happy.",
                            ),
                            "notes": types.Schema(
                                type=types.Type.STRING,
                                description="Brief note about what the caller said.",
                            ),
                        },
                        required=["category"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="book_demo_meeting",
                    description="Book a live sales demo / onboarding consultation for an interested (WILLING) lead.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "date_time": types.Schema(
                                type=types.Type.STRING,
                                description="Requested date and time in IST, e.g. 'Tomorrow 11:00 AM IST'.",
                            ),
                            "service_interest": types.Schema(
                                type=types.Type.STRING,
                                description="Which service or package the caller wants to discuss.",
                            ),
                            "attendee_email": types.Schema(
                                type=types.Type.STRING,
                                description="Optional email address for calendar invite.",
                            ),
                        },
                        required=["date_time"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="schedule_callback",
                    description="Schedule an automated follow-up callback when the lead is busy or diplomatic and wants a later touchpoint.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "preferred_time": types.Schema(
                                type=types.Type.STRING,
                                description="Human-readable preferred callback time e.g. 'Tomorrow evening 5 PM'.",
                            ),
                            "delay_hours": types.Schema(
                                type=types.Type.INTEGER,
                                description="Approximate hours from now until callback (default 24).",
                            ),
                            "reason": types.Schema(
                                type=types.Type.STRING,
                                description="Why the callback is scheduled (e.g. driving, discussing with partner).",
                            ),
                        },
                        required=["preferred_time"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="send_whatsapp_brochure",
                    description="Trigger an instant WhatsApp brochure/pricing summary message to the caller's phone number (great for Diplomatic or Willing leads).",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "language": types.Schema(
                                type=types.Type.STRING,
                                description="Preferred language for the WhatsApp message e.g. Tenglish, Hinglish, English.",
                            ),
                            "topic": types.Schema(
                                type=types.Type.STRING,
                                description="What to include e.g. pricing_deck, case_studies, demo_link.",
                            ),
                        },
                    ),
                ),
                types.FunctionDeclaration(
                    name="mark_dnd",
                    description="Immediately mark this lead as Do-Not-Disturb if they ask not to be called again.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "reason": types.Schema(type=types.Type.STRING),
                        },
                    ),
                ),
                types.FunctionDeclaration(
                    name="transfer_to_human",
                    description="Log an urgent warm-handoff request to a human senior advisor when the caller requests a specialist or complex custom pricing.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "reason": types.Schema(type=types.Type.STRING),
                        },
                        required=["reason"],
                    ),
                ),
                types.FunctionDeclaration(
                    name="end_call",
                    description="End the phone call cleanly after giving a brief warm goodbye.",
                    parameters=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "reason": types.Schema(
                                type=types.Type.STRING,
                                description="Why the call is ending e.g. caller_goodbye, demo_booked, not_interested, dnd.",
                            ),
                        },
                    ),
                ),
            ]
        )
    ]


def execute_live_tool(name: str, args: dict[str, Any], lead_id: str | None = None) -> dict[str, Any]:
    """Execute a live mid-call tool and persist updates into SQLite immediately."""
    now_ist = datetime.now(IST)

    if name == "mark_lead_qualification":
        category = str(args.get("category", "DIPLOMATIC")).upper()
        notes = str(args.get("notes", "")).strip()
        if lead_id:
            lead = db.get_lead(lead_id)
            merged_notes = f"{lead.get('notes', '')}\n[Live AI] {category}: {notes}".strip() if lead else notes
            db.update_lead(lead_id, {"category": category, "notes": merged_notes})
        return {"ok": True, "category": category, "recorded": True}

    if name == "book_demo_meeting":
        dt_str = str(args.get("date_time", "Next business day"))
        service = str(args.get("service_interest", "General Consultation"))
        booking_ref = f"CLR-{now_ist.strftime('%m%d')}-{now_ist.strftime('%H%M')}"
        if lead_id:
            lead = db.get_lead(lead_id)
            note = f"[Demo Booked {booking_ref}] {dt_str} | Service: {service}"
            merged = f"{lead.get('notes', '')}\n{note}".strip() if lead else note
            updates: dict[str, Any] = {"category": "WILLING", "status": "COMPLETED", "notes": merged}
            if args.get("attendee_email"):
                updates["email"] = str(args["attendee_email"])
            db.update_lead(lead_id, updates)
        return {
            "ok": True,
            "booking_reference": booking_ref,
            "date_time": dt_str,
            "service_interest": service,
            "message": f"Demo booked for {dt_str}. Reference {booking_ref}.",
        }

    if name == "schedule_callback":
        preferred = str(args.get("preferred_time", "Tomorrow"))
        delay_hours = int(args.get("delay_hours") or 24)
        next_at = (datetime.now(timezone.utc) + timedelta(hours=max(1, delay_hours))).replace(microsecond=0).isoformat()
        if lead_id:
            lead = db.get_lead(lead_id)
            note = f"[Callback Scheduled] {preferred} ({args.get('reason', 'caller requested')})"
            merged = f"{lead.get('notes', '')}\n{note}".strip() if lead else note
            db.update_lead(
                lead_id,
                {"status": "RETRY_SCHEDULED", "next_call_at": next_at, "notes": merged},
            )
        return {"ok": True, "preferred_time": preferred, "next_call_at": next_at}

    if name == "send_whatsapp_brochure":
        lang = str(args.get("language", "Tenglish"))
        topic = str(args.get("topic", "pricing_deck"))
        if lead_id:
            lead = db.get_lead(lead_id)
            note = f"[WhatsApp Queued] Sent {topic} brochure in {lang}"
            merged = f"{lead.get('notes', '')}\n{note}".strip() if lead else note
            db.update_lead(lead_id, {"notes": merged})
        return {"ok": True, "channel": "whatsapp", "language": lang, "topic": topic, "queued": True}

    if name == "mark_dnd":
        if lead_id:
            db.update_lead(lead_id, {"dnd": True, "category": "NOT_WILLING", "status": "DND"})
        return {"ok": True, "dnd": True, "message": "Lead added to Do-Not-Disturb list immediately."}

    if name == "transfer_to_human":
        reason = str(args.get("reason", "Caller requested human specialist"))
        if lead_id:
            lead = db.get_lead(lead_id)
            note = f"[Human Escalation] {reason}"
            merged = f"{lead.get('notes', '')}\n{note}".strip() if lead else note
            db.update_lead(lead_id, {"notes": merged})
        return {"ok": True, "escalated": True, "reason": reason}

    if name == "end_call":
        return {"ok": True, "ending": True, "reason": str(args.get("reason", "completed"))}

    return {"ok": False, "error": f"Unknown tool: {name}"}
