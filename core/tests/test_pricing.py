from decimal import Decimal

from garnison_core.pricing import Usage, cost_eur, format_eur, money_to_eur, price_for


def test_haiku_price_and_eur_conversion(monkeypatch):
    monkeypatch.setenv("GARNISON_USD_EUR", "0.92")
    # 50 000 tokens en entrée (0,005 $) + 1 M en sortie (0,50 $) = 0,505 $ = 0,4646 €
    cost, known = cost_eur("anthropic", "claude-haiku-5-5", Usage(50_000, 1_000_000))
    assert known and cost == Decimal("0.464600")


def test_long_context_tier_for_haiku():
    assert price_for("anthropic", "claude-haiku-5-5", 50_000)[:2] == (
        Decimal("0.10"),
        Decimal("0.50"),
    )
    assert price_for("anthropic", "claude-haiku-5-5", 150_000)[:2] == (
        Decimal("0.50"),
        Decimal("2.50"),
    )


def test_cache_tokens(monkeypatch):
    monkeypatch.setenv("GARNISON_USD_EUR", "1")
    cost, _ = cost_eur(
        "anthropic",
        "claude-opus-5-5",
        Usage(cache_write_tokens=1_000_000, cache_read_tokens=1_000_000),
    )
    # écriture 4 $ × 1,25 + lecture 4 $ × 0,10
    assert cost == Decimal("5.400000")


def test_free_and_unknown_models(monkeypatch):
    assert cost_eur("ollama", "qwen3.5:4b", Usage(10_000, 10_000)) == (Decimal("0.000000"), True)
    cost, known = cost_eur("openai", "inconnu", Usage(1_000_000, 0))
    assert not known and cost > 0  # tarif prudent
    monkeypatch.setenv("GARNISON_PRICES", '{"inconnu": [1, 2]}')
    assert price_for("openai", "inconnu") == (Decimal("1"), Decimal("2"), True)


def test_money_and_format(monkeypatch):
    monkeypatch.setenv("GARNISON_USD_EUR", "0.9")
    assert money_to_eur(Decimal("10"), "USD") == Decimal("9.0")
    assert format_eur(Decimal("0.0026")) == "0,0026 €"
    assert format_eur(Decimal("1.5")) == "1,50 €"
    assert format_eur(0) == "0 €"


def test_tiny_amounts_are_not_shown_as_zero():
    assert format_eur(Decimal("0.000035")) == "0,000035 €"
    assert format_eur(Decimal("0.0021")) == "0,0021 €"
