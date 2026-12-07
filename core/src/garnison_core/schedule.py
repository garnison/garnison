"""Planification depuis l'interface : traduction lisible, prochaines exécutions, historique.

Le planificateur lui-même vit dans runs.schedule_due_runs (appelé par le réconciliateur) ;
ce module ne fait que lire et modifier `spec.trigger.schedule`, en passant par l'apply
habituel (révision, audit), comme si le manifeste avait été modifié à la main.

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import copy
from collections.abc import Callable, Iterator
from datetime import datetime
from typing import Annotated, Any

from croniter import croniter
from fastapi import Body, Depends, FastAPI, HTTPException
from pydantic_core import PydanticCustomError
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import ResourceRow, RunRow
from .units import parse_cron

DAYS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
          "septembre", "octobre", "novembre", "décembre"]  # fmt: skip
HISTORY = 20


# --- Traduction en français ----------------------------------------------------------


def _values(field: str, lo: int, hi: int) -> list[int] | None:
    """Valeurs d'un champ cron ; None pour `*`."""
    if field == "*":
        return None
    out: set[int] = set()
    for atom in field.split(","):
        base, _, step = atom.partition("/")
        if base == "*":
            a, b = lo, hi
        elif "-" in base:
            a, b = (int(x) for x in base.split("-"))
        else:
            a = int(base)
            b = hi if step else a
        out.update(range(a, b + 1, int(step) if step else 1))
    return sorted(out)


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " et " + items[-1]


def _at(h: int, m: int) -> str:
    return f"{h} h" if m == 0 else f"{h} h {m:02d}"


def _days_of_week(field: str) -> str | None:
    vals = _values(field, 0, 7)
    if vals is None:
        return None
    days = sorted({v % 7 for v in vals})
    if days == [1, 2, 3, 4, 5]:
        return "du lundi au vendredi"
    if days == [0, 6]:
        return "le week-end"
    if len(days) == 1:
        return f"le {DAYS[days[0]]}"
    order = sorted(days, key=lambda d: (d + 6) % 7)  # lundi d'abord
    return "les " + _join([DAYS[d] for d in order])


def _days_of_month(field: str) -> str | None:
    vals = _values(field, 1, 31)
    if vals is None:
        return None
    names = ["1er" if d == 1 else str(d) for d in vals]
    return f"le {_join(names)} du mois"


def describe(expr: str) -> str:
    """« tous les jours à 8 h », « toutes les 15 minutes », « le lundi à 9 h 30 »…

    Couvre les formes usuelles ; pour le reste, une description champ par champ."""
    minute, hour, dom, month, dow = expr.split()
    when_days = []
    d_month, d_week = _days_of_month(dom), _days_of_week(dow)
    if d_month and d_week:  # cron : l'un OU l'autre
        when_days.append(f"{d_month} ou {d_week}")
    elif d_month or d_week:
        when_days.append(d_month or d_week)
    months = _values(month, 1, 12)
    if months is not None:
        when_days.append("en " + _join([MONTHS[m - 1] for m in months]))
    days = " ".join(when_days)

    mins, hours = _values(minute, 0, 59), _values(hour, 0, 23)
    every_min = minute.startswith("*/") and "," not in minute
    every_hour = hour.startswith("*/") and "," not in hour
    if mins is None and hours is None:
        time = "chaque minute"
    elif every_min and hours is None:
        n = int(minute[2:])
        time = "chaque minute" if n == 1 else f"toutes les {n} minutes"
    elif mins is not None and hours is None:
        time = (
            "toutes les heures pile"
            if mins == [0]
            else f"toutes les heures, à la minute {_join([str(m) for m in mins])}"
        )
    elif mins is not None and every_hour:
        n = int(hour[2:])
        time = f"toutes les {n} heures" + ("" if mins == [0] else f", à la minute {mins[0]}")
    elif mins is not None and hours is not None and len(hours) * len(mins) <= 6:
        time = "à " + _join([_at(h, m) for h in hours for m in mins])
    elif mins is not None and hours is not None and len(mins) == 1:
        time = f"toutes les heures de {_at(hours[0], mins[0])} à {_at(hours[-1], mins[0])}"
    else:
        time = f"minutes « {minute} », heures « {hour} »"

    if not days:
        return ("tous les jours " + time) if time.startswith("à ") else time
    return f"{days} {time}" if time.startswith("à ") else f"{time}, {days}"


DAYS_EN = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August",
             "September", "October", "November", "December"]  # fmt: skip


def _join_en(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def describe_en(expr: str) -> str:
    """« every day at 8:00 », « every 15 minutes », « on Monday at 9:30 »…"""
    minute, hour, dom, month, dow = expr.split()
    when_days = []
    vals_dom, vals_dow = _values(dom, 1, 31), _values(dow, 0, 7)
    d_month = (
        f"on the {_join_en([_ordinal(d) for d in vals_dom])} of the month" if vals_dom else None
    )
    d_week = None
    if vals_dow is not None:
        days = sorted({v % 7 for v in vals_dow})
        if days == [1, 2, 3, 4, 5]:
            d_week = "Monday to Friday"
        elif days == [0, 6]:
            d_week = "at weekends"
        else:
            d_week = "on " + _join_en([DAYS_EN[d] for d in sorted(days, key=lambda d: (d + 6) % 7)])
    if d_month and d_week:
        when_days.append(f"{d_month} or {d_week}")
    elif d_month or d_week:
        when_days.append(d_month or d_week)
    months = _values(month, 1, 12)
    if months is not None:
        when_days.append("in " + _join_en([MONTHS_EN[m - 1] for m in months]))
    days_txt = " ".join(when_days)
    at = lambda h, m: f"{h}:{m:02d}"  # noqa: E731
    mins, hours = _values(minute, 0, 59), _values(hour, 0, 23)
    every_min = minute.startswith("*/") and "," not in minute
    every_hour = hour.startswith("*/") and "," not in hour
    if mins is None and hours is None:
        time = "every minute"
    elif every_min and hours is None:
        n = int(minute[2:])
        time = "every minute" if n == 1 else f"every {n} minutes"
    elif mins is not None and hours is None:
        time = (
            "every hour on the hour"
            if mins == [0]
            else f"every hour, at minute {_join_en([str(m) for m in mins])}"
        )
    elif mins is not None and every_hour:
        n = int(hour[2:])
        time = f"every {n} hours" + ("" if mins == [0] else f", at minute {mins[0]}")
    elif mins is not None and hours is not None and len(hours) * len(mins) <= 6:
        time = "at " + _join_en([at(h, m) for h in hours for m in mins])
    elif mins is not None and hours is not None and len(mins) == 1:
        time = f"every hour from {at(hours[0], mins[0])} to {at(hours[-1], mins[0])}"
    else:
        time = f'minutes "{minute}", hours "{hour}"'
    if not days_txt:
        return ("every day " + time) if time.startswith("at ") else time
    return f"{days_txt} {time}" if time.startswith("at ") else f"{time}, {days_txt}"


def describe_for(expr: str) -> str:
    from .i18n import current

    return describe_en(expr) if current() == "en" else describe(expr)


def upcoming(expr: str, n: int = 5, now: datetime | None = None) -> list[datetime]:
    from .runs import _now, timezone

    it = croniter(expr, (now or _now()).astimezone(timezone()))
    return [it.get_next(datetime) for _ in range(n)]


def check(raw: Any) -> str:
    try:
        return parse_cron(raw)
    except PydanticCustomError as exc:
        raise HTTPException(
            400,
            detail={
                "error": "bad_schedule",
                "message": exc.message(),
                "hint": (exc.context or {}).get("hint"),
            },
        ) from exc


# --- Modifier un manifeste d'agent par l'API -----------------------------------------


def patch_agent(
    session: Session,
    name: str,
    mutate: Callable[[dict[str, Any]], None],
    note: str,
    kind: str,
    details: dict[str, Any],
) -> str:
    """Applique une modification du manifeste comme un apply (révision + audit).

    Renvoie l'action ('configured' ou 'unchanged')."""
    from . import store
    from .api import _issue
    from .audit import record
    from .validation import validate_objects

    row = store.get_row(session, "Agent", name)
    if row is None:
        raise HTTPException(
            404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
        )
    manifest = copy.deepcopy(row.manifest)
    mutate(manifest)
    report = validate_objects([manifest], source=note)
    if not report.ok:
        first = report.errors[0]
        raise HTTPException(
            400,
            detail={
                "error": "invalid",
                "message": first.message,
                "hint": first.hint,
                "issues": [_issue(i) for i in report.errors],
            },
        )
    (result,) = store.apply(session, report.resources, note=note)
    if result.action != "unchanged":
        record(
            session, kind, actor="admin", agent=name, target=f"Agent/{name}",
            details={**details, "generation": result.generation},
        )  # fmt: skip
    session.commit()
    return result.action


# --- Vue ------------------------------------------------------------------------------


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def view(session: Session, row: ResourceRow) -> dict[str, Any]:
    from .runs import timezone

    expr = (row.manifest["spec"].get("trigger") or {}).get("schedule")
    runs = session.scalars(
        select(RunRow)
        .where(RunRow.agent == row.name, RunRow.trigger == "schedule")
        .order_by(RunRow.scheduled_for.desc())
        .limit(HISTORY)
    )
    history = []
    for r in runs:
        delay = (
            round((r.started_at - r.scheduled_for).total_seconds(), 1)
            if r.started_at and r.scheduled_for
            else None
        )
        duration = (
            round((r.finished_at - r.started_at).total_seconds(), 1)
            if r.finished_at and r.started_at
            else None
        )
        history.append({
            "runId": r.id, "scheduledFor": _iso(r.scheduled_for), "status": r.status,
            "startedAt": _iso(r.started_at), "finishedAt": _iso(r.finished_at),
            "delaySeconds": delay, "durationSeconds": duration, "error": r.error,
            "costEur": float(r.cost_eur or 0),
        })  # fmt: skip
    return {
        "agent": row.name,
        "schedule": expr,
        "description": describe_for(expr) if expr else None,
        "timezone": str(timezone()),
        "paused": row.phase == "paused",
        "next": [d.isoformat() for d in upcoming(expr)] if expr else [],
        "history": history,
    }


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    @app.get("/v1/schedule/preview", dependencies=[admin])
    def preview(expr: str) -> dict[str, Any]:
        """Traduit une expression cron et donne ses 5 prochaines échéances (sans rien modifier)."""
        from .runs import timezone

        expr = check(expr)
        return {
            "schedule": expr,
            "description": describe_for(expr),
            "timezone": str(timezone()),
            "next": [d.isoformat() for d in upcoming(expr)],
        }

    @app.get("/v1/agents/{name}/schedule", dependencies=[admin])
    def get_schedule(name: str, session: DB) -> dict[str, Any]:
        """Planification d'un agent : expression, traduction, prochaines échéances, historique."""
        from . import store

        row = store.get_row(session, "Agent", name)
        if row is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Agent `{name}` introuvable."}
            )
        return view(session, row)

    @app.put("/v1/agents/{name}/schedule", dependencies=[admin])
    def set_schedule(
        name: str, session: DB, body: Annotated[dict[str, Any], Body()]
    ) -> dict[str, Any]:
        """Planifie un agent (`schedule` : expression cron) ou retire la planification (null)."""
        from . import store

        raw = body.get("schedule")
        expr = check(raw) if raw not in (None, "") else None

        def mutate(m: dict[str, Any]) -> None:
            trigger = m["spec"].setdefault("trigger", {})
            trigger["schedule"] = expr

        note = f"planification : {expr}" if expr else "planification retirée"
        action = patch_agent(session, name, mutate, note, "agent.schedule_set",
                             {"schedule": expr})  # fmt: skip
        out = view(session, store.get_row(session, "Agent", name))
        return {**out, "action": action}
