"""Gemini Live BidiGenerateContent session builder (google-genai >= 3.11, v1beta).

Based directly on sravani-voice-agent/server/gemini_session.py:
- Uses gemini-live-1 on v1beta
- Intentionally omits language_code so Gemini Live seamlessly auto-detects and
  code-switches across Tenglish, Hinglish, Telugu, Hindi, Tamil, Kannada,
  Malayalam, Marathi, Bengali, Gujarati, Punjabi, and English!
- Tuned VAD + ContextWindowCompression + SessionResumptionConfig
"""

from __future__ import annotations

from typing import Any

from google import genai
from google.genai import types

from app.config import load_yaml_config, settings
from app.voice.prompt_builder import build_voice_system_prompt
from app.voice.tools import get_live_tool_declarations


def create_gemini_live_client(api_key: str | None = None) -> genai.Client:
    """Create a v1beta google-genai client required for Gemini Live API."""
    key = (api_key or settings.gemini_api_key).strip()
    return genai.Client(api_key=key, http_options={"api_version": "v1beta"})


def build_live_connect_config(
    voice_name: str | None = None,
    resumption_handle: str | None = None,
    lead: dict[str, Any] | None = None,
    campaign: dict[str, Any] | None = None,
    call_direction: str = "outbound",
    language_mode: str = "auto",
) -> types.LiveConnectConfig:
    """Build LiveConnectConfig for Callora's multilingual Sravani telecalling agent."""
    cfg = load_yaml_config()
    voice_cfg = cfg.get("voice", {})
    selected_voice = (
        voice_name
        or (campaign or {}).get("voice_name")
        or voice_cfg.get("default")
        or "te-in-csagent-5"
    ).strip()

    vad_cfg = cfg.get("vad", {})
    silence_ms = int(vad_cfg.get("silence_duration_ms", 600))
    prefix_padding_ms = int(vad_cfg.get("prefix_padding_ms", 150))
    custom_vocab = [str(w) for w in cfg.get("custom_vocabulary", []) if str(w).strip()]

    system_prompt = build_voice_system_prompt(
        lead=lead,
        campaign=campaign,
        call_direction=call_direction,
        language_mode=language_mode,
    )

    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=selected_voice)
            )
        ),
        system_instruction=system_prompt,
        tools=get_live_tool_declarations(),
        input_audio_transcription=types.AudioTranscriptionConfig(
            custom_vocabulary=custom_vocab if custom_vocab else None,
        ),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=prefix_padding_ms,
                silence_duration_ms=silence_ms,
            )
        ),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow(),
        ),
        session_resumption=types.SessionResumptionConfig(
            handle=resumption_handle,
        ),
    )
