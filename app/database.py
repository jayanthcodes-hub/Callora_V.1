"""Thread-safe SQLite database layer for Callora (zero external ORM compile deps)."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import settings

_LOCK = threading.RLock()


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class Database:
    """Lightweight, clean SQLite repository for Callora."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or settings.db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with _LOCK:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS campaigns (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    company_name TEXT DEFAULT '',
                    agent_name TEXT DEFAULT 'Sravani',
                    voice_name TEXT DEFAULT 'te-in-csagent-5',
                    primary_language TEXT DEFAULT 'auto',
                    script_instructions TEXT DEFAULT '',
                    offer_summary TEXT DEFAULT '',
                    auto_dial_new_leads INTEGER DEFAULT 1,
                    max_retries INTEGER DEFAULT 3,
                    retry_delay_minutes INTEGER DEFAULT 60,
                    calling_start_hour INTEGER DEFAULT 9,
                    calling_end_hour INTEGER DEFAULT 21,
                    status TEXT DEFAULT 'ACTIVE',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS leads (
                    id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    phone TEXT NOT NULL,
                    normalized_phone TEXT NOT NULL,
                    email TEXT,
                    company TEXT,
                    city TEXT,
                    source TEXT DEFAULT 'manual',
                    source_campaign TEXT,
                    source_form_name TEXT,
                    external_lead_id TEXT,
                    preferred_language TEXT DEFAULT 'auto',
                    status TEXT DEFAULT 'NEW',
                    category TEXT DEFAULT 'UNCONTACTED',
                    willingness_score INTEGER DEFAULT 0,
                    campaign_id TEXT,
                    attempts INTEGER DEFAULT 0,
                    next_call_at TEXT,
                    dnd INTEGER DEFAULT 0,
                    notes TEXT DEFAULT '',
                    custom_fields_json TEXT DEFAULT '{}',
                    last_call_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(normalized_phone);
                CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status);
                CREATE INDEX IF NOT EXISTS idx_leads_category ON leads(category);

                CREATE TABLE IF NOT EXISTS calls (
                    id TEXT PRIMARY KEY,
                    lead_id TEXT,
                    campaign_id TEXT,
                    direction TEXT DEFAULT 'outbound',
                    provider TEXT DEFAULT 'browser_live',
                    provider_call_sid TEXT,
                    status TEXT DEFAULT 'INITIATED',
                    voice_name TEXT,
                    detected_language TEXT,
                    duration_seconds INTEGER DEFAULT 0,
                    recording_path TEXT,
                    recording_url TEXT,
                    transcript_json TEXT DEFAULT '[]',
                    transcript_text TEXT DEFAULT '',
                    category TEXT DEFAULT 'UNCONTACTED',
                    sub_category TEXT DEFAULT '',
                    willingness_score INTEGER DEFAULT 0,
                    sentiment TEXT DEFAULT 'neutral',
                    executive_summary TEXT DEFAULT '',
                    buying_signals_json TEXT DEFAULT '[]',
                    key_objections_json TEXT DEFAULT '[]',
                    next_action TEXT DEFAULT '',
                    diplomatic_playbook_json TEXT,
                    extracted_fields_json TEXT DEFAULT '{}',
                    metrics_json TEXT DEFAULT '{}',
                    crm_sync_status TEXT DEFAULT 'PENDING',
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    FOREIGN KEY (lead_id) REFERENCES leads(id) ON DELETE SET NULL,
                    FOREIGN KEY (campaign_id) REFERENCES campaigns(id) ON DELETE SET NULL
                );

                CREATE INDEX IF NOT EXISTS idx_calls_lead ON calls(lead_id);
                CREATE INDEX IF NOT EXISTS idx_calls_category ON calls(category);

                CREATE TABLE IF NOT EXISTS crm_targets (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    endpoint_url TEXT NOT NULL,
                    api_key TEXT,
                    api_secret TEXT,
                    headers_json TEXT DEFAULT '{}',
                    enabled INTEGER DEFAULT 1,
                    auto_push_on_call_end INTEGER DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS crm_sync_logs (
                    id TEXT PRIMARY KEY,
                    call_id TEXT,
                    lead_id TEXT,
                    target_id TEXT,
                    target_name TEXT,
                    provider TEXT,
                    status TEXT NOT NULL,
                    http_status INTEGER,
                    payload_json TEXT NOT NULL,
                    response_body TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mock_crm_inbox (
                    id TEXT PRIMARY KEY,
                    received_at TEXT NOT NULL,
                    source_header TEXT,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS webhook_events (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    event_type TEXT,
                    status TEXT DEFAULT 'PROCESSED',
                    lead_id TEXT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------
    # Row deserializers
    # ------------------------------------------------------------------
    @staticmethod
    def _row_to_campaign(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        d = dict(row)
        d["auto_dial_new_leads"] = bool(d["auto_dial_new_leads"])
        return d

    @staticmethod
    def _row_to_lead(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        d = dict(row)
        d["dnd"] = bool(d["dnd"])
        d["custom_fields"] = json.loads(d.pop("custom_fields_json") or "{}")
        return d

    @staticmethod
    def _row_to_call(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        d = dict(row)
        d["transcript"] = json.loads(d.pop("transcript_json") or "[]")
        d["buying_signals"] = json.loads(d.pop("buying_signals_json") or "[]")
        d["key_objections"] = json.loads(d.pop("key_objections_json") or "[]")
        dp = d.pop("diplomatic_playbook_json")
        d["diplomatic_playbook"] = json.loads(dp) if dp else None
        d["extracted_fields"] = json.loads(d.pop("extracted_fields_json") or "{}")
        d["metrics"] = json.loads(d.pop("metrics_json") or "{}")
        return d

    @staticmethod
    def _row_to_crm_target(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        d = dict(row)
        d["headers"] = json.loads(d.pop("headers_json") or "{}")
        d["enabled"] = bool(d["enabled"])
        d["auto_push_on_call_end"] = bool(d["auto_push_on_call_end"])
        # Mask secrets on read while exposing presence flag
        d["has_api_key"] = bool(d.get("api_key"))
        d["has_api_secret"] = bool(d.get("api_secret"))
        return d

    # ------------------------------------------------------------------
    # Campaigns CRUD
    # ------------------------------------------------------------------
    def create_campaign(self, data: dict[str, Any]) -> dict[str, Any]:
        cid = data.get("id") or new_id("cmp")
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO campaigns (
                    id, name, description, company_name, agent_name, voice_name,
                    primary_language, script_instructions, offer_summary,
                    auto_dial_new_leads, max_retries, retry_delay_minutes,
                    calling_start_hour, calling_end_hour, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    data["name"],
                    data.get("description", ""),
                    data.get("company_name", ""),
                    data.get("agent_name", "Sravani"),
                    data.get("voice_name", "te-in-csagent-5"),
                    data.get("primary_language", "auto"),
                    data.get("script_instructions", ""),
                    data.get("offer_summary", ""),
                    1 if data.get("auto_dial_new_leads", True) else 0,
                    int(data.get("max_retries", 3)),
                    int(data.get("retry_delay_minutes", 60)),
                    int(data.get("calling_start_hour", 9)),
                    int(data.get("calling_end_hour", 21)),
                    data.get("status", "ACTIVE"),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (cid,)).fetchone()
        return self._row_to_campaign(row)  # type: ignore[return-value]

    def list_campaigns(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY created_at DESC").fetchall()
        return [self._row_to_campaign(r) for r in rows if r]  # type: ignore[misc]

    def get_campaign(self, campaign_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        return self._row_to_campaign(row)

    def get_default_active_campaign(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM campaigns WHERE status = 'ACTIVE' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                row = conn.execute("SELECT * FROM campaigns ORDER BY created_at ASC LIMIT 1").fetchone()
        return self._row_to_campaign(row)

    def update_campaign(self, campaign_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "name", "description", "company_name", "agent_name", "voice_name",
            "primary_language", "script_instructions", "offer_summary",
            "auto_dial_new_leads", "max_retries", "retry_delay_minutes",
            "calling_start_hour", "calling_end_hour", "status",
        }
        fields = {k: v for k, v in updates.items() if k in allowed and v is not None}
        if not fields:
            return self.get_campaign(campaign_id)
        if "auto_dial_new_leads" in fields:
            fields["auto_dial_new_leads"] = 1 if fields["auto_dial_new_leads"] else 0
        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [campaign_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE campaigns SET {set_clause} WHERE id = ?", values)
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
        return self._row_to_campaign(row)

    def delete_campaign(self, campaign_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
        return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Leads CRUD & Queue Queries
    # ------------------------------------------------------------------
    def create_or_upsert_lead(self, data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Insert a new lead or update existing lead matched by normalized_phone.

        Returns (lead_dict, created_bool).
        """
        norm_phone = data["normalized_phone"]
        now = utc_now_iso()
        with self.connect() as conn:
            existing = conn.execute(
                "SELECT * FROM leads WHERE normalized_phone = ? LIMIT 1", (norm_phone,)
            ).fetchone()
            if existing:
                # Update metadata if enriched by a fresh form submission (do not override DND)
                merged_cf = json.loads(existing["custom_fields_json"] or "{}")
                merged_cf.update(data.get("custom_fields") or {})
                new_status = existing["status"]
                if not existing["dnd"] and data.get("auto_call") and existing["status"] in {"NEW", "FAILED", "NO_ANSWER_OR_VOICEMAIL"}:
                    new_status = "QUEUED"
                conn.execute(
                    """
                    UPDATE leads SET
                        full_name = COALESCE(NULLIF(?, ''), full_name),
                        email = COALESCE(NULLIF(?, ''), email),
                        company = COALESCE(NULLIF(?, ''), company),
                        city = COALESCE(NULLIF(?, ''), city),
                        source = COALESCE(NULLIF(?, ''), source),
                        source_campaign = COALESCE(NULLIF(?, ''), source_campaign),
                        source_form_name = COALESCE(NULLIF(?, ''), source_form_name),
                        campaign_id = COALESCE(?, campaign_id),
                        status = ?,
                        custom_fields_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        data.get("full_name", ""),
                        data.get("email") or "",
                        data.get("company") or "",
                        data.get("city") or "",
                        data.get("source") or "",
                        data.get("source_campaign") or "",
                        data.get("source_form_name") or "",
                        data.get("campaign_id"),
                        new_status,
                        json.dumps(merged_cf, ensure_ascii=False),
                        now,
                        existing["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM leads WHERE id = ?", (existing["id"],)).fetchone()
                return self._row_to_lead(row), False  # type: ignore[return-value]

            lid = data.get("id") or new_id("lead")
            status = data.get("status") or ("QUEUED" if data.get("auto_call", True) else "NEW")
            next_call = data.get("next_call_at") or (now if status == "QUEUED" else None)
            conn.execute(
                """
                INSERT INTO leads (
                    id, full_name, phone, normalized_phone, email, company, city,
                    source, source_campaign, source_form_name, external_lead_id,
                    preferred_language, status, category, willingness_score,
                    campaign_id, attempts, next_call_at, dnd, notes,
                    custom_fields_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    lid,
                    data["full_name"],
                    data["phone"],
                    norm_phone,
                    data.get("email"),
                    data.get("company"),
                    data.get("city"),
                    data.get("source", "manual"),
                    data.get("source_campaign"),
                    data.get("source_form_name"),
                    data.get("external_lead_id"),
                    data.get("preferred_language", "auto"),
                    status,
                    data.get("category", "UNCONTACTED"),
                    int(data.get("willingness_score", 0)),
                    data.get("campaign_id"),
                    int(data.get("attempts", 0)),
                    next_call,
                    1 if data.get("dnd", False) else 0,
                    data.get("notes") or "",
                    json.dumps(data.get("custom_fields") or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lid,)).fetchone()
        return self._row_to_lead(row), True  # type: ignore[return-value]

    def list_leads(
        self,
        source: str | None = None,
        category: str | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if source:
            clauses.append("source = ?")
            params.append(source)
        if category:
            clauses.append("category = ?")
            params.append(category)
        if status:
            clauses.append("status = ?")
            params.append(status)
        if search:
            like = f"%{search.strip()}%"
            clauses.append("(full_name LIKE ? OR phone LIKE ? OR company LIKE ? OR city LIKE ?)")
            params.extend([like, like, like, like])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM leads {where} ORDER BY created_at DESC LIMIT ?", params
            ).fetchall()
        return [self._row_to_lead(r) for r in rows if r]  # type: ignore[misc]

    def get_lead(self, lead_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return self._row_to_lead(row)

    def update_lead(self, lead_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "full_name", "email", "company", "city", "preferred_language",
            "status", "category", "willingness_score", "campaign_id",
            "attempts", "next_call_at", "dnd", "notes", "last_call_id",
        }
        fields = {k: v for k, v in updates.items() if k in allowed}
        if not fields:
            return self.get_lead(lead_id)
        if "dnd" in fields and fields["dnd"] is not None:
            fields["dnd"] = 1 if fields["dnd"] else 0
            if fields["dnd"] == 1:
                fields["status"] = "DND"
                fields["next_call_at"] = None
        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [lead_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE leads SET {set_clause} WHERE id = ?", values)
            row = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
        return self._row_to_lead(row)

    def delete_lead(self, lead_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM leads WHERE id = ?", (lead_id,))
        return cur.rowcount > 0

    def get_due_leads_for_dialer(self, limit: int = 5) -> list[dict[str, Any]]:
        now = utc_now_iso()
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT l.* FROM leads l
                LEFT JOIN campaigns c ON l.campaign_id = c.id
                WHERE l.dnd = 0
                  AND l.status IN ('QUEUED', 'RETRY_SCHEDULED')
                  AND (l.next_call_at IS NULL OR l.next_call_at <= ?)
                  AND (l.campaign_id IS NULL OR c.status = 'ACTIVE')
                ORDER BY l.created_at ASC
                LIMIT ?
                """,
                (now, limit),
            ).fetchall()
        return [self._row_to_lead(r) for r in rows if r]  # type: ignore[misc]

    # ------------------------------------------------------------------
    # Calls CRUD
    # ------------------------------------------------------------------
    def create_call(self, data: dict[str, Any]) -> dict[str, Any]:
        call_id = data.get("id") or new_id("call")
        now = data.get("started_at") or utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO calls (
                    id, lead_id, campaign_id, direction, provider, provider_call_sid,
                    status, voice_name, detected_language, duration_seconds,
                    recording_path, recording_url, transcript_json, transcript_text,
                    category, sub_category, willingness_score, sentiment,
                    executive_summary, buying_signals_json, key_objections_json,
                    next_action, diplomatic_playbook_json, extracted_fields_json,
                    metrics_json, crm_sync_status, started_at, ended_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    call_id,
                    data.get("lead_id"),
                    data.get("campaign_id"),
                    data.get("direction", "outbound"),
                    data.get("provider", "browser_live"),
                    data.get("provider_call_sid"),
                    data.get("status", "INITIATED"),
                    data.get("voice_name"),
                    data.get("detected_language"),
                    int(data.get("duration_seconds", 0)),
                    data.get("recording_path"),
                    data.get("recording_url"),
                    json.dumps(data.get("transcript") or [], ensure_ascii=False),
                    data.get("transcript_text") or "",
                    data.get("category", "UNCONTACTED"),
                    data.get("sub_category") or "",
                    int(data.get("willingness_score", 0)),
                    data.get("sentiment", "neutral"),
                    data.get("executive_summary") or "",
                    json.dumps(data.get("buying_signals") or [], ensure_ascii=False),
                    json.dumps(data.get("key_objections") or [], ensure_ascii=False),
                    data.get("next_action") or "",
                    json.dumps(data["diplomatic_playbook"], ensure_ascii=False)
                    if data.get("diplomatic_playbook")
                    else None,
                    json.dumps(data.get("extracted_fields") or {}, ensure_ascii=False),
                    json.dumps(data.get("metrics") or {}, ensure_ascii=False),
                    data.get("crm_sync_status", "PENDING"),
                    now,
                    data.get("ended_at"),
                ),
            )
            row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        return self._row_to_call(row)  # type: ignore[return-value]

    def update_call(self, call_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        json_map = {
            "transcript": "transcript_json",
            "buying_signals": "buying_signals_json",
            "key_objections": "key_objections_json",
            "diplomatic_playbook": "diplomatic_playbook_json",
            "extracted_fields": "extracted_fields_json",
            "metrics": "metrics_json",
        }
        scalar_allowed = {
            "provider_call_sid", "status", "voice_name", "detected_language",
            "duration_seconds", "recording_path", "recording_url", "transcript_text",
            "category", "sub_category", "willingness_score", "sentiment",
            "executive_summary", "next_action", "crm_sync_status", "ended_at",
        }
        fields: dict[str, Any] = {}
        for k, v in updates.items():
            if k in json_map:
                fields[json_map[k]] = None if v is None else json.dumps(v, ensure_ascii=False)
            elif k in scalar_allowed:
                fields[k] = v
        if not fields:
            return self.get_call(call_id)
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [call_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE calls SET {set_clause} WHERE id = ?", values)
            row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        return self._row_to_call(row)

    def get_call(self, call_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM calls WHERE id = ?", (call_id,)).fetchone()
        return self._row_to_call(row)

    def list_calls(
        self,
        category: str | None = None,
        lead_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("c.category = ?")
            params.append(category)
        if lead_id:
            clauses.append("c.lead_id = ?")
            params.append(lead_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT c.*, l.full_name AS lead_name, l.phone AS lead_phone, l.source AS lead_source
                FROM calls c
                LEFT JOIN leads l ON c.lead_id = l.id
                {where}
                ORDER BY c.started_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
        return [self._row_to_call(r) for r in rows if r]  # type: ignore[misc]

    # ------------------------------------------------------------------
    # CRM Targets & Audit Logs
    # ------------------------------------------------------------------
    def create_crm_target(self, data: dict[str, Any]) -> dict[str, Any]:
        tid = data.get("id") or new_id("crm")
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO crm_targets (
                    id, name, provider, endpoint_url, api_key, api_secret,
                    headers_json, enabled, auto_push_on_call_end, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tid,
                    data["name"],
                    data["provider"],
                    data["endpoint_url"],
                    data.get("api_key"),
                    data.get("api_secret"),
                    json.dumps(data.get("headers") or {}, ensure_ascii=False),
                    1 if data.get("enabled", True) else 0,
                    1 if data.get("auto_push_on_call_end", True) else 0,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM crm_targets WHERE id = ?", (tid,)).fetchone()
        return self._row_to_crm_target(row)  # type: ignore[return-value]

    def list_crm_targets(self, enabled_only: bool = False, include_secrets: bool = False) -> list[dict[str, Any]]:
        where = "WHERE enabled = 1" if enabled_only else ""
        with self.connect() as conn:
            rows = conn.execute(f"SELECT * FROM crm_targets {where} ORDER BY created_at DESC").fetchall()
        results = []
        for r in rows:
            item = self._row_to_crm_target(r)
            if item and not include_secrets:
                item["api_key"] = "***" if item.get("api_key") else None
                item["api_secret"] = "***" if item.get("api_secret") else None
            if item:
                results.append(item)
        return results

    def get_crm_target(self, target_id: str, include_secrets: bool = False) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM crm_targets WHERE id = ?", (target_id,)).fetchone()
        item = self._row_to_crm_target(row)
        if item and not include_secrets:
            item["api_key"] = "***" if item.get("api_key") else None
            item["api_secret"] = "***" if item.get("api_secret") else None
        return item

    def update_crm_target(self, target_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"name", "provider", "endpoint_url", "api_key", "api_secret", "enabled", "auto_push_on_call_end"}
        fields: dict[str, Any] = {}
        for k, v in updates.items():
            if k == "headers" and v is not None:
                fields["headers_json"] = json.dumps(v, ensure_ascii=False)
            elif k in allowed and v is not None:
                if k in {"enabled", "auto_push_on_call_end"}:
                    fields[k] = 1 if v else 0
                else:
                    fields[k] = v
        if not fields:
            return self.get_crm_target(target_id)
        fields["updated_at"] = utc_now_iso()
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        values = list(fields.values()) + [target_id]
        with self.connect() as conn:
            conn.execute(f"UPDATE crm_targets SET {set_clause} WHERE id = ?", values)
        return self.get_crm_target(target_id)

    def delete_crm_target(self, target_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM crm_targets WHERE id = ?", (target_id,))
        return cur.rowcount > 0

    def log_crm_sync(self, data: dict[str, Any]) -> dict[str, Any]:
        sid = new_id("sync")
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO crm_sync_logs (
                    id, call_id, lead_id, target_id, target_name, provider,
                    status, http_status, payload_json, response_body, error_message, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    data.get("call_id"),
                    data.get("lead_id"),
                    data.get("target_id"),
                    data.get("target_name"),
                    data.get("provider"),
                    data["status"],
                    data.get("http_status"),
                    json.dumps(data.get("payload") or {}, ensure_ascii=False),
                    data.get("response_body"),
                    data.get("error_message"),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM crm_sync_logs WHERE id = ?", (sid,)).fetchone()
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json") or "{}")
        return d

    def list_crm_sync_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM crm_sync_logs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["payload"] = json.loads(d.pop("payload_json") or "{}")
            out.append(d)
        return out

    def record_mock_crm_payload(self, payload: dict[str, Any], source_header: str | None = None) -> dict[str, Any]:
        mid = new_id("mcrm")
        now = utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO mock_crm_inbox (id, received_at, source_header, payload_json) VALUES (?, ?, ?, ?)",
                (mid, now, source_header, json.dumps(payload, ensure_ascii=False)),
            )
        return {"id": mid, "received_at": now, "payload": payload}

    def list_mock_crm_inbox(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM mock_crm_inbox ORDER BY received_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "received_at": r["received_at"],
                "source_header": r["source_header"],
                "payload": json.loads(r["payload_json"] or "{}"),
            }
            for r in rows
        ]

    def log_webhook_event(
        self,
        source: str,
        payload: dict[str, Any],
        event_type: str = "lead_received",
        status: str = "PROCESSED",
        lead_id: str | None = None,
    ) -> str:
        wid = new_id("wh")
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO webhook_events (id, source, event_type, status, lead_id, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (wid, source, event_type, status, lead_id, json.dumps(payload, ensure_ascii=False), utc_now_iso()),
            )
        return wid

    def list_webhook_events(self, limit: int = 40) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM webhook_events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [
            {
                "id": r["id"],
                "source": r["source"],
                "event_type": r["event_type"],
                "status": r["status"],
                "lead_id": r["lead_id"],
                "payload": json.loads(r["payload_json"] or "{}"),
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Analytics Dashboard Summary
    # ------------------------------------------------------------------
    def get_dashboard_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            total_leads = conn.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
            queued_leads = conn.execute(
                "SELECT COUNT(*) FROM leads WHERE status IN ('QUEUED', 'RETRY_SCHEDULED') AND dnd = 0"
            ).fetchone()[0]
            total_calls = conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0]
            completed_calls = conn.execute(
                "SELECT COUNT(*) FROM calls WHERE status = 'COMPLETED'"
            ).fetchone()[0]
            active_campaigns = conn.execute(
                "SELECT COUNT(*) FROM campaigns WHERE status = 'ACTIVE'"
            ).fetchone()[0]

            cat_rows = conn.execute(
                "SELECT category, COUNT(*) AS cnt FROM leads GROUP BY category"
            ).fetchall()
            categories = {r["category"]: r["cnt"] for r in cat_rows}

            src_rows = conn.execute(
                "SELECT source, COUNT(*) AS cnt FROM leads GROUP BY source"
            ).fetchall()
            sources = {r["source"]: r["cnt"] for r in src_rows}

            sync_ok = conn.execute(
                "SELECT COUNT(*) FROM crm_sync_logs WHERE status = 'SUCCESS'"
            ).fetchone()[0]
            sync_total = conn.execute("SELECT COUNT(*) FROM crm_sync_logs").fetchone()[0]

            avg_score_row = conn.execute(
                "SELECT AVG(willingness_score) FROM calls WHERE status = 'COMPLETED'"
            ).fetchone()
            avg_score = round(avg_score_row[0], 1) if avg_score_row and avg_score_row[0] is not None else 0.0

        return {
            "total_leads": total_leads,
            "queued_leads": queued_leads,
            "total_calls": total_calls,
            "completed_calls": completed_calls,
            "active_campaigns": active_campaigns,
            "willing_leads": categories.get("WILLING", 0),
            "diplomatic_leads": categories.get("DIPLOMATIC", 0),
            "not_willing_leads": categories.get("NOT_WILLING", 0),
            "callback_leads": categories.get("CALLBACK_REQUESTED", 0),
            "uncontacted_leads": categories.get("UNCONTACTED", 0),
            "categories": categories,
            "sources": sources,
            "avg_willingness_score": avg_score,
            "crm_sync_success": sync_ok,
            "crm_sync_total": sync_total,
        }


db = Database()
