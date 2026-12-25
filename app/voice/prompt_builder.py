"""Compiles Callora's dynamic multilingual voice agent prompt with live IST time,
lead context, campaign script, and verified services.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import PROMPTS_DIR, load_yaml_config

IST = timezone(timedelta(hours=5, minutes=30))


def build_voice_system_prompt(
    lead: dict[str, Any] | None = None,
    campaign: dict[str, Any] | None = None,
    call_direction: str = "outbound",
    language_mode: str = "auto",
) -> str:
    cfg = load_yaml_config()
    company_cfg = cfg.get("company", {})
    services = cfg.get("services", [])

    agent_name = (campaign or {}).get("agent_name") or company_cfg.get("agent_name", "Sravani")
    company_name = (campaign or {}).get("company_name") or company_cfg.get("name", "Callora Growth Solutions")

    now_ist = datetime.now(IST)
    current_date = now_ist.strftime("%A, %d %B %Y")
    current_time = now_ist.strftime("%I:%M %p IST")

    # Build lead context block
    if lead:
        lead_lines = [
            f"- Lead Name: {lead.get('full_name') or 'Unknown'}",
            f"- Source Platform: {lead.get('source', 'social_form')}",
        ]
        if lead.get("source_campaign"):
            lead_lines.append(f"- Ad Campaign: {lead['source_campaign']}")
        if lead.get("source_form_name"):
            lead_lines.append(f"- Form Submitted: {lead['source_form_name']}")
        if lead.get("company"):
            lead_lines.append(f"- Lead Company: {lead['company']}")
        if lead.get("city"):
            lead_lines.append(f"- City: {lead['city']}")
        if lead.get("notes"):
            lead_lines.append(f"- Prior Notes: {lead['notes']}")
        lead_context = "Caller / Lead Details:\n" + "\n".join(lead_lines)
    else:
        lead_context = "Caller / Lead Details:\n- Ad-hoc live studio test call (ask caller's name naturally if relevant)."

    # Build campaign script block
    if campaign and (campaign.get("script_instructions") or campaign.get("offer_summary")):
        c_lines = [f"Campaign Name: {campaign.get('name', 'Default Campaign')}"]
        if campaign.get("offer_summary"):
            c_lines.append(f"Primary Offer: {campaign['offer_summary']}")
        if campaign.get("script_instructions"):
            c_lines.append(f"Campaign Instructions:\n{campaign['script_instructions']}")
        campaign_script = "\n".join(c_lines)
    else:
        campaign_script = (
            "Campaign Instructions:\n"
            "- Follow up warmly on the lead's recent Meta/social media enquiry.\n"
            "- Understand their requirement, check if they are willing to try our service, handle diplomatic hesitations gracefully, and offer a quick demo or WhatsApp brochure."
        )

    # Services catalog
    if services:
        s_lines = ["Verified Services & Starting Prices:"]
        for svc in services:
            s_lines.append(f"- {svc.get('name')} ({svc.get('starting_price', 'Custom pricing')}): {svc.get('summary', '')}")
        services_info = "\n".join(s_lines)
    else:
        services_info = "Verified Services: Ask about the caller's needs and offer a specialist demo."

    template_path = PROMPTS_DIR / "voice_agent_prompt.txt"
    template = template_path.read_text(encoding="utf-8")

    return template.format(
        AGENT_NAME=agent_name,
        COMPANY_NAME=company_name,
        CALL_DIRECTION=call_direction,
        CURRENT_DATE_IST=current_date,
        CURRENT_TIME_IST=current_time,
        LANGUAGE_MODE=language_mode,
        LEAD_CONTEXT=lead_context,
        CAMPAIGN_SCRIPT=campaign_script,
        SERVICES_INFO=services_info,
    )
