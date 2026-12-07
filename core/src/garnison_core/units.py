"""Types scalaires des manifestes : durées, mémoire, CPU, montants, cron."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from pydantic import BeforeValidator, PlainSerializer
from pydantic_core import PydanticCustomError


def _fail(message: str, hint: str) -> PydanticCustomError:
    # Les messages ne doivent pas contenir d'accolades (gabarit pydantic).
    return PydanticCustomError("garnison", message, {"hint": hint})


# --- Durées : 30s, 15m, 1h30m, 2d -------------------------------------------------

_DURATION_RE = re.compile(r"^(?:\d+[smhd])+$")
_DURATION_PART = re.compile(r"(\d+)([smhd])")
_DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(value: Any) -> timedelta:
    if isinstance(value, timedelta):
        return value
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise _fail("Durée invalide.", "Exemples : `30s`, `15m`, `1h30m`, `2d`.")
    if isinstance(value, int):
        raise _fail("Durée sans unité.", f"Précise l'unité, par exemple `{value}s` ou `{value}m`.")
    text = value.strip()
    if not _DURATION_RE.match(text):
        raise _fail(
            f"Durée invalide : `{value}`.",
            "Unités acceptées : s, m, h, d. Exemples : `30s`, `15m`, `1h30m`.",
        )
    seconds = sum(int(n) * _DURATION_UNITS[u] for n, u in _DURATION_PART.findall(text))
    if seconds <= 0:
        raise _fail("La durée doit être supérieure à zéro.", "Exemple : `15m`.")
    return timedelta(seconds=seconds)


def _format_duration(td: timedelta) -> str:
    total = int(td.total_seconds())
    out = []
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60), ("s", 1)):
        if total >= size:
            out.append(f"{total // size}{unit}")
            total %= size
    return "".join(out) or "0s"


Duration = Annotated[timedelta, BeforeValidator(parse_duration), PlainSerializer(_format_duration)]


# --- Mémoire : 512Mi, 2Gi ---------------------------------------------------------

_MEMORY_RE = re.compile(r"^(\d+)(Ki|Mi|Gi)$")
_MEMORY_UNITS = {"Ki": 1024, "Mi": 1024**2, "Gi": 1024**3}


def parse_memory(value: Any) -> int:
    if isinstance(value, str):
        m = _MEMORY_RE.match(value.strip())
        if m and int(m.group(1)) > 0:
            return int(m.group(1)) * _MEMORY_UNITS[m.group(2)]
        if re.match(r"^\d+\s*(M|G|MB|GB|m|g)$", value.strip()):
            raise _fail(
                f"Unité de mémoire ambiguë : `{value}`.",
                "Utilise les unités binaires Ki, Mi ou Gi, par exemple `512Mi` ou `2Gi`.",
            )
    raise _fail(f"Mémoire invalide : `{value}`.", "Exemples : `256Mi`, `512Mi`, `2Gi`.")


def _format_memory(n: int) -> str:
    for unit in ("Gi", "Mi", "Ki"):
        size = _MEMORY_UNITS[unit]
        if n % size == 0:
            return f"{n // size}{unit}"
    return str(n)


Memory = Annotated[int, BeforeValidator(parse_memory), PlainSerializer(_format_memory)]


# --- CPU : 0.5, "0.5", "500m" -----------------------------------------------------


def parse_cpu(value: Any) -> float:
    cores: float | None = None
    if isinstance(value, bool):
        cores = None
    elif isinstance(value, (int, float)):
        cores = float(value)
    elif isinstance(value, str):
        text = value.strip()
        try:
            cores = int(text[:-1]) / 1000 if text.endswith("m") else float(text)
        except ValueError:
            cores = None
    if cores is None or cores <= 0:
        raise _fail(
            f"CPU invalide : `{value}`.",
            'Nombre de cœurs, par exemple `"0.5"`, `"2"` ou `"500m"` (millicœurs).',
        )
    return cores


Cpu = Annotated[float, BeforeValidator(parse_cpu), PlainSerializer(lambda c: f"{c:g}")]


# --- Montants : "5 EUR", "0.10 USD" -----------------------------------------------

CURRENCIES = ("EUR", "USD")
_MONEY_RE = re.compile(r"^(\d+(?:[.,]\d{1,4})?)\s*([A-Za-z€$]+)$")


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    def __str__(self) -> str:
        return f"{self.amount} {self.currency}"


def parse_money(value: Any) -> Money:
    if isinstance(value, Money):
        return value
    example = "Exemples : `5 EUR`, `0.10 EUR`, `20 USD`."
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        raise _fail("Montant sans devise.", f"Ajoute la devise, par exemple `{value} EUR`.")
    if not isinstance(value, str):
        raise _fail("Montant invalide.", example)
    m = _MONEY_RE.match(value.strip())
    if not m:
        raise _fail(f"Montant invalide : `{value}`.", example)
    currency = {"€": "EUR", "$": "USD"}.get(m.group(2), m.group(2).upper())
    if currency not in CURRENCIES:
        raise _fail(
            f"Devise non prise en charge : `{m.group(2)}`.",
            f"Devises acceptées : {', '.join(CURRENCIES)}.",
        )
    try:
        amount = Decimal(m.group(1).replace(",", "."))
    except InvalidOperation as exc:  # pragma: no cover - garanti par la regex
        raise _fail(f"Montant invalide : `{value}`.", example) from exc
    if amount <= 0:
        raise _fail("Le montant doit être supérieur à zéro.", example)
    return Money(amount, currency)


MoneyAmount = Annotated[Money, BeforeValidator(parse_money), PlainSerializer(str)]


# --- Cron : 5 champs ---------------------------------------------------------------

_CRON_FIELDS = (
    ("minute", 0, 59),
    ("heure", 0, 23),
    ("jour du mois", 1, 31),
    ("mois", 1, 12),
    ("jour de la semaine", 0, 7),
)
_CRON_ATOM = re.compile(r"^(\*|\d+(?:-\d+)?)(?:/(\d+))?$")


def parse_cron(value: Any) -> str:
    hint = 'Format cron à 5 champs, par exemple `"0 7 * * *"` (tous les jours à 7 h).'
    if not isinstance(value, str):
        raise _fail("Planification cron invalide.", hint + " Pense aux guillemets.")
    parts = value.split()
    if len(parts) != 5:
        raise _fail(
            f"Planification cron invalide : `{value}` ({len(parts)} champ(s) au lieu de 5).",
            hint,
        )
    for part, (label, lo, hi) in zip(parts, _CRON_FIELDS, strict=True):
        for atom in part.split(","):
            m = _CRON_ATOM.match(atom)
            if not m:
                raise _fail(f"Champ cron « {label} » invalide : `{part}`.", hint)
            nums = [int(n) for n in re.findall(r"\d+", m.group(1))]
            if any(n < lo or n > hi for n in nums) or (m.group(2) and int(m.group(2)) == 0):
                raise _fail(
                    f"Champ cron « {label} » hors limites : `{part}`.",
                    f"Valeurs acceptées pour « {label} » : {lo} à {hi}.",
                )
    return " ".join(parts)


Cron = Annotated[str, BeforeValidator(parse_cron)]
