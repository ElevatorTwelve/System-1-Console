"""Decision-model players for live game episodes."""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from local_config import make_ssl_context  # noqa: E402


@dataclass
class Decision:
    action: str
    probabilities: dict[str, float]
    confidence: float
    latency_s: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    returned_model: str | None = None
    error: str = ""


def _data_uri(image) -> str:
    buf = io.BytesIO()
    image.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


DEFAULT_TIMEOUT_S = 7.0


def decision_timeout() -> float:
    """Hard per-decision wall-clock budget. Override with DECISION_TIMEOUT_S."""
    raw = os.environ.get("DECISION_TIMEOUT_S", "")
    try:
        value = float(raw) if raw else DEFAULT_TIMEOUT_S
    except ValueError:
        value = DEFAULT_TIMEOUT_S
    return value if value > 0 else DEFAULT_TIMEOUT_S


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, TimeoutError) or "timed out" in str(exc).lower()


def _post_json(url: str, body: dict, key: str = "", timeout: float = DEFAULT_TIMEOUT_S) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=make_ssl_context()) as response:
        return json.loads(response.read())


class SystemOnePlayer:
    def __init__(self, name: str, endpoint: str, model: str, key: str = "",
                 image_mode: str = "content", think=False, tta: int = 1,
                 timeout_s: float | None = None) -> None:
        self.name, self.endpoint, self.model = name, endpoint, model
        self.key, self.image_mode = key, image_mode
        self.think, self.tta = think, tta
        self.timeout_s = timeout_s if timeout_s and timeout_s > 0 else decision_timeout()

    def decide(self, state_text: str, image, actions: list[str],
               descriptions: dict[str, str], instruction: str) -> Decision:
        criteria = {action: descriptions.get(action, action) for action in actions}
        questions = {"action": {"type": "choice", "instructions": instruction, "criteria": criteria}}
        if self.image_mode == "thx":
            payload = {"model": self.model, "state": state_text, "questions": questions,
                       "think": self.think, "tta": self.tta}
            if image is not None:
                payload["images"] = [_data_uri(image)]
        else:
            state = ([{"type": "text", "text": state_text},
                      {"type": "image_url", "image_url": {"url": _data_uri(image)}}]
                     if image is not None else state_text)
            payload = {"model": self.model, "state": state, "questions": questions}
        started = time.time()
        try:
            data = _post_json(self.endpoint, payload, self.key, timeout=self.timeout_s)
        except urllib.error.HTTPError as exc:
            detail = exc.read()[:300].decode(errors="replace")
            return Decision("", {}, 0.0, time.time() - started, error=f"HTTP {exc.code}: {detail}")
        except Exception as exc:  # noqa: BLE001
            if _is_timeout(exc):
                return Decision("", {}, 0.0, time.time() - started,
                                error=f"TIMEOUT after {self.timeout_s:g}s: {exc}")
            return Decision("", {}, 0.0, time.time() - started, error=f"{type(exc).__name__}: {exc}")
        if time.time() - started > self.timeout_s:
            return Decision("", {}, 0.0, time.time() - started,
                            error=f"TIMEOUT after {self.timeout_s:g}s: response arrived over budget")
        answer = ((data.get("answers") or {}).get("action") or {})
        probs = {}
        try:
            probs = {str(k): float(v) for k, v in (answer.get("probabilities") or {}).items()}
        except Exception:
            probs = {}
        action = str(answer.get("choice") or (max(probs, key=probs.get) if probs else ""))
        usage = data.get("usage") or {}
        cost = usage.get("cost")
        if cost is None:
            cost = (usage.get("cost_details") or {}).get("upstream_inference_cost")
        return Decision(
            action=action,
            probabilities=probs,
            confidence=float(answer.get("confidence", probs.get(action, 0.0)) or 0.0),
            latency_s=time.time() - started,
            input_tokens=usage.get("input_tokens", usage.get("prompt_tokens")),
            output_tokens=usage.get("output_tokens", usage.get("completion_tokens")),
            cost_usd=float(cost) if cost is not None else None,
            returned_model=data.get("model"),
        )


class QwenPlayer:
    def __init__(self, endpoint: str, model: str, key: str = "",
                 timeout_s: float | None = None) -> None:
        self.name, self.endpoint, self.model, self.key = "qwen", endpoint, model, key
        self.timeout_s = timeout_s if timeout_s and timeout_s > 0 else decision_timeout()

    def decide(self, state_text: str, image, actions: list[str],
               descriptions: dict[str, str], instruction: str) -> Decision:
        schema = {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": actions},
                "probabilities": {
                    "type": "object",
                    "properties": {a: {"type": "number", "minimum": 0, "maximum": 1} for a in actions},
                    "required": actions, "additionalProperties": False,
                },
                "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            },
            "required": ["action", "probabilities", "confidence"],
            "additionalProperties": False,
        }
        content = [{"type": "text", "text": instruction + "\n\n" + state_text + "\nLegal actions:\n" +
                    "\n".join(f"- {a}: {descriptions.get(a, a)}" for a in actions)}]
        if image is not None:
            content.append({"type": "image_url", "image_url": {"url": _data_uri(image)}})
        body = {
            "model": self.model, "temperature": 0, "top_p": 1, "max_tokens": 512,
            "messages": [
                {"role": "system", "content": "Return JSON only. Choose one declared action. Probabilities must sum to 1."},
                {"role": "user", "content": content},
            ],
            "response_format": {"type": "json_schema", "json_schema": {"name": "action", "schema": schema, "strict": True}},
        }
        started = time.time()
        try:
            data = _post_json(self.endpoint, body, self.key, timeout=self.timeout_s)
            parsed = json.loads(data["choices"][0]["message"]["content"])
        except Exception as exc:  # noqa: BLE001
            if _is_timeout(exc) or time.time() - started > self.timeout_s:
                return Decision("", {}, 0.0, time.time() - started,
                                error=f"TIMEOUT after {self.timeout_s:g}s: {exc}")
            return Decision("", {}, 0.0, time.time() - started, error=f"{type(exc).__name__}: {exc}")
        if time.time() - started > self.timeout_s:
            return Decision("", {}, 0.0, time.time() - started,
                            error=f"TIMEOUT after {self.timeout_s:g}s: response arrived over budget")
        probs = {str(k): float(v) for k, v in (parsed.get("probabilities") or {}).items()}
        total = sum(probs.values()) or 1.0
        probs = {key: value / total for key, value in probs.items()}
        usage = data.get("usage") or {}
        return Decision(
            action=str(parsed.get("action", "")), probabilities=probs,
            confidence=float(parsed.get("confidence", probs.get(str(parsed.get("action")), 0.0)) or 0.0),
            latency_s=time.time() - started,
            input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"),
            returned_model=data.get("model"))


def make_player(spec: str):
    if spec == "heuristic":
        return None
    if spec == "jev":
        return SystemOnePlayer("jev", "https://api.typesafe.ai/v1/systemone",
                               os.environ.get("JEV_MODEL", "jev-latest"), os.environ.get("JEV_API_KEY", ""))
    hosted = {
        "microsoft": "microsoft/microsoft-decision-1.1",
        "google": "google/gemini-decision-1",
        "clef-flash": "cloudflare/clef-flash",
        "clef-large": "cloudflare/clef",
    }
    if spec in hosted:
        return SystemOnePlayer(spec, "https://openrouter.ai/api/v1/systemone", hosted[spec],
                               os.environ.get("OPENROUTER_API_KEY", ""))
    if spec == "thx" or spec.startswith("thx-"):
        think, tta = ("auto", 1) if spec == "thx-auto" else (False, 4) if spec == "thx-tta4" else (False, 1)
        base = os.environ.get("THX02_BASE_URL", "http://127.0.0.1:8200").rstrip("/")
        endpoint = base if base.endswith("/v1/systemone") else base + "/v1/systemone"
        return SystemOnePlayer(spec, endpoint, "THX-02",
                               os.environ.get("THX_API_KEY", ""), image_mode="thx", think=think, tta=tta)
    if spec == "qwen":
        base = os.environ.get("QWEN_BASE_URL", "http://127.0.0.1:18080/v1/chat/completions")
        return QwenPlayer(base, os.environ.get("QWEN_MODEL", "qwen3.8-27b-q8"),
                          os.environ.get("QWEN_API_KEY", ""))
    raise ValueError(f"unknown player {spec}")
