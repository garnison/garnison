"""Estimation du coût des appels aux modèles, en euros.

Les prix sont en dollars par million de tokens (tarifs publics Anthropic de novembre 2026).
C'est une estimation : la facture du fournisseur fait foi (change, remises, cache).

Surcharges possibles :
- GARNISON_PRICES : JSON {"modèle": [entrée, sortie]} en $/MTok ;
- GARNISON_USD_EUR : taux de conversion (0,92 par défaut).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

# modèle : (entrée $/MTok, sortie $/MTok)
ANTHROPIC_PRICES: dict[str, tuple[str, str]] = {
    "claude-fable-5-2": ("8", "40"),
    "claude-mythos-5-2": ("8", "40"),
    "claude-fable-5-1": ("10", "50"),
    "claude-mythos-5-1": ("10", "50"),
    "claude-fable-5": ("10", "50"),
    "claude-opus-5-5": ("4", "20"),
    "claude-opus-5": ("5", "25"),
    "claude-opus-4-8": ("5", "25"),
    "claude-opus-4-7": ("5", "25"),
    "claude-opus-4-6": ("5", "25"),
    "claude-sonnet-5-5": ("2", "10"),
    "claude-sonnet-5": ("2", "10"),
    "claude-sonnet-4-6": ("3", "15"),
    "claude-haiku-5-5": ("0.10", "0.50"),
    "claude-haiku-4-5": ("1", "5"),
}
# Claude Haiku 5.5 : tarif majoré au-delà de 100 000 tokens d'entrée.
LONG_CONTEXT = {"claude-haiku-5-5": (100_000, ("0.50", "2.50"))}
# Modèle inconnu : on compte au prix fort plutôt que de sous-estimer.
UNKNOWN_PRICE = ("10", "50")
FREE_PROVIDERS = ("ollama", "vllm")
CACHE_WRITE_FACTOR = Decimal("1.25")
CACHE_READ_FACTOR = Decimal("0.10")
MTOK = Decimal(1_000_000)


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_write_tokens: int = 0
    cache_read_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_write_tokens + self.cache_read_tokens


def usd_to_eur() -> Decimal:
    return Decimal(os.environ.get("GARNISON_USD_EUR", "0.92"))


def _overrides() -> dict[str, tuple[str, str]]:
    raw = os.environ.get("GARNISON_PRICES")
    if not raw:
        return {}
    data = json.loads(raw)
    return {k: (str(v[0]), str(v[1])) for k, v in data.items()}


def price_for(provider: str, model: str, prompt_tokens: int = 0) -> tuple[Decimal, Decimal, bool]:
    """(entrée, sortie) en $/MTok, et True si le prix est connu."""
    if provider in FREE_PROVIDERS:
        return Decimal(0), Decimal(0), True
    table = {**ANTHROPIC_PRICES, **_overrides()}
    if model in LONG_CONTEXT and model not in _overrides():
        threshold, long_price = LONG_CONTEXT[model]
        if prompt_tokens > threshold:
            return Decimal(long_price[0]), Decimal(long_price[1]), True
    if model in table:
        inp, out = table[model]
        return Decimal(inp), Decimal(out), True
    return Decimal(UNKNOWN_PRICE[0]), Decimal(UNKNOWN_PRICE[1]), False


def cost_eur(provider: str, model: str, usage: Usage) -> tuple[Decimal, bool]:
    inp, out, known = price_for(provider, model, usage.prompt_tokens)
    usd = (
        Decimal(usage.input_tokens) * inp
        + Decimal(usage.cache_write_tokens) * inp * CACHE_WRITE_FACTOR
        + Decimal(usage.cache_read_tokens) * inp * CACHE_READ_FACTOR
        + Decimal(usage.output_tokens) * out
    ) / MTOK
    eur = (usd * usd_to_eur()).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    return eur, known


def money_to_eur(amount: Decimal, currency: str) -> Decimal:
    if currency == "EUR":
        return amount
    if currency == "USD":
        return amount * usd_to_eur()
    raise ValueError(f"devise non prise en charge : {currency}")


def format_eur(value: Decimal | float) -> str:
    v = Decimal(str(value))
    if v == 0:
        return "0 €"
    if v < Decimal("0.0001"):
        return f"{v:.6f} €".replace(".", ",")
    if v < Decimal("0.01"):
        return f"{v:.4f} €".replace(".", ",")
    return f"{v:.2f} €".replace(".", ",")
