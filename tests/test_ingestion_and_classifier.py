"""Tests for phone normalization, multi-source lead ingestion, and Willing/Diplomatic/Not Willing classification."""

from __future__ import annotations

import asyncio

from app.services.classifier import _build_rule_based_classification
from app.services.lead_ingestion import normalize_phone


def test_indian_phone_normalization():
    assert normalize_phone("9848012345") == "+919848012345"
    assert normalize_phone("09848012345") == "+919848012345"
    assert normalize_phone("+91 98480-12345") == "+919848012345"
    assert normalize_phone("919848012345") == "+919848012345"
    assert normalize_phone("+1 (415) 555-0199") == "+14155550199"


def test_classifier_willing_tenglish():
    transcript = [
        {"role": "assistant", "text": "Hello Ramesh garu! Nenu Sravani, Callora nunchi call chesthunnanu."},
        {"role": "user", "text": "Haan cheppandi, naku definitely interest undi. Repu 11 AM ki demo book cheyandi."},
    ]
    res = _build_rule_based_classification(transcript, {"full_name": "Ramesh"})
    assert res.category == "WILLING"
    assert res.willingness_score >= 70
    assert res.detected_language == "Tenglish"


def test_classifier_diplomatic_hinglish_generates_playbook():
    transcript = [
        {"role": "assistant", "text": "Hi Priya ji! Main Sravani bol rahi hoon Callora se."},
        {"role": "user", "text": "Accha theek hai, aap WhatsApp bhej do, partner aur team se discuss karke soch ke batata hoon."},
    ]
    res = _build_rule_based_classification(transcript, {"full_name": "Priya"})
    assert res.category == "DIPLOMATIC"
    assert res.diplomatic_playbook is not None
    assert res.diplomatic_playbook.sub_type == "needs_stakeholder_approval"
    assert "Priya" in res.diplomatic_playbook.whatsapp_followup_message
    assert res.detected_language == "Hinglish"


def test_classifier_not_willing_dnd():
    transcript = [
        {"role": "assistant", "text": "Hello sir!"},
        {"role": "user", "text": "Naku avasaram ledhu, malli call cheyoddu please."},
    ]
    res = _build_rule_based_classification(transcript, {"full_name": "Rajesh"})
    assert res.category == "NOT_WILLING"
    assert res.dnd_requested is True
    assert res.willingness_score <= 20


def test_classifier_callback_busy_driving():
    transcript = [
        {"role": "assistant", "text": "Hi Ananya, Sravani from Callora."},
        {"role": "user", "text": "I'm actually driving and busy right now, please call me back later this evening."},
    ]
    res = _build_rule_based_classification(transcript, {"full_name": "Ananya"})
    assert res.category == "CALLBACK_REQUESTED"
    assert res.recommended_callback_hours == 4

