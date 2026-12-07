"""Worker d'agent : demande du travail au plan de contrôle, l'exécute, rend le résultat."""

from __future__ import annotations

import asyncio
import contextlib
import os
import signal
import sys
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx2 as httpx

from . import __version__
from .agent import Outcome, run
from .i18n import current, set_lang, tx
from .tools import Approvals, Toolbox


def log(msg: str) -> None:
    print(tx(msg), flush=True)


class ControlPlane:
    def __init__(self, url: str, token: str, http: httpx.AsyncClient | None = None):
        self.http = http or httpx.AsyncClient(base_url=url, timeout=30.0)
        self.http.headers["Authorization"] = f"Bearer {token}"

    async def claim(self, wait: float = 20) -> dict[str, Any] | None:
        # attente longue côté API : un run créé pendant l'attente est pris aussitôt
        r = await self.http.post("/v1/agent/runs/next", params={"wait": wait}, timeout=wait + 15)
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return r.json()

    async def tokens(self) -> dict[str, Any]:
        """Jetons courts du run : passerelle MCP et passerelle modèles."""
        r = await self.http.post("/v1/agent/tokens")
        r.raise_for_status()
        return r.json()

    async def events(self, run_id: int, events: list[dict[str, Any]]) -> None:
        r = await self.http.post(f"/v1/agent/runs/{run_id}/events", json={"events": events})
        r.raise_for_status()

    async def checkpoint(
        self, run_id: int, kind: str, step: int, state: dict[str, Any], usage: dict[str, int]
    ) -> int:
        r = await self.http.post(
            f"/v1/agent/runs/{run_id}/checkpoint",
            json={"kind": kind, "step": step, "state": state, "usage": usage},
        )
        r.raise_for_status()
        return r.json()["seq"]

    async def finish(self, run_id: int, outcome: Outcome) -> None:
        body: dict[str, Any] = {
            "status": outcome.status,
            "output": outcome.output,
            "error": outcome.error,
            "usage": outcome.usage(),
        }
        if outcome.messages is not None:  # tour de chat : la session garde la conversation
            body["conversation"] = {"family": outcome.family, "messages": outcome.messages}
        r = await self.http.post(f"/v1/agent/runs/{run_id}/finish", json=body)
        r.raise_for_status()


class RunApprovals(Approvals):
    def __init__(self, cp: ControlPlane, run_id: int):
        self.cp, self.run_id = cp, run_id

    async def tools(self) -> list[dict[str, Any]]:
        r = await self.cp.http.get("/v1/agent/approval-tools")
        r.raise_for_status()
        return r.json()["items"]

    async def request(self, call_id: str, ref: str, action: str, args: dict[str, Any]) -> dict:
        r = await self.cp.http.post(
            f"/v1/agent/runs/{self.run_id}/approvals",
            json={"callId": call_id, "tool": ref, "action": action, "arguments": args},
        )
        r.raise_for_status()
        return r.json()

    async def poll(self, approval_id: int) -> dict[str, Any]:
        r = await self.cp.http.get(f"/v1/agent/approvals/{approval_id}")
        r.raise_for_status()
        return r.json()


def build_user_message(job: dict[str, Any]) -> str:
    run_ = job["run"]
    if run_["trigger"] == "chat":  # conversation : le message tel quel
        return run_.get("input") or ""
    tz = ZoneInfo(job.get("timezone") or "Europe/Paris")
    now = datetime.now(tz).strftime("%A %d %B %Y, %H:%M (%Z)")
    task = run_.get("input") or tx("Exécute ta tâche maintenant.")
    trigger = run_["trigger"]
    if current() == "fr":
        trigger = {"manual": "manuel", "schedule": "planifié", "api": "API"}.get(trigger, trigger)
    return tx(f"{task}\n\n---\nRun #{run_['id']}, déclenchement {trigger}. Date : {now}.")


async def execute(cp: ControlPlane, job: dict[str, Any]) -> Outcome:
    run_id = job["run"]["id"]
    spec = job["agent"]["spec"]
    set_lang(job.get("language"))

    async def emit(type_: str, message: str, level: str = "info", data: dict | None = None):
        if type_ != "message":  # jamais le texte du modèle
            message = tx(message)
        log(f"[run #{run_id}] {message}")
        try:
            await cp.events(
                run_id, [{"type": type_, "level": level, "message": message, "data": data}]
            )
        except httpx.HTTPError as exc:  # les logs ne doivent pas faire échouer le run
            log(f"[run #{run_id}] événement non transmis : {exc}")

    model = spec["model"]
    resume = job.get("resume")
    if resume:
        state = resume.get("state") or {}
        await emit(
            "run.resumed",
            f"Reprise depuis le checkpoint #{resume['seq']} (étape {resume.get('step', 0)}, "
            f"{len(state.get('messages') or [])} messages, "
            f"{(state.get('budget') or {}).get('toolCalls', 0)} appel(s) d'outils déjà faits).",
            data={"checkpoint": resume["seq"]},
        )
    elif job["run"].get("resumes"):
        await emit("run.resumed", "Reprise depuis le début : aucun checkpoint enregistré.", "warn")
    else:
        await emit("run.started", f"Run démarré avec {model['provider']}/{model['name']}.")

    async def save(kind: str, step: int, state: dict[str, Any], usage: dict[str, int]) -> None:
        await cp.checkpoint(run_id, kind, step, state, usage)

    try:
        tokens = await cp.tokens()

        async def mcp_access() -> dict[str, Any]:
            return tokens["mcp"]

        gated = (spec.get("approval") or {}).get("required_for") or []
        async with Toolbox(
            spec.get("tools") or [],
            emit,
            token_provider=mcp_access,
            run_id=run_id,
            approvals=RunApprovals(cp, run_id) if gated else None,
        ) as toolbox:
            outcome = await run(
                spec,
                spec["prompt"]["text"],
                build_user_message(job),
                toolbox,
                emit,
                run_id=run_id,
                model_token=tokens["models"]["token"],
                save=save,
                resume=resume,
                history=_history(job),
            )
    except Exception as exc:  # noqa: BLE001 - un run en erreur est rapporté, le worker continue
        outcome = Outcome(status="failed", error=f"Erreur du runtime : {type(exc).__name__}: {exc}")
    if outcome.status == "succeeded":
        await emit(
            "run.finished",
            f"Run terminé : {outcome.input_tokens + outcome.output_tokens} tokens, "
            f"{outcome.tool_calls} appel(s) d'outils.",
        )
    else:
        await emit("run.failed", f"Run en échec : {outcome.error}", "error")
    await cp.finish(run_id, outcome)
    return outcome


def _history(job: dict[str, Any]) -> list[Any] | None:
    """Historique de la conversation, s'il est au format du fournisseur actuel."""
    sess = job.get("session")
    if not sess or not sess.get("messages"):
        return None
    provider = job["agent"]["spec"]["model"]["provider"]
    family = "anthropic" if provider == "anthropic" else "openai"
    return sess["messages"] if sess.get("family") in (None, family) else None


async def serve(stop: asyncio.Event) -> None:
    url = os.environ.get("GARNISON_API_URL", "http://garnison-api:8740")
    token = os.environ.get("GARNISON_AGENT_TOKEN")
    poll = float(os.environ.get("GARNISON_POLL_INTERVAL", "5"))
    name = os.environ.get("GARNISON_AGENT", "?")
    if not token:
        log("GARNISON_AGENT_TOKEN absent : ce conteneur doit être lancé par le réconciliateur.")
        sys.exit(2)
    cp = ControlPlane(url, token)
    log(
        f"agent {name} : worker {__version__} prêt "
        f"(API {url}, attente longue : un run est pris dès sa création)"
    )
    while not stop.is_set():
        try:
            job = await cp.claim()
        except httpx.HTTPError as exc:
            log(
                f"plan de contrôle injoignable ou refus : {exc} ; "
                f"nouvel essai dans {poll * 3:.0f} s"
            )
            await _sleep(stop, poll * 3)
            continue
        if job is None:  # l'API a déjà attendu (attente longue) : on redemande aussitôt
            await _sleep(stop, 0.5)
            continue
        try:
            await execute(cp, job)
        except httpx.HTTPError as exc:
            log(f"résultat du run #{job['run']['id']} non transmis : {exc}")


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


def main() -> None:
    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await serve(stop)
        log("arrêt propre du worker")

    asyncio.run(_main())


if __name__ == "__main__":
    main()
