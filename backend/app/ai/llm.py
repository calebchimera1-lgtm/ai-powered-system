"""One way to call whichever AI service the shop has chosen.

The assistant and the invoice reader build their requests in the Messages API's shape
(system prompt, messages with text/image/document/tool blocks, tool definitions) and get
back an object with ``.content`` blocks, ``.stop_reason``, ``.usage`` and ``.model``.

* Claude (Anthropic): sent as is through Anthropic's SDK, with server-side fallbacks.
* Every other service: translated to the OpenAI-compatible Chat Completions API and the
  answer translated back, so the rest of the app does not need to know which AI it uses.

API keys are read on the server only and never sent to the browser.
"""

from __future__ import annotations

import base64
import io
import json
import logging
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

import anthropic
import httpx

from app.ai.providers import AIConfig, current
from app.core.config import get_settings

logger = logging.getLogger(__name__)

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_PDF_PAGES = 5


class AIUnavailable(Exception):
    """The AI service could not answer; the message is safe to show to staff."""


def _require() -> AIConfig:
    config = current()
    if config is None:
        raise AIUnavailable(
            "The AI features are not set up: an administrator chooses an AI service and enters "
            "its API key under Administration → AI settings."
        )
    return config


def create(*, output_config: dict[str, Any] | None = None, **kw: Any) -> Any:
    """Send one request to the configured AI service.

    Raises AIUnavailable with a readable reason for every API or network failure."""
    return create_with(_require(), output_config=output_config, **kw)


def create_with(config: AIConfig, *, output_config: dict[str, Any] | None = None, **kw: Any) -> Any:
    """As create(), with explicit settings (the settings page's "Test connection")."""
    if config.is_anthropic:
        return _anthropic_create(config, output_config, **kw)
    return _openai_create(config, output_config, **kw)


def text_of(response: Any) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def usage_of(response: Any) -> dict[str, int]:
    u = response.usage
    return {
        "input_tokens": int(getattr(u, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(u, "output_tokens", 0) or 0),
    }


# --- Claude (Anthropic SDK) -----------------------------------------------------------------

_anthropic_client: anthropic.Anthropic | None = None
_anthropic_key: str | None = None
_pinned_anthropic_client: anthropic.Anthropic | None = None


def set_anthropic_client(client: anthropic.Anthropic | None) -> None:
    """Tests plug in a client whose HTTP transport is a fake."""
    global _pinned_anthropic_client
    _pinned_anthropic_client = client


def _anthropic(config: AIConfig) -> anthropic.Anthropic:
    global _anthropic_client, _anthropic_key
    if _pinned_anthropic_client is not None:
        return _pinned_anthropic_client
    if _anthropic_client is None or _anthropic_key != config.api_key:
        _anthropic_client = anthropic.Anthropic(
            api_key=config.api_key, timeout=180.0, max_retries=2
        )
        _anthropic_key = config.api_key
    return _anthropic_client


def _anthropic_create(config: AIConfig, output_config: dict[str, Any] | None, **kw: Any) -> Any:
    out = {"effort": config.effort, **(output_config or {})}
    try:
        response = _anthropic(config).beta.messages.create(
            model=config.model,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config=out,
            **kw,
        )
    except anthropic.AuthenticationError as exc:
        raise AIUnavailable("Anthropic refused the API key. Check it under AI settings.") from exc
    except anthropic.PermissionDeniedError as exc:
        raise AIUnavailable("This API key is not allowed to use that Claude model.") from exc
    except anthropic.NotFoundError as exc:
        raise AIUnavailable(f"Anthropic does not know the model “{config.model}”.") from exc
    except anthropic.RateLimitError as exc:
        raise AIUnavailable("The AI service is busy. Please try again in a minute.") from exc
    except anthropic.APITimeoutError as exc:
        raise AIUnavailable("The AI service took too long to answer. Please try again.") from exc
    except anthropic.APIConnectionError as exc:
        raise AIUnavailable(
            "The AI service could not be reached. Check the server's internet connection."
        ) from exc
    except anthropic.APIStatusError as exc:
        logger.warning("Claude API error %s: %s", exc.status_code, str(exc)[:300])
        if exc.status_code == 402 or "credit" in str(exc).lower():
            raise AIUnavailable(
                "The Anthropic account has no credit left (console.anthropic.com → Billing)."
            ) from exc
        raise AIUnavailable(
            f"The AI service answered with an error (HTTP {exc.status_code})."
        ) from exc
    if response.stop_reason == "refusal":
        raise AIUnavailable("The AI declined this request.")
    return response


# --- Any OpenAI-compatible service --------------------------------------------------------------

_pinned_http_client: httpx.Client | None = None


def set_http_client(client: httpx.Client | None) -> None:
    """Tests plug in a client whose transport is a fake."""
    global _pinned_http_client
    _pinned_http_client = client


_shared_http_client: httpx.Client | None = None


def _http() -> httpx.Client:
    global _shared_http_client
    if _pinned_http_client is not None:
        return _pinned_http_client
    if _shared_http_client is None:
        _shared_http_client = httpx.Client(timeout=httpx.Timeout(180.0, connect=15.0))
    return _shared_http_client


def _get(block: Any, key: str, default: Any = None) -> Any:
    """Blocks may be dicts (built here) or objects (an SDK or translated answer)."""
    if isinstance(block, dict):
        return block.get(key, default)
    return getattr(block, key, default)


def _pdf_parts(data_b64: str) -> list[dict[str, Any]]:
    """Most OpenAI-compatible services take images, not PDFs: send the pages as images,
    plus the PDF's own text when it has a text layer."""
    raw = base64.b64decode(data_b64)
    parts: list[dict[str, Any]] = []
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            text = "\n".join((p.extract_text() or "") for p in pdf.pages[:MAX_PDF_PAGES]).strip()
        if text:
            parts.append(
                {"type": "text", "text": f"Text layer of the attached PDF:\n{text[:20000]}"}
            )
    except Exception:  # noqa: BLE001 - the page images are still sent
        logger.info("No text layer read from PDF")
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(raw)
    try:
        for i in range(min(len(pdf), MAX_PDF_PAGES)):
            img = pdf[i].render(scale=1.6).to_pil()
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=85)
            url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
            parts.append({"type": "image_url", "image_url": {"url": url}})
    finally:
        pdf.close()
    return parts


def _user_parts(content: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Returns (parts for one user message, separate tool-result messages)."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}], []
    parts: list[dict[str, Any]] = []
    tool_messages: list[dict[str, Any]] = []
    for block in content:
        kind = _get(block, "type")
        if kind == "text":
            parts.append({"type": "text", "text": _get(block, "text", "")})
        elif kind in ("image", "document"):
            source = _get(block, "source", {}) or {}
            media, data = source.get("media_type", ""), source.get("data", "")
            if media == "application/pdf":
                parts.extend(_pdf_parts(data))
            else:
                parts.append(
                    {"type": "image_url", "image_url": {"url": f"data:{media};base64,{data}"}}
                )
        elif kind == "tool_result":
            result = _get(block, "content", "")
            if isinstance(result, list):
                result = "".join(_get(b, "text", "") for b in result)
            tool_messages.append(
                {"role": "tool", "tool_call_id": _get(block, "tool_use_id"), "content": str(result)}
            )
    return parts, tool_messages


def _assistant_message(content: Any) -> dict[str, Any]:
    if isinstance(content, str):
        return {"role": "assistant", "content": content}
    text = "".join(_get(b, "text", "") for b in content if _get(b, "type") == "text")
    calls = [
        {
            "id": _get(b, "id"),
            "type": "function",
            "function": {"name": _get(b, "name"), "arguments": json.dumps(_get(b, "input") or {})},
        }
        for b in content
        if _get(b, "type") == "tool_use"
    ]
    msg: dict[str, Any] = {"role": "assistant", "content": text or None}
    if calls:
        msg["tool_calls"] = calls
    return msg


def to_openai_messages(system: Any, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if system:
        if isinstance(system, list):
            system = "\n\n".join(_get(b, "text", "") for b in system)
        out.append({"role": "system", "content": system})
    for m in messages:
        if m["role"] == "assistant":
            out.append(_assistant_message(m["content"]))
            continue
        parts, tool_messages = _user_parts(m["content"])
        out.extend(tool_messages)  # tool results answer the previous assistant turn first
        if parts:
            only_text = all(p["type"] == "text" for p in parts)
            out.append(
                {
                    "role": "user",
                    "content": "\n".join(p["text"] for p in parts) if only_text else parts,
                }
            )
    return out


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
            },
        }
        for t in tools
    ]


def from_openai(data: dict[str, Any], model: str) -> Any:
    """An OpenAI-style answer in the shape the rest of the app reads."""
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    blocks: list[Any] = []
    if msg.get("content"):
        blocks.append(SimpleNamespace(type="text", text=msg["content"]))
    for call in msg.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        blocks.append(
            SimpleNamespace(
                type="tool_use",
                id=call.get("id") or fn.get("name"),
                name=fn.get("name"),
                input=args,
            )
        )
    finish = choice.get("finish_reason")
    if msg.get("refusal"):
        stop = "refusal"
    elif any(b.type == "tool_use" for b in blocks):
        stop = "tool_use"
    elif finish == "length":
        stop = "max_tokens"
    else:
        stop = "end_turn"
    usage = data.get("usage") or {}
    return SimpleNamespace(
        content=blocks,
        stop_reason=stop,
        model=data.get("model") or model,
        usage=SimpleNamespace(
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        ),
    )


def _error_text(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        err = body.get("error") if isinstance(body, dict) else None
        if isinstance(err, dict):
            return str(err.get("message") or "")[:200]
        if isinstance(err, str):
            return err[:200]
        if isinstance(body, list) and body and isinstance(body[0], dict):
            return str((body[0].get("error") or {}).get("message") or "")[:200]
    except ValueError:
        pass
    return resp.text[:200]


def _openai_create(
    config: AIConfig,
    output_config: dict[str, Any] | None,
    *,
    messages: list[dict[str, Any]],
    max_tokens: int = 4096,
    system: Any = None,
    tools: list[dict[str, Any]] | None = None,
    **_: Any,
) -> Any:
    body: dict[str, Any] = {
        "model": config.model,
        "messages": to_openai_messages(system, messages),
    }
    limit = min(max_tokens, get_settings().ai_max_output_tokens)
    # OpenAI's newer models only accept max_completion_tokens; most others want max_tokens.
    body["max_completion_tokens" if config.provider == "openai" else "max_tokens"] = limit
    if tools:
        body["tools"] = to_openai_tools(tools)
    fmt = (output_config or {}).get("format")
    if fmt and fmt.get("type") == "json_schema":
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "answer", "schema": fmt["schema"]},
        }
    headers = {"Content-Type": "application/json"}
    if config.api_key:
        headers["Authorization"] = f"Bearer {config.api_key}"
    if config.provider == "openrouter":
        headers["X-Title"] = "Smart Inventory"
    url = f"{config.base_url}/chat/completions"
    resp = _post(url, body, headers, config)
    if resp.status_code == 400 and "response_format" in body:
        # Some services do not support JSON schemas: ask for plain JSON, schema in the prompt.
        schema = body.pop("response_format")["json_schema"]["schema"]
        body["response_format"] = {"type": "json_object"}
        body["messages"].append(
            {
                "role": "user",
                "content": "Answer with JSON only, following this JSON schema:\n"
                + json.dumps(schema),
            }
        )
        resp = _post(url, body, headers, config)
        if resp.status_code == 400:
            body.pop("response_format")
            resp = _post(url, body, headers, config)
    _raise_for(resp, config)
    try:
        data = resp.json()
    except ValueError as exc:
        raise AIUnavailable("The AI service sent an answer the app could not read.") from exc
    response = from_openai(data, config.model)
    if response.stop_reason == "refusal":
        raise AIUnavailable("The AI declined this request.")
    return response


def _post(
    url: str, body: dict[str, Any], headers: dict[str, str], config: AIConfig
) -> httpx.Response:
    try:
        return _http().post(url, json=body, headers=headers)
    except httpx.TimeoutException as exc:
        raise AIUnavailable("The AI service took too long to answer. Please try again.") from exc
    except httpx.HTTPError as exc:
        raise AIUnavailable(_unreachable(config)) from exc


def _unreachable(config: AIConfig) -> str:
    message = (
        f"{config.label} could not be reached at {config.base_url}. Check the address and the "
        "server's internet connection."
    )
    host = (urlparse(config.base_url).hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        message += (
            " “localhost” means the machine the app's server runs on. Make sure the model "
            "server is running there (for Ollama: “ollama serve”). If the app runs in Docker, "
            "use http://host.docker.internal instead of localhost (for example "
            "http://host.docker.internal:11434/v1), and let Ollama listen beyond localhost "
            "with OLLAMA_HOST=0.0.0.0."
        )
    return message


def list_models(config: AIConfig) -> list[str]:
    """The model names the service offers (for "Find models"): pulled Ollama models, the
    model loaded in LM Studio, or a hosted service's catalogue. Raises AIUnavailable."""
    if config.is_anthropic:
        try:
            return sorted(m.id for m in _anthropic(config).models.list(limit=100))
        except anthropic.AuthenticationError as exc:
            raise AIUnavailable(f"{config.label} refused the API key.") from exc
        except anthropic.APIError as exc:
            raise AIUnavailable(f"{config.label} could not list its models: {exc}") from exc
    headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
    urls = [f"{config.base_url}/models"]
    if config.provider == "ollama" and config.base_url.endswith("/v1"):
        urls.append(config.base_url[: -len("/v1")] + "/api/tags")  # Ollama's own list
    last: httpx.Response | None = None
    for url in urls:
        try:
            resp = _http().get(url, headers=headers, timeout=15.0)
        except httpx.HTTPError as exc:
            raise AIUnavailable(_unreachable(config)) from exc
        if resp.status_code < 400:
            try:
                data = resp.json()
            except ValueError:
                continue
            items = data.get("data") or data.get("models") or []
            names = {
                str(m.get("id") or m.get("name") or m.get("model") or "")
                for m in items
                if isinstance(m, dict)
            }
            return sorted(n for n in names if n)
        last = resp
    if last is not None:
        _raise_for(last, config)
    raise AIUnavailable(f"{config.label} did not list any models.")


def _raise_for(resp: httpx.Response, config: AIConfig) -> None:
    if resp.status_code < 400:
        return
    detail = _error_text(resp)
    logger.warning("%s API error %s: %s", config.label, resp.status_code, detail)
    who = config.label
    if resp.status_code == 401:
        raise AIUnavailable(f"{who} refused the API key. Check it under AI settings.")
    if resp.status_code == 403:
        raise AIUnavailable(f"{who} does not allow this API key to use “{config.model}”.")
    if resp.status_code == 404:
        raise AIUnavailable(
            f"{who} does not know the model “{config.model}” (or the address is wrong)."
        )
    if resp.status_code == 402 or "credit" in detail.lower() or "quota" in detail.lower():
        raise AIUnavailable(f"The {who} account has no credit or quota left.")
    if resp.status_code == 429:
        raise AIUnavailable(
            "The AI service is busy or the account's limit is reached. Try again in a minute."
        )
    suffix = f": {detail}" if detail else ""
    raise AIUnavailable(f"{who} answered with an error (HTTP {resp.status_code}){suffix}")
