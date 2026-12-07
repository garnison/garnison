"""Outils MCP de l'agent, obtenus via la passerelle MCP de Garnison (agentgateway).

L'agent ne joint aucun serveur MCP en direct : il se connecte à un seul point, la
passerelle, avec un jeton JWT court émis par le plan de contrôle. La passerelle ne lui
montre que les actions qui lui sont accordées (`tools[].actions` et `allowedAgents`) et
refuse tout autre appel. Les noms d'outils sont préfixés par l'outil : `prometheus_query`.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass
from typing import Any

MAX_RESULT_CHARS = 20_000

TokenProvider = Callable[[], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class ToolDef:
    public: str  # nom vu par le modèle, tel que fourni par la passerelle (outil_action)
    ref: str
    action: str
    description: str
    schema: dict[str, Any]
    gated: bool = False  # soumise à approbation humaine : exécutée par le plan de contrôle


class Approvals:
    """Côté plan de contrôle : définitions des actions gardées, demandes et décisions."""

    async def tools(self) -> list[dict[str, Any]]:  # pragma: no cover - interface
        raise NotImplementedError

    async def request(self, call_id: str, ref: str, action: str, args: dict[str, Any]) -> dict:
        raise NotImplementedError  # pragma: no cover

    async def poll(self, approval_id: int) -> dict[str, Any]:
        raise NotImplementedError  # pragma: no cover


APPROVAL_POLL_S = 3.0
FINAL = ("executed", "failed", "denied", "expired")


def split_name(public: str) -> tuple[str, str]:
    ref, _, action = public.partition("_")
    return ref, action


class Toolbox:
    def __init__(
        self,
        grants: list[dict[str, Any]],
        emit,
        token_provider: TokenProvider | None = None,
        connect: Callable[..., Any] | None = None,
        run_id: int | None = None,
        approvals: Approvals | None = None,
        poll_s: float = APPROVAL_POLL_S,
    ):
        self.approvals, self.poll_s = approvals, poll_s
        self.waited_s = 0.0  # temps passé à attendre un humain (hors délai du run)
        self.grants = grants
        self.emit = emit
        self.token_provider = token_provider
        self.connect = connect or _connect
        self.run_id = run_id
        self.defs: dict[str, ToolDef] = {}
        self.client: Any = None
        self._stack = AsyncExitStack()

    async def __aenter__(self) -> Toolbox:
        await self._stack.__aenter__()
        if not self.grants:
            return self
        if self.token_provider is None:
            await self.emit("tool.unavailable", "Aucun accès à la passerelle MCP.", "warn")
            return self
        try:
            access = await self.token_provider()
            self.client = await self._stack.enter_async_context(
                self.connect(access["url"], access["token"], self.run_id)
            )
            listed = (await self.client.list_tools()).tools
        except Exception as exc:  # noqa: BLE001 - une passerelle en panne ne doit pas tuer le run
            await self.emit(
                "tool.unavailable", f"Passerelle MCP injoignable : {type(exc).__name__}", "warn"
            )
            self.client = None
            return self
        for t in listed:
            ref, action = split_name(t.name)
            self.defs[t.name] = ToolDef(
                public=t.name,
                ref=ref,
                action=action,
                description=(t.description or t.name)[:1024],
                schema=t.input_schema or {"type": "object", "properties": {}},
            )
        if self.approvals is not None:
            try:
                for t in await self.approvals.tools():
                    self.defs[t["public"]] = ToolDef(
                        public=t["public"],
                        ref=t["ref"],
                        action=t["action"],
                        description=(
                            (t.get("description") or t["public"])[:900]
                            + " (Soumise à approbation humaine : l'appel attend une décision.)"
                        ),
                        schema=t.get("schema") or {"type": "object", "properties": {}},
                        gated=True,
                    )
            except Exception as exc:  # noqa: BLE001
                await self.emit(
                    "tool.unavailable",
                    f"Actions soumises à approbation indisponibles : {type(exc).__name__}",
                    "warn",
                )
        for grant in self.grants:
            exposed = sorted(d.action for d in self.defs.values() if d.ref == grant["ref"])
            if exposed:
                await self.emit(
                    "tool.ready",
                    f"Outil `{grant['ref']}` : {len(exposed)} action(s) accessible(s) "
                    f"via la passerelle ({', '.join(exposed)}).",
                    data={"exposed": exposed},
                )
            else:
                await self.emit(
                    "tool.unavailable",
                    f"Outil `{grant['ref']}` : aucune action accessible (droits, sélecteur "
                    "allowedAgents ou serveur indisponible).",
                    "warn",
                )
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self._stack.__aexit__(*exc)

    async def call(
        self, public: str, arguments: dict[str, Any], call_id: str | None = None
    ) -> tuple[str, bool]:
        d = self.defs.get(public)
        if d is not None and d.gated:
            return await self._call_gated(d, arguments, call_id or public)
        if self.client is None:
            return f"Action `{public}` indisponible : pas de connexion à la passerelle MCP.", True
        # Tout appel part vers la passerelle, même inconnu : c'est elle qui décide, et elle
        # trace chaque refus au même endroit.
        try:
            result = await self.client.call_tool(public, arguments, read_timeout_seconds=60)
        except Exception as exc:  # noqa: BLE001 - refus de la passerelle ou panne de l'outil
            if "unknown resource" in str(exc) or public not in self.defs:
                return (
                    f"Action `{public}` refusée par la passerelle MCP : elle ne fait pas partie "
                    "des droits de cet agent. Continue sans elle.",
                    True,
                )
            return f"Appel de `{public}` en échec : {exc}", True
        if result.is_error and public not in self.defs:
            return (
                f"Action `{public}` refusée par la passerelle MCP : elle ne fait pas partie "
                "des droits de cet agent. Continue sans elle.",
                True,
            )
        parts = [c.text for c in result.content if getattr(c, "type", None) == "text"]
        if not parts and result.structured_content is not None:
            parts = [json.dumps(result.structured_content, ensure_ascii=False)]
        text = "\n".join(parts) or "(résultat vide)"
        if len(text) > MAX_RESULT_CHARS:
            text = text[:MAX_RESULT_CHARS] + "\n… (résultat tronqué)"
        return text, bool(result.is_error)

    async def _call_gated(self, d: ToolDef, args: dict[str, Any], call_id: str) -> tuple[str, bool]:
        import asyncio
        import time

        assert self.approvals is not None
        a = await self.approvals.request(call_id, d.ref, d.action, args)
        if a["status"] == "pending":
            await self.emit(
                "approval.waiting",
                f"`{d.public}` attend une approbation humaine (demande #{a['id']}, "
                f"gsn approve {a['id']} / gsn deny {a['id']}).",
                "warn",
                data={"approval": a["id"]},
            )
        started = time.monotonic()
        while a["status"] not in FINAL:
            await asyncio.sleep(self.poll_s)
            try:
                a = await self.approvals.poll(a["id"])
            except Exception:  # noqa: BLE001 - plan de contrôle momentanément injoignable
                continue
        self.waited_s += time.monotonic() - started
        labels = {
            "executed": "approuvée et exécutée",
            "failed": "approuvée, mais l'exécution a échoué",
            "denied": "refusée par un humain",
            "expired": "expirée sans réponse (refus par défaut)",
        }
        await self.emit(
            "approval.decided",
            f"Demande #{a['id']} ({d.public}) : {labels[a['status']]}.",
            "info" if a["status"] == "executed" else "warn",
            data={"approval": a["id"], "status": a["status"]},
        )
        text = a.get("result") or labels[a["status"]]
        if a["status"] in ("denied", "expired"):
            text += " Ne réessaie pas cette action ; continue sans elle ou conclus."
        return text, a["status"] != "executed"


def _connect(url: str, token: str, run_id: int | None = None):
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    headers = {"Authorization": f"Bearer {token}"}
    if run_id is not None:
        headers["X-Garnison-Run"] = str(run_id)  # relevé dans le journal de la passerelle
    http = httpx2.AsyncClient(headers=headers, timeout=60)
    return Client(streamable_http_client(url, http_client=http))
