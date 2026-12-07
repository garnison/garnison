"""Client HTTP de l'API Garnison."""

from __future__ import annotations

from typing import Any

import httpx

from .config import Context


class ApiError(RuntimeError):
    def __init__(self, status: int, payload: dict[str, Any]):
        super().__init__(payload.get("message") or f"Erreur HTTP {status}")
        self.status = status
        self.payload = payload

    @property
    def hint(self) -> str | None:
        return self.payload.get("hint")

    @property
    def issues(self) -> list[dict[str, Any]]:
        return self.payload.get("issues") or []


class Unreachable(RuntimeError):
    pass


class GarnisonClient:
    def __init__(self, ctx: Context, http: httpx.Client | None = None, timeout: float = 15.0):
        self.ctx = ctx
        self.http = http or httpx.Client(base_url=ctx.url, timeout=timeout)
        self.http.headers["Authorization"] = f"Bearer {ctx.token}"
        from garnison_core.i18n import from_env

        self.http.headers["Accept-Language"] = from_env()

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            r = self.http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise Unreachable(f"API injoignable ({self.ctx.url}) : {exc}") from exc
        try:
            payload = r.json()
        except ValueError:
            payload = {"message": r.text[:200] or f"Erreur HTTP {r.status_code}"}
        if r.status_code >= 400:
            raise ApiError(r.status_code, payload if isinstance(payload, dict) else {})
        return payload

    def apply(self, manifests: list[dict[str, Any]], dry_run: bool = False) -> dict[str, Any]:
        params = {"dryRun": "true"} if dry_run else None
        return self._request("POST", "/v1/apply", json={"items": manifests}, params=params)

    def list(self, plural: str, selector: str | None = None) -> list[dict[str, Any]]:
        params = {"selector": selector} if selector else None
        return self._request("GET", f"/v1/{plural}", params=params)["items"]

    def get(self, plural: str, name: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/{plural}/{name}")

    def delete(self, plural: str, name: str) -> dict[str, Any]:
        return self._request("DELETE", f"/v1/{plural}/{name}")

    def start_run(self, agent: str, input: str | None = None) -> dict[str, Any]:
        return self._request("POST", f"/v1/agents/{agent}/runs", json={"input": input})

    def list_runs(self, agent: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if agent:
            params["agent"] = agent
        return self._request("GET", "/v1/runs", params=params)["items"]

    def get_run(self, run_id: int) -> dict[str, Any]:
        return self._request("GET", f"/v1/runs/{run_id}")

    def run_events(self, run_id: int, after: int = 0) -> dict[str, Any]:
        return self._request("GET", f"/v1/runs/{run_id}/events", params={"after": after})

    def cancel_run(self, run_id: int) -> dict[str, Any]:
        return self._request("POST", f"/v1/runs/{run_id}/cancel")

    def start_bench(self, agent: str, models: list[Any], task: dict[str, Any]) -> dict[str, Any]:
        return self._request(
            "POST", f"/v1/agents/{agent}/bench", json={"models": models, "task": task}
        )

    def get_bench(self, bench_id: int) -> dict[str, Any]:
        return self._request("GET", f"/v1/benches/{bench_id}")

    def templates(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/templates")["items"]

    def install_template(
        self, name: str, params: dict[str, str], dry_run: bool = False, force: bool = False
    ) -> dict[str, Any]:
        body = {"params": params, "dryRun": dry_run, "force": force}
        return self._request("POST", f"/v1/templates/{name}/install", json=body)

    def set_model(self, agent: str, model: Any) -> dict[str, Any]:
        return self._request("PUT", f"/v1/agents/{agent}/model", json={"model": model})

    def pause(self, agent: str) -> dict[str, Any]:
        return self._request("POST", f"/v1/agents/{agent}/pause")

    def resume(
        self, agent: str, from_: int | None = None, run: int | None = None
    ) -> dict[str, Any]:
        params = {k: v for k, v in {"from": from_, "run": run}.items() if v is not None}
        return self._request("POST", f"/v1/agents/{agent}/resume", params=params or None)

    def approvals(self, status: str = "pending", agent: str | None = None) -> list[dict[str, Any]]:
        params = {"status": status, **({"agent": agent} if agent else {})}
        return self._request("GET", "/v1/approvals", params=params)["items"]

    def decide(self, approval_id: int, verb: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", f"/v1/approvals/{approval_id}/{verb}", json=body)

    def create_api_client(self, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/v1/api-clients", json=body)

    def api_clients(self) -> list[dict[str, Any]]:
        return self._request("GET", "/v1/api-clients")["items"]

    def revoke_api_client(self, name: str) -> dict[str, Any]:
        return self._request("DELETE", f"/v1/api-clients/{name}")

    def invoke(self, agent: str, body: dict[str, Any]) -> dict[str, Any]:
        timeout = float(body.get("timeout", 120)) + 15
        return self._request("POST", f"/v1/agents/{agent}/invoke", json=body, timeout=timeout)

    def checkpoints(self, run_id: int) -> list[dict[str, Any]]:
        return self._request("GET", f"/v1/runs/{run_id}/checkpoints")["items"]

    def pause_all(self, reason: str | None = None) -> dict[str, Any]:
        params = {"reason": reason} if reason else None
        return self._request("POST", "/v1/agents/pause-all", params=params)

    def resume_all(self) -> dict[str, Any]:
        return self._request("POST", "/v1/agents/resume-all")

    def put_secret(self, name: str, value: str, mode: str, description: str | None = None):
        body = {"value": value, "mode": mode, "description": description}
        return self._request("POST", f"/v1/secrets/{name}/value", json=body)

    def audit(self, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean.get("format") == "csv":
            try:
                r = self.http.get("/v1/audit", params=clean)
            except httpx.HTTPError as exc:
                raise Unreachable(f"API injoignable ({self.ctx.url}) : {exc}") from exc
            if r.status_code >= 400:
                raise ApiError(r.status_code, r.json())
            return r.text
        return self._request("GET", "/v1/audit", params=clean)["items"]

    def audit_verify(self) -> dict[str, Any]:
        return self._request("GET", "/v1/audit/verify")

    def tool_calls(
        self,
        agent: str | None = None,
        run: int | None = None,
        denied: bool = False,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limit": limit}
        if agent:
            params["agent"] = agent
        if run is not None:
            params["run"] = run
        if denied:
            params["denied"] = "true"
        return self._request("GET", "/v1/tool-calls", params=params)["items"]

    def tool_catalog(self, name: str) -> dict[str, Any]:
        return self._request("GET", f"/v1/tools/{name}/catalog")

    def health(self) -> dict[str, Any]:
        return self._request("GET", "/healthz")
