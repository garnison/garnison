"""Page de statut publique : montrer que les agents tournent, sans rien exposer de sensible.

- opt-in par agent (`spec.publicStatus.enabled`, désactivé par défaut) ;
- seuls paraissent le nom PUBLIC, la description publique, l'état et la disponibilité sur
  30 jours (part des runs réussis par jour) : ni nom interne, ni outils, ni coûts, ni logs,
  ni messages d'erreur ;
- page HTML autonome rendue côté serveur (pas de JavaScript, pas le bundle du dashboard),
  mise en cache GARNISON_STATUS_CACHE_S secondes (60 par défaut).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import html
import os
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import ResourceRow, RunRow

DAYS = 30
MONTHS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.",
          "nov.", "déc."]  # fmt: skip
STATES = {
    "ok": ("Opérationnel", "✓"),
    "degraded": ("Perturbé", "!"),
    "down": ("Incident", "✕"),
    "paused": ("En pause", "Ⅱ"),
    "starting": ("Démarrage", "…"),
}


def cache_seconds() -> float:
    return float(os.environ.get("GARNISON_STATUS_CACHE_S", "60"))


def title() -> str:
    return os.environ.get("GARNISON_STATUS_TITLE", "État des agents")


MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _fr(d: date, lang: str = "fr") -> str:
    return f"{d.day} {MONTHS[d.month - 1]}" if lang == "fr" else f"{d.day} {MONTHS_EN[d.month - 1]}"


def build(session: Session, now: datetime | None = None) -> dict[str, Any]:
    """Données publiques. Les noms internes servent au calcul et ne sortent jamais d'ici."""
    from .runs import _now, timezone

    tz = timezone()
    now = (now or _now()).astimezone(tz)
    today = now.date()
    first = today - timedelta(days=DAYS - 1)
    agents = [
        r
        for r in session.scalars(select(ResourceRow).where(ResourceRow.kind == "Agent"))
        if (r.manifest["spec"].get("publicStatus") or {}).get("enabled")
    ]
    internal = [a.name for a in agents]
    counts: dict[str, dict[date, dict[str, int]]] = defaultdict(
        lambda: defaultdict(lambda: {"succeeded": 0, "failed": 0})
    )
    last: dict[str, str] = {}
    if internal:
        day = func.date(func.timezone(str(tz), RunRow.finished_at))
        q = (
            select(RunRow.agent, day, RunRow.status, func.count())
            .where(
                RunRow.agent.in_(internal),
                RunRow.status.in_(("succeeded", "failed")),
                RunRow.finished_at >= datetime.combine(first, datetime.min.time(), tz),
            )
            .group_by(RunRow.agent, day, RunRow.status)
        )
        for agent, d, status, n in session.execute(q):
            counts[agent][d][status] += n
        for name in internal:
            last[name] = session.scalar(
                select(RunRow.status)
                .where(RunRow.agent == name, RunRow.status.in_(("succeeded", "failed")))
                .order_by(RunRow.finished_at.desc().nulls_last())
                .limit(1)
            )

    items = []
    for a in agents:
        pub = a.manifest["spec"]["publicStatus"]
        days, ok_total, done_total = [], 0, 0
        for i in range(DAYS):
            d = first + timedelta(days=i)
            c = counts[a.name][d]
            done = c["succeeded"] + c["failed"]
            ok_total += c["succeeded"]
            done_total += done
            state = (
                "none" if done == 0
                else "ok" if c["failed"] == 0
                else "degraded" if c["succeeded"] >= c["failed"]
                else "down"
            )  # fmt: skip
            days.append({"date": d.isoformat(), "runs": done, "succeeded": c["succeeded"],
                         "state": state})  # fmt: skip
        if a.phase == "paused":
            state = "paused"
        elif a.phase == "failed":
            state = "down"
        elif a.phase == "pending":
            state = "starting"
        elif last.get(a.name) == "failed":
            state = "degraded"
        else:
            state = "ok"
        items.append({
            "name": pub["name"], "description": pub.get("description"), "state": state,
            "stateLabel": STATES[state][0],
            "uptime30d": round(100 * ok_total / done_total, 2) if done_total else None,
            "days": days,
        })  # fmt: skip
    items.sort(key=lambda x: x["name"].lower())
    worst = [x for x in items if x["state"] != "ok"]
    return {
        "title": title(),
        "generatedAt": now.isoformat(timespec="seconds"),
        "timezone": str(tz),
        "summary": (
            "Aucun agent publié."
            if not items
            else "Tous les agents sont opérationnels."
            if not worst
            else f"{len(worst)} agent(s) sur {len(items)} à surveiller."
        ),  # fmt: skip
        "allOk": bool(items) and not worst,
        "agents": items,
    }


CSS = """
:root{--bg:#f6f5f2;--panel:#fff;--ink:#1d1b18;--muted:#5f5a52;--line:#e4e0d8;--none:#dcd8cf;
--ok:#2a7146;--warn:#8a5800;--bad:#b3261e;--info:#2d5f8a;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#161513;--panel:#1f1d1a;--ink:#ece8e1;--muted:#a09a90;
--line:#33302b;--none:#3a3631;--ok:#5cb87f;--warn:#d9a03b;--bad:#ef6b62;--info:#6fa3d1;color-scheme:dark}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:40px 20px 60px}
h1{font-size:26px;margin:0 0 4px}.muted{color:var(--muted)}.small{font-size:13px}
.banner{display:flex;gap:10px;align-items:center;border:1px solid var(--line);background:var(--panel);
border-radius:10px;padding:14px 16px;margin:20px 0 24px;font-weight:600}
.agent{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:12px}
.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:baseline}
.name{font-weight:600;font-size:16px}.state{font-weight:600;white-space:nowrap}
.s-ok{color:var(--ok)}.s-degraded{color:var(--warn)}.s-down{color:var(--bad)}
.s-paused{color:var(--muted)}.s-starting{color:var(--info)}
.ico{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;
border:2px solid currentColor;font-size:11px;line-height:1;margin-right:6px;vertical-align:-4px}
.bars{display:flex;gap:2px;margin:12px 0 4px;height:34px}
.bars span{flex:1;border-radius:3px;background:var(--none)}
.bars .ok{background:var(--ok)}.bars .degraded{background:var(--warn)}.bars .down{background:var(--bad)}
.axis{display:flex;justify-content:space-between}
.legend{display:flex;gap:16px;flex-wrap:wrap;margin-top:24px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
footer{margin-top:28px}
"""


def render(data: dict[str, Any], lang: str = "fr") -> str:
    from .i18n import tr, translate

    e = html.escape

    def L(fr: str, *args: Any) -> str:  # noqa: N802
        return tr(fr, *args, lang=lang)

    def D(d: date) -> str:  # noqa: N802
        return _fr(d, lang)

    parts = []
    for a in data["agents"]:
        label, icon = STATES[a["state"]]
        label = L(label)
        bars = []
        for d in a["days"]:
            day = D(date.fromisoformat(d["date"]))
            tip = (
                L("{0} : aucune exécution", day)
                if d["runs"] == 0
                else L("{0} : {1} réussie(s) sur {2}", day, d["succeeded"], d["runs"])
            )
            bars.append(
                f'<span class="{d["state"]}" title="{e(tip)}" aria-label="{e(tip)}"></span>'
            )
        uptime = (
            (f"{a['uptime30d']:.2f} %".replace(".", ",") if lang == "fr" else f"{a['uptime30d']:.2f}%")
            if a["uptime30d"] is not None
            else L("pas encore d'exécution")
        )  # fmt: skip
        first, last = (date.fromisoformat(a["days"][i]["date"]) for i in (0, -1))
        parts.append(f"""
<section class="agent">
  <div class="top"><div><div class="name">{e(a["name"])}</div>
  {f'<div class="small muted">{e(a["description"])}</div>' if a.get("description") else ""}</div>
  <div class="state s-{a["state"]}"><span class="ico" aria-hidden="true">{icon}</span>{e(label)}</div></div>
  <div class="bars" role="img" aria-label="{e(L("Disponibilité sur {0} jours : {1}", DAYS, uptime))}">{"".join(bars)}</div>
  <div class="axis small muted"><span>{D(first)}</span><span>{e(L("{0} sur {1} jours", uptime, DAYS))}</span><span>{D(last)}</span></div>
</section>""")
    when = datetime.fromisoformat(data["generatedAt"])
    ok = data["allOk"]
    return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{e(translate(data["title"], lang))}</title><style>{CSS}</style></head>
<body><main>
<h1>{e(translate(data["title"], lang))}</h1>
<div class="small muted">{e(L("Mis à jour le {0} à {1} ({2})", D(when.date()), f"{when:%H:%M}", data["timezone"]))}</div>
<div class="banner"><span class="state s-{"ok" if ok else "degraded"}"><span class="ico" aria-hidden="true">{"✓" if ok else "!"}</span></span>{e(translate(data["summary"], lang))}</div>
{"".join(parts)}
<div class="legend small muted">
<span><i style="background:var(--ok)"></i>{e(L("tout réussi"))}</span>
<span><i style="background:var(--warn)"></i>{e(L("quelques échecs"))}</span>
<span><i style="background:var(--bad)"></i>{e(L("majorité d'échecs"))}</span>
<span><i style="background:var(--none)"></i>{e(L("aucune exécution"))}</span></div>
<footer class="small muted">{e(L("Disponibilité : part des exécutions réussies, par jour, sur {0} jours.", DAYS))}
{e(L("Page générée par Garnison."))}</footer>
</main></body></html>"""


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]
    app.state.status_cache = {}

    def cached(session: Session) -> dict[str, Any]:
        from .i18n import current

        c = app.state.status_cache
        if not c or time.monotonic() - c["at"] > cache_seconds():
            c.clear()
            c.update(at=time.monotonic(), data=build(session))
        lang = current()
        if f"html_{lang}" not in c:  # une page par langue (Accept-Language du visiteur)
            c[f"html_{lang}"] = render(c["data"], lang)
        return {**c, "html": c[f"html_{lang}"]}

    def headers() -> dict[str, str]:
        return {"Cache-Control": f"public, max-age={int(cache_seconds())}"}

    @app.get("/v1/public/status")
    def public_status(session: DB) -> JSONResponse:
        """Statut public, SANS authentification : agents publiés, état, disponibilité 30 j."""
        return JSONResponse(cached(session)["data"], headers=headers())

    @app.get("/status", include_in_schema=False)
    @app.get("/statut", include_in_schema=False)
    def public_status_page(session: DB) -> HTMLResponse:
        return HTMLResponse(cached(session)["html"], headers=headers())

    @app.put("/v1/agents/{name}/public-status", dependencies=[admin])
    def set_public_status(
        name: str, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Publie (ou retire) un agent sur la page de statut : `enabled`, `name`, `description`."""
        from .schedule import patch_agent

        pub = {
            "enabled": bool(body.get("enabled")),
            "name": (body.get("name") or "").strip() or None,
            "description": (body.get("description") or "").strip() or None,
        }

        def mutate(m: dict[str, Any]) -> None:
            m["spec"]["publicStatus"] = pub

        note = "page de statut : " + ("publié" if pub["enabled"] else "retiré")
        action = patch_agent(session, name, mutate, note, "agent.public_status_set", pub)
        app.state.status_cache.clear()
        return {"agent": name, "publicStatus": pub, "action": action}
