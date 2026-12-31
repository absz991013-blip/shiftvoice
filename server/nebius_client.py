"""Minimal, dependency-free client for the Nebius Token Factory API.

The hackathon requires hosted model inference to call the Nebius Token Factory
API *directly* (not through a third-party router or provider). This module is
that direct client: it speaks the OpenAI-compatible HTTP API at
``https://api.tokenfactory.nebius.com/v1`` with ``Authorization: Bearer``.

Design notes
------------
* Only the Python standard library is used, so the client can run anywhere.
* Every request goes through ``_request`` which handles retries (429/5xx),
  error mapping and per-call cost accounting from the published price list.
* ``opener`` is injectable, so tests exercise the full request/response path
  with canned HTTP replies and no network access.
* ``structured()`` asks for a JSON schema first and degrades gracefully to
  JSON-object mode if the serving stack rejects ``json_schema``.
"""
from __future__ import annotations

import base64
import json
import logging
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

from .config import DEFAULT_BASE_URL, MODEL_REGISTRY

log = logging.getLogger("shiftvoice.nebius")

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class NebiusError(Exception):
    def __init__(self, message: str, status: Optional[int] = None, body: str = "", code: str = "nebus_error"):
        super().__init__(message)
        self.status = status
        self.body = body
        self.code = code


class NebiusParseError(NebiusError):
    def __init__(self, message: str, content: str = ""):
        super().__init__(message, status=None, body=content, code="parse_error")
        self.content = content


class NebiusBudgetExceeded(NebiusError):
    def __init__(self, spent: float, cap: float):
        super().__init__(
            f"Spend cap reached: ${spent:.4f} of ${cap:.2f} budget used. Raise SHIFTVOICE_BUDGET_CAP_USD to continue.",
            status=None,
            code="budget_exceeded",
        )
        self.spent = spent
        self.cap = cap


def _default_opener(method: str, url: str, headers: dict, body: Optional[bytes], timeout: float):
    """Default HTTP transport built on urllib. Returns (status, headers, body)."""
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as exc:  # 4xx/5xx still carry a body we want to read
        return exc.code, dict(exc.headers.items()) if exc.headers else {}, exc.read()
    except urllib.error.URLError as exc:
        raise NebiusError(f"Network error calling Nebius Token Factory: {exc.reason}", status=None, code="network_error")


def price_for(model: str) -> Optional[dict]:
    entry = MODEL_REGISTRY.get(model)
    if not entry:
        return None
    return entry["price_usd_per_mtok"]


def estimate_cost_usd(model: str, usage: Optional[dict]) -> float:
    """Cost in USD from a Token Factory `usage` block and the published prices."""
    price = price_for(model)
    if not price or not usage:
        return 0.0
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    details = usage.get("prompt_tokens_details") or {}
    cached = int(details.get("cached_tokens") or usage.get("cached_tokens") or 0)
    cached = max(0, min(cached, prompt_tokens))
    uncached = prompt_tokens - cached
    cost = (
        uncached * price["input"]
        + cached * price.get("cached_input", price["input"])
        + completion_tokens * price["output"]
    ) / 1_000_000.0
    return round(cost, 8)


def extract_json(text: Optional[str]) -> Optional[Any]:
    """Parse the first JSON object/array in a model reply.

    Handles ```json fences, leading prose and small trailing artefacts that
    reasoning-capable models sometimes add around a structured answer.
    """
    if not text or not isinstance(text, str):
        return None
    s = text.strip()
    if s.startswith("```"):
        # drop the opening fence line and the closing fence
        first_nl = s.find("\n")
        if first_nl != -1:
            s = s[first_nl + 1 :]
        if s.rstrip().endswith("```"):
            s = s.rstrip()[:-3]
        s = s.strip()
    try:
        return json.loads(s)
    except Exception:
        pass
    start = s.find("{")
    if start == -1:
        start = s.find("[")
        if start == -1:
            return None
    opener = s[start]
    closer = "}" if opener == "{" else "]"
    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(s)):
        ch = s[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                candidate = s[start : i + 1]
                try:
                    return json.loads(candidate)
                except Exception:
                    return None
    return None


class NebiusClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        opener: Optional[Callable[[str, str, dict, Optional[bytes], float], tuple]] = None,
        timeout: float = 90.0,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        budget_cap_usd: Optional[float] = None,
        usage_path: Optional[str] = None,
    ) -> None:
        if not api_key:
            raise ValueError("NebiusClient requires NEBIUS_API_KEY")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self._opener = opener or _default_opener
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self._sleep = sleep
        self.budget_cap_usd = budget_cap_usd
        self.usage_path = usage_path
        self.spend_usd = 0.0
        self.call_log: list[dict] = []
        if usage_path:
            self._load_usage()

    # ---------------- usage ledger ----------------
    def _load_usage(self) -> None:
        try:
            with open(self.usage_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.spend_usd = float(data.get("spend_usd") or 0.0)
        except Exception:
            self.spend_usd = 0.0

    def _save_usage(self) -> None:
        if not self.usage_path:
            return
        try:
            prev: dict = {"spend_usd": 0.0, "calls": []}
            try:
                with open(self.usage_path, "r", encoding="utf-8") as fh:
                    prev = json.load(fh)
            except Exception:
                pass
            calls = prev.get("calls", [])
            calls.extend(self.call_log[-1:])  # _save_usage runs right after each new call is appended
            with open(self.usage_path, "w", encoding="utf-8") as fh:
                json.dump(
                    {"spend_usd": round(self.spend_usd, 6), "calls": calls[-200:]},
                    fh,
                    ensure_ascii=False,
                    indent=1,
                )
        except Exception:
            pass

    def _record(self, model: str, kind: str, usage: dict, cost: float, latency_ms: int) -> None:
        self.spend_usd = round(self.spend_usd + cost, 8)
        self.call_log.append(
            {
                "ts": int(time.time()),
                "kind": kind,
                "model": model,
                "usage": usage,
                "cost_usd": cost,
                "latency_ms": latency_ms,
            }
        )
        self._save_usage()

    def _check_budget(self) -> None:
        if self.budget_cap_usd is not None and self.spend_usd >= self.budget_cap_usd:
            raise NebiusBudgetExceeded(self.spend_usd, self.budget_cap_usd)

    def budget_state(self) -> dict:
        return {
            "spent_usd": round(self.spend_usd, 5),
            "cap_usd": self.budget_cap_usd,
            "calls": len(self.call_log),
        }

    # ---------------- HTTP ----------------
    def _request(self, method: str, path: str, payload: Optional[dict] = None) -> dict:
        self._check_budget()
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "ShiftVoice-Nebius/2.0",
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
        last_error: Optional[NebiusError] = None
        for attempt in range(self.max_retries + 1):
            try:
                status, resp_headers, raw = self._opener(method, url, headers, body, self.timeout)
            except NebiusError as exc:
                last_error = exc
                if attempt < self.max_retries:
                    self._sleep(0.6 * (attempt + 1))
                    continue
                raise
            text = raw.decode("utf-8", errors="replace") if isinstance(raw, (bytes, bytearray)) else str(raw or "")
            if 200 <= status < 300:
                try:
                    return json.loads(text) if text else {}
                except Exception as exc:
                    raise NebiusError(f"Invalid JSON from Nebius API: {exc}", status=status, body=text[:2000], code="bad_json")
            # error path
            message = text[:600]
            try:
                err = json.loads(text)
                message = (err.get("error") or {}).get("message") or err.get("message") or message
            except Exception:
                pass
            last_error = NebiusError(
                f"Nebius Token Factory HTTP {status}: {message}",
                status=status,
                body=text[:4000],
                code="http_error",
            )
            if status in RETRYABLE_STATUS and attempt < self.max_retries:
                delay = 0.6 * (attempt + 1)
                retry_after = None
                for k, v in (resp_headers or {}).items():
                    if k.lower() == "retry-after":
                        retry_after = v
                if retry_after:
                    try:
                        delay = min(3.0, float(retry_after))
                    except Exception:
                        pass
                self._sleep(delay)
                continue
            raise last_error
        raise last_error or NebiusError("Unknown Nebius API failure", code="unknown")

    def list_models(self) -> dict:
        return self._request("GET", "/models")

    # ---------------- chat ----------------
    def chat(
        self,
        model: str,
        messages: list[dict],
        *,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        response_format: Optional[dict] = None,
        extra_body: Optional[dict] = None,
        kind: str = "chat",
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if response_format is not None:
            payload["response_format"] = response_format
        if extra_body:
            payload.update(extra_body)
        started = time.time()
        data = self._request("POST", "/chat/completions", payload)
        latency_ms = int((time.time() - started) * 1000)
        # One Info line per runtime call so the server log itself shows the direct
        # Token Factory endpoint and model (no router in between). The API key is
        # never logged.
        log.info("POST %s/chat/completions model=%s -> 200 (%d ms)", self.base_url, model, latency_ms)
        choices = data.get("choices") or []
        if not choices:
            raise NebiusError("Token Factory returned no choices", status=200, body=json.dumps(data)[:1000], code="empty_choices")
        choice = choices[0]
        msg = choice.get("message") or {}
        usage = data.get("usage") or {}
        cost = estimate_cost_usd(model, usage)
        self._record(model, kind, usage, cost, latency_ms)
        return {
            "content": msg.get("content"),
            "reasoning_content": msg.get("reasoning_content"),
            "finish_reason": choice.get("finish_reason"),
            "usage": usage,
            "cost_usd": cost,
            "latency_ms": latency_ms,
            "model": data.get("model", model),
            "raw": data,
        }

    def structured(
        self,
        model: str,
        messages: list[dict],
        schema: dict,
        *,
        schema_name: str = "result",
        temperature: float = 0.1,
        max_tokens: int = 1500,
        extra_body: Optional[dict] = None,
        kind: str = "structured",
    ) -> dict:
        """Return a parsed JSON object that follows `schema`.

        Tries JSON-schema response_format, then falls back to json_object and
        finally to plain text parsing. Any fallback is recorded in `mode_used`.
        """
        schema_rf = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        }
        attempts = [
            ("json_schema", schema_rf),
            ("json_object", {"type": "json_object"}),
            ("text", None),
        ]
        last_err: Optional[Exception] = None
        for label, rf in attempts:
            try:
                out = self.chat(
                    model,
                    messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    response_format=rf,
                    extra_body=extra_body,
                    kind=kind,
                )
            except NebiusError as exc:
                # Only schema/format rejections should fall through to the next mode.
                if exc.status in (400, 422) and label != "text":
                    last_err = exc
                    continue
                raise
            parsed = extract_json(out.get("content"))
            if parsed is None:
                # Some reasoning models put the answer only in content after reasoning;
                # try reasoning_content as a last resort, then fail clearly.
                parsed = extract_json(out.get("reasoning_content"))
            if isinstance(parsed, dict):
                out["parsed"] = parsed
                out["format_used"] = label
                return out
            last_err = NebiusParseError("Model reply was not valid JSON", content=str(out.get("content"))[:2000])
            if label == "text":
                break
        raise last_err or NebiusParseError("No structured output")

    def vision(
        self,
        model: str,
        *,
        system_prompt: str,
        user_prompt: str,
        schema: dict,
        schema_name: str = "extraction",
        image_bytes: bytes,
        mime: str = "image/jpeg",
        temperature: float = 0.0,
        max_tokens: int = 2500,
        extra_body: Optional[dict] = None,
    ) -> dict:
        """Send an image (base64 data URI) + text to a vision model with a JSON schema."""
        if not image_bytes:
            raise ValueError("image_bytes is required")
        b64 = base64.b64encode(image_bytes).decode("ascii")
        data_uri = f"data:{mime};base64,{b64}"
        messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": user_prompt},
                    {"type": "image_url", "image_url": {"url": data_uri}},
                ],
            },
        ]
        return self.structured(
            model,
            messages,
            schema,
            schema_name=schema_name,
            temperature=temperature,
            max_tokens=max_tokens,
            extra_body=extra_body,
            kind="vision",
        )
