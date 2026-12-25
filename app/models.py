"""Pydantic data models for Callora API, classification, webhooks, and CRM sync."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field

LeadCategory = Literal[
    "UNCONTACTED",
    "WILLING",
    "NOT_WILLING",
    "DIPLOMATIC",
    "CALLBACK_REQUESTED",
    "NO_ANSWER_OR_VOICEMAIL",
]

LeadStatus = Literal[
    "NEW",
    "QUEUED",
    "DIALING",
    "IN_CALL",
    "COMPLETED",
    "RETRY_SCHEDULED",
    "DND",
    "FAILED",
]

LeadSource = Literal[
    "meta_ads",
    "instagram_ads",
    "google_ads",
    "linkedin_ads",
    "typeform",
    "website_form",
    "whatsapp_form",
    "csv_import",
    "manual",
    "webhook",
]

CRMProviderType = Literal[
    "generic_webhook",
    "hubspot",
    "zoho",
    "leadsquared",
    "salesforce",
    "google_sheets",
]


class DiplomaticPlaybook(BaseModel):
    sub_type: Literal[
        "polite_brush_off",
        "needs_stakeholder_approval",
        "price_sensitivity",
        "timing_mismatch",
        "wants_whatsapp_details",
        "comparing_competitors",
    ] = Field(description="Primary psychological/business reason behind the diplomatic stance.")
    true_objection_hypothesis: str = Field(
        description="Candid assessment of what is truly holding this diplomatic prospect back."
    )
    strategy: str = Field(
        description="Step-by-step approach for handling this diplomatic client without pushing them away."
    )
    recommended_channel: Literal[
        "whatsapp_then_call",
        "whatsapp_case_study",
        "call_with_offer",
        "email_proposal_then_call",
    ] = Field(description="Best next touchpoint channel.")
    talking_points: list[str] = Field(
        default_factory=list,
        description="3 concrete objection-handling lines for the next conversation.",
    )
    whatsapp_followup_message: str = Field(
        description="Ready-to-send, non-pushy WhatsApp follow-up message in the caller's language (e.g. Tenglish or Hinglish)."
    )


class CallClassificationResult(BaseModel):
    category: Literal[
        "WILLING",
        "NOT_WILLING",
        "DIPLOMATIC",
        "CALLBACK_REQUESTED",
        "NO_ANSWER_OR_VOICEMAIL",
    ] = Field(description="Primary disposition bucket for CRM routing.")
    sub_category: str = Field(
        description="Specific sub-disposition e.g. hot_demo_booked, price_sensitive_diplomatic, competitor_locked, busy_driving."
    )
    willingness_score: int = Field(
        ge=0, le=100, description="0-100 likelihood of converting to a paying customer."
    )
    sentiment: Literal["positive", "neutral", "hesitant", "negative"] = Field(
        description="Overall caller emotional sentiment."
    )
    detected_language: str = Field(
        description="Detected language/code-mix e.g. Tenglish, Hinglish, Telugu, Hindi, Tamil, Kannada, English."
    )
    executive_summary: str = Field(
        description="Crisp 2-4 sentence CRM-ready executive summary of the call."
    )
    buying_signals: list[str] = Field(
        default_factory=list, description="Explicit positive signals detected in the call."
    )
    key_objections: list[str] = Field(
        default_factory=list, description="Explicit or implicit objections raised by caller."
    )
    next_action: str = Field(
        description="Immediate recommended next action for sales team or automation."
    )
    recommended_callback_hours: int | None = Field(
        default=None,
        description="Suggested hours until next follow-up (null if NOT_WILLING or DND).",
    )
    dnd_requested: bool = Field(
        default=False, description="True if caller asked never to be called again."
    )
    diplomatic_playbook: DiplomaticPlaybook | None = Field(
        default=None,
        description="Required when category is DIPLOMATIC; null otherwise.",
    )
    extracted_fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Structured fields captured: service_interest, budget, timeline, decision_maker, preferred_callback_time.",
    )


class LeadCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    phone: str = Field(min_length=7, max_length=32)
    email: str | None = None
    company: str | None = None
    city: str | None = None
    source: str = "manual"
    source_campaign: str | None = None
    source_form_name: str | None = None
    external_lead_id: str | None = None
    preferred_language: str = "auto"
    notes: str | None = None
    custom_fields: dict[str, Any] = Field(default_factory=dict)
    campaign_id: str | None = None
    auto_call: bool = True


class LeadUpdate(BaseModel):
    full_name: str | None = None
    email: str | None = None
    company: str | None = None
    city: str | None = None
    preferred_language: str | None = None
    status: str | None = None
    category: str | None = None
    campaign_id: str | None = None
    notes: str | None = None
    dnd: bool | None = None


class CampaignCreate(BaseModel):
    name: str = Field(min_length=2, max_length=140)
    description: str = ""
    company_name: str = ""
    agent_name: str = "Sravani"
    voice_name: str = "te-in-csagent-5"
    primary_language: str = "auto"
    script_instructions: str = ""
    offer_summary: str = ""
    auto_dial_new_leads: bool = True
    max_retries: int = Field(default=3, ge=0, le=10)
    retry_delay_minutes: int = Field(default=60, ge=1, le=10080)
    calling_start_hour: int = Field(default=9, ge=0, le=23)
    calling_end_hour: int = Field(default=21, ge=1, le=24)
    status: Literal["ACTIVE", "PAUSED", "DRAFT"] = "ACTIVE"


class CampaignUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    company_name: str | None = None
    agent_name: str | None = None
    voice_name: str | None = None
    primary_language: str | None = None
    script_instructions: str | None = None
    offer_summary: str | None = None
    auto_dial_new_leads: bool | None = None
    max_retries: int | None = None
    retry_delay_minutes: int | None = None
    calling_start_hour: int | None = None
    calling_end_hour: int | None = None
    status: Literal["ACTIVE", "PAUSED", "DRAFT"] | None = None


class SimulateCallRequest(BaseModel):
    lead_id: str
    campaign_id: str | None = None
    scenario: Literal["willing", "not_willing", "diplomatic", "callback", "auto"] = "auto"
    language: Literal["tenglish", "hinglish", "tanglish", "kanglish", "marathi", "english"] = "tenglish"
    push_to_crm: bool = True


class CRMTargetCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    provider: CRMProviderType = "generic_webhook"
    endpoint_url: str = Field(min_length=4)
    api_key: str | None = None
    api_secret: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True
    auto_push_on_call_end: bool = True


class CRMTargetUpdate(BaseModel):
    name: str | None = None
    provider: CRMProviderType | None = None
    endpoint_url: str | None = None
    api_key: str | None = None
    api_secret: str | None = None
    headers: dict[str, str] | None = None
    enabled: bool | None = None
    auto_push_on_call_end: bool | None = None
