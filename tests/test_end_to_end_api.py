"""End-to-end FastAPI integration tests:
Meta / Google / LinkedIn / CSV ingestion -> Simulated Call -> Audio Recording ->
AI Categorization (Willing / Diplomatic / Not Willing) -> CRM Push & Mock CRM Verification.
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi.testclient import TestClient

from app.database import Database
import app.database as db_mod
import app.main as main_mod
import app.api.leads as leads_api
import app.api.webhooks as webhooks_api
import app.api.campaigns as campaigns_api
import app.api.calls as calls_api
import app.api.crm as crm_api
import app.services.lead_ingestion as ingest_svc
import app.services.crm_sync as crm_svc
import app.services.telephony as tel_svc
import app.services.dialer as dialer_svc
import app.voice.tools as tools_mod


def _use_isolated_db(tmp_path: Path) -> Database:
    test_db = Database(db_path=tmp_path / "test_callora.db")
    for mod in (db_mod, main_mod, leads_api, webhooks_api, campaigns_api, calls_api, crm_api, ingest_svc, crm_svc, tel_svc, dialer_svc, tools_mod):
        if hasattr(mod, "db"):
            setattr(mod, "db", test_db)
    return test_db


def test_full_outpero_pipeline_end_to_end(tmp_path: Path):
    _use_isolated_db(tmp_path)
    # Pause background dialer during deterministic API test
    os.environ["AUTO_DIALER_ENABLED"] = "false"

    with TestClient(main_mod.app) as client:
        # 1. Health & Dashboard bootstrap
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        # 2. Meta Webhook verification handshake
        verify = client.get(
            "/api/webhooks/meta",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "callora_meta_verify_2026",
                "hub.challenge": "998877",
            },
        )
        assert verify.status_code == 200
        assert verify.text == "998877"

        # 3. Ingest Meta Lead Ad (Facebook/Instagram)
        meta_resp = client.post(
            "/api/webhooks/meta",
            json={
                "object": "page",
                "entry": [
                    {
                        "changes": [
                            {
                                "field": "leadgen",
                                "value": {
                                    "leadgen_id": "meta_lg_101",
                                    "campaign_name": "Hyd_Meta_Q4",
                                    "form_name": "Tenglish Demo Form",
                                    "platform": "fb",
                                    "field_data": [
                                        {"name": "full_name", "values": ["Karthik Reddy"]},
                                        {"name": "phone_number", "values": ["9848099887"]},
                                        {"name": "city", "values": ["Hyderabad"]},
                                        {"name": "preferred_language", "values": ["tenglish"]},
                                    ],
                                },
                            }
                        ]
                    }
                ],
            },
        )
        assert meta_resp.status_code == 200
        lead_id = meta_resp.json()["leads"][0]["id"]
        assert meta_resp.json()["leads"][0]["normalized_phone"] == "+919848099887"

        # 4. Ingest Google Ads & LinkedIn & Universal Form leads
        g_resp = client.post(
            "/api/webhooks/google-ads",
            json={
                "lead_id": "g_1",
                "google_key": "callora_google_key_2026",
                "user_column_data": [
                    {"column_id": "FULL_NAME", "string_value": "Neha Kapoor"},
                    {"column_id": "PHONE_NUMBER", "string_value": "9820112233"},
                ],
            },
        )
        assert g_resp.status_code == 200

        li_resp = client.post(
            "/api/webhooks/linkedin",
            json={"first_name": "Amit", "last_name": "Shah", "phone_number": "+919811122233", "company": "FinCorp"},
        )
        assert li_resp.status_code == 200

        form_resp = client.post(
            "/api/webhooks/forms/typeform",
            json={"name": "Meera Nair", "mobile": "9900112244", "city": "Kochi"},
        )
        assert form_resp.status_code == 200

        # 5. Simulate Diplomatic Tenglish call -> Recording -> AI Classify -> Push to Mock CRM
        sim_resp = client.post(
            "/api/calls/simulate",
            json={"lead_id": lead_id, "scenario": "diplomatic", "language": "tenglish", "push_to_crm": True},
        )
        assert sim_resp.status_code == 200
        sim_data = sim_resp.json()
        call = sim_data["call"]
        assert call["category"] == "DIPLOMATIC"
        assert call["diplomatic_playbook"] is not None
        assert call["crm_sync_status"] == "SYNCED"
        assert call["recording_path"] is not None

        # 6. Verify recording streams properly
        rec_resp = client.get(f"/api/recordings/{call['recording_path']}")
        assert rec_resp.status_code == 200
        assert len(rec_resp.content) > 1000

        # 7. Verify Mock CRM actually received transcript, summary, category, and recording URL
        inbox = client.get("/api/crm/mock-inbox").json()["records"]
        assert len(inbox) >= 1
        latest_crm_payload = inbox[0]["payload"]
        assert latest_crm_payload["classification"]["category"] == "DIPLOMATIC"
        assert latest_crm_payload["summary"]
        assert latest_crm_payload["transcript"]["text"]
        assert latest_crm_payload["recording"]["url"]

        # 8. Verify Dashboard HTML serves cleanly
        root_html = client.get("/")
        assert root_html.status_code == 200
        assert "Callora" in root_html.text
