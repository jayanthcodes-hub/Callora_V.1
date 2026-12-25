"""Verify Callora local environment, dependencies, config, ffmpeg, and Gemini API."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    print("=== Callora Setup Health Check ===\n")
    ok = True

    print(f"Python: {sys.version.split()[0]} ({sys.executable})")

    required_pkgs = ["fastapi", "uvicorn", "google.genai", "pydantic", "dotenv", "yaml", "websockets", "httpx"]
    for pkg in required_pkgs:
        try:
            importlib.import_module(pkg)
            print(f"  [OK] {pkg}")
        except ImportError:
            print(f"  [MISSING] {pkg} -> run: pip install -r requirements.txt")
            ok = False

    from app.config import CONFIG_PATH, PROMPTS_DIR, settings
    from app.voice.recorder import find_ffmpeg

    print(f"\nConfig YAML: {'OK' if CONFIG_PATH.exists() else 'MISSING'} ({CONFIG_PATH})")
    print(f"Voice Prompt: {'OK' if (PROMPTS_DIR / 'voice_agent_prompt.txt').exists() else 'MISSING'}")
    print(f"Classifier Prompt: {'OK' if (PROMPTS_DIR / 'post_call_classifier.txt').exists() else 'MISSING'}")

    ffmpeg = find_ffmpeg()
    print(f"FFmpeg (MP3 encoding): {'OK -> ' + ffmpeg if ffmpeg else 'Not found (will save .wav recordings automatically)'}")

    env_file = ROOT / ".env"
    if not env_file.exists():
        print("\n[INFO] .env file not found yet. Copy .env.example to .env to add GEMINI_API_KEY.")
    if settings.gemini_api_key:
        print(f"GEMINI_API_KEY: Configured (Live: {settings.gemini_live_model}, Analysis: {settings.gemini_analysis_model})")
    else:
        print("GEMINI_API_KEY: Not set (Simulator, Webhooks, Local Classifier & Mock CRM still work offline!)")

    print(f"Telephony Provider: {settings.telephony_provider}")
    print("\n=== Check Complete ===")
    if ok:
        print("Run Callora locally with:")
        print("  python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
