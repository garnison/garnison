# Models: fallback, switching, benchmarks

An agent declares a main model. The model gateway is the only one calling providers: it is the
one that switches, converts and counts. The agent's runtime always speaks the format of its
declared provider and sees no difference.

## Automatic fallback

```yaml
spec:
  model:
    provider: anthropic
    name: claude-haiku-5-5
    secretRef: anthropic-key
    fallback:
      - ollama/qwen2.5:3b          # short form: provider/model
      - provider: openai           # full form, with its key
        name: gpt-5-mini
        secretRef: openai-key
    fallbackRetryAfter: 600        # seconds before retrying the main model (default 300)
```

**When the gateway switches:**

- the provider is unreachable or does not answer in time (`GARNISON_FALLBACK_TIMEOUT_S`,
  120 s by default, applied only when a fallback exists);
- it rejects the key (401, 403), does not know the model (404), is overloaded (429, 529) or
  down (5xx);
- the **daily budget** is reached and a **free** fallback exists (Ollama, vLLM): the agent
  carries on locally instead of being paused.

An invalid request (400, 413, 422) would fail elsewhere too: no switch.

**What happens:** the call is replayed on the fallback within the same request. The whole
history is converted (Anthropic ↔ OpenAI: messages, tool calls, results) and the run carries
on without interruption. The audit log records `model.fallback` (from what to what, and why).
The cost is counted at the rate of the model actually used. The dashboard shows a
**⤵ fallback** badge on the agent.

**Back to the main model:** the gateway stays on the fallback for `fallbackRetryAfter`, then
retries the main model. If it answers, the audit log records `model.recovered` and the badge
disappears. Otherwise, it switches again.

Policies apply to fallbacks: a fallback refused by `models.allow` is skipped.

!!! warning "A local model on a small CPU is slow"
    On a laptop i5, `qwen2.5:3b` took 3 min 30 to read back the history of a monitoring run
    (6 tool calls). The fallback keeps the agent alive; it does not replace the main model in
    speed or quality. Plan a `limits.timeout` that leaves this margin.

### Ollama shipped with Garnison

The compose file has an optional `ollama` service, reachable by the model gateway only (never
by an agent):

```bash
# .env
COMPOSE_PROFILES=ollama          # add to existing profiles, comma-separated

docker compose up -d ollama
docker compose exec ollama ollama pull qwen2.5:3b
```

The default URL of an `ollama` model is `http://ollama:11434`: nothing else to configure.
Maximum memory: `OLLAMA_MEM_LIMIT` (4 GB by default). The model stays in memory 15 min after
the last call (`OLLAMA_KEEP_ALIVE`). An Ollama already installed on the machine remains usable
with `baseUrl: http://host.docker.internal:11434`.

## Switch models without redeploying

```bash
gsn set model watch ollama/qwen2.5:3b               # from the next model call
gsn set model watch anthropic/claude-sonnet-5-5     # key taken from the same provider
gsn set model watch openai/gpt-5-mini --secret openai-key
gsn set model watch --reset                         # back to the manifest's model
```

The agent's container is not recreated and an `apply` does not erase the override: it is kept
apart from the manifest. `gsn get agents` shows the effective model; the dashboard says
"instead of …". Without `--secret`, the key is taken from the main model or from a fallback of
the same provider; a cloud provider with no known key is refused. Policies (`models.allow`)
apply. Every change is recorded (`agent.model_set`).

**In the chat**, the **Model** selector changes the model of the conversation only, from the
next message. The history, tool calls included, is converted for the new provider: the
conversation carries on without losing track. The chat header shows the cost per model, and
each turn shows the model that answered.

Priority order: model imposed on the run (conversation, benchmark) → `gsn set model` →
manifest. The manifest's fallbacks remain valid in every case.

## Benchmarks: which model does the job, for how much

```yaml
# task.yaml
name: prometheus-targets
input: How many Prometheus targets are up? Give their number and their names.
expect:                       # optional: without expectations, success = finishing without error
  contains: [alertmanager, cadvisor, node-exporter]   # case-insensitive
  notContains: [error]
  regex: '\b4\b'
  maxToolCalls: 4
```

```bash
gsn bench sentinelle --models anthropic/claude-haiku-5-5,anthropic/claude-sonnet-5-5,ollama/qwen2.5:3b \
  --task task.yaml --json results.json
```

```text
MODEL                           RESULT      COST       LATENCY   TOKENS   TOOLS    DETAILS
★ anthropic/claude-haiku-5-5    succeeded   €0.0003    1.9 s     3142     1
  anthropic/claude-sonnet-5-5   succeeded   €0.0063    5.0 s     3086     1
  ollama/qwen2.5:3b             failure     €0.0000    13.8 s    1742     1        pattern `\b4\b` not found

Cheapest success: anthropic/claude-haiku-5-5
```

One run per model (`bench` trigger), one after the other, under the agent's rules: same tools,
policies, approvals and budget. The verdict picks the cheapest model that succeeds (at equal
cost, the fastest). The dashboard (**Benchmarks**) starts a benchmark, follows its progress,
compares the results and exports them as JSON.

!!! tip "The verdict is only as good as the expectations"
    Without the `regex`, the same benchmark picked `qwen2.5:3b`. It did name the four targets,
    but announced "5 targets up". Check a correct answer yourself, then write expectations that
    tell it apart from a wrong one.
