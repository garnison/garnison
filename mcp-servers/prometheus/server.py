"""Prometheus MCP server, read-only by design.

It only calls the read-only GET routes of the Prometheus API:
/api/v1/query, /api/v1/query_range, /api/v1/alerts and /api/v1/targets.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx2 as httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://localhost:9090").rstrip("/")
MAX_SERIES = 50

server = MCPServer(
    "prometheus",
    instructions=(
        "Read-only access to the homelab's Prometheus metrics. "
        "Use `query` for an instant value (PromQL), `query_range` for a trend, "
        "`alerts` for active alerts and `targets` for the state of monitored targets."
    ),
)


def _get(path: str, params: dict[str, Any] | None = None) -> Any:
    r = httpx.get(f"{PROMETHEUS_URL}{path}", params=params, timeout=20.0)
    r.raise_for_status()
    body = r.json()
    if body.get("status") != "success":
        raise RuntimeError(body.get("error") or "Prometheus answered with an error")
    return body["data"]


def _labels(metric: dict[str, str]) -> str:
    name = metric.get("__name__", "")
    rest = ",".join(f'{k}="{v}"' for k, v in sorted(metric.items()) if k != "__name__")
    return f"{name}{{{rest}}}" if rest else name or "{}"


def _seconds(text: str) -> int:
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if not text or text[-1] not in units or not text[:-1].isdigit():
        raise ValueError(f"invalid duration: {text!r} (e.g. 30m, 6h, 1d)")
    return int(text[:-1]) * units[text[-1]]


@server.tool()
def query(promql: str) -> str:
    """Run an instant PromQL query and return each series with its value.

    Examples: `100 * (1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)`,
    `up`, `count(container_last_seen)`.
    """
    data = _get("/api/v1/query", {"query": promql})
    if data["resultType"] == "scalar":
        return f"scalar: {data['result'][1]}"
    series = data["result"]
    lines = [f"{_labels(s['metric'])} = {s['value'][1]}" for s in series[:MAX_SERIES]]
    if len(series) > MAX_SERIES:
        lines.append(f"… {len(series) - MAX_SERIES} more series not shown")
    return "\n".join(lines) or "no series"


@server.tool()
def query_range(promql: str, duration: str = "1h", step: str = "5m") -> str:
    """How a PromQL query evolves over a period (e.g. duration=6h, step=15m).

    Returns, per series: minimum, average, maximum and last value.
    """
    end = time.time()
    data = _get(
        "/api/v1/query_range",
        {"query": promql, "start": end - _seconds(duration), "end": end, "step": _seconds(step)},
    )
    lines = []
    for s in data["result"][:MAX_SERIES]:
        vals = [float(v) for _, v in s["values"]]
        if not vals:
            continue
        lines.append(
            f"{_labels(s['metric'])}: min={min(vals):.4g} avg={sum(vals) / len(vals):.4g} "
            f"max={max(vals):.4g} last={vals[-1]:.4g} ({len(vals)} points)"
        )
    return "\n".join(lines) or "no series"


@server.tool()
def alerts() -> str:
    """List the active Prometheus alerts (state, severity, summary)."""
    items = _get("/api/v1/alerts")["alerts"]
    if not items:
        return "no active alert"
    out = []
    for a in items:
        labels, ann = a.get("labels", {}), a.get("annotations", {})
        summary = ann.get("summary") or ann.get("description", "")
        out.append(
            f"[{a.get('state')}] {labels.get('alertname')} severity={labels.get('severity', '-')} "
            f"instance={labels.get('instance', '-')}: {summary}"
        )
    return "\n".join(out)


@server.tool()
def targets() -> str:
    """State of the targets monitored by Prometheus (job, instance, health, last error)."""
    items = _get("/api/v1/targets", {"state": "active"})["activeTargets"]
    out = []
    for t in items:
        lab = t.get("labels", {})
        err = t.get("lastError") or ""
        out.append(f"{lab.get('job')} {lab.get('instance')}: {t.get('health')} {err}".rstrip())
    return "\n".join(out) or "no target"


def main() -> None:
    hosts = [h.strip() for h in os.environ.get("MCP_ALLOWED_HOSTS", "localhost:*").split(",") if h]
    server.run(
        "streamable-http",
        host=os.environ.get("MCP_HOST", "0.0.0.0"),
        port=int(os.environ.get("MCP_PORT", "8000")),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=hosts
        ),
    )


if __name__ == "__main__":
    main()
