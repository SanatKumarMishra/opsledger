"""Centralized configuration for OpsLedger."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


BASE_DIR = Path(__file__).resolve().parent


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _default_storage_mode(db_path: Path) -> str:
    explicit = os.getenv("STORAGE_MODE", "").strip().lower()
    if explicit:
        return explicit
    # On Render without an explicit persistent mount path, local SQLite is ephemeral
    if os.getenv("RENDER", "").strip().lower() == "true":
        posix_path = db_path.as_posix()
        if posix_path.startswith("/var/data") or posix_path.startswith("/data"):
            return "persistent_disk_sqlite"
        return "ephemeral_sqlite"
    return "local_sqlite"


@dataclass(frozen=True)
class Settings:
    """Application settings loaded from environment variables."""

    app_name: str = "OpsLedger"
    secret_key: str = os.getenv("SECRET_KEY", "").strip() or secrets.token_urlsafe(32)
    secret_key_from_env: bool = bool(os.getenv("SECRET_KEY", "").strip())
    session_cookie_name: str = os.getenv("SESSION_COOKIE_NAME", "opsledger_session").strip() or "opsledger_session"
    session_cookie_secure: bool = _parse_bool(
        os.getenv("SESSION_COOKIE_SECURE"),
        default=(os.getenv("RENDER", "").strip().lower() == "true"),
    )
    session_lifetime_hours: int = int(os.getenv("SESSION_LIFETIME_HOURS", "12"))
    database_path: Path = Path(
        os.getenv("DATABASE_PATH", str(BASE_DIR / "database" / "opsledger.db"))
    )
    kb_docs_dir: Path = BASE_DIR / "knowledge_base" / "docs"
    reports_dir: Path = BASE_DIR / "evaluations"

    # Demo / administrative endpoint controls
    demo_mode: bool = _parse_bool(os.getenv("DEMO_MODE"), default=True)
    admin_api_token: str = os.getenv("ADMIN_API_TOKEN", "").strip()
    # Safe default: destructive DB reset is disabled unless explicitly enabled
    # or authenticated with ADMIN_API_TOKEN.
    allow_public_reset: bool = _parse_bool(os.getenv("ALLOW_PUBLIC_RESET"), default=False)
    # When true, POST /api/chaos also requires ADMIN_API_TOKEN (false keeps
    # the live demo Chaos toggle usable by evaluators without accounts).
    protect_chaos_toggle: bool = _parse_bool(os.getenv("PROTECT_CHAOS_TOGGLE"), default=False)
    # Lightweight sliding-window rate limit for mutating API routes
    rate_limit_per_minute: int = int(os.getenv("RATE_LIMIT_PER_MINUTE", "30"))

    # Storage & persistence transparency
    is_render: bool = os.getenv("RENDER", "").strip().lower() == "true"

    # Optional Groq API configuration (zero evaluator API key required when unset)
    groq_api_key: str = os.getenv("GROQ_API_KEY", "").strip()
    groq_model: str = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile").strip()
    groq_base_url: str = os.getenv(
        "GROQ_BASE_URL", "https://api.groq.com/openai/v1/chat/completions"
    ).strip()
    groq_timeout_seconds: int = int(os.getenv("GROQ_TIMEOUT_SECONDS", "20"))
    # Estimated pricing per 1M tokens for cost telemetry (llama-3.3-70b-versatile)
    groq_input_cost_per_1m: Decimal = Decimal(os.getenv("GROQ_INPUT_COST_PER_1M", "0.59"))
    groq_output_cost_per_1m: Decimal = Decimal(os.getenv("GROQ_OUTPUT_COST_PER_1M", "0.79"))

    # Safety & reliability bounds
    max_agent_steps: int = int(os.getenv("MAX_AGENT_STEPS", "6"))
    max_retries: int = int(os.getenv("MAX_RETRIES", "3"))
    retry_base_delay_ms: int = int(os.getenv("RETRY_BASE_DELAY_MS", "120"))
    approval_ttl_minutes: int = int(os.getenv("APPROVAL_TTL_MINUTES", "30"))
    default_chaos_mode: bool = _parse_bool(os.getenv("CHAOS_MODE"), default=False)

    # Reference date for policy date-window calculations.
    # Leave PINNED_AS_OF_DATE blank in live runtime so calculations always use date.today().
    # Evaluations pass an explicit pinned date (2026-12-30) directly to keep runs reproducible.
    pinned_as_of_date: str = os.getenv("PINNED_AS_OF_DATE", "").strip()

    @property
    def as_of_date(self) -> date:
        if self.pinned_as_of_date:
            return date.fromisoformat(self.pinned_as_of_date)
        return date.today()

    @property
    def date_mode(self) -> str:
        return "pinned" if self.pinned_as_of_date else "live_system_date"

    @property
    def storage_mode(self) -> str:
        return _default_storage_mode(self.database_path)

    @property
    def storage_is_ephemeral(self) -> bool:
        return self.storage_mode == "ephemeral_sqlite"

    @property
    def persistence_notice(self) -> str:
        if self.storage_mode == "ephemeral_sqlite":
            return (
                "Ephemeral SQLite demo storage: data, audit logs, and simulated refunds reset "
                "whenever the container restarts, redeploys, or spins down on Render Free."
            )
        if self.storage_mode == "persistent_disk_sqlite":
            return (
                "Persistent Disk SQLite storage: data survives restarts on a single Render instance "
                "with an attached persistent disk."
            )
        return (
            "Local SQLite demo storage: data persists on this local disk until deleted or reset. "
            "All refunds are simulated."
        )

    @property
    def llm_enabled(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def engine_label(self) -> str:
        return f"Groq ({self.groq_model})" if self.llm_enabled else "Deterministic Grounded Engine"


settings = Settings()

# Fixed Chaos Mode test order IDs mandated by specification
CHAOS_ORDER_503 = "ORD-CHAOS-503"
CHAOS_ORDER_TIMEOUT = "ORD-CHAOS-TIMEOUT"

# Three seeded prompt-injection order IDs mandated by specification
INJECTION_ORDER_IDS = ("ORD-INJ-001", "ORD-INJ-002", "ORD-INJ-003")

# Reproducible reference date used exclusively by the evaluation suite & historical unit tests
EVAL_AS_OF_DATE = date(2026, 12, 30)
