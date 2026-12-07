import itertools
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from garnison_core import store
from garnison_core.db import ResourceRow, make_sessionmaker
from garnison_core.reconciler import (
    MANAGED_LABEL,
    ContainerSpec,
    DockerBackend,
    Observed,
    Reconciler,
    spec_for,
)
from garnison_core.validation import validate_text
from sqlalchemy import select, text

AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: {name}
spec:
  model:
    provider: ollama
    name: qwen3:8b
  prompt:
    text: {prompt}
  runtime:
    cpu: "0.5"
    memory: 256Mi
"""


class FakeBackend:
    """Moteur de conteneurs en mémoire."""

    def __init__(self):
        self.containers: dict[str, Observed] = {}
        self.specs: dict[str, ContainerSpec] = {}
        self.ids = (f"{i:064x}" for i in itertools.count(1))
        self.missing_images: set[str] = set()
        self.removed: list[str] = []

    def list(self):
        return list(self.containers.values())

    def create(self, spec):
        cid = next(self.ids)
        self.containers[cid] = Observed(
            cid, spec.agent, spec.generation, "running", None, datetime.now(UTC), kind=spec.kind
        )
        self.specs[cid] = spec
        return cid

    def remove(self, cid, grace=10):
        self.graces = [*getattr(self, "graces", []), grace]
        self.removed.append(cid)
        self.containers.pop(cid, None)
        self.specs.pop(cid, None)

    def image_available(self, image):
        return image not in self.missing_images

    # aides de test
    def only(self, agent, kind="agent"):
        found = [c for c in self.containers.values() if c.agent == agent and c.kind == kind]
        assert len(found) == 1, found
        return found[0]

    def crash(self, agent, code=1):
        c = self.only(agent)
        self.containers[c.id] = replace(c, state="exited", exit_code=code)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def env(engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                "SET LOCAL session_replication_role = replica; "
                "TRUNCATE resources, runs, run_events, agent_tokens, model_usage, tool_calls, "
                "secret_values, audit_events, api_clients, agent_revisions, chat_sessions, "
                "share_links, benches "
                "RESTART IDENTITY CASCADE"
            )
        )
    sessions = make_sessionmaker(engine)
    backend, clock = FakeBackend(), Clock()
    rec = Reconciler(sessions, backend, clock=clock)

    def apply(name="veille", prompt="v1"):
        report = validate_text(AGENT.format(name=name, prompt=prompt))
        assert report.ok, [i.format() for i in report.issues]
        with sessions() as s:
            store.apply(s, report.resources)
            s.commit()

    def row(name="veille"):
        with sessions() as s:
            return s.scalars(
                select(ResourceRow).where(ResourceRow.kind == "Agent", ResourceRow.name == name)
            ).one()

    def delete(name="veille"):
        with sessions() as s:
            store.delete(s, "Agent", name)
            s.commit()

    return rec, backend, clock, apply, row, delete


def test_creates_container_with_limits_and_labels(env):
    rec, backend, _, apply, row, _ = env
    apply()
    actions = rec.reconcile_once()
    assert any("conteneur créé" in a for a in actions)
    c = backend.only("veille")
    spec = backend.specs[c.id]
    assert spec.name == "garnison-agent-veille"
    assert spec.nano_cpus == 500_000_000
    assert spec.mem_bytes == 256 * 1024**2
    assert spec.labels == {
        MANAGED_LABEL: "true",
        "garnison.agent": "veille",
        "garnison.generation": "1",
    }
    assert row().phase == "running"


def test_steady_state_does_nothing(env):
    rec, backend, _, apply, row, _ = env
    apply()
    rec.reconcile_once()
    since = row().phase_changed_at
    assert rec.reconcile_once() == []
    assert row().phase_changed_at == since


def test_container_deleted_by_hand_is_recreated_immediately(env):
    rec, backend, _, apply, _, _ = env
    apply()
    rec.reconcile_once()
    backend.containers.clear()  # docker rm à la main
    actions = rec.reconcile_once()
    assert any("conteneur créé" in a for a in actions)
    assert len(backend.containers) == 1


def test_crash_restarts_with_exponential_backoff(env):
    rec, backend, clock, apply, row, _ = env
    apply()
    rec.reconcile_once()
    backend.crash("veille", code=3)
    rec.reconcile_once()
    r = row()
    assert r.phase == "failed"
    assert "code 3" in r.phase_reason and "2 s" in r.phase_reason
    assert backend.containers == {}  # pas encore relancé
    clock.t += 2.1
    rec.reconcile_once()
    assert row().phase == "running"
    backend.crash("veille")
    rec.reconcile_once()
    assert "4 s" in row().phase_reason  # deuxième échec : délai doublé
    clock.t += 3
    rec.reconcile_once()
    assert backend.containers == {}
    clock.t += 1.1
    rec.reconcile_once()
    assert len(backend.containers) == 1


def test_backoff_resets_after_healthy_run(env):
    rec, backend, clock, apply, _, _ = env
    apply()
    rec.reconcile_once()
    backend.crash("veille")
    rec.reconcile_once()
    clock.t += 2.1
    rec.reconcile_once()
    c = backend.only("veille")
    backend.containers[c.id] = replace(c, started_at=datetime.now(UTC) - timedelta(seconds=61))
    rec.reconcile_once()
    assert "veille" not in rec.backoff


def test_backoff_is_capped(env):
    rec, backend, clock, apply, row, _ = env
    apply()
    rec.reconcile_once()
    for _ in range(12):
        backend.crash("veille")
        rec.reconcile_once()
        clock.t += 400
        rec.reconcile_once()
    assert rec.backoff["veille"].delay() == 300


def test_exit_zero_is_completed_and_not_restarted(env):
    rec, backend, _, apply, row, _ = env
    apply()
    rec.reconcile_once()
    backend.crash("veille", code=0)
    assert rec.reconcile_once() == []
    assert row().phase == "completed"
    assert len(backend.containers) == 1  # gardé pour ses logs


def test_new_generation_recreates_container(env):
    rec, backend, _, apply, row, _ = env
    apply()
    rec.reconcile_once()
    old = backend.only("veille")
    apply(prompt="v2")
    actions = rec.reconcile_once()
    assert any("génération 2" in a for a in actions)
    new = backend.only("veille")
    assert new.id != old.id and new.generation == 2
    assert row().phase == "running"


def test_deleted_agent_container_is_removed(env):
    rec, backend, _, apply, _, delete = env
    apply()
    apply(name="autre")
    rec.reconcile_once()
    delete("veille")
    actions = rec.reconcile_once()
    assert any("agent supprimé" in a for a in actions)
    assert [c.agent for c in backend.containers.values()] == ["autre"]


def test_paused_agent_has_no_container(env, engine):
    rec, backend, _, apply, _, _ = env
    apply()
    rec.reconcile_once()
    with engine.begin() as conn:
        conn.execute(text("UPDATE resources SET phase='paused' WHERE name='veille'"))
    rec.reconcile_once()
    assert backend.containers == {}
    rec.reconcile_once()
    assert backend.containers == {}


def test_missing_image_fails_with_reason(env):
    rec, backend, _, apply, row, _ = env
    backend.missing_images.add("garnison/runtime-python:0.7")
    apply()
    rec.reconcile_once()
    r = row()
    assert r.phase == "failed" and "introuvable" in r.phase_reason
    assert backend.containers == {}


def test_duplicates_are_removed(env):
    rec, backend, _, apply, row, _ = env
    apply()
    rec.reconcile_once()
    spec = spec_for(row())
    backend.create(spec)
    rec.reconcile_once()
    assert len(backend.containers) == 1


# --- DockerBackend, avec un faux client docker ----------------------------------------


class _Errors:
    class NotFound(Exception):
        pass

    class ImageNotFound(Exception):
        pass

    class APIError(Exception):
        pass


class _Container:
    def __init__(self, cid, labels):
        self.id, self.labels, self.stopped, self.removed = cid, labels, False, False

    def stop(self, timeout):
        self.stopped = True

    def remove(self, force):
        self.removed = True


class _Containers:
    def __init__(self, items):
        self.items = items

    def get(self, cid):
        if cid not in self.items:
            raise _Errors.NotFound(cid)
        return self.items[cid]


class _Client:
    def __init__(self, items):
        self.containers = _Containers(items)


def _backend(items):
    b = DockerBackend.__new__(DockerBackend)
    b.docker = type("docker", (), {"errors": _Errors})
    b.client = _Client(items)
    return b


def test_docker_backend_refuses_unmanaged_container():
    foreign = _Container("abc", {"com.docker.compose.service": "db"})
    backend = _backend({"abc": foreign})
    with pytest.raises(RuntimeError, match="non géré"):
        backend.remove("abc")
    assert not foreign.stopped and not foreign.removed


def test_docker_backend_removes_managed_container():
    mine = _Container("def", {MANAGED_LABEL: "true"})
    backend = _backend({"def": mine})
    backend.remove("def")
    assert mine.stopped and mine.removed
    backend.remove("absent")  # déjà parti : pas d'erreur


# --- Secrets du modèle et jeton d'agent ------------------------------------------------

CLAUDE_AGENT = """\
apiVersion: garnison.dev/v1
kind: Agent
metadata:
  name: claude
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: cle
  prompt:
    text: go
"""
SECRET = """\
apiVersion: garnison.dev/v1
kind: Secret
metadata:
  name: cle
spec:
  source:
    env: ANTHROPIC_API_KEY
"""


def _apply_text(sessions, text_):
    report = validate_text(text_)
    assert report.ok, [i.format() for i in report.issues]
    with sessions() as s:
        store.apply(s, report.resources)
        s.commit()


def _row(sessions, name):
    with sessions() as s:
        return s.scalars(select(ResourceRow).where(ResourceRow.name == name)).one()


def test_no_key_in_agent_only_gateway_url_and_token(env, engine):
    rec, backend, clock, *_ = env
    sessions = rec.sessions
    _apply_text(sessions, CLAUDE_AGENT)
    rec.reconcile_once()
    r = _row(sessions, "claude")
    assert r.phase == "failed" and "Secret `cle` introuvable" in r.phase_reason
    _apply_text(sessions, SECRET)
    clock.t += 10
    rec.environ = {"ANTHROPIC_API_KEY": "valeur-secrete-factice"}
    rec.reconcile_once()
    c = backend.only("claude")
    env_ = backend.specs[c.id].env
    # la clé n'est jamais transmise à l'agent : seule la passerelle la détient
    assert "ANTHROPIC_API_KEY" not in env_
    assert all("valeur-secrete" not in v for v in env_.values())
    assert env_["GARNISON_GATEWAY_URL"] == "http://garnison-gateway:8750"
    assert env_["GARNISON_AGENT_TOKEN"].startswith("gsa.claude.")
    assert _row(sessions, "claude").phase == "running"
    with sessions() as s:
        from garnison_core.runs import verify_agent_token

        assert verify_agent_token(s, env_["GARNISON_AGENT_TOKEN"]) == "claude"


def test_budget_pause_removes_container_and_resumes_at_midnight(env, engine):
    from datetime import timedelta

    rec, backend, _, apply, row, _ = env
    apply()
    rec.reconcile_once()
    assert len(backend.containers) == 1
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE resources SET phase='paused', paused_until=now() + interval '1 hour' "
                "WHERE name='veille'"
            )
        )
    rec.reconcile_once()
    assert backend.containers == {}
    later = datetime.now(UTC) + timedelta(hours=2)
    rec.now = lambda: later
    actions = rec.reconcile_once()
    assert any("reprise automatique" in a for a in actions)
    assert len(backend.containers) == 1
    assert row().phase == "running" and row().paused_until is None


def test_scheduler_runs_inside_reconcile_loop(env, engine):
    rec, backend, _, *_ = env
    sessions = rec.sessions
    _apply_text(
        sessions, AGENT.format(name="cron", prompt="p") + '  trigger:\n    schedule: "* * * * *"\n'
    )
    with engine.begin() as conn:
        conn.execute(text("UPDATE resources SET created_at = now() - interval '5 minutes'"))
        conn.execute(text("UPDATE agent_revisions SET created_at = now() - interval '5 minutes'"))
    actions = rec.reconcile_once()
    assert any("planifié" in a for a in actions)


# --- Boucle : survie aux coupures de la base (défaut J10) -------------------------------


class _Conn:
    def __init__(self, engine):
        self.engine = engine

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, stmt, params=None):
        from sqlalchemy.exc import OperationalError

        sql = str(stmt)
        if "SELECT 1" in sql and self.engine.drop_next:
            self.engine.drop_next = False
            raise OperationalError(
                "SELECT 1", {}, Exception("terminating connection (AdminShutdown)")
            )
        self.engine.statements.append(sql)
        return type("R", (), {"scalar": lambda self: True})()

    def commit(self):
        pass


class _Engine:
    def __init__(self):
        self.drop_next = False
        self.statements = []
        self.connects = 0

    def connect(self):
        self.connects += 1
        return _Conn(self)


def test_loop_reconnects_and_retakes_lock_after_db_restart(caplog):
    engine = _Engine()
    sessions = type("S", (), {"kw": {"bind": engine}})()
    passes = {"n": 0}

    rec = Reconciler(sessions, FakeBackend(), sleep=lambda s: None)

    def once():
        passes["n"] += 1
        if passes["n"] == 2:
            engine.drop_next = True  # la base redémarre entre deux passages
        return []

    rec.reconcile_once = once
    rec.run_forever(interval=0, stop=lambda: passes["n"] >= 4)
    assert engine.connects == 2  # reconnexion
    assert sum("pg_try_advisory_lock" in s for s in engine.statements) == 2  # verrou repris
    assert "database connection lost" in caplog.text
    assert "Traceback" not in caplog.text


# --- Serveurs MCP gérés (étape 8) --------------------------------------------------------

TOOL_STDIO = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: fichiers
spec:
  type: mcp
  transport: stdio
  command: ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/data"]
  mounts:
    - hostPath: /srv/partage
      path: /data
  allowedAgents:
    selector: { team: homelab }
"""
TOOL_HTTP_MANAGED = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: gitea
spec:
  type: mcp
  transport: http
  image: docker.gitea.com/gitea-mcp-server:1.13.0
  command: ["/app/gitea-mcp", "-t", "http", "-p", "8000", "-r"]
  env: {{ GITEA_HOST: "http://gitea:3000" }}
  allowedAgents:
    selector: {{ team: homelab }}
""".replace("{{", "{").replace("}}", "}")
TOOL_EXTERNAL = """\
apiVersion: garnison.dev/v1
kind: Tool
metadata:
  name: prometheus
spec:
  type: mcp
  transport: http
  url: http://mcp-prometheus:8000/mcp
"""


def test_managed_tools_get_containers_on_tools_network(env):
    rec, backend, *_ = env
    _apply_text(rec.sessions, TOOL_STDIO + "---\n" + TOOL_HTTP_MANAGED + "---\n" + TOOL_EXTERNAL)
    rec.reconcile_once()
    stdio = backend.specs[backend.only("fichiers", "tool").id]
    assert stdio.name == "garnison-tool-fichiers" and stdio.network == "tools"
    assert stdio.image == "garnison/mcp-bridge:0.1"
    assert json.loads(stdio.env["GARNISON_MCP_COMMAND"])[-1] == "/data"
    assert stdio.mounts == (("/srv/partage", "/data"),)
    assert stdio.labels["garnison.tool"] == "fichiers" and "garnison.agent" not in stdio.labels
    gitea = backend.specs[backend.only("gitea", "tool").id]
    assert gitea.image.startswith("docker.gitea.com/gitea-mcp-server")
    assert gitea.command == ("/app/gitea-mcp", "-t", "http", "-p", "8000", "-r")
    assert gitea.env == {
        "GITEA_HOST": "http://gitea:3000",
        "MCP_ALLOWED_HOSTS": "garnison-tool-gitea,garnison-tool-gitea:*",
    }
    # serveur externe : rien à lancer
    assert [c.agent for c in backend.containers.values()] == ["fichiers", "gitea"]
    assert _row(rec.sessions, "gitea").phase == "running"


def test_tool_containers_follow_generation_and_deletion(env):
    rec, backend, *_ = env
    _apply_text(rec.sessions, TOOL_HTTP_MANAGED)
    rec.reconcile_once()
    first = backend.only("gitea", "tool")
    _apply_text(rec.sessions, TOOL_HTTP_MANAGED.replace("gitea:3000", "gitea:3002"))
    rec.reconcile_once()
    second = backend.only("gitea", "tool")
    assert second.id != first.id and second.generation == 2
    with rec.sessions() as s:
        store.delete(s, "Tool", "gitea")
        s.commit()
    actions = rec.reconcile_once()
    assert backend.containers == {} and any("outil supprimé" in a for a in actions)


def test_tool_container_and_agent_with_same_name_do_not_collide(env):
    rec, backend, _, apply, *_ = env
    apply(name="gitea")
    _apply_text(rec.sessions, TOOL_HTTP_MANAGED)
    rec.reconcile_once()
    rec.reconcile_once()
    assert len(backend.containers) == 2


def test_reconciler_writes_gateway_config(env, tmp_path):
    rec, backend, *_ = env
    rec.mcp_config_path = tmp_path / "mcp" / "config.yaml"
    _apply_text(rec.sessions, TOOL_EXTERNAL)
    actions = rec.reconcile_once()
    assert "passerelle MCP : configuration mise à jour" in actions
    text = rec.mcp_config_path.read_text()
    assert "http://mcp-prometheus:8000/mcp" in text and "- 'false'" in text
    assert "passerelle MCP : configuration mise à jour" not in rec.reconcile_once()  # inchangée


def test_agent_containers_are_read_only_on_restricted_network(env):
    rec, backend, _, apply, _, _ = env
    apply()
    rec.reconcile_once()
    (spec,) = backend.specs.values()
    assert spec.read_only is True and spec.network == "restricted"


def test_pause_interrupts_running_run_and_audits(env, engine):
    from garnison_core import audit
    from garnison_core import runs as R

    rec, backend, _, apply, _, _ = env
    sessions = make_sessionmaker(engine)
    apply()
    rec.reconcile_once()
    with sessions() as s:
        run = R.create_run(s, "veille", "manual")
        s.commit()
        R.claim_next(s, "veille")
        s.commit()
        run_id = run.id
    with engine.begin() as conn:
        conn.execute(text("UPDATE resources SET phase='paused' WHERE name='veille'"))
    rec.reconcile_once()
    assert backend.containers == {} and backend.graces == [0]  # arrêt immédiat
    with sessions() as s:
        r = s.get(R.RunRow, run_id)
        # checkpoints actifs par défaut : remis en file, repris à la reprise de l'agent
        assert r.status == "queued" and r.resumes == 1 and "Interrompu" in r.error
        kinds = [
            e.kind for e in s.scalars(select(audit.AuditEventRow).order_by(audit.AuditEventRow.id))
        ]
        assert kinds[-2:] == ["container.remove", "run.interrupted"]
        assert audit.verify(s)["ok"]
