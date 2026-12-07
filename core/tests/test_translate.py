"""Traduction Anthropic ↔ OpenAI (sans base de données)."""

from garnison_core.translate import (
    anthropic_to_openai_response,
    openai_to_anthropic_request,
    request_for,
    response_for,
)

OPENAI_HISTORY = {
    "model": "qwen2.5:3b",
    "messages": [
        {"role": "system", "content": "Tu surveilles."},
        {"role": "user", "content": "état ?"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "q", "arguments": '{"a": 1}'},
                },
                {
                    "id": "c2",
                    "type": "function",
                    "function": {"name": "q", "arguments": '{"a": 2}'},
                },
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "un"},
        {"role": "tool", "tool_call_id": "c2", "content": "deux"},
        {"role": "user", "content": "et alors ?"},
    ],
    "tools": [{"type": "function", "function": {"name": "q", "parameters": {"type": "object"}}}],
}


def test_openai_history_to_anthropic_keeps_alternation_and_tool_pairs():
    req = openai_to_anthropic_request(OPENAI_HISTORY, "claude-haiku-5-5")
    assert req["system"] == "Tu surveilles." and req["max_tokens"] == 4096
    assert [m["role"] for m in req["messages"]] == ["user", "assistant", "user"]
    calls = req["messages"][1]["content"]
    assert [c["id"] for c in calls] == ["c1", "c2"] and calls[1]["input"] == {"a": 2}
    # Deux résultats d'outils + la question suivante fusionnés dans un seul tour utilisateur.
    last = req["messages"][2]["content"]
    assert [b["type"] for b in last] == ["tool_result", "tool_result", "text"]
    assert req["tools"][0] == {"name": "q", "description": "", "input_schema": {"type": "object"}}


def test_anthropic_reply_to_openai():
    data = {
        "content": [
            {"type": "text", "text": "Je regarde."},
            {"type": "tool_use", "id": "t1", "name": "q", "input": {"a": 3}},
        ],
        "stop_reason": "tool_use",
        "usage": {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 90},
    }
    out = anthropic_to_openai_response(data, "qwen2.5:3b")
    msg = out["choices"][0]["message"]
    assert (
        msg["content"] == "Je regarde."
        and msg["tool_calls"][0]["function"]["arguments"] == '{"a": 3}'
    )
    assert out["choices"][0]["finish_reason"] == "tool_calls"
    assert out["usage"] == {"prompt_tokens": 100, "completion_tokens": 5, "total_tokens": 105}


def test_same_family_only_renames_model():
    body = {"model": "a", "messages": []}
    assert request_for(body, "openai", "openai", "b") == {"model": "b", "messages": []}
    assert response_for({"x": 1}, "anthropic", "anthropic", "m") == {"x": 1}


def test_anthropic_tool_error_and_system_blocks():
    body = {
        "system": [{"type": "text", "text": "Règle 1."}, {"type": "text", "text": "Règle 2."}],
        "messages": [
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "t", "is_error": True,
                 "content": [{"type": "text", "text": "refusé"}]},
            ]},
        ],
        "max_tokens": 50,
    }  # fmt: skip
    req = request_for(body, "anthropic", "openai", "qwen")
    assert req["messages"][0] == {"role": "system", "content": "Règle 1.\nRègle 2."}
    assert req["messages"][1] == {"role": "tool", "tool_call_id": "t", "content": "ERREUR : refusé"}
    assert req["max_tokens"] == 50
