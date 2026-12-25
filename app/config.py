"""Central configuration loader for Callora (environment + config/callora.yaml)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT_DIR / "config" / "callora.yaml"
PROMPTS_DIR = ROOT_DIR / "prompts"
DATA_DIR = ROOT_DIR / "data"
RECORDINGS_DIR = ROOT_DIR / "recordings"
LOGS_DIR = ROOT_DIR / "logs"
WEB_DIR = ROOT_DIR / "web"

for _d in (DATA_DIR, RECORDINGS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

load_dotenv(ROOT_DIR / ".env")


def _env_bool(key: str, default: bool) -> bool:
    val = os.getenv(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    """Runtime settings read from environment variables."""

    @property
    def host(self) -> str:
        return os.getenv("HOST", "127.0.0.1").strip()

    @property
    def port(self) -> int:
        return int(os.getenv("PORT", "8000"))

    @property
    def public_base_url(self) -> str:
        return os.getenv("PUBLIC_BASE_URL", f"http://{self.host}:{self.port}").rstrip("/")

    @property
    def db_path(self) -> Path:
        custom = os.getenv("CALLORA_DB_PATH", "").strip()
        return Path(custom) if custom else DATA_DIR / "callora.db"

    @property
    def gemini_api_key(self) -> str:
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if key == "your_gemini_api_key_here":
            return ""
        return key

    @property
    def gemini_live_model(self) -> str:
        return os.getenv("GEMINI_LIVE_MODEL", "gemini-live-1").strip()

    @property
    def gemini_analysis_model(self) -> str:
        return os.getenv("GEMINI_ANALYSIS_MODEL", "gemini-helium").strip()

    @property
    def telephony_provider(self) -> str:
        return os.getenv("TELEPHONY_PROVIDER", "simulator").strip().lower()

    @property
    def auto_dialer_enabled(self) -> bool:
        return _env_bool("AUTO_DIALER_ENABLED", True)

    @property
    def auto_dialer_poll_seconds(self) -> int:
        return max(2, int(os.getenv("AUTO_DIALER_POLL_SECONDS", "5")))

    @property
    def respect_trai_hours(self) -> bool:
        return _env_bool("RESPECT_TRAI_HOURS", False)

    # Meta Lead Ads
    @property
    def meta_verify_token(self) -> str:
        return os.getenv("META_VERIFY_TOKEN", "callora_meta_verify_2026").strip()

    @property
    def meta_app_secret(self) -> str:
        return os.getenv("META_APP_SECRET", "").strip()

    @property
    def meta_page_access_token(self) -> str:
        return os.getenv("META_PAGE_ACCESS_TOKEN", "").strip()

    # Google / LinkedIn / Universal webhooks
    @property
    def google_ads_webhook_key(self) -> str:
        return os.getenv("GOOGLE_ADS_WEBHOOK_KEY", "callora_google_key_2026").strip()

    @property
    def linkedin_webhook_secret(self) -> str:
        return os.getenv("LINKEDIN_WEBHOOK_SECRET", "").strip()

    @property
    def universal_webhook_token(self) -> str:
        return os.getenv("UNIVERSAL_WEBHOOK_TOKEN", "").strip()

    # Telephony credentials
    @property
    def twilio_account_sid(self) -> str:
        return os.getenv("TWILIO_ACCOUNT_SID", "").strip()

    @property
    def twilio_auth_token(self) -> str:
        return os.getenv("TWILIO_AUTH_TOKEN", "").strip()

    @property
    def twilio_phone_number(self) -> str:
        return os.getenv("TWILIO_PHONE_NUMBER", "").strip()

    @property
    def exotel_api_key(self) -> str:
        return os.getenv("EXOTEL_API_KEY", "").strip()

    @property
    def exotel_api_token(self) -> str:
        return os.getenv("EXOTEL_API_TOKEN", "").strip()

    @property
    def exotel_sid(self) -> str:
        return os.getenv("EXOTEL_SID", "").strip()

    @property
    def exotel_subdomain(self) -> str:
        return os.getenv("EXOTEL_SUBDOMAIN", "api.exotel.com").strip()

    @property
    def exotel_caller_id(self) -> str:
        return os.getenv("EXOTEL_CALLER_ID", "").strip()

    @property
    def exotel_app_id(self) -> str:
        return os.getenv("EXOTEL_APP_ID", "").strip()

    @property
    def plivo_auth_id(self) -> str:
        return os.getenv("PLIVO_AUTH_ID", "").strip()

    @property
    def plivo_auth_token(self) -> str:
        return os.getenv("PLIVO_AUTH_TOKEN", "").strip()

    @property
    def plivo_phone_number(self) -> str:
        return os.getenv("PLIVO_PHONE_NUMBER", "").strip()

    @property
    def default_crm_webhook_url(self) -> str:
        return os.getenv("DEFAULT_CRM_WEBHOOK_URL", f"{self.public_base_url}/api/crm/mock-receiver").strip()


settings = Settings()


@lru_cache(maxsize=1)
def load_yaml_config() -> dict[str, Any]:
    """Load config/callora.yaml with safe fallback."""
    if not CONFIG_PATH.exists():
        return {}
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}


def reload_yaml_config() -> dict[str, Any]:
    load_yaml_config.cache_clear()
    return load_yaml_config()
