"""Seed realistic Indian telecalling demo data (Meta/IG/Google/LinkedIn leads + sample calls)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.main import _bootstrap_defaults
from app.services.lead_ingestion import ingest_lead_record
from app.services.telephony import run_simulated_call


async def seed() -> None:
    _bootstrap_defaults()

    demo_leads = [
        {
            "full_name": "Kiran Kumar Reddy",
            "phone": "+91 98480 11223",
            "email": "kiran@deccanrealty.in",
            "company": "Deccan Realty Hyderabad",
            "city": "Hyderabad",
            "source": "meta_ads",
            "source_campaign": "Hyderabad_RealEstate_Meta_LeadGen",
            "source_form_name": "Tenglish AI Calling Form",
            "preferred_language": "tenglish",
            "scenario": "willing",
            "lang": "tenglish",
        },
        {
            "full_name": "Priya Verma",
            "phone": "+91 98201 33445",
            "email": "priya@glowclinic.in",
            "company": "Glow Aesthetics Mumbai",
            "city": "Mumbai",
            "source": "instagram_ads",
            "source_campaign": "Mumbai_Clinics_IG_Reels",
            "source_form_name": "Instant WhatsApp Quote",
            "preferred_language": "hinglish",
            "scenario": "diplomatic",
            "lang": "hinglish",
        },
        {
            "full_name": "Suresh Naidu",
            "phone": "+91 98490 55667",
            "email": "suresh@vizagsolar.in",
            "company": "Vizag Solar Tech",
            "city": "Visakhapatnam",
            "source": "meta_ads",
            "source_campaign": "AP_Telangana_Solar_Leads",
            "source_form_name": "Solar Franchise Inquiry",
            "preferred_language": "tenglish",
            "scenario": "diplomatic",
            "lang": "tenglish",
        },
        {
            "full_name": "Rohit Malhotra",
            "phone": "+91 98111 77889",
            "email": "rohit@delhifinance.in",
            "company": "CapitalEdge Advisory",
            "city": "New Delhi",
            "source": "linkedin_ads",
            "source_campaign": "LinkedIn_B2B_Founders",
            "source_form_name": "Enterprise AI Sales Form",
            "preferred_language": "hinglish",
            "scenario": "not_willing",
            "lang": "hinglish",
        },
        {
            "full_name": "Ananya Iyer",
            "phone": "+91 99001 88990",
            "email": "ananya@eduspark.in",
            "company": "EduSpark Academy",
            "city": "Bengaluru",
            "source": "google_ads",
            "source_campaign": "Google_Search_AI_Telecaller",
            "source_form_name": "Google Lead Extension",
            "preferred_language": "english",
            "scenario": "callback",
            "lang": "english",
        },
    ]

    for item in demo_leads:
        scenario = item.pop("scenario")
        lang = item.pop("lang")
        lead, _ = ingest_lead_record(**item, auto_call=False)
        res = await run_simulated_call(
            lead_id=lead["id"],
            scenario=scenario,
            language=lang,
            push_to_crm=True,
        )
        print(f"[SEEDED] {lead['full_name']} ({lead['source']}) -> {res['call']['category']} ({res['call']['willingness_score']}/100)")

    print("\nSeed complete! Start server with:")
    print("  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload")


if __name__ == "__main__":
    asyncio.run(seed())
