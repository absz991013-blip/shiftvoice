"""Runtime settings for the ShiftVoice 2.0 prototype.

Everything that touches the Nebius Token Factory API is configured through
environment variables so no key is ever stored in source or in the browser.

  NEBIUS_API_KEY        Token Factory API key (never leaves the server)
  NEBIUS_BASE_URL       default https://api.tokenfactory.nebius.com/v1
  SHIFTVOICE_MODE       live | replay   (default: live when a key is present, else replay)
  NEBIUS_VISION_MODEL   default nvidia/Nemotron-3.5-Super-VL
  NEBIUS_TEXT_MODEL     default Qwen/Qwen3-30B-A3B-Instruct-2507
  NEBIUS_DRAFT_MODEL    default nvidia/Nemotron-3_5-Lightning
  NEBIUS_REASONING_EFFORT  optional extra_body reasoning_effort (e.g. low)
  SHIFTVOICE_BUDGET_CAP_USD  hard spend cap in USD (default 3.00)
  SHIFTVOICE_STATE_DIR   where usage.json / approved_logs.json live (default prototype/.state)
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # prototype/

# Default public endpoint of Nebius Token Factory (OpenAI-compatible).
# The project calls this directly; no third-party router or aggregator is used.
DEFAULT_BASE_URL = "https://api.tokenfactory.nebius.com/v1"

# Model catalog source: https://tokenfactory.nebius.com/model-catalog.md (checked 2026-12-20)
MODEL_REGISTRY = {
    "nvidia/Nemotron-3.5-Super-VL": {
        "role": "vision",
        "name": "Nemotron 3.5 Super VL",
        "vendor": "NVIDIA",
        "params_b": 121,
        "context_k": 1024,
        "modalities": ["text", "image", "video"],
        "price_usd_per_mtok": {"input": 0.30, "cached_input": 0.06, "output": 0.90},
        "hosting_provider": "Nebius Token Factory",
        "region": "us-north1",
    },
    "Qwen/Qwen3-30B-A3B-Instruct-2507": {
        "role": "grounded answer + handover brief",
        "name": "Qwen3-30B-A3B-Instruct-2507",
        "vendor": "Qwen",
        "params_b": 30.5,
        "context_k": 262,
        "modalities": ["text"],
        "price_usd_per_mtok": {"input": 0.10, "cached_input": 0.10, "output": 0.30},
        "hosting_provider": "Nebius Token Factory",
        "region": "eu-north1",
    },
    "nvidia/Nemotron-3_5-Lightning": {
        "role": "log draft normalisation",
        "name": "Nemotron 3.5 Lightning",
        "vendor": "NVIDIA",
        "params_b": 30,
        "context_k": 1024,
        "modalities": ["text"],
        "price_usd_per_mtok": {"input": 0.06, "cached_input": 0.03, "output": 0.24},
        "hosting_provider": "Nebius Token Factory",
        "region": "eu-north1",
    },
}


def _bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self) -> None:
        key = os.environ.get("NEBIUS_API_KEY", "").strip()
        self.api_key = key
        self.base_url = os.environ.get("NEBIUS_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        mode = os.environ.get("SHIFTVOICE_MODE", "").strip().lower()
        if not mode:
            mode = "live" if key else "replay"
        self.mode = mode if mode in ("live", "replay") else "replay"

        self.vision_model = os.environ.get("NEBIUS_VISION_MODEL", "nvidia/Nemotron-3.5-Super-VL")
        self.text_model = os.environ.get("NEBIUS_TEXT_MODEL", "Qwen/Qwen3-30B-A3B-Instruct-2507")
        self.draft_model = os.environ.get("NEBIUS_DRAFT_MODEL", "nvidia/Nemotron-3_5-Lightning")
        self.reasoning_effort = os.environ.get("NEBIUS_REASONING_EFFORT", "").strip() or None

        self.temperature = float(os.environ.get("NEBIUS_TEMPERATURE", "0.2"))
        # Reasoning models count reasoning tokens against max_tokens; leave headroom.
        self.max_output_tokens = int(os.environ.get("NEBIUS_MAX_OUTPUT_TOKENS", "3000"))
        self.request_timeout = float(os.environ.get("NEBIUS_TIMEOUT", "90"))
        self.max_retries = int(os.environ.get("NEBIUS_MAX_RETRIES", "2"))
        self.budget_cap_usd = float(os.environ.get("SHIFTVOICE_BUDGET_CAP_USD", "3.00"))
        self.max_image_bytes = int(os.environ.get("SHIFTVOICE_MAX_IMAGE_BYTES", str(4 * 1024 * 1024)))
        self.confidence_floor = float(os.environ.get("SHIFTVOICE_CONFIDENCE_FLOOR", "0.42"))
        self.field_confidence_floor = float(os.environ.get("SHIFTVOICE_FIELD_CONFIDENCE_FLOOR", "0.80"))
        self.allow_replay = _bool_env("SHIFTVOICE_ALLOW_REPLAY", True)

        self.state_dir = Path(os.environ.get("SHIFTVOICE_STATE_DIR", str(ROOT / ".state")))
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.fixtures_dir = ROOT / "fixtures"
        self.web_dir = ROOT / "web"
        self.eval_dir = ROOT / "eval"

    @property
    def has_key(self) -> bool:
        return bool(self.api_key)

    @property
    def live_enabled(self) -> bool:
        return self.mode == "live" and self.has_key

    def public_dict(self) -> dict:
        """Configuration safe to send to the browser (no key)."""
        return {
            "mode": self.mode,
            "live": self.live_enabled,
            "has_key": self.has_key,
            "base_url": self.base_url,
            "models": {
                "vision": self.vision_model,
                "text": self.text_model,
                "draft": self.draft_model,
            },
            "budget_cap_usd": self.budget_cap_usd,
            "confidence_floor": self.confidence_floor,
            "field_confidence_floor": self.field_confidence_floor,
        }
