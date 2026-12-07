import asyncio
from types import SimpleNamespace as NS

import pytest
from garnison_runtime.agent import Limits, run_anthropic, run_openai_compat
from garnison_runtime.tools import Toolbox
from mcp import Client
from mcp.server.mcpserver import MCPServer


def make_server():
    """Simule la passerelle MCP : elle ne publie que les actions accordées, préfixées."""
    server = MCPServer("passerelle")

    @server.tool(name="infra_ping")
    def ping(host: str) -> str:
        """Teste la joignabilité d'un hôte."""
        return f"{host} répond"

    return server


class Recorder:
    def __init__(self):
        self.events = []

    async def __call__(self, type_, message, level="info", data=None):
        self.events.append((type_, level, message))

    def types(self):
        return [t for t, _, _ in self.events]


async def _token():
    return {"token": "jwt-factice", "url": "http://garnison-mcp:3000/mcp"}


def toolbox(emit, grants=None, server=None, run_id=None):
    server = server or make_server()
    grants = grants if grants is not None else [{"ref": "infra", "actions": ["ping"]}]
    seen = {}

    def connect(url, token, run_id=None):
        seen.update(url=url, token=token)
        if run_id is not None:
            seen["run_id"] = run_id
        return Client(server)

    tb = Toolbox(grants, emit, token_provider=_token, connect=connect, run_id=run_id)
    tb.seen = seen
    return tb


def run(coro):
    return asyncio.run(coro)


# --- Accès via la passerelle -----------------------------------------------------------


def test_toolbox_uses_gateway_with_agent_jwt():
    async def go():
        rec = Recorder()
        tb = toolbox(rec)
        async with tb:
            assert tb.seen == {"url": "http://garnison-mcp:3000/mcp", "token": "jwt-factice"}
            assert list(tb.defs) == ["infra_ping"]
            d = tb.defs["infra_ping"]
            assert (d.ref, d.action) == ("infra", "ping")
            assert await tb.call("infra_ping", {"host": "moses"}) == ("moses répond", False)
            text, err = await tb.call("infra_delete_everything", {})
            assert err and "refusée par la passerelle MCP" in text
        assert any("1 action(s) accessible(s)" in m for t, _, m in rec.events if t == "tool.ready")

    run(go())


def test_toolbox_warns_when_a_grant_has_no_visible_action():
    async def go():
        rec = Recorder()
        grants = [{"ref": "infra", "actions": ["ping"]}, {"ref": "gitea", "actions": ["repo_read"]}]
        async with toolbox(rec, grants=grants) as tb:
            assert list(tb.defs) == ["infra_ping"]
        assert any("`gitea` : aucune action accessible" in m for _, _, m in rec.events)

    run(go())


def test_toolbox_without_grants_does_not_connect():
    async def go():
        rec = Recorder()
        tb = toolbox(rec, grants=[])
        async with tb:
            assert tb.seen == {} and tb.defs == {}

    run(go())


def test_toolbox_survives_gateway_outage():
    async def go():
        rec = Recorder()

        async def broken():
            raise ConnectionError("passerelle absente")

        async with Toolbox(
            [{"ref": "infra", "actions": ["ping"]}], rec, token_provider=broken
        ) as tb:
            assert tb.defs == {}
            assert (await tb.call("infra_ping", {}))[1] is True
        assert "tool.unavailable" in rec.types()

    run(go())


# --- Boucle Anthropic (faux client) ----------------------------------------------------


class Block(NS):
    def model_dump(self, mode="python", exclude_none=False):
        return dict(vars(self))


def text_block(t):
    return Block(type="text", text=t)


def tool_block(id_, name, inp):
    return Block(type="tool_use", id=id_, name=name, input=inp)


def response(stop, *blocks, inp=10, out=5):
    return NS(
        stop_reason=stop,
        content=list(blocks),
        usage=NS(input_tokens=inp, output_tokens=out),
        _request_id="req_test",
        stop_details=None,
    )


class FakeAnthropic:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def test_anthropic_loop_calls_tool_then_answers():
    async def go():
        rec = Recorder()
        fake = FakeAnthropic(
            [
                response(
                    "tool_use",
                    text_block("Je vérifie."),
                    tool_block("t1", "infra_ping", {"host": "samson"}),
                ),
                response("end_turn", text_block("Samson répond. Tout va bien.")),
            ]
        )
        async with toolbox(rec) as tb:
            out = await run_anthropic(
                "claude-haiku-5-5", "sys", "go", tb, Limits(), rec, client=fake
            )
        assert out.status == "succeeded"
        assert out.output == "Samson répond. Tout va bien."
        assert (out.input_tokens, out.output_tokens, out.tool_calls) == (20, 10, 1)
        first = fake.calls[0]
        assert first["model"] == "claude-haiku-5-5" and first["system"] == "sys"
        assert [t["name"] for t in first["tools"]] == ["infra_ping"]
        second_msgs = fake.calls[1]["messages"]
        assert second_msgs[1]["role"] == "assistant"
        result = second_msgs[2]["content"][0]
        assert result["type"] == "tool_result" and result["tool_use_id"] == "t1"
        assert result["content"] == "samson répond" and result["is_error"] is False
        assert "tool.call" in rec.types() and "tool.result" in rec.types()

    run(go())


def test_anthropic_refused_action_is_reported_to_model():
    async def go():
        rec = Recorder()
        fake = FakeAnthropic(
            [
                response("tool_use", tool_block("t1", "infra_delete_everything", {})),
                response("end_turn", text_block("Je n'ai pas le droit.")),
            ]
        )
        async with toolbox(rec) as tb:
            out = await run_anthropic("m", "s", "u", tb, Limits(), rec, client=fake)
        assert out.status == "succeeded"
        result = fake.calls[1]["messages"][2]["content"][0]
        assert result["is_error"] is True and "refusée par la passerelle" in result["content"]

    run(go())


@pytest.mark.parametrize(
    ("limits", "needle"),
    [
        (Limits(max_tool_calls=1), "appels d'outils"),
        (Limits(max_tokens_per_run=20, max_repeated_calls=99), "tokens"),
        (Limits(), "Boucle détectée : `infra_ping` appelé 3 fois"),
    ],
)
def test_anthropic_limits_stop_the_run(limits, needle):
    async def go():
        rec = Recorder()
        loop = [
            response("tool_use", tool_block(f"t{i}", "infra_ping", {"host": "x"})) for i in range(5)
        ]
        async with toolbox(rec) as tb:
            out = await run_anthropic("m", "s", "u", tb, limits, rec, client=FakeAnthropic(loop))
        assert out.status == "failed" and needle in out.error

    run(go())


def test_anthropic_refusal_and_no_tools():
    async def go():
        rec = Recorder()
        async with Toolbox([], rec) as tb:
            fake = FakeAnthropic([response("refusal")])
            out = await run_anthropic("m", "s", "u", tb, Limits(), rec, client=fake)
            assert "tools" not in fake.calls[0]
        assert out.status == "failed" and "refusé" in out.error

    run(go())


# --- Boucle OpenAI-compatible (faux client) --------------------------------------------


class FakeMsg(NS):
    def model_dump(self, mode="python", exclude_none=True):
        return {
            "role": "assistant",
            "content": self.content,
            "tool_calls": [
                {
                    "id": c.id,
                    "type": "function",
                    "function": {"name": c.function.name, "arguments": c.function.arguments},
                }
                for c in (self.tool_calls or [])
            ],
        }


class FakeOpenAI:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.chat = NS(completions=self)

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def oa(content=None, calls=None, finish="stop"):
    return NS(
        choices=[NS(finish_reason=finish, message=FakeMsg(content=content, tool_calls=calls))],
        usage=NS(prompt_tokens=7, completion_tokens=3),
    )


def test_openai_compat_loop():
    async def go():
        rec = Recorder()
        call = NS(id="c1", function=NS(name="infra_ping", arguments='{"host": "moses"}'))
        fake = FakeOpenAI([oa(calls=[call], finish="tool_calls"), oa(content="Moses répond.")])
        async with toolbox(rec) as tb:
            out = await run_openai_compat(
                "ollama", "qwen3.5:4b", None, "s", "u", tb, Limits(), rec, client=fake
            )
        assert out.status == "succeeded" and out.output == "Moses répond."
        msgs = fake.calls[1]["messages"]
        assert msgs[-1] == {"role": "tool", "tool_call_id": "c1", "content": "moses répond"}
        assert fake.calls[0]["tools"][0]["function"]["name"] == "infra_ping"

    run(go())


def test_limits_from_spec():
    lim = Limits.from_spec({"maxTokensPerRun": 5000, "timeout": "1h30m", "maxToolCallsPerRun": 7})
    assert (lim.max_tokens_per_run, lim.timeout_s, lim.max_tool_calls) == (5000, 5400.0, 7)
    assert Limits.from_spec({}).max_tool_calls == 50
    assert Limits.from_spec({}).max_repeated_calls == 3
    assert Limits.from_spec({"maxRepeatedCalls": 5}).max_repeated_calls == 5


def test_toolbox_passes_run_id_to_gateway():
    async def go():
        rec = Recorder()
        tb = toolbox(rec, run_id=42)
        async with tb:
            assert tb.seen["run_id"] == 42

    run(go())


def test_same_tool_with_other_args_is_not_a_loop():
    async def go():
        rec = Recorder()
        calls = [
            response("tool_use", tool_block(f"t{i}", "infra_ping", {"host": f"h{i}"}))
            for i in range(4)
        ]
        async with toolbox(rec) as tb:
            fake = FakeAnthropic([*calls, response("end_turn", text_block("ok"))])
            out = await run_anthropic("m", "s", "u", tb, Limits(), rec, client=fake)
        assert out.status == "succeeded" and out.tool_calls == 4

    run(go())


# --- Checkpoints et reprise -------------------------------------------------------------


class Killed(BaseException):
    """Simule la coupure du conteneur (BaseException : rien ne l'attrape)."""


def recorder_save(saved, kill_when=None):
    import copy
    import json

    async def save(kind, step, state, usage):
        saved.append((kind, step, json.loads(json.dumps(copy.deepcopy(state)))))
        if kill_when and kill_when(kind, state):
            raise Killed

    return save


def test_anthropic_resumes_mid_turn_without_redoing_tools():
    async def go():
        rec = Recorder()
        two_tools = response(
            "tool_use",
            tool_block("t1", "infra_ping", {"host": "a"}),
            tool_block("t2", "infra_ping", {"host": "b"}),
        )
        saved = []
        # coupure juste après le 1er outil (checkpoint tool_call avec 1 résultat)
        save = recorder_save(saved, lambda k, st: k == "tool_call" and len(st["partial"]) == 1)
        async with toolbox(rec) as tb:
            with pytest.raises(Killed):
                await run_anthropic(
                    "m", "s", "u", tb, Limits(), rec, client=FakeAnthropic([two_tools]), save=save
                )
        kind, step, state = saved[-1]
        assert kind == "tool_call" and step == 1 and state["budget"]["toolCalls"] == 1

        rec2 = Recorder()
        fake = FakeAnthropic([response("end_turn", text_block("Les deux répondent."))])
        async with toolbox(rec2) as tb:
            out = await run_anthropic(
                "m", "s", "u", tb, Limits(), rec2, client=fake,
                save=recorder_save(saved), resume={"seq": 2, "step": step, "state": state},
            )  # fmt: skip
        assert out.status == "succeeded" and out.output == "Les deux répondent."
        # seul t2 a été exécuté à la reprise
        assert [m for t, _, m in rec2.events if t == "tool.call"] == [
            'Appel de `infra_ping` {"host": "b"}'
        ]
        sent = fake.calls[0]["messages"]
        assert [m["role"] for m in sent] == ["user", "assistant", "user"]
        assert [r["tool_use_id"] for r in sent[2]["content"]] == ["t1", "t2"]
        # les compteurs couvrent tout le run, pas seulement la reprise
        assert (out.tool_calls, out.input_tokens) == (2, 20)

    run(go())


def test_step_checkpoints_skip_tool_level_saves():
    async def go():
        rec, saved = Recorder(), []
        fake = FakeAnthropic(
            [
                response("tool_use", tool_block("t1", "infra_ping", {"host": "a"})),
                response("end_turn", text_block("ok")),
            ]
        )
        async with toolbox(rec) as tb:
            await run_anthropic(
                "m", "s", "u", tb, Limits(), rec, client=fake,
                save=recorder_save(saved), every="step",
            )  # fmt: skip
        assert [k for k, _, _ in saved] == ["step"]
        saved.clear()
        done = FakeAnthropic([response("end_turn", text_block("ok"))])
        async with toolbox(rec) as tb:
            await run_anthropic(
                "m", "s", "u", tb, Limits(), rec, client=done,
                save=recorder_save(saved), every="manual",
            )  # fmt: skip
        assert saved == []

    run(go())


def test_resume_restores_elapsed_time_and_loop_memory():
    from garnison_runtime.agent import _Budget

    b = _Budget(
        Limits(timeout_s=100, max_repeated_calls=3),
        clock=lambda: 1000.0,
        restored={"toolCalls": 4, "elapsedS": 90.0, "seen": {"x {}": 2}},
    )
    assert b.deadline == 1010.0 and b.outcome.tool_calls == 4
    assert b.add_tool_call("x", {}) is not None  # 3e appel identique, compté avant la coupure


def test_openai_resumes_missing_tool_results():
    async def go():
        rec, saved = Recorder(), []
        calls = [
            NS(id="c1", function=NS(name="infra_ping", arguments='{"host": "a"}')),
            NS(id="c2", function=NS(name="infra_ping", arguments='{"host": "b"}')),
        ]
        save = recorder_save(
            saved, lambda k, st: k == "tool_call" and st["messages"][-1]["role"] == "tool"
        )
        async with toolbox(rec) as tb:
            with pytest.raises(Killed):
                await run_openai_compat(
                    "ollama", "m", None, "s", "u", tb, Limits(), rec,
                    client=FakeOpenAI([oa(calls=calls, finish="tool_calls")]), save=save,
                )  # fmt: skip
        _, step, state = saved[-1]
        rec2 = Recorder()
        fake = FakeOpenAI([oa(content="fini")])
        async with toolbox(rec2) as tb:
            out = await run_openai_compat(
                "ollama", "m", None, "s", "u", tb, Limits(), rec2, client=fake,
                resume={"seq": 1, "step": step, "state": state},
            )  # fmt: skip
        assert out.status == "succeeded" and out.tool_calls == 2
        roles = [m["role"] for m in fake.calls[0]["messages"]]
        assert roles == ["system", "user", "assistant", "tool", "tool"]

    run(go())


# --- Approbations ------------------------------------------------------------------------


class FakeApprovals:
    def __init__(self, decisions):
        self.decisions = list(decisions)  # statuts successifs renvoyés par poll
        self.requests = []

    async def tools(self):
        return [{"public": "infra_reboot", "ref": "infra", "action": "reboot",
                 "description": "Redémarre", "schema": {"type": "object"}}]  # fmt: skip

    async def request(self, call_id, ref, action, args):
        self.requests.append((call_id, ref, action, args))
        return {"id": 7, "status": "pending"}

    async def poll(self, approval_id):
        status = self.decisions.pop(0)
        return {"id": 7, "status": status, "result": "Redémarré." if status == "executed" else None}


def test_gated_tool_waits_for_decision_and_excludes_wait_from_timeout():
    async def go():
        rec = Recorder()
        appr = FakeApprovals(["pending", "pending", "executed"])
        tb = toolbox(rec)
        tb.approvals, tb.poll_s = appr, 0.01
        fake = FakeAnthropic(
            [
                response("tool_use", tool_block("t1", "infra_reboot", {"host": "moses"})),
                response("end_turn", text_block("fait")),
            ]
        )
        async with tb:
            assert tb.defs["infra_reboot"].gated
            out = await run_anthropic("m", "s", "u", tb, Limits(), rec, client=fake)
        assert out.status == "succeeded"
        assert appr.requests == [("t1", "infra", "reboot", {"host": "moses"})]
        result = fake.calls[1]["messages"][2]["content"][0]
        assert result["content"] == "Redémarré." and result["is_error"] is False
        assert "approval.waiting" in rec.types() and "approval.decided" in rec.types()
        assert tb.waited_s > 0

    run(go())


def test_denied_tool_returns_refusal_to_model():
    async def go():
        rec = Recorder()
        tb = toolbox(rec)
        tb.approvals, tb.poll_s = FakeApprovals(["denied"]), 0.01
        async with tb:
            text, err = await tb.call("infra_reboot", {}, call_id="x")
        assert err and "refusée par un humain" in text and "Ne réessaie pas" in text

    run(go())


def test_chat_history_is_sent_and_conversation_returned():
    async def go():
        rec = Recorder()
        history = [
            {"role": "user", "content": "Je m'appelle Yann."},
            {"role": "assistant", "content": [{"type": "text", "text": "Enchanté."}]},
        ]
        step = response(
            "tool_use", text_block("Je vérifie."), tool_block("t1", "infra_ping", {"host": "moses"})
        )
        fake = FakeAnthropic([step, response("end_turn", text_block("Moses répond, Yann."))])
        async with toolbox(rec) as tb:
            out = await run_anthropic(
                "m", "s", "Et Moses ?", tb, Limits(), rec, client=fake, history=history
            )
        sent = fake.calls[0]["messages"]
        assert sent[:2] == history and sent[2] == {"role": "user", "content": "Et Moses ?"}
        assert out.family == "anthropic" and out.messages[-1]["role"] == "assistant"
        assert [m for t, _, m in rec.events if t == "message"] == [
            "Je vérifie.",
            "Moses répond, Yann.",
        ]
        call = next(e for e in rec.events if e[0] == "tool.call")
        assert call  # données structurées vérifiées côté serveur

    run(go())
