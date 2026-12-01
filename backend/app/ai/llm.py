"""Choose the AI provider: Anthropic Claude, or any service with an OpenAI-compatible API.

The assistant and the invoice reader call `create()` with Messages-API-style arguments
(system, messages with text/image/document/tool blocks, tools, optional JSON output). For
Anthropic they go to Claude as they are. For every other provider they are translated to
the OpenAI "chat completions" format, which OpenAI, Google Gemini, Groq, DeepSeek,
OpenRouter, Mistral, Together, a local Ollama and many more accept, and the answer is
translated back, so the rest of the app does not care which provider is used.

Where the settings come from: what an administrator saved under Administration → AI
settings (the key encrypted in the database), otherwise the .env file
(ANTHROPIC_API_KEY, or AI_API_KEY with AI_BASE_URL and AI_MODEL).
"""

import base64
import json
import logging
import re
import threading
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.config import get_settings
from app.core.secretbox import seal, unseal

logger = logging.getLogger(__name__)

SETTING_KEY = "ai"
# Providers that can run without an API key (a model on this computer or network).
KEYLESS = ("ollama", "lmstudio", "custom")

# Provider presets shown in the settings page. `model` is only an example: the page can
# load the provider's own list of models.
PRESETS: dict[str, dict[str, str]] = {
    "anthropic": {"label": "Anthropic Claude", "base_url": "", "model": "claude-opus-5-5"},
    "openai": {"label": "OpenAI (ChatGPT)", "base_url": "https://api.openai.com/v1", "model": ""},
    "gemini": {
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "",
    },
    "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1", "model": ""},
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": ""},
    "openrouter": {
        "label": "OpenRouter (many models)",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "",
    },
    "mistral": {"label": "Mistral AI", "base_url": "https://api.mistral.ai/v1", "model": ""},
    "ollama": {
        "label": "Ollama (model on this computer, no key)",
        "base_url": "http://host.docker.internal:11434/v1",
        "model": "",
    },
    "lmstudio": {
        "label": "LM Studio (model on this computer, no key)",
        "base_url": "http://host.docker.internal:1234/v1",
        "model": "",
    },
    "custom": {
        "label": "Other OpenAI-compatible service (online or on your network)",
        "base_url": "",
        "model": "",
    },
}


class AIUnavailable(Exception):
    """The AI service could not answer; the message is safe to show to staff."""


@dataclass
class AIConfig:
    provider: str  # a PRESETS key
    model: str
    api_key: str
    base_url: str = ""
    source: str = "settings"  # "settings" (the shop's), "personal" (one user's) or "env"
    ai_invoice_reading: bool = True

    @property
    def label(self) -> str:
        return PRESETS.get(self.provider, PRESETS["custom"])["label"]

    @property
    def native_anthropic(self) -> bool:
        return self.provider == "anthropic"


# --- Loading and saving -----------------------------------------------------------------

_lock = threading.Lock()
# (row updated_at, config): the database row is checked on every use (a cheap primary-key
# read), and the key is decrypted again only when the row changed. This keeps every server
# process in step as soon as an administrator saves new settings.
_cache: tuple[Any, AIConfig | None] | None = None


def clear_cache() -> None:
    global _cache
    with _lock:
        _cache = None
        _personal_cache.clear()


def _from_env() -> AIConfig | None:
    s = get_settings()
    if s.anthropic_api_key:
        return AIConfig(
            "anthropic", s.assistant_model, s.anthropic_api_key, "", "env", s.ai_invoice_reading
        )
    if s.ai_api_key and s.ai_base_url and s.ai_model:
        return AIConfig(
            "custom", s.ai_model, s.ai_api_key, s.ai_base_url, "env", s.ai_invoice_reading
        )
    return None


def _config_from(v: dict[str, Any]) -> AIConfig | None:
    if not v.get("enabled", True):
        return None
    key = unseal(v["api_key"]) if v.get("api_key") else ""
    if key is None:
        logger.warning("Saved AI key cannot be read (JWT_SECRET changed?); enter it again")
        return None
    if not key and v.get("provider") not in KEYLESS:
        return None
    return AIConfig(
        provider=v.get("provider", "custom"),
        model=v.get("model", ""),
        api_key=key,
        base_url=v.get("base_url", ""),
        source="settings",
        ai_invoice_reading=bool(v.get("ai_invoice_reading", True)),
    )


def personal_key(user_id: int) -> str:
    return f"ai:user:{user_id}"


def _load(setting_key: str) -> tuple[bool, Any, dict[str, Any] | None]:
    """(read ok, row stamp, value) for one settings row."""
    from app.core.database import SessionLocal
    from app.models import AppSetting

    try:
        with SessionLocal() as db:
            row = db.get(AppSetting, setting_key)
            if row is None:
                return True, None, None
            return True, row.updated_at, dict(row.value)
    except Exception:  # database not ready
        logger.exception("Could not read the AI settings")
        return False, None, None


_personal_cache: dict[int, tuple[Any, AIConfig | None]] = {}


def current(user_id: int | None = None) -> AIConfig | None:
    """The AI configuration to use: the person's own key when they saved one, else the
    shop's (saved in the app, else .env). None when nothing is set up."""
    global _cache
    if user_id is not None:
        ok, stamp, value = _load(personal_key(user_id))
        if ok and value is not None:
            with _lock:
                hit = _personal_cache.get(user_id)
            if hit is not None and hit[0] == stamp:
                cfg = hit[1]
            else:
                cfg = _config_from(value)
                if cfg is not None:
                    cfg.source = "personal"
                with _lock:
                    _personal_cache[user_id] = (stamp, cfg)
            if cfg is not None:
                return cfg
    ok, stamp, value = _load(SETTING_KEY)
    if not ok or value is None:
        return _from_env()
    with _lock:
        if _cache is not None and _cache[0] == stamp:
            return _cache[1]
    cfg = _config_from(value) or _from_env()
    with _lock:
        _cache = (stamp, cfg)
    return cfg


def enabled(user_id: int | None = None) -> bool:
    return current(user_id) is not None


def invoice_reading_enabled(user_id: int | None = None) -> bool:
    cfg = current(user_id)
    return cfg is not None and cfg.ai_invoice_reading


def validate_base_url(url: str) -> str:
    url = url.strip().rstrip("/")
    parts = urlparse(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ValueError("The address must start with https:// (or http:// for a local model).")
    if parts.scheme == "http" and not is_local_host(parts.hostname or ""):
        raise ValueError(
            "Use https:// for an online provider, so the API key is encrypted. http:// is "
            "allowed only for a model on this computer or on the shop's own network."
        )
    return url


def is_local_host(host: str) -> bool:
    """This computer, the Docker host, or the shop's own network (private addresses)."""
    import ipaddress

    host = host.lower()
    if host in ("localhost", "host.docker.internal") or host.endswith((".local", ".lan", ".home")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "." not in host  # a bare name such as "ollama" (a container or LAN machine)
    return ip.is_private or ip.is_loopback


def saved_view(db: Any, setting_key: str = SETTING_KEY) -> dict[str, Any]:
    """What the settings page shows. Never includes the key itself."""
    from app.models import AppSetting

    row = db.get(AppSetting, setting_key)
    v = dict(row.value) if row else {}
    key = unseal(v["api_key"]) if v.get("api_key") else None
    env = _from_env()
    return {
        "provider": v.get("provider"),
        "base_url": v.get("base_url", ""),
        "model": v.get("model", ""),
        "ai_invoice_reading": bool(v.get("ai_invoice_reading", True)),
        "has_key": bool(key),
        "key_hint": f"…{key[-4:]}" if key and len(key) >= 8 else None,
        "key_unreadable": bool(v.get("api_key")) and key is None,
        "updated_at": row.updated_at if row else None,
        "env_provider": env.label if env else None,
        "active": (active.label if (active := current()) else None),
    }


def save(
    db: Any,
    *,
    provider: str,
    model: str,
    base_url: str,
    api_key: str | None,
    ai_invoice_reading: bool,
    user_id: int,
    setting_key: str = SETTING_KEY,
) -> None:
    """api_key None keeps the saved key; "" removes it."""
    from app.models import AppSetting

    if provider not in PRESETS:
        raise ValueError("Unknown provider.")
    if provider == "anthropic":
        base_url = ""
    else:
        base_url = validate_base_url(base_url or PRESETS[provider]["base_url"])
    if not model.strip():
        raise ValueError("Enter the model name (press “Load models” to choose from a list).")
    row = db.get(AppSetting, setting_key)
    old = dict(row.value) if row else {}
    value = {
        "provider": provider,
        "model": model.strip()[:120],
        "base_url": base_url,
        "ai_invoice_reading": ai_invoice_reading,
        "enabled": True,
        "api_key": old.get("api_key", "")
        if api_key is None
        else (seal(api_key.strip()) if api_key.strip() else ""),
    }
    if row is None:
        db.add(AppSetting(key=setting_key, value=value, updated_by_id=user_id))
    else:
        row.value, row.updated_by_id = value, user_id
    db.flush()
    clear_cache()


def remove(db: Any, setting_key: str = SETTING_KEY) -> None:
    from app.models import AppSetting

    row = db.get(AppSetting, setting_key)
    if row is not None:
        db.delete(row)
        db.flush()
    clear_cache()


# --- Calling the model ------------------------------------------------------------------


@dataclass
class Block:
    type: str  # "text" or "tool_use"
    text: str = ""
    id: str = ""
    name: str = ""
    input: dict[str, Any] = field(default_factory=dict)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class Reply:
    content: list[Block]
    stop_reason: str  # end_turn, tool_use, max_tokens, refusal
    model: str
    usage: Usage


def create(
    *,
    system: str | None = None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    max_tokens: int = 8000,
    json_schema: dict[str, Any] | None = None,
    config: AIConfig | None = None,
) -> Any:
    """Send one request to the configured provider. Raises AIUnavailable."""
    cfg = config or current()
    if cfg is None:
        raise AIUnavailable(
            "The AI features are not set up: an administrator chooses an AI provider and "
            "enters its API key under Administration → AI settings."
        )
    if cfg.native_anthropic:
        from app.ai import claude

        kw: dict[str, Any] = {"max_tokens": max_tokens, "messages": messages}
        if system:
            kw["system"] = system
        if tools:
            kw["tools"] = tools
        if json_schema:
            kw["output_config"] = {"format": {"type": "json_schema", "schema": json_schema}}
        return claude.create(config=cfg, **kw)
    return _openai_create(cfg, system, messages, tools, json_schema)


def text_of(response: Any) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def usage_of(response: Any) -> dict[str, int]:
    u = response.usage
    return {
        "input_tokens": int(getattr(u, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(u, "output_tokens", 0) or 0),
    }


# --- OpenAI-compatible translation ------------------------------------------------------

_transport: httpx.BaseTransport | None = None


def set_transport(transport: httpx.BaseTransport | None) -> None:
    """Used by tests to replace the provider with a fake."""
    global _transport
    _transport = transport


def _attr(block: Any, name: str, default: Any = None) -> Any:
    return block.get(name, default) if isinstance(block, dict) else getattr(block, name, default)


def _pdf_as_images(data_b64: str, max_pages: int = 4) -> list[dict[str, Any]]:
    """Most OpenAI-compatible models take images but not PDFs: send the first pages."""
    from app.ai.ocr import claude_reader, engines

    pages = engines.render_pdf(base64.b64decode(data_b64), max_pages=max_pages)
    return [
        {
            "type": "image_url",
            "image_url": {
                "url": "data:image/jpeg;base64," + base64.b64encode(claude_reader._jpeg(p)).decode()
            },
        }
        for p in pages
    ]


def _to_openai_messages(system: str | None, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if system:
        out.append({"role": "system", "content": system})
    for m in messages:
        content = m["content"]
        blocks = [{"type": "text", "text": content}] if isinstance(content, str) else list(content)
        if m["role"] == "assistant":
            text = "".join(_attr(b, "text", "") for b in blocks if _attr(b, "type") == "text")
            calls = [
                {
                    "id": _attr(b, "id"),
                    "type": "function",
                    "function": {
                        "name": _attr(b, "name"),
                        "arguments": json.dumps(_attr(b, "input") or {}),
                    },
                }
                for b in blocks
                if _attr(b, "type") == "tool_use"
            ]
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        parts: list[dict[str, Any]] = []
        for b in blocks:
            kind = _attr(b, "type")
            if kind == "tool_result":
                c = _attr(b, "content", "")
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": _attr(b, "tool_use_id"),
                        "content": c if isinstance(c, str) else json.dumps(c),
                    }
                )
            elif kind == "text":
                parts.append({"type": "text", "text": _attr(b, "text", "")})
            elif kind == "image":
                src = _attr(b, "source")
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{src['media_type']};base64,{src['data']}"},
                    }
                )
            elif kind == "document":
                parts.extend(_pdf_as_images(_attr(b, "source")["data"]))
        if parts:
            if all(p["type"] == "text" for p in parts):
                out.append({"role": "user", "content": "\n\n".join(p["text"] for p in parts)})
            else:
                out.append({"role": "user", "content": parts})
    return out


def loose_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The widely supported subset of JSON Schema: a single type per field (a nullable
    field becomes optional), no null in enums, no additionalProperties. Google Gemini and
    others reject the rest."""
    out: dict[str, Any] = {}
    nullable = False
    for k, v in schema.items():
        if k == "type" and isinstance(v, list):
            types = [t for t in v if t != "null"]
            nullable = len(types) < len(v)
            out["type"] = types[0] if types else "string"
        elif k == "enum":
            out["enum"] = [e for e in v if e is not None]
        elif k in ("additionalProperties", "strict"):
            continue
        elif k == "properties":
            props = {name: loose_schema(p) for name, p in v.items()}
            out["properties"] = {n: p for n, (p, _) in props.items()}
            optional = {n for n, (_, opt) in props.items() if opt}
            if "required" in schema:
                out["required"] = [r for r in schema["required"] if r not in optional]
        elif k == "required":
            continue
        elif k == "items" and isinstance(v, dict):
            out["items"] = loose_schema(v)[0]
        else:
            out[k] = v
    return out, nullable  # type: ignore[return-value]


def _json_from(text: str) -> str:
    """Some models wrap JSON in ``` fences or add a sentence: keep the object only."""
    t = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", t, re.S)
    if fence:
        return fence.group(1)
    start, end = t.find("{"), t.rfind("}")
    return t[start : end + 1] if start != -1 and end > start else t


def _openai_create(
    cfg: AIConfig,
    system: str | None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    json_schema: dict[str, Any] | None,
) -> Reply:
    msgs = _to_openai_messages(system, messages)
    body: dict[str, Any] = {"model": cfg.model, "messages": msgs}
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": loose_schema(t["input_schema"])[0],
                },
            }
            for t in tools
        ]
    if json_schema:
        body["response_format"] = {"type": "json_object"}
        note = (
            "\n\nReply with one JSON object only, no other text, following this JSON schema:\n"
            + json.dumps(json_schema)
        )
        last = msgs[-1]
        if isinstance(last["content"], str):
            last["content"] += note
        else:
            last["content"].append({"type": "text", "text": note})
    data = _post(cfg, "/chat/completions", body)
    try:
        choice = data["choices"][0]
        msg = choice["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIUnavailable("The AI service sent an answer this app cannot read.") from exc
    content: list[Block] = []
    text = msg.get("content") or ""
    if isinstance(text, list):  # some providers return content parts
        text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
    if json_schema and text:
        text = _json_from(text)
    if text:
        content.append(Block("text", text=text))
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        content.append(
            Block(
                "tool_use",
                id=call.get("id") or fn.get("name", "call"),
                name=fn.get("name", ""),
                input=args if isinstance(args, dict) else {},
            )
        )
    finish = choice.get("finish_reason")
    stop = {
        "tool_calls": "tool_use",
        "function_call": "tool_use",
        "length": "max_tokens",
        "content_filter": "refusal",
    }.get(finish or "", "end_turn")
    if any(b.type == "tool_use" for b in content):
        stop = "tool_use"
    if stop == "refusal":
        raise AIUnavailable("The AI declined this request.")
    usage = data.get("usage") or {}
    return Reply(
        content=content,
        stop_reason=stop,
        model=str(data.get("model") or cfg.model),
        usage=Usage(int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)),
    )


def _client(cfg: AIConfig) -> httpx.Client:
    headers = {"Content-Type": "application/json"}
    if cfg.api_key:
        headers["Authorization"] = f"Bearer {cfg.api_key}"
    if cfg.provider == "openrouter":
        headers["X-Title"] = "Smart Inventory"
    return httpx.Client(
        base_url=cfg.base_url.rstrip("/"), headers=headers, timeout=180.0, transport=_transport
    )


def _explain(status: int, body: str) -> str:
    low = body.lower()
    if status in (401, 403):
        return "The AI provider refused the API key. Check it under Administration → AI settings."
    if status == 402 or "credit" in low or "quota" in low or "billing" in low:
        return "The AI provider account has no credit or quota left."
    if status == 404 and "model" in low:
        return "The AI provider does not know that model name. Choose another model."
    if status == 404:
        return "The AI provider address is wrong (nothing found there)."
    if status == 429:
        return "The AI service is busy or the free limit was reached. Try again in a minute."
    if status == 400 and ("image" in low or "vision" in low or "multimodal" in low):
        return "This model cannot read pictures. Choose a model that supports images (vision)."
    return f"The AI service answered with an error (HTTP {status})."


def _post(cfg: AIConfig, path: str, body: dict[str, Any]) -> dict[str, Any]:
    try:
        with _client(cfg) as c:
            r = c.post(path, json=body)
    except httpx.TimeoutException as exc:
        raise AIUnavailable("The AI service took too long to answer. Please try again.") from exc
    except httpx.HTTPError as exc:
        raise AIUnavailable(
            "The AI service could not be reached. Check the address and the internet connection."
        ) from exc
    if r.status_code >= 400:
        logger.warning("AI provider error %s: %s", r.status_code, r.text[:300])
        raise AIUnavailable(_explain(r.status_code, r.text[:2000]))
    try:
        return r.json()
    except ValueError as exc:
        raise AIUnavailable("The AI service sent an answer this app cannot read.") from exc


def list_models(cfg: AIConfig) -> list[str]:
    """The provider's model names, for the settings page."""
    if cfg.native_anthropic:
        from app.ai import claude

        return claude.list_models(cfg)
    try:
        with _client(cfg) as c:
            r = c.get("/models")
    except httpx.HTTPError as exc:
        raise AIUnavailable(
            "The AI service could not be reached. Check the address and the internet connection."
        ) from exc
    if r.status_code >= 400:
        raise AIUnavailable(_explain(r.status_code, r.text[:2000]))
    try:
        data = r.json()
    except ValueError as exc:
        raise AIUnavailable("The AI service sent an answer this app cannot read.") from exc
    rows = data.get("data", data) if isinstance(data, dict) else data
    names = [
        str(m.get("id")).removeprefix("models/")
        for m in rows or []
        if isinstance(m, dict) and m.get("id")
    ]
    return sorted(set(names))[:500]
