"""Langue des messages du runtime (événements, réponses d'outils au modèle).

Copie autonome de garnison_core.i18n (le runtime ne dépend pas du plan de contrôle) : la
langue vient du job (`language`, réglage GARNISON_LANGUAGE du serveur), le catalogue de
locales_en.json. Le contenu produit par le modèle n'est jamais traduit.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

_SLOT = re.compile(r"\{(\d+)\}")
_LANG = {"value": "fr"}


def set_lang(lang: str | None) -> None:
    # absent (ancien plan de contrôle) : français, la langue d'origine des messages
    _LANG["value"] = "en" if (lang or "fr").startswith("en") else "fr"


def current() -> str:
    return _LANG["value"]


def tx(text: Any) -> Any:
    return translate(text)


def _unescape(s: str) -> str:
    return s.replace("{{", "{").replace("}}", "}")


@lru_cache(maxsize=1)
def catalog() -> dict[str, str]:
    return json.loads((Path(__file__).parent / "locales_en.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _index() -> tuple[dict[str, str], list[tuple[re.Pattern[str], str]], list[tuple[str, str]]]:
    plain: dict[str, str] = {}
    patterns: list[tuple[re.Pattern[str], str, int]] = []
    for fr, en in catalog().items():
        if not _SLOT.search(fr):
            plain[_unescape(fr)] = _unescape(en)
            continue
        pieces = _SLOT.split(fr)  # littéral, n°, littéral, n°…
        literal = "".join(pieces[0::2])
        if len(literal.strip(" :.—()`«»,")) < 6:
            continue  # modèle trop vague pour être reconnu sans ambiguïté
        rx = ""
        for i, p in enumerate(pieces):
            rx += re.escape(_unescape(p)) if i % 2 == 0 else f"(?P<g{p}>.+?)"
        patterns.append((re.compile(f"^{rx}$", re.S), en, len(literal)))
    patterns.sort(key=lambda x: -x[2])
    fragments = sorted(((k, v) for k, v in plain.items() if len(k) >= 12), key=lambda x: -len(x[0]))
    return plain, [(p, e) for p, e, _ in patterns], fragments


def tr(fr: str, *args: Any, lang: str | None = None) -> str:
    """Modèle connu → texte dans la langue courante, parties variables insérées."""
    tpl = catalog().get(fr, fr) if (lang or current()) == "en" else fr
    return tpl.format(*args) if args else _unescape(tpl)


def translate(text: Any, lang: str | None = None, fragments: bool = True) -> Any:
    """Texte déjà formé → sa version anglaise si un modèle le reconnaît ; inchangé sinon."""
    if not isinstance(text, str) or not text or (lang or current()) != "en":
        return text
    plain, patterns, frags = _index()
    if text in plain:
        return plain[text]
    core = text.strip()
    for variant, suffix in ((core, ""), (" " + core, ""), (core.rstrip("."), ".")):
        if variant in plain and variant:
            return plain[variant].strip() + (
                suffix if not plain[variant].rstrip().endswith(".") else ""
            )
    for rx, en in patterns:
        m = rx.match(text)
        if m:
            vals = {int(k[1:]): translate(v, "en", False) for k, v in m.groupdict().items()}
            return _SLOT.sub(
                lambda s, vals=vals: str(vals.get(int(s.group(1)), "")), _unescape_slots(en)
            )
    # message composé de plusieurs phrases connues (« … introuvable. Par exemple `x`. »)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Þ`(])", text)
    if len(parts) > 1:
        joined = " ".join(translate(p, "en", fragments) for p in parts)
        if joined != text:
            return joined
    if fragments:
        for fr, en in frags:
            if fr in text:
                text = text.replace(fr, en)
    return text


def _unescape_slots(en: str) -> str:
    # garde {0} intacts, transforme {{ et }} en accolades simples
    return re.sub(r"\{\{|\}\}", lambda m: m.group(0)[0], en)
