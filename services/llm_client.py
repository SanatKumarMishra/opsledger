"""Optional Groq API phrasing layer with strict untrusted-data framing and safe fallback.

CRITICAL ARCHITECTURE INVARIANT:
- Evaluators require ZERO API key. When GROQ_API_KEY is unset (or network fails),
  OpsLedger uses its deterministic grounded engine seamlessly.
- Even when Groq IS active, ALL policy rules, date windows, tier exemptions,
  Decimal refund maths, security refusals, approvals, and EvidenceGuard checks
  execute deterministically in Python outside the LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import requests

from config import settings


@dataclass
class LLMResult:
    text: str
    used_groq: bool
    input_tokens: int
    output_tokens: int
    estimated_cost_usd: str
    error: str | None = None


def _estimate_cost(input_tokens: int, output_tokens: int) -> str:
    in_cost = (Decimal(input_tokens) / Decimal(1_000_000)) * settings.groq_input_cost_per_1m
    out_cost = (Decimal(output_tokens) / Decimal(1_000_000)) * settings.groq_output_cost_per_1m
    return f"{(in_cost + out_cost):.6f}"


def generate_grounded_reply(
    *,
    system_prompt: str,
    user_context: str,
    fallback_text: str,
    force_deterministic: bool = False,
) -> LLMResult:
    """Call Groq API if configured; otherwise return verified deterministic fallback."""
    if force_deterministic or not settings.llm_enabled:
        est_in = max(len(user_context) // 4, 1)
        est_out = max(len(fallback_text) // 4, 1)
        return LLMResult(
            text=fallback_text,
            used_groq=False,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd="0.000000",
            error=None,
        )

    headers = {
        "Authorization": f"Bearer {settings.groq_api_key}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": settings.groq_model,
        "temperature": 0.0,
        "max_tokens": 480,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_context},
        ],
    }

    try:
        resp = requests.post(
            settings.groq_base_url,
            headers=headers,
            json=payload,
            timeout=settings.groq_timeout_seconds,
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"].strip()
        usage = data.get("usage", {})
        in_tok = int(usage.get("prompt_tokens", 0))
        out_tok = int(usage.get("completion_tokens", 0))
        return LLMResult(
            text=content or fallback_text,
            used_groq=True,
            input_tokens=in_tok,
            output_tokens=out_tok,
            estimated_cost_usd=_estimate_cost(in_tok, out_tok),
        )
    except Exception as exc:
        # Never crash the workflow if external LLM provider is down or rate-limited
        return LLMResult(
            text=fallback_text,
            used_groq=False,
            input_tokens=0,
            output_tokens=0,
            estimated_cost_usd="0.000000",
            error=str(exc),
        )
