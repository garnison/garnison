"""Traduction Anthropic Messages ↔ OpenAI Chat Completions, dans la passerelle modèles.

Le runtime parle toujours le format de son fournisseur déclaré. Quand la passerelle envoie
l'appel ailleurs (secours, changement de modèle, banc d'essai), elle traduit la requête, tout
l'historique compris (messages, appels d'outils, résultats), puis la réponse dans l'autre sens.
Le runtime ne voit aucune différence. Pas de streaming (non pris en charge par la passerelle).
"""

from __future__ import annotations

import json
import secrets
from typing import Any

ANTHROPIC_STOP = {"stop": "end_turn", "tool_calls": "tool_use", "length": "max_tokens"}
OPENAI_STOP = {v: k for k, v in ANTHROPIC_STOP.items()} | {"stop_sequence": "stop"}
DEFAULT_MAX_TOKENS = 4096


def family_of(provider: str) -> str:
    return "anthropic" if provider == "anthropic" else "openai"


def _text_of(content: Any) -> str:
    """Texte d'un contenu Anthropic (chaîne ou liste de blocs)."""
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
        elif isinstance(b, dict) and b.get("type") == "image":
            parts.append("[image non transmise]")
    return "\n".join(p for p in parts if p)


# --- Anthropic → OpenAI ----------------------------------------------------------------


def anthropic_to_openai_request(body: dict[str, Any], model: str) -> dict[str, Any]:
    out: list[dict[str, Any]] = []
    system = body.get("system")
    if system:
        out.append({"role": "system", "content": _text_of(system)})
    for m in body.get("messages", []):
        content = m.get("content")
        if m.get("role") == "assistant":
            blocks = [{"type": "text", "text": content}] if isinstance(content, str) else content
            text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
            calls = [
                {
                    "id": b["id"], "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)},
                }
                for b in blocks
                if b.get("type") == "tool_use"
            ]  # fmt: skip
            msg: dict[str, Any] = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        if isinstance(content, str):
            out.append({"role": "user", "content": content})
            continue
        # Utilisateur : résultats d'outils (un message « tool » chacun) puis le texte éventuel.
        texts = []
        for b in content or []:
            if b.get("type") == "tool_result":
                res = _text_of(b.get("content"))
                if b.get("is_error"):
                    res = f"ERREUR : {res}"
                out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": res})
            else:
                t = _text_of([b])
                if t:
                    texts.append(t)
        if texts:
            out.append({"role": "user", "content": "\n".join(texts)})
    req: dict[str, Any] = {"model": model, "messages": out}
    if body.get("max_tokens"):
        req["max_tokens"] = body["max_tokens"]
    for k in ("temperature", "top_p"):
        if k in body:
            req[k] = body[k]
    if body.get("stop_sequences"):
        req["stop"] = body["stop_sequences"]
    if body.get("tools"):
        req["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
                },
            }
            for t in body["tools"]
            if "input_schema" in t or "name" in t
        ]
        choice = body.get("tool_choice") or {}
        if choice.get("type") == "any":
            req["tool_choice"] = "required"
        elif choice.get("type") == "tool":
            req["tool_choice"] = {"type": "function", "function": {"name": choice["name"]}}
        elif choice.get("type") == "none":
            req["tool_choice"] = "none"
    return req


def openai_to_anthropic_response(data: dict[str, Any], model: str) -> dict[str, Any]:
    choice = (data.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content: list[dict[str, Any]] = []
    if msg.get("content"):
        content.append({"type": "text", "text": msg["content"]})
    for c in msg.get("tool_calls") or []:
        fn = c.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = {"_brut": fn.get("arguments")}
        content.append({
            "type": "tool_use", "id": c.get("id") or f"toolu_{secrets.token_hex(8)}",
            "name": fn.get("name", ""), "input": args if isinstance(args, dict) else {"valeur": args},
        })  # fmt: skip
    stop = (
        "tool_use"
        if msg.get("tool_calls")
        else ANTHROPIC_STOP.get(choice.get("finish_reason"), "end_turn")
    )
    usage = data.get("usage") or {}
    return {
        "id": data.get("id") or f"msg_{secrets.token_hex(8)}", "type": "message", "role": "assistant",
        "model": model, "content": content or [{"type": "text", "text": ""}], "stop_reason": stop,
        "stop_sequence": None,
        "usage": {
            "input_tokens": usage.get("prompt_tokens", 0), "output_tokens": usage.get("completion_tokens", 0),
            "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0,
        },
    }  # fmt: skip


# --- OpenAI → Anthropic ----------------------------------------------------------------


def openai_to_anthropic_request(body: dict[str, Any], model: str) -> dict[str, Any]:
    system: list[str] = []
    msgs: list[dict[str, Any]] = []

    def push(role: str, blocks: list[dict[str, Any]]):
        # Anthropic exige l'alternance user/assistant : on fusionne les messages consécutifs.
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"].extend(blocks)
        else:
            msgs.append({"role": role, "content": blocks})

    for m in body.get("messages", []):
        role, content = m.get("role"), m.get("content")
        text = content if isinstance(content, str) else _text_of(content)
        if role in ("system", "developer"):
            system.append(text)
        elif role == "assistant":
            blocks: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                blocks.append(
                    {"type": "tool_use", "id": c["id"], "name": fn.get("name", ""), "input": args}
                )
            push("assistant", blocks or [{"type": "text", "text": "…"}])
        elif role == "tool":
            push(
                "user",
                [
                    {
                        "type": "tool_result",
                        "tool_use_id": m.get("tool_call_id"),
                        "content": text or "",
                    }
                ],
            )
        else:
            push("user", [{"type": "text", "text": text or "…"}])
    req: dict[str, Any] = {
        "model": model, "messages": msgs,
        "max_tokens": body.get("max_tokens") or body.get("max_completion_tokens") or DEFAULT_MAX_TOKENS,
    }  # fmt: skip
    if system:
        req["system"] = "\n\n".join(system)
    for k in ("temperature", "top_p"):
        if k in body:
            req[k] = body[k]
    if body.get("stop"):
        req["stop_sequences"] = body["stop"] if isinstance(body["stop"], list) else [body["stop"]]
    if body.get("tools"):
        req["tools"] = [
            {
                "name": t["function"]["name"],
                "description": t["function"].get("description", ""),
                "input_schema": t["function"].get("parameters")
                or {"type": "object", "properties": {}},
            }
            for t in body["tools"]
            if t.get("type") == "function"
        ]
        choice = body.get("tool_choice")
        if choice == "required":
            req["tool_choice"] = {"type": "any"}
        elif choice == "none":
            req["tool_choice"] = {"type": "none"}
        elif isinstance(choice, dict):
            req["tool_choice"] = {"type": "tool", "name": choice["function"]["name"]}
    return req


def anthropic_to_openai_response(data: dict[str, Any], model: str) -> dict[str, Any]:
    blocks = data.get("content") or []
    text = "\n".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    calls = [
        {"id": b["id"], "type": "function",
         "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {}, ensure_ascii=False)}}
        for b in blocks
        if b.get("type") == "tool_use"
    ]  # fmt: skip
    msg: dict[str, Any] = {"role": "assistant", "content": text or None}
    if calls:
        msg["tool_calls"] = calls
    usage = data.get("usage") or {}
    inp = (
        usage.get("input_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0)
        + usage.get("cache_read_input_tokens", 0)
    )
    return {
        "id": data.get("id") or f"chatcmpl-{secrets.token_hex(8)}", "object": "chat.completion", "model": model,
        "choices": [{"index": 0, "message": msg, "finish_reason": OPENAI_STOP.get(data.get("stop_reason"), "stop")}],
        "usage": {"prompt_tokens": inp, "completion_tokens": usage.get("output_tokens", 0),
                  "total_tokens": inp + usage.get("output_tokens", 0)},
    }  # fmt: skip


def request_for(body: dict[str, Any], src: str, dst: str, model: str) -> dict[str, Any]:
    """Corps de requête pour la famille `dst`, à partir d'une requête de la famille `src`."""
    if src == dst:
        return {**body, "model": model}
    if src == "anthropic":
        return anthropic_to_openai_request(body, model)
    return openai_to_anthropic_request(body, model)


def response_for(data: dict[str, Any], src: str, dst: str, model: str) -> dict[str, Any]:
    """Réponse `src` (fournisseur réel) remise au format `dst` (celui du runtime)."""
    if src == dst:
        return data
    if src == "openai":
        return openai_to_anthropic_response(data, model)
    return anthropic_to_openai_response(data, model)
