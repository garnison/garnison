"""Langue de la CLI : GARNISON_LANG, puis LC_ALL / LANG (français → fr, sinon anglais).

Les messages sont écrits en français dans le code ; en anglais, ils sont traduits à
l'affichage (garnison_core.i18n), l'aide (--help) est traduite au chargement, et le serveur
répond dans la même langue (en-tête Accept-Language).
"""

from __future__ import annotations

import inspect
import re
from typing import Any

import typer
from garnison_core import i18n

LANG = i18n.from_env()
i18n.LANG.set(LANG)

HEADER = re.compile(r"\b[A-ZÀ-ÖØ-Þ][A-ZÀ-ÖØ-Þ/]{1,}(?: [A-ZÀ-ÖØ-Þ]{2,})?\b")
_PREFIX = re.compile(r"^(\s*(?:[→✓✗•★-]\s+|---\s+)?)(.*)$", re.S)


def tx(text: Any) -> Any:
    """Traduit un texte affiché, ligne par ligne (indentation et puces conservées)."""
    if LANG != "en" or not isinstance(text, str) or not text:
        return text
    out = []
    for line in text.split("\n"):
        pre, rest = _PREFIX.match(line).groups()
        new = i18n.translate(rest, "en")
        if new == rest and rest.isupper() or re.fullmatch(r"[A-ZÀ-Þ0-9/ #]+", rest.strip() or "x"):
            new = HEADER.sub(lambda m: i18n.catalog().get(m.group(0), m.group(0)), rest)
        elif new == rest and HEADER.search(rest) and rest.split()[0].isupper():
            # ligne d'en-tête de tableau (mots en capitales alignés)
            new = HEADER.sub(lambda m: i18n.catalog().get(m.group(0), m.group(0)), rest)
        out.append(pre + new)
    return "\n".join(out)


def patch_echo() -> None:
    if LANG != "en":
        return
    echo, secho = typer.echo, typer.secho

    def _echo(message: Any = None, *a: Any, **k: Any) -> None:
        echo(tx(message), *a, **k)

    def _secho(message: Any = None, *a: Any, **k: Any) -> None:
        secho(tx(message), *a, **k)

    typer.echo, typer.secho = _echo, _secho


def localize(app: typer.Typer) -> None:
    """Traduit l'aide : groupes, commandes (docstrings) et options."""
    if LANG != "en":
        return

    def one(t: typer.Typer) -> None:
        if t.info.help:
            t.info.help = i18n.translate(t.info.help, "en")
        cbs = list(t.registered_commands)
        if t.registered_callback is not None:
            cbs.append(t.registered_callback)
        for cmd in cbs:
            cb = cmd.callback
            if cmd.help:
                cmd.help = i18n.translate(cmd.help, "en")
            if cb is not None and cb.__doc__:
                cb.__doc__ = i18n.translate(inspect.cleandoc(cb.__doc__), "en")
            if cb is not None:
                for p in inspect.signature(cb).parameters.values():
                    for meta in getattr(p.annotation, "__metadata__", ()):
                        if getattr(meta, "help", None):
                            meta.help = i18n.translate(meta.help, "en")
        for g in t.registered_groups:
            if g.help:
                g.help = i18n.translate(g.help, "en")
            if g.typer_instance is not None:
                one(g.typer_instance)

    one(app)
