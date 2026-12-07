"""Boucle d'agent : le modèle raisonne, appelle des outils, et rend un résultat.

Deux implémentations :
- Anthropic, via le SDK officiel (Messages API, boucle d'outils manuelle) ;
- OpenAI et compatibles (Ollama, vLLM), via le SDK `openai`.

La boucle est écrite à la main, et non via le Tool Runner, pour appliquer à chaque
étape la liste blanche des outils, les limites du manifeste et l'émission d'événements.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from .i18n import tx
from .tools import Toolbox

Emit = Callable[..., Awaitable[None]]
# save(kind, step, state, usage) : envoie un checkpoint au plan de contrôle
Save = Callable[[str, int, dict[str, Any], dict[str, int]], Awaitable[None]]

DEFAULT_MAX_TOOL_CALLS = 50
DEFAULT_MAX_REPEATED_CALLS = 3  # même outil, mêmes arguments : au 3e appel, c'est une boucle
DEFAULT_MAX_TOKENS_PER_RUN = 200_000
DEFAULT_TIMEOUT_S = 15 * 60
MAX_TOKENS_PER_RESPONSE = 16_000


@dataclass(frozen=True)
class Limits:
    max_tokens_per_run: int = DEFAULT_MAX_TOKENS_PER_RUN
    max_tool_calls: int = DEFAULT_MAX_TOOL_CALLS
    timeout_s: float = DEFAULT_TIMEOUT_S
    max_repeated_calls: int = DEFAULT_MAX_REPEATED_CALLS

    @classmethod
    def from_spec(cls, limits: dict[str, Any]) -> Limits:
        return cls(
            max_tokens_per_run=limits.get("maxTokensPerRun") or DEFAULT_MAX_TOKENS_PER_RUN,
            max_tool_calls=limits.get("maxToolCallsPerRun") or DEFAULT_MAX_TOOL_CALLS,
            timeout_s=_duration_s(limits.get("timeout")) or DEFAULT_TIMEOUT_S,
            max_repeated_calls=limits.get("maxRepeatedCalls") or DEFAULT_MAX_REPEATED_CALLS,
        )


def _duration_s(value: str | None) -> float | None:
    if not value:
        return None
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    total, num = 0, ""
    for ch in value:
        if ch.isdigit():
            num += ch
        else:
            total += int(num) * units[ch]
            num = ""
    return float(total)


@dataclass
class Outcome:
    status: str  # succeeded | failed
    output: str | None = None
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    # Conversation complète à la fin d'un tour réussi (chat : renvoyée à la session).
    messages: list[Any] | None = None
    family: str | None = None

    def usage(self) -> dict[str, int]:
        return {
            "inputTokens": self.input_tokens,
            "outputTokens": self.output_tokens,
            "toolCalls": self.tool_calls,
        }


class _Budget:
    def __init__(
        self,
        limits: Limits,
        clock: Callable[[], float] = time.monotonic,
        restored: dict[str, Any] | None = None,
    ):
        self.limits, self.clock = limits, clock
        self.started = clock()
        self.prior_elapsed = 0.0
        self.outcome = Outcome(status="running")
        self.seen: dict[str, int] = {}
        if restored:  # reprise : les limites portent sur tout le run, pas sur la reprise
            self.outcome.input_tokens = int(restored.get("inputTokens", 0))
            self.outcome.output_tokens = int(restored.get("outputTokens", 0))
            self.outcome.tool_calls = int(restored.get("toolCalls", 0))
            self.seen = dict(restored.get("seen") or {})
            self.prior_elapsed = float(restored.get("elapsedS", 0.0))
        self.deadline = self.started + limits.timeout_s - self.prior_elapsed

    def snapshot(self) -> dict[str, Any]:
        return {
            **self.outcome.usage(),
            "seen": self.seen,
            "elapsedS": round(self.prior_elapsed + self.clock() - self.started, 3),
        }

    def add_tokens(self, inp: int, out: int) -> str | None:
        self.outcome.input_tokens += inp
        self.outcome.output_tokens += out
        total = self.outcome.input_tokens + self.outcome.output_tokens
        if total > self.limits.max_tokens_per_run:
            return f"Limite de tokens atteinte ({total} > {self.limits.max_tokens_per_run})."
        return None

    def add_tool_call(self, name: str = "", args: Any = None) -> str | None:
        self.outcome.tool_calls += 1
        if self.outcome.tool_calls > self.limits.max_tool_calls:
            return f"Limite d'appels d'outils atteinte ({self.limits.max_tool_calls})."
        # (pas de \x00 : l'état est stocké en JSONB, qui le refuse)
        key = name + " " + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        self.seen[key] = self.seen.get(key, 0) + 1
        if self.seen[key] >= self.limits.max_repeated_calls:
            return (
                f"Boucle détectée : `{name}` appelé {self.seen[key]} fois avec les mêmes "
                f"arguments (limite `maxRepeatedCalls` : {self.limits.max_repeated_calls})."
            )
        return None

    def expired(self) -> str | None:
        if self.clock() > self.deadline:
            return f"Délai dépassé ({self.limits.timeout_s:.0f} s)."
        return None

    def fail(self, error: str) -> Outcome:
        self.outcome.status, self.outcome.error = "failed", error
        return self.outcome

    def succeed(self, text: str) -> Outcome:
        self.outcome.status, self.outcome.output = "succeeded", text
        return self.outcome


class _Checkpoints:
    """Envoie l'état du run selon `checkpoint.every` ; une erreur d'envoi ne fait pas échouer
    le run (elle est signalée)."""

    def __init__(self, save: Save | None, every: str, emit: Emit, budget: _Budget, family: str):
        self.save, self.every, self.emit, self.budget, self.family = (
            save,
            every,
            emit,
            budget,
            family,
        )
        self.step = 0

    async def __call__(self, kind: str, messages: list[Any], partial: Any = None) -> None:
        if self.save is None or self.every == "manual":
            return
        if kind == "tool_call" and self.every != "tool_call":
            return
        state = {
            "family": self.family,
            "messages": messages,
            "partial": partial,
            "budget": self.budget.snapshot(),
        }
        try:
            await self.save(kind, self.step, state, self.budget.outcome.usage())
        except Exception as exc:  # noqa: BLE001
            await self.emit("checkpoint.failed", f"Checkpoint non enregistré : {exc}", "warn")


def _dump_blocks(content: Any) -> list[dict[str, Any]]:
    out = []
    for b in content:
        out.append(b if isinstance(b, dict) else b.model_dump(mode="json", exclude_none=True))
    return out


def _args_preview(args: Any) -> str:
    text = json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 300 else text[:297] + "…"


async def _run_tool(
    toolbox: Toolbox,
    budget: _Budget,
    emit: Emit,
    name: str,
    args: Any,
    call_id: str | None = None,
):
    if (stop := budget.add_tool_call(name, args)) is not None:
        return None, stop
    await emit(
        "tool.call",
        f"Appel de `{name}` {_args_preview(args)}",
        data={"tool": name, "args": args if len(json.dumps(args, default=str)) < 4000 else None},
    )
    waited = getattr(toolbox, "waited_s", 0.0)
    kwargs = {"call_id": call_id} if call_id else {}
    text, is_error = await toolbox.call(name, args if isinstance(args, dict) else {}, **kwargs)
    if is_error:  # messages de Garnison (refus, approbation) ; un résultat d'outil reste tel quel
        text = tx(text)
    # l'attente d'une décision humaine ne compte pas dans le délai du run
    budget.deadline += getattr(toolbox, "waited_s", 0.0) - waited
    level = "warn" if is_error else "info"
    preview = text if len(text) <= 300 else text[:297] + "…"
    await emit(
        "tool.result",
        f"Résultat de `{name}` : {preview}",
        level,
        data={"tool": name, "error": is_error, "text": text[:4000]},
    )
    return (text, is_error), None


def _api_message(exc: Any) -> str:
    """Message lisible d'une erreur de fournisseur ou de la passerelle (sans le JSON brut)."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if body.get("message"):
            return str(body["message"])
    return str(getattr(exc, "message", exc))


def gateway_client_options(run_id: int | None, token: str | None = None) -> dict[str, Any]:
    """L'agent parle à la passerelle avec son JWT court (1 h), jamais avec une clé."""
    headers = {"X-Garnison-Run": str(run_id)} if run_id is not None else {}
    return {
        "api_key": token or os.environ.get("GARNISON_AGENT_TOKEN", ""),
        "default_headers": headers,
    }


def _gateway(path: str) -> str:
    base = os.environ.get("GARNISON_GATEWAY_URL", "http://garnison-gateway:8750").rstrip("/")
    return f"{base}{path}"


# --- Anthropic ---------------------------------------------------------------------------


async def run_anthropic(
    model: str,
    system: str,
    user: str,
    toolbox: Toolbox,
    limits: Limits,
    emit: Emit,
    client: Any = None,
    run_id: int | None = None,
    model_token: str | None = None,
    save: Save | None = None,
    every: str = "tool_call",
    resume: dict[str, Any] | None = None,
    history: list[Any] | None = None,
) -> Outcome:
    import anthropic

    if client is None:
        client = anthropic.AsyncAnthropic(
            base_url=_gateway("/anthropic"),
            max_retries=2,
            **gateway_client_options(run_id, model_token),
        )
    state = (resume or {}).get("state") or {}
    budget = _Budget(limits, restored=state.get("budget"))
    cp = _Checkpoints(save, every, emit, budget, "anthropic")
    cp.step = int((resume or {}).get("step") or 0)
    tools = [
        {"name": d.public, "description": d.description, "input_schema": d.schema}
        for d in toolbox.defs.values()
    ]
    messages: list[dict[str, Any]] = state.get("messages") or [
        *(history or []),
        {"role": "user", "content": user},
    ]
    extra: dict[str, Any] = {"tools": tools} if tools else {}

    async def run_tools(content: list[dict[str, Any]], done: list[dict[str, Any]]):
        """Exécute les tool_use du dernier message assistant qui n'ont pas encore de résultat."""
        results = list(done)
        answered = {r["tool_use_id"] for r in results}
        for block in content:
            if block.get("type") != "tool_use" or block["id"] in answered:
                continue
            res, stop = await _run_tool(
                toolbox, budget, emit, block["name"], block.get("input"), block["id"]
            )
            if stop is not None:
                return stop
            text, is_error = res
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": text,
                    "is_error": is_error,
                }
            )
            await cp("tool_call", messages, results)
        messages.append({"role": "user", "content": results})
        await cp("step", messages)
        return None

    # Reprise au milieu d'un tour : des outils du dernier message ont peut-être déjà répondu.
    pending = state.get("partial") is not None and messages[-1]["role"] == "assistant"
    if pending and (stop := await run_tools(messages[-1]["content"], state["partial"])):
        return budget.fail(stop)

    while True:
        if (stop := budget.expired()) is not None:
            return budget.fail(stop)
        try:
            response = await client.messages.create(
                model=model,
                max_tokens=MAX_TOKENS_PER_RESPONSE,
                system=system,
                messages=messages,
                **extra,
            )
        except anthropic.AuthenticationError as exc:
            return budget.fail(f"Authentification refusée : {_api_message(exc)}")
        except anthropic.NotFoundError as exc:
            return budget.fail(f"Modèle `{model}` introuvable : {_api_message(exc)}")
        except anthropic.APIStatusError as exc:
            return budget.fail(f"Erreur {exc.status_code} : {_api_message(exc)}")
        except anthropic.APIConnectionError as exc:
            return budget.fail(f"API Anthropic injoignable : {exc}")
        cp.step += 1

        usage = response.usage
        stop = budget.add_tokens(usage.input_tokens or 0, usage.output_tokens or 0)
        await emit(
            "model.response",
            f"Réponse du modèle ({response.stop_reason}) : {usage.input_tokens} tokens en entrée, "
            f"{usage.output_tokens} en sortie.",
            data={"stopReason": response.stop_reason, "requestId": response._request_id},
        )
        if stop is not None:
            return budget.fail(stop)

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            return budget.fail(
                f"Le modèle a refusé la tâche (catégorie : {category or 'inconnue'})."
            )
        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": _dump_blocks(response.content)})
            await cp("step", messages)
            continue
        said = "\n".join(b.text for b in response.content if b.type == "text").strip()
        if said:  # ce que l'agent dit, y compris avant d'appeler un outil (chat)
            await emit("message", said, data={"text": said})
        if response.stop_reason == "tool_use":
            content = _dump_blocks(response.content)
            messages.append({"role": "assistant", "content": content})
            await cp("tool_call", messages, [])
            if (stop := await run_tools(content, [])) is not None:
                return budget.fail(stop)
            continue

        if response.stop_reason == "max_tokens":
            await emit("model.truncated", "Réponse tronquée : limite de longueur atteinte.", "warn")
        # nouvelle liste : celle déjà transmise au client du modèle n'est pas modifiée
        final = [*messages, {"role": "assistant", "content": _dump_blocks(response.content)}]
        out = budget.succeed(said or "(réponse vide)")
        out.messages, out.family = final, "anthropic"
        return out


# --- OpenAI et compatibles (Ollama, vLLM) -------------------------------------------------


async def run_openai_compat(
    provider: str,
    model: str,
    base_url: str | None,
    system: str,
    user: str,
    toolbox: Toolbox,
    limits: Limits,
    emit: Emit,
    client: Any = None,
    run_id: int | None = None,
    model_token: str | None = None,
    save: Save | None = None,
    every: str = "tool_call",
    resume: dict[str, Any] | None = None,
    history: list[Any] | None = None,
) -> Outcome:
    import openai

    if client is None:
        # L'URL réelle (OpenAI, Ollama, vLLM) est choisie par la passerelle d'après le YAML.
        client = openai.AsyncOpenAI(
            base_url=_gateway("/openai/v1"),
            max_retries=2,
            **gateway_client_options(run_id, model_token),
        )
    state = (resume or {}).get("state") or {}
    budget = _Budget(limits, restored=state.get("budget"))
    cp = _Checkpoints(save, every, emit, budget, "openai")
    cp.step = int((resume or {}).get("step") or 0)
    tools = [
        {
            "type": "function",
            "function": {"name": d.public, "description": d.description, "parameters": d.schema},
        }
        for d in toolbox.defs.values()
    ]
    messages: list[dict[str, Any]] = state.get("messages") or [
        {"role": "system", "content": system},
        *(history or []),
        {"role": "user", "content": user},
    ]
    extra: dict[str, Any] = {"tools": tools} if tools else {}

    async def run_tools(assistant: dict[str, Any]) -> str | None:
        answered = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
        for call in assistant.get("tool_calls") or []:
            if call["id"] in answered:
                continue
            try:
                args = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            res, stop = await _run_tool(
                toolbox, budget, emit, call["function"]["name"], args, call["id"]
            )
            if stop is not None:
                return stop
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": res[0]})
            await cp("tool_call", messages, True)
        await cp("step", messages)
        return None

    last_assistant = next((m for m in reversed(messages) if m.get("role") == "assistant"), None)
    pending = bool(state.get("partial") and last_assistant and last_assistant.get("tool_calls"))
    if pending and (stop := await run_tools(last_assistant)):
        return budget.fail(stop)

    while True:
        if (stop := budget.expired()) is not None:
            return budget.fail(stop)
        try:
            response = await client.chat.completions.create(model=model, messages=messages, **extra)
        except openai.APIStatusError as exc:
            return budget.fail(f"Erreur {exc.status_code} ({provider}) : {_api_message(exc)}")
        except openai.APIConnectionError as exc:
            return budget.fail(f"Fournisseur {provider} injoignable : {exc}")
        cp.step += 1

        usage = response.usage
        stop = budget.add_tokens(
            getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0
        )
        choice = response.choices[0]
        await emit(
            "model.response",
            f"Réponse du modèle ({choice.finish_reason}) : "
            f"{getattr(usage, 'prompt_tokens', 0)} tokens en entrée, "
            f"{getattr(usage, 'completion_tokens', 0)} en sortie.",
            data={"stopReason": choice.finish_reason},
        )
        if stop is not None:
            return budget.fail(stop)

        msg = choice.message
        if (msg.content or "").strip():
            await emit("message", msg.content.strip(), data={"text": msg.content.strip()})
        if msg.tool_calls:
            assistant = msg.model_dump(mode="json", exclude_none=True)
            messages.append(assistant)
            await cp("tool_call", messages, True)
            if (stop := await run_tools(assistant)) is not None:
                return budget.fail(stop)
            continue
        out = budget.succeed((msg.content or "").strip() or "(réponse vide)")
        out.messages = [m for m in messages if m.get("role") != "system"] + [
            {"role": "assistant", "content": msg.content or ""}
        ]
        out.family = "openai"
        return out


async def run(
    spec: dict[str, Any],
    system: str,
    user: str,
    toolbox: Toolbox,
    emit: Emit,
    run_id: int | None = None,
    model_token: str | None = None,
    save: Save | None = None,
    resume: dict[str, Any] | None = None,
    history: list[Any] | None = None,
) -> Outcome:
    model = spec["model"]
    limits = Limits.from_spec(spec.get("limits") or {})
    every = (spec.get("checkpoint") or {}).get("every", "tool_call")
    ckpt = {"save": save, "every": every, "resume": resume, "history": history}
    if model["provider"] == "anthropic":
        return await run_anthropic(
            model["name"],
            system,
            user,
            toolbox,
            limits,
            emit,
            run_id=run_id,
            model_token=model_token,
            **ckpt,
        )
    return await run_openai_compat(
        model["provider"],
        model["name"],
        model.get("baseUrl"),
        system,
        user,
        toolbox,
        limits,
        emit,
        run_id=run_id,
        model_token=model_token,
        **ckpt,
    )
