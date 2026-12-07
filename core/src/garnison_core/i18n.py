"""Langue des messages : anglais ou français.

Le code écrit ses messages en français ; locales/en.json donne, pour chaque modèle de message
(les parties variables notées {0}, {1}…), sa version anglaise. Deux usages :

- tr("Agent `{0}` introuvable.", name) : traduction explicite d'un modèle connu ;
- translate(texte) : traduction d'un texte déjà formé (réponse d'erreur, raison d'un état),
  retrouvé par motif parmi les modèles, puis par fragments connus.

La langue d'une requête vient de son en-tête Accept-Language, à défaut de GARNISON_LANGUAGE
(anglais par défaut). La CLI la prend dans GARNISON_LANG, puis LC_ALL / LANG.
"""

from __future__ import annotations

import contextvars
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

LANGS = ("en", "fr")
LANG: contextvars.ContextVar[str | None] = contextvars.ContextVar("garnison_lang", default=None)
_SLOT = re.compile(r"\{(\d+)\}")


def default_lang() -> str:
    v = os.environ.get("GARNISON_LANGUAGE", "en").strip().lower()[:2]
    return v if v in LANGS else "en"


def current() -> str:
    return LANG.get() or default_lang()


def from_header(value: str | None) -> str | None:
    """Première langue prise en charge d'un en-tête Accept-Language (fr-FR,fr;q=0.9,en…)."""
    for part in (value or "").split(","):
        tag = part.split(";")[0].strip().lower()[:2]
        if tag in LANGS:
            return tag
    return None


def from_env() -> str:
    for var in ("GARNISON_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        v = os.environ.get(var, "").strip().lower()
        if v and v not in ("c", "posix", "c.utf-8"):
            return "fr" if v.startswith("fr") else "en"
    return default_lang()


def _unescape(s: str) -> str:
    return s.replace("{{", "{").replace("}}", "}")


@lru_cache(maxsize=1)
def catalog() -> dict[str, str]:
    return json.loads((Path(__file__).parent / "locales" / "en.json").read_text(encoding="utf-8"))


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


# Champs des réponses JSON qui portent un message de Garnison (jamais un contenu d'agent).
MESSAGE_KEYS = {"message", "hint"}
REASON_KEYS = {"reason", "error", "stateLabel", "summary", "warning", "problem", "refusal",
               "maxCostPerDaySource", "action", "target", "result"}  # fmt: skip


def translate_payload(data: Any, lang: str | None = None) -> Any:
    """Parcourt une réponse JSON et traduit les champs de message connus."""
    if (lang or current()) != "en":
        return data
    if isinstance(data, dict):
        if data.get("type") == "message" or data.get("role") in ("user", "assistant"):
            return data  # paroles du modèle ou de l'utilisateur : jamais traduites
        # notices de Garnison dans un fil (approbation, refus) : le texte est un message à nous
        ours = data.get("type") in ("approval", "notice") or (
            data.get("type") == "tool_result" and data.get("error") is True
        )
        out = {}
        for k, v in data.items():
            if isinstance(v, str) and k in MESSAGE_KEYS:
                out[k] = translate(v, "en")
            elif isinstance(v, str) and (k in REASON_KEYS or (k == "text" and ours)):
                out[k] = translate(v, "en", fragments=False)
            else:
                out[k] = translate_payload(v, "en")
        return out
    if isinstance(data, list):
        return [translate_payload(v, "en") for v in data]
    return data


def install(app: Any) -> None:
    """Middleware : langue de la requête, et traduction des réponses JSON en anglais."""
    from starlette.responses import Response

    @app.middleware("http")
    async def _language(request: Any, call_next: Any) -> Any:
        token = LANG.set(from_header(request.headers.get("accept-language")) or default_lang())
        try:
            response = await call_next(request)
            if current() != "en" or not response.headers.get("content-type", "").startswith(
                "application/json"
            ):
                return response
            body = b"".join([chunk async for chunk in response.body_iterator])
            try:
                data = json.loads(body)
            except ValueError:
                data = None
            if data is not None:
                body = json.dumps(translate_payload(data, "en"), ensure_ascii=False).encode()
            headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
            return Response(body, status_code=response.status_code, headers=headers,
                            media_type="application/json")  # fmt: skip
        finally:
            LANG.reset(token)
