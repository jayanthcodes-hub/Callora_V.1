"""Unit tests for Pan-Indian transliteration (Tenglish/Hinglish), language detection,
CallState intent detectors, and G.711 μ-law telephony codec.
"""

from __future__ import annotations

from app.voice.call_state import TelecallState, is_short_acknowledgement, is_termination_intent, is_wait_request
from app.voice.g711_codec import pcm16_to_ulaw, resample_pcm16, ulaw_to_pcm16
from app.voice.indic_transliterator import (
    detect_indian_language,
    devanagari_to_hinglish,
    romanize_indic_text,
    telugu_to_tenglish,
)


def test_telugu_and_hindi_romanization():
    te = telugu_to_tenglish("హలో సర్, వాట్సాప్ లో డీటెయిల్స్ పంపించండి")
    assert "Hello" in te or "halo" in te.lower()
    assert "WhatsApp" in te

    hi = devanagari_to_hinglish("नमस्ते जी, मुझे डेमो चाहिए")
    assert "namaste" in hi.lower()
    assert "demo" in hi.lower()

    mixed = romanize_indic_text("హలో, call back చేయండి")
    assert "call back" in mixed.lower()


def test_indian_language_detection():
    assert detect_indian_language("Meeru WhatsApp lo details pettandi, chusthaanu andi") == "Tenglish"
    assert detect_indian_language("Aap WhatsApp bhej do, soch ke batata hoon ji") == "Hinglish"
    assert detect_indian_language("Sure, please send me the pricing deck via email") == "Indian English"
    assert detect_indian_language("வணக்கம், pricing details sollunga") == "Tanglish"


def test_pan_indian_call_state_intents():
    assert is_termination_intent("Sare call cut cheyandi")
    assert is_termination_intent("Abhi nahi chahiye phone rakho")
    assert is_termination_intent("Bye")
    assert is_wait_request("Okka nimisham aagandi")
    assert is_wait_request("Ek minute rukiye")
    assert is_short_acknowledgement("hmm")
    assert is_short_acknowledgement("haan ji")

    st = TelecallState(call_id="call_test")
    st.observe_user_utterance("Partner tho discuss chesi chepthanu")
    assert st.emotion_hint == "hesitant_diplomatic"
    st.observe_user_utterance("Call cut cheyandi")
    assert st.termination_requested is True


def test_g711_ulaw_roundtrip_and_resample():
    pcm8k = (b"\x00\x10\x00\x20\x00\xf0\x00\xe0") * 20
    ulaw = pcm16_to_ulaw(pcm8k)
    assert len(ulaw) == len(pcm8k) // 2
    decoded = ulaw_to_pcm16(ulaw)
    assert len(decoded) == len(pcm8k)
    pcm16k = resample_pcm16(decoded, 8000, 16000)
    assert len(pcm16k) == len(decoded) * 2
