"""Réconciliateur : fait coïncider les conteneurs Docker avec l'état voulu des agents.

À chaque passage :
1. il lit les agents voulus (table `resources`) ;
2. il liste les conteneurs gérés par Garnison (label `garnison.managed=true`) ;
3. il crée, recrée, relance ou supprime ce qu'il faut, puis met à jour le statut.

Il ne touche JAMAIS à un conteneur sans le label `garnison.managed=true`.
"""

from __future__ import annotations

import contextlib
import logging
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from .db import ResourceRow
from .i18n import default_lang, translate

log = logging.getLogger("garnison.reconciler")

MANAGED_LABEL = "garnison.managed"
AGENT_LABEL = "garnison.agent"
TOOL_LABEL = "garnison.tool"
GENERATION_LABEL = "garnison.generation"
AGENT_NETWORK = "garnison-agents"
TOOLS_NETWORK = "garnison-tools"
# Réseau interne (aucune sortie : ni Internet, ni LAN). Seuls l'API et les deux passerelles y
# sont : c'est tout ce qu'un agent `restricted` peut joindre.
RESTRICTED_NETWORK = "garnison-restricted"
AGENT_TMPFS = "size=64m,mode=1777"
BRIDGE_IMAGE = "garnison/mcp-bridge:0.1"
TOOL_CPU = 0.5
TOOL_MEMORY = 256 * 1024**2
ADVISORY_LOCK_ID = 7_320_517  # un seul réconciliateur actif par base

BACKOFF_BASE = 2.0
BACKOFF_MAX = 300.0
HEALTHY_AFTER = 60.0  # secondes de fonctionnement avant de remettre le compteur à zéro


# --- Interface avec le moteur de conteneurs --------------------------------------------


@dataclass(frozen=True)
class ContainerSpec:
    agent: str  # nom de l'agent, ou de l'outil si kind == "tool"
    generation: int
    image: str
    nano_cpus: int
    mem_bytes: int
    network: str  # none | restricted | open | tools
    env: dict[str, str]
    kind: str = "agent"  # agent | tool
    command: tuple[str, ...] | None = None
    mounts: tuple[tuple[str, str], ...] = ()  # (hôte, conteneur), toujours en lecture seule
    read_only: bool = False  # système de fichiers en lecture seule, /tmp en mémoire

    @property
    def name(self) -> str:
        return f"garnison-{self.kind}-{self.agent}"

    @property
    def labels(self) -> dict[str, str]:
        return {
            MANAGED_LABEL: "true",
            (TOOL_LABEL if self.kind == "tool" else AGENT_LABEL): self.agent,
            GENERATION_LABEL: str(self.generation),
        }


@dataclass(frozen=True)
class Observed:
    id: str
    agent: str
    generation: int
    state: str  # running, exited, created, restarting, paused, dead…
    exit_code: int | None = None
    started_at: datetime | None = None
    kind: str = "agent"

    @property
    def short_id(self) -> str:
        return self.id[:12]


class Backend(Protocol):
    def list(self) -> list[Observed]: ...
    def logs(self, container: str, since: datetime | None) -> list[str]: ...
    def create(self, spec: ContainerSpec) -> str: ...
    def remove(self, container_id: str, grace: int = 10) -> None: ...
    def image_available(self, image: str) -> bool: ...


def spec_for(row: ResourceRow, extra_env: Mapping[str, str] | None = None) -> ContainerSpec:
    runtime = row.manifest["spec"]["runtime"]
    cpu = float(runtime["cpu"])
    mem = _memory_bytes(runtime["memory"])
    return ContainerSpec(
        agent=row.name,
        generation=row.generation,
        image=runtime["image"],
        nano_cpus=int(cpu * 1_000_000_000),
        mem_bytes=mem,
        network=runtime["network"],
        read_only=True,
        env={
            "GARNISON_AGENT": row.name,
            "GARNISON_GENERATION": str(row.generation),
            **(extra_env or {}),
        },
    )


def tool_spec_for(row: ResourceRow, bridge_image: str = BRIDGE_IMAGE) -> ContainerSpec:
    """Conteneur d'un serveur MCP géré par Garnison (image http, ou pont pour stdio)."""
    import json as _json

    spec = row.manifest["spec"]
    name = f"garnison-tool-{row.name}"
    env = dict(spec.get("env") or {})
    if spec["transport"] == "stdio":
        image, command = bridge_image, None
        env["GARNISON_MCP_COMMAND"] = _json.dumps(spec["command"])
        env["MCP_ALLOWED_HOSTS"] = f"{name},{name}:*"
    else:
        image = spec["image"]
        command = tuple(spec["command"]) if spec.get("command") else None
        # serveurs MCP Python (SDK officiel) : protection DNS rebinding, nom du conteneur
        env.setdefault("MCP_ALLOWED_HOSTS", f"{name},{name}:*")
    return ContainerSpec(
        agent=row.name,
        generation=row.generation,
        image=image,
        nano_cpus=int(TOOL_CPU * 1_000_000_000),
        mem_bytes=TOOL_MEMORY,
        network="tools",
        env=env,
        kind="tool",
        command=command,
        mounts=tuple((m["hostPath"], m["path"]) for m in spec.get("mounts") or []),
    )


def is_managed_tool(row: ResourceRow) -> bool:
    spec = row.manifest["spec"]
    return spec["transport"] == "stdio" or bool(spec.get("image"))


def _memory_bytes(value: str | int) -> int:
    from .units import parse_memory

    return value if isinstance(value, int) else parse_memory(value)


# --- Backoff ---------------------------------------------------------------------------


@dataclass
class Backoff:
    failures: int = 0
    next_at: float = 0.0

    def delay(self) -> float:
        return min(BACKOFF_BASE**self.failures, BACKOFF_MAX)


# --- Réconciliateur --------------------------------------------------------------------


@dataclass
class Reconciler:
    sessions: sessionmaker
    backend: Backend
    clock: Callable[[], float] = time.monotonic
    now: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    backoff: dict[str, Backoff] = field(default_factory=dict)
    # URL de l'API vue depuis les conteneurs d'agents, et environnement où lire les secrets.
    agent_api_url: str = "http://garnison-api:8740"
    agent_gateway_url: str = "http://garnison-gateway:8750"
    environ: Mapping[str, str] = field(default_factory=lambda: os.environ)
    schedule: bool = True
    sleep: Callable[[float], None] = time.sleep
    # Passerelle MCP (agentgateway) : fichier de configuration généré, et chemin du JWKS
    # tel que la passerelle le voit. None : pas de génération (tests, installation sans MCP).
    mcp_config_path: Any = None
    mcp_jwks_in_gateway: str = "/cfg/jwks.json"
    mcp_secrets_in_gateway: str = "/secrets"
    bridge_image: str = BRIDGE_IMAGE
    # Conteneur de la passerelle MCP dont on relève le journal (appels d'outils).
    mcp_container: str | None = None
    _log_cursor: Any = None

    def reconcile_once(self) -> list[str]:
        """Un passage complet. Retourne les actions effectuées (pour les logs et les tests)."""
        actions: list[str] = []
        observed = self.backend.list()
        by_agent: dict[str, list[Observed]] = {}
        by_tool: dict[str, list[Observed]] = {}
        for c in observed:
            (by_tool if c.kind == "tool" else by_agent).setdefault(c.agent, []).append(c)

        with self.sessions() as session:
            self._session = session
            rows = {
                r.name: r
                for r in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent"))
            }
            for agent, containers in by_agent.items():
                if agent not in rows:
                    for c in containers:
                        self._remove(c, "agent supprimé", actions, grace=0)
                    self.backoff.pop(agent, None)
            for name, row in rows.items():
                self._reconcile_agent(session, row, by_agent.get(name, []), actions)
            self._reconcile_tools(session, by_tool, actions)
            if self.mcp_config_path is not None:
                self._write_gateway_config(session, actions)
            if self.mcp_container:
                self._ingest_gateway_log(session)
            if self.schedule:
                from .audit import record
                from .runs import schedule_due_runs

                for run in schedule_due_runs(session):
                    record(
                        session,
                        "run.queued",
                        actor="system:scheduler",
                        agent=run.agent,
                        run_id=run.id,
                        action="schedule",
                        details={"scheduledFor": run.scheduled_for.isoformat()},
                    )
                    actions.append(f"agent/{run.agent} : run #{run.id} planifié")
                    log.info(
                        "agent/%s: run #%s scheduled (%s)", run.agent, run.id, run.scheduled_for
                    )
            from .invoke import deliver_due

            for line in deliver_due(session, post=getattr(self, "webhook_post", None)):
                actions.append(line)
                log.info("%s", translate(line, default_lang()))
            session.commit()
        return actions

    # -- un agent ----------------------------------------------------------------------

    def _reconcile_agent(
        self, session: Session, row: ResourceRow, containers: list[Observed], actions: list[str]
    ):
        name = row.name
        if row.phase == "paused":
            from .budget import resume_due

            if resume_due(row, self.now()):
                from .audit import record

                record(
                    session, "agent.resume", actor="system:reconciler", agent=name, action="budget"
                )
                actions.append(f"agent/{name} : reprise automatique (nouveau budget du jour)")
                log.info("agent/%s: automatic resume", name)
        if row.phase == "paused":
            for c in containers:
                # pause (manuelle, budget, arrêt d'urgence) : immédiat, le run en cours ne
                # doit pas pouvoir se terminer
                self._remove(c, "agent en pause", actions, grace=0)
            return

        current = [c for c in containers if c.generation == row.generation]
        for c in containers:
            if c.generation != row.generation:
                self._remove(c, f"mise à jour vers la génération {row.generation}", actions)

        running = [c for c in current if c.state in ("running", "restarting")]
        for extra in running[1:]:
            self._remove(extra, "doublon", actions)
        if running:
            c = running[0]
            bo = self.backoff.get(name)
            if bo and c.started_at and (self.now() - c.started_at).total_seconds() >= HEALTHY_AFTER:
                self.backoff.pop(name, None)
            self._set_phase(
                row, "running", f"Conteneur {c.short_id} en marche (génération {row.generation})."
            )
            return

        finished = [c for c in current if c.state not in ("running", "restarting")]
        if any(c.exit_code == 0 for c in finished):
            self._set_phase(row, "completed", "Le conteneur a terminé sa tâche (code 0).")
            return
        for c in finished:
            bo = self.backoff.setdefault(name, Backoff())
            bo.failures += 1
            bo.next_at = self.clock() + bo.delay()
            self._remove(c, f"arrêté avec le code {c.exit_code}", actions)
            self._set_phase(
                row,
                "failed",
                f"Conteneur arrêté (code {c.exit_code}) : relance dans {bo.delay():.0f} s "
                f"(échec n° {bo.failures}).",
            )

        bo = self.backoff.get(name)
        if bo and self.clock() < bo.next_at:
            return  # on attend la fin du backoff

        from .policies import matching, network_refusal

        problem = self._secret_problem(session, row) or network_refusal(
            matching(session, row), row.manifest["spec"]["runtime"]["network"]
        )
        if problem:
            bo = self.backoff.setdefault(name, Backoff())
            bo.failures += 1
            bo.next_at = self.clock() + bo.delay()
            self._set_phase(row, "failed", problem)
            actions.append(f"agent/{name} : {problem}")
            return

        spec = spec_for(row)
        if not self.backend.image_available(spec.image):
            bo = self.backoff.setdefault(name, Backoff())
            bo.failures += 1
            bo.next_at = self.clock() + bo.delay()
            self._set_phase(
                row,
                "failed",
                f"Image `{spec.image}` introuvable : nouvel essai dans {bo.delay():.0f} s.",
            )
            actions.append(f"agent/{name} : image {spec.image} introuvable")
            return

        from .runs import issue_agent_token

        env = {
            "GARNISON_API_URL": self.agent_api_url,
            "GARNISON_GATEWAY_URL": self.agent_gateway_url,
            "GARNISON_AGENT_TOKEN": issue_agent_token(session, name),
        }
        cid = self.backend.create(spec_for(row, env))
        from .audit import record

        record(
            session,
            "container.create",
            actor="system:reconciler",
            agent=name,
            target=f"agent/{name}",
            details={"container": cid[:12], "generation": row.generation},
        )
        actions.append(f"agent/{name} : conteneur créé ({cid[:12]}, génération {row.generation})")
        log.info("agent/%s: container created (%s, generation %s)", name, cid[:12], row.generation)
        self._set_phase(
            row, "running", f"Conteneur {cid[:12]} démarré (génération {row.generation})."
        )

    # -- outils MCP gérés --------------------------------------------------------------

    def _reconcile_tools(
        self, session: Session, by_tool: dict[str, list[Observed]], actions: list[str]
    ) -> None:
        managed = {
            t.name: t
            for t in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Tool"))
            if is_managed_tool(t)
        }
        for name, containers in by_tool.items():
            if name not in managed:
                for c in containers:
                    self._remove(c, "outil supprimé ou non géré", actions, kind="tool")
                self.backoff.pop(f"tool/{name}", None)
        for name, row in managed.items():
            containers = by_tool.get(name, [])
            key = f"tool/{name}"
            for c in containers:
                if c.generation != row.generation:
                    self._remove(
                        c, f"mise à jour vers la génération {row.generation}", actions, "tool"
                    )
            current = [c for c in containers if c.generation == row.generation]
            running = [c for c in current if c.state in ("running", "restarting")]
            for extra in running[1:]:
                self._remove(extra, "doublon", actions, "tool")
            if running:
                c = running[0]
                bo = self.backoff.get(key)
                started = c.started_at
                if bo and started and (self.now() - started).total_seconds() >= HEALTHY_AFTER:
                    self.backoff.pop(key, None)
                self._set_phase(row, "running", f"Serveur MCP {c.short_id} en marche.")
                continue
            for c in [c for c in current if c.state not in ("running", "restarting")]:
                bo = self.backoff.setdefault(key, Backoff())
                bo.failures += 1
                bo.next_at = self.clock() + bo.delay()
                self._remove(c, f"arrêté avec le code {c.exit_code}", actions, "tool")
                self._set_phase(
                    row,
                    "failed",
                    f"Serveur MCP arrêté (code {c.exit_code}) : relance dans {bo.delay():.0f} s.",
                )
            bo = self.backoff.get(key)
            if bo and self.clock() < bo.next_at:
                continue
            spec = tool_spec_for(row, self.bridge_image)
            if not self.backend.image_available(spec.image):
                bo = self.backoff.setdefault(key, Backoff())
                bo.failures += 1
                bo.next_at = self.clock() + bo.delay()
                self._set_phase(row, "failed", f"Image `{spec.image}` introuvable.")
                continue
            cid = self.backend.create(spec)
            actions.append(f"tool/{name} : conteneur créé ({cid[:12]})")
            log.info("tool/%s: MCP server created (%s)", name, cid[:12])
            self._set_phase(row, "running", f"Serveur MCP {cid[:12]} démarré.")

    def _write_gateway_config(self, session: Session, actions: list[str]) -> None:
        from pathlib import Path

        from .mcpgw import build_config, write_if_changed

        cfg = build_config(
            session, jwks_path=self.mcp_jwks_in_gateway, secrets_dir=self.mcp_secrets_in_gateway
        )
        if write_if_changed(Path(self.mcp_config_path), cfg.render()):
            actions.append("passerelle MCP : configuration mise à jour")
            log.info(
                "MCP gateway: configuration updated (%d tool(s), %d rule(s))",
                len(cfg.config["mcp"]["targets"]),
                len(cfg.config["mcp"]["policies"]["mcpAuthorization"]["rules"]),
            )
            for problem in cfg.skipped:
                log.warning("MCP gateway: tool not published — %s", problem)

    def _ingest_gateway_log(self, session: Session) -> None:
        """Relève les appels d'outils (acceptés et refusés) dans le journal de la passerelle MCP."""
        from sqlalchemy import func

        from .db import ToolCallRow
        from .mcpgw import parse_log_line

        if self._log_cursor is None:
            self._log_cursor = session.scalar(select(func.max(ToolCallRow.ts)))
        lines = self.backend.logs(self.mcp_container, self._log_cursor)
        for line in lines:
            call = parse_log_line(line)
            if call is None or (self._log_cursor and call["ts"] <= self._log_cursor):
                continue
            session.add(ToolCallRow(**call))
            self._log_cursor = call["ts"]
            from .audit import record

            record(
                session,
                "tool.call",
                actor=f"agent:{call['agent']}",
                agent=call["agent"],
                target=call["tool"],
                action=call["action"],
                result="ok" if call["allowed"] else "denied",
                duration_ms=call["duration_ms"],
                run_id=call["run_id"],
                details={"status": call["http_status"], "reason": call["reason"]}
                if not call["allowed"]
                else None,
                ts=call["ts"],
            )
            if not call["allowed"]:
                log.warning(
                    "MCP gateway: call denied — agent/%s %s.%s (%s)",
                    call["agent"],
                    call["tool"],
                    call["action"],
                    call["reason"] or call["http_status"],
                )

    # -- utilitaires -------------------------------------------------------------------

    def _secret_problem(self, session: Session, row: ResourceRow) -> str | None:
        """Le Secret référencé doit exister. Sa valeur, elle, n'est lue que par la passerelle."""
        ref = row.manifest["spec"]["model"].get("secretRef")
        if not ref:
            return None
        from .store import get_row

        if get_row(session, "Secret", ref) is None:
            return f"Secret `{ref}` introuvable : applique son manifeste."
        return None

    def _remove(
        self, c: Observed, why: str, actions: list[str], kind: str = "agent", grace: int = 10
    ) -> None:
        self.backend.remove(c.id, grace=grace)
        session = getattr(self, "_session", None)
        if session is not None:
            from .audit import record

            record(
                session,
                "container.remove",
                actor="system:reconciler",
                agent=c.agent if kind == "agent" else None,
                target=f"{kind}/{c.agent}",
                action=why[:128],
                details={"container": c.short_id, "generation": c.generation},
            )
            if kind == "agent":
                self._interrupt_runs(session, c, why)
        actions.append(f"{kind}/{c.agent} : conteneur {c.short_id} supprimé ({why})")
        log.info("%s/%s: container %s deleted (%s)", kind, c.agent, c.short_id, why)

    def _interrupt_runs(self, session: Session, c: Observed, why: str) -> None:
        """Un run en cours dans un conteneur supprimé ne finira jamais : il est repris depuis
        son dernier checkpoint si l'agent le permet, sinon clos en échec."""
        from .db import RunRow
        from .runs import interrupt_run

        running = session.scalars(
            select(RunRow).where(
                RunRow.agent == c.agent,
                RunRow.status == "running",
                RunRow.generation == c.generation,
            )
        )
        for run in list(running):
            interrupt_run(session, run, f"conteneur supprimé : {why}")

    def _set_phase(self, row: ResourceRow, phase: str, reason: str) -> None:
        if row.phase != phase:
            row.phase = phase
            row.phase_changed_at = self.now()
        if row.phase_reason != reason:
            row.phase_reason = reason

    # -- boucle ------------------------------------------------------------------------

    def run_forever(self, interval: float = 2.0, stop: Callable[[], bool] = lambda: False) -> None:
        """Boucle principale. Survit aux coupures de la base : reconnexion et reprise du verrou."""
        from sqlalchemy.exc import OperationalError

        engine = self.sessions.kw["bind"]
        while not stop():
            try:
                with engine.connect() as lock_conn:
                    if not self._acquire_lock(lock_conn, stop):
                        return
                    log.info("reconciler active (interval %.0f s)", interval)
                    while not stop():
                        started = time.monotonic()
                        # Le verrou vit avec cette connexion : si elle tombe, on le reprend.
                        lock_conn.execute(text("SELECT 1"))
                        try:
                            self.reconcile_once()
                        except OperationalError as exc:
                            log.warning("database unreachable during the pass: %s", _short(exc))
                        except Exception:  # noqa: BLE001 - la boucle ne doit jamais mourir
                            log.exception("reconciliation pass failed; carrying on")
                        self.sleep(max(0.0, interval - (time.monotonic() - started)))
            except OperationalError as exc:
                log.warning("database connection lost (%s); reconnecting in 5 s", _short(exc))
                self.sleep(5)

    def _acquire_lock(self, conn: Any, stop: Callable[[], bool]) -> bool:
        while not conn.execute(
            text("SELECT pg_try_advisory_lock(:id)"), {"id": ADVISORY_LOCK_ID}
        ).scalar():
            log.warning("another reconciler is active; retrying in 10 s")
            conn.commit()
            if stop():
                return False
            self.sleep(10)
        return True


def _short(exc: Exception) -> str:
    text_ = str(getattr(exc, "orig", exc)).strip().splitlines()
    return text_[0] if text_ else type(exc).__name__


# --- Docker ----------------------------------------------------------------------------


class DockerBackend:
    """Implémentation réelle, via le socket Docker."""

    def __init__(self, client: Any | None = None):
        import docker

        self.docker = docker
        self.client = client or docker.from_env()

    def list(self) -> list[Observed]:
        out = []
        for c in self.client.containers.list(all=True, filters={"label": f"{MANAGED_LABEL}=true"}):
            labels = c.labels or {}
            kind = "tool" if TOOL_LABEL in labels else "agent"
            state = c.attrs.get("State", {})
            started = state.get("StartedAt")
            out.append(
                Observed(
                    id=c.id,
                    agent=labels.get(TOOL_LABEL if kind == "tool" else AGENT_LABEL, "?"),
                    generation=int(labels.get(GENERATION_LABEL, "0")),
                    state=state.get("Status", c.status),
                    exit_code=state.get("ExitCode"),
                    started_at=_parse_docker_time(started),
                    kind=kind,
                )
            )
        return out

    def _network(self, mode: str) -> str:
        if mode == "none":
            return "none"
        # Les agents (`restricted` et `open`, filtrage à l'étape 12) sont sur le réseau des
        # agents ; les serveurs MCP gérés, sur le réseau des outils, que seule la passerelle
        # MCP rejoint : un agent ne peut pas les appeler en direct.
        name = {"tools": TOOLS_NETWORK, "restricted": RESTRICTED_NETWORK}.get(mode, AGENT_NETWORK)
        if not self.client.networks.list(names=[name]):
            self.client.networks.create(
                name,
                driver="bridge",
                internal=name == RESTRICTED_NETWORK,
                labels={MANAGED_LABEL: "true"},
            )
        return name

    def create(self, spec: ContainerSpec) -> str:
        try:  # un conteneur géré du même nom, invisible au passage précédent
            old = self.client.containers.get(spec.name)
            if (old.labels or {}).get(MANAGED_LABEL) == "true":
                old.remove(force=True)
        except self.docker.errors.NotFound:
            pass
        container = self.client.containers.run(
            spec.image,
            detach=True,
            name=spec.name,
            labels=spec.labels,
            environment=spec.env,
            nano_cpus=spec.nano_cpus,
            mem_limit=spec.mem_bytes,
            memswap_limit=spec.mem_bytes,
            pids_limit=256,
            network=self._network(spec.network),
            command=list(spec.command) if spec.command else None,
            volumes={host: {"bind": path, "mode": "ro"} for host, path in spec.mounts},
            restart_policy={"Name": "no"},  # les relances sont gérées ici, avec backoff
            security_opt=["no-new-privileges"],
            cap_drop=["ALL"],
            read_only=spec.read_only,
            tmpfs={"/tmp": AGENT_TMPFS} if spec.read_only else None,
            log_config={"type": "json-file", "config": {"max-size": "10m", "max-file": "3"}},
        )
        return container.id

    def remove(self, container_id: str, grace: int = 10) -> None:
        """`grace` : secondes laissées au worker pour finir (0 = arrêt immédiat)."""
        try:
            c = self.client.containers.get(container_id)
        except self.docker.errors.NotFound:
            return
        if (c.labels or {}).get(MANAGED_LABEL) != "true":
            raise RuntimeError(
                f"refus de supprimer {container_id[:12]} : conteneur non géré par Garnison"
            )
        with contextlib.suppress(self.docker.errors.APIError):
            if grace > 0:
                c.stop(timeout=grace)
        c.remove(force=True)  # SIGKILL si encore vivant

    def logs(self, container: str, since: datetime | None) -> list[str]:
        """Lignes de journal d'un conteneur (lecture seule), depuis `since`."""
        try:
            c = self.client.containers.get(container)
        except self.docker.errors.NotFound:
            return []
        kwargs: dict[str, Any] = {"stdout": True, "stderr": True}
        if since is not None:
            kwargs["since"] = since
        raw = c.logs(**kwargs)
        return raw.decode("utf-8", errors="replace").splitlines()

    def image_available(self, image: str) -> bool:
        try:
            self.client.images.get(image)
            return True
        except self.docker.errors.ImageNotFound:
            pass
        try:
            self.client.images.pull(image)
            return True
        except self.docker.errors.APIError:
            return False


def _parse_docker_time(value: str | None) -> datetime | None:
    if not value or value.startswith("0001-"):
        return None
    try:
        # Docker renvoie des nanosecondes : on tronque aux microsecondes.
        head, _, frac = value.rstrip("Z").partition(".")
        frac = (frac + "000000")[:6]
        return datetime.fromisoformat(f"{head}.{frac}+00:00")
    except ValueError:
        return None
