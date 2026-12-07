"""Étape 37 : chaque thème du tableau de bord respecte le contraste WCAG AA (4,5:1 pour le texte).

Lit web/src/styles.css : jetons de :root (clair), puis surcharges [data-theme=dark|garnison].
"""

import re
from pathlib import Path

import pytest

CSS = (Path(__file__).parents[2] / "web" / "src" / "styles.css").read_text()


def _block(selector: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in re.finditer(re.escape(selector) + r"\s*\{([^}]*)\}", CSS):
        out.update(dict(re.findall(r"--([a-z0-9-]+)\s*:\s*([^;]+);", m.group(1))))
    return out


def tokens(theme: str) -> dict[str, str]:
    t = _block(":root")
    if theme != "light":
        t.update(_block(f':root[data-theme="{theme}"]'))
    return t


def _hex(v: str) -> tuple[float, float, float]:
    v = v.lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    return tuple(int(v[i : i + 2], 16) / 255 for i in (0, 2, 4))


def color(t: dict[str, str], value: str) -> tuple[float, float, float]:
    value = value.strip()
    m = re.fullmatch(r"var\(--([a-z0-9-]+)\)", value)
    if m:
        return color(t, t[m.group(1)])
    m = re.fullmatch(r"mix\((\S+) (\d+) (\S+)\)", value)  # notation du test : mix(a pct b)
    if m:
        a, b, p = color(t, m.group(1)), color(t, m.group(3)), int(m.group(2)) / 100
        return tuple(x * p + y * (1 - p) for x, y in zip(a, b, strict=True))
    if value.startswith("#"):
        return _hex(value)
    return color(t, f"var(--{value})")


def lum(c: tuple[float, float, float]) -> float:
    def ch(x: float) -> float:
        return x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4

    r, g, b = (ch(x) for x in c)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def ratio(a, b) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# (texte, fond) : tout texte de l'interface posé sur l'un de ces fonds.
PAIRS = [
    *[("ink", bg) for bg in ("bg", "panel", "chip", "code")],
    *[("muted", bg) for bg in ("bg", "panel", "chip", "code")],
    *[(c, bg) for c in ("ok", "warn", "bad", "info") for bg in ("bg", "panel")],
    ("accent", "panel"),
    ("accent", "bg"),
    ("accent-ink", "accent"),
    ("bad-ink", "bad"),
    ("nav-ink", "nav"),
    ("nav-active-ink", "nav-active"),
    # puces colorées (.chip.ok…) et lignes de diff (fond teinté)
    ("ok", "mix(ok 15 panel)"),
    ("warn", "mix(warn 18 panel)"),
    ("bad", "mix(bad 14 panel)"),
    ("ink", "mix(bad 13 panel)"),
    ("ink", "mix(ok 13 panel)"),
    ("accent", "mix(accent 8 panel)"),
]


@pytest.mark.parametrize("theme", ["light", "dark", "garnison"])
def test_theme_contrast_aa(theme):
    t = tokens(theme)
    low = []
    for fg, bg in PAIRS:
        r = ratio(color(t, fg), color(t, bg))
        if r < 4.5:
            low.append(f"{fg} sur {bg} : {r:.2f}")
    assert not low, f"thème {theme} : " + " ; ".join(low)


def test_every_theme_defines_the_same_tokens():
    base = set(_block(":root"))
    for theme in ("dark", "garnison"):
        assert set(_block(f':root[data-theme="{theme}"]')) <= base | {"or"}, theme
    assert "prefers-color-scheme: dark" not in CSS  # le thème « système » passe par theme.ts
