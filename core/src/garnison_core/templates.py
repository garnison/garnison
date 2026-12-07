"""Catalogue de modèles d'agents (templates) : un agent utile en deux minutes.

Un template est un dossier `templates/<nom>/` :

    template.yaml    # fiche : titre, résumé, catégorie, prérequis, réglages
    manifests.yaml   # les ressources (Agent, Tool, Secret…), réglages en {{ NOM }}
    README.md        # ce qu'il fait, prérequis, installation

Les réglages s'écrivent `"{{ NOM }}"` entre guillemets doubles dans manifests.yaml ; la valeur
est échappée à l'insertion. Le serveur lit GARNISON_TEMPLATES_DIR (l'image y copie le dossier
`templates/` du dépôt) ; la CLI installe aussi un dossier local (`gsn template install ./x`).

Pas de `from __future__ import annotations` : FastAPI doit voir les annotations réelles.
"""

import json
import os
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

import yaml
from fastapi import Body, Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session

NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
PARAM_RE = re.compile(r"\{\{\s*([A-Z][A-Z0-9_]*)\s*\}\}")
REQUIRED_META = ("name", "title", "summary", "category")


class TemplateError(ValueError):
    pass


@dataclass
class Template:
    name: str
    title: str
    summary: str
    category: str
    tags: list[str]
    model: str | None
    secrets: list[str]
    notes: list[str]
    params: list[dict[str, Any]]
    manifests: str
    readme: str
    path: Path | None = None
    resources: list[tuple[str, str]] = field(default_factory=list)
    # version anglaise (bloc `en:` de template.yaml, README.en.md)
    en: dict[str, Any] = field(default_factory=dict)
    readme_en: str | None = None

    def as_dict(self, lang: str = "fr") -> dict[str, Any]:
        e = self.en if lang == "en" else {}
        labels = e.get("params") or {}
        params = [{**p, "label": labels.get(p["name"], p["label"])} for p in self.params]
        return {
            "name": self.name, "title": e.get("title", self.title), "summary": e.get("summary", self.summary),
            "category": e.get("category", self.category), "tags": e.get("tags", self.tags), "model": self.model,
            "requires": {"secrets": self.secrets, "notes": e.get("notes", self.notes)}, "params": params,
            "readme": (self.readme_en if lang == "en" and self.readme_en else self.readme),
            "resources": [{"kind": k, "name": n} for k, n in self.resources],
        }  # fmt: skip


def templates_dir() -> Path | None:
    raw = os.environ.get("GARNISON_TEMPLATES_DIR")
    candidates = [Path(raw)] if raw else []
    candidates += [
        Path("/opt/garnison/templates"),
        Path(__file__).resolve().parents[3] / "templates",
    ]
    return next((p for p in candidates if p.is_dir()), None)


def load(path: Path) -> Template:
    """Charge et contrôle la forme d'un dossier de template (sans valider les manifestes)."""
    try:
        meta = yaml.safe_load((path / "template.yaml").read_text(encoding="utf-8")) or {}
    except FileNotFoundError as exc:
        raise TemplateError(f"{path.name} : template.yaml manquant.") from exc
    except yaml.YAMLError as exc:
        raise TemplateError(f"{path.name} : template.yaml illisible ({exc}).") from exc
    if not isinstance(meta, dict):
        raise TemplateError(f"{path.name} : template.yaml doit être un objet.")
    missing = [k for k in REQUIRED_META if not str(meta.get(k) or "").strip()]
    if missing:
        raise TemplateError(
            f"{path.name} : champ(s) obligatoire(s) manquant(s) : {', '.join(missing)}."
        )
    if meta["name"] != path.name or not NAME_RE.match(meta["name"]):
        raise TemplateError(
            f"{path.name} : `name` doit reprendre le nom du dossier (minuscules, chiffres, tirets)."
        )
    for f in ("manifests.yaml", "README.md"):
        if not (path / f).is_file():
            raise TemplateError(f"{path.name} : {f} manquant.")
    req = meta.get("requires") or {}
    params = []
    for p in meta.get("params") or []:
        if not isinstance(p, dict) or not re.fullmatch(r"[A-Z][A-Z0-9_]*", str(p.get("name", ""))):
            raise TemplateError(f"{path.name} : réglage invalide {p!r} (`name` en MAJUSCULES).")
        params.append({
            "name": p["name"], "label": p.get("label") or p["name"],
            "default": None if p.get("default") is None else str(p["default"]),
            "required": bool(p.get("required")), "description": p.get("description"),
        })  # fmt: skip
    en = meta.get("en") or {}
    if not isinstance(en, dict) or set(en) - {
        "title",
        "summary",
        "category",
        "tags",
        "notes",
        "params",
    }:
        raise TemplateError(
            f"{path.name} : bloc `en` invalide (title, summary, category, tags, notes, params)."
        )
    if set(en.get("params") or {}) - {p["name"] for p in params}:
        raise TemplateError(f"{path.name} : `en.params` nomme un réglage non déclaré.")
    manifests = (path / "manifests.yaml").read_text(encoding="utf-8")
    used = set(PARAM_RE.findall(manifests))
    declared = {p["name"] for p in params}
    if used - declared:
        raise TemplateError(
            f"{path.name} : réglage(s) non déclaré(s) : {', '.join(sorted(used - declared))}."
        )
    if declared - used:
        raise TemplateError(
            f"{path.name} : réglage(s) inutilisé(s) : {', '.join(sorted(declared - used))}."
        )
    t = Template(
        name=meta["name"], title=meta["title"], summary=meta["summary"], category=meta["category"],
        tags=[str(x) for x in meta.get("tags") or []], model=meta.get("model"),
        secrets=[str(x) for x in req.get("secrets") or []], notes=[str(x) for x in req.get("notes") or []],
        params=params, manifests=manifests, readme=(path / "README.md").read_text(encoding="utf-8"),
        path=path, en=meta.get("en") or {},
        readme_en=(path / "README.en.md").read_text(encoding="utf-8") if (path / "README.en.md").is_file() else None,
    )  # fmt: skip
    t.resources = [
        (d.get("kind", "?"), (d.get("metadata") or {}).get("name", "?"))
        for d in yaml.safe_load_all(render(t, {}, check=False))
        if isinstance(d, dict)
    ]
    return t


def catalog(root: Path | None = None) -> list[Template]:
    root = root or templates_dir()
    if root is None:
        return []
    return [
        load(p) for p in sorted(root.iterdir()) if p.is_dir() and (p / "template.yaml").exists()
    ]


def get(name: str, root: Path | None = None) -> Template | None:
    root = root or templates_dir()
    if root is None or not NAME_RE.match(name) or not (root / name / "template.yaml").exists():
        return None
    return load(root / name)


def render(t: Template, values: dict[str, Any], *, check: bool = True) -> str:
    """manifests.yaml avec les réglages remplacés (défauts, puis valeurs données)."""
    unknown = set(values) - {p["name"] for p in t.params}
    if check and unknown:
        raise TemplateError(f"Réglage(s) inconnu(s) : {', '.join(sorted(unknown))}.")
    final: dict[str, str] = {}
    for p in t.params:
        v = values.get(p["name"])
        given = v is not None and str(v).strip() != ""
        # un réglage obligatoire se donne toujours : son défaut n'est qu'un exemple
        v = str(v).strip() if given else (None if p["required"] and check else p["default"])
        if check and (v is None or v == ""):
            raise TemplateError(f"Réglage obligatoire manquant : {p['name']} ({p['label']}).")
        final[p["name"]] = v or ""
    # échappement façon chaîne JSON : sûr entre les guillemets doubles du YAML
    return PARAM_RE.sub(lambda m: json.dumps(final.get(m.group(1), ""))[1:-1], t.manifests)


LABEL = "template"


def labeled(text: str, name: str) -> str:
    """Ajoute le label `template: <nom>` à chaque ressource : on reconnaît ce qu'il a installé."""
    docs = [d for d in yaml.safe_load_all(text) if d]
    for d in docs:
        if isinstance(d, dict):
            meta = d.setdefault("metadata", {})
            if isinstance(meta, dict):
                meta["labels"] = {**(meta.get("labels") or {}), LABEL: name}
    return yaml.safe_dump_all(docs, allow_unicode=True, sort_keys=False)


def parse_sets(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items:
        k, sep, v = it.partition("=")
        if not sep or not k.strip():
            raise TemplateError(f"`--set {it}` : format attendu NOM=valeur.")
        out[k.strip()] = v
    return out


def validate(t: Template, values: dict[str, Any] | None = None):
    """Rapport de validation des manifestes rendus (défauts si aucune valeur)."""
    from .validation import validate_text

    return validate_text(render(t, values or {}, check=False), f"{t.name}/manifests.yaml")


# --- API ------------------------------------------------------------------------------


def _state(session: Session, t: Template) -> dict[str, Any]:
    from . import store
    from .secrets_store import value_info

    values = value_info(session)
    missing = []
    for s in t.secrets:
        row = store.get_row(session, "Secret", s)
        if row is None or (row.manifest["spec"]["source"].get("store") and s not in values):
            missing.append(s)
    agents = [n for k, n in t.resources if k == "Agent"]
    rows = {(k, n): store.get_row(session, k, n) for k, n in t.resources}
    mine = {
        key for key, r in rows.items() if r is not None and (r.labels or {}).get(LABEL) == t.name
    }
    conflicts = [f"{k}/{n}" for (k, n), r in rows.items() if r is not None and (k, n) not in mine]
    installed = bool(agents) and all(("Agent", n) in mine for n in agents)
    return {
        "installed": installed,
        "agents": agents,
        "missingSecrets": missing,
        "conflicts": conflicts,
    }


def register(app: FastAPI, admin: Any, db: Callable[[], Iterator[Session]]):
    DB = Annotated[Session, Depends(db)]

    def find(name: str) -> Template:
        try:
            t = get(name)
        except TemplateError as exc:
            raise HTTPException(500, detail={"error": "bad_template", "message": str(exc)}) from exc
        if t is None:
            raise HTTPException(
                404, detail={"error": "not_found", "message": f"Template `{name}` introuvable."}
            )
        return t

    @app.get("/v1/templates", dependencies=[admin])
    def list_templates(session: DB) -> dict[str, Any]:
        """Catalogue des templates : fiche, README, ressources, état (installé, secrets manquants)."""
        try:
            items = catalog()
        except TemplateError as exc:
            raise HTTPException(500, detail={"error": "bad_template", "message": str(exc)}) from exc
        from .i18n import current

        return {"items": [{**t.as_dict(current()), **_state(session, t)} for t in items]}

    @app.get("/v1/templates/{name}", dependencies=[admin])
    def get_template(name: str, session: DB) -> dict[str, Any]:
        """Un template : fiche, README, manifestes (réglages par défaut), état."""
        t = find(name)
        from .i18n import current

        return {**t.as_dict(current()), **_state(session, t), "manifests": t.manifests}

    @app.post("/v1/templates/{name}/install", dependencies=[admin])
    def install(name: str, session: DB, body: Annotated[dict[str, Any], Body()]) -> dict[str, Any]:
        """Installe un template : réglages (`params`), apply habituel (`dryRun`) ; `force` remplace
        des ressources existantes créées hors de ce template (refusé sinon, 409)."""
        from . import store
        from .api import _issue
        from .audit import record

        t = find(name)
        params = body.get("params") or {}
        if not isinstance(params, dict):
            raise HTTPException(
                400, detail={"error": "bad_params", "message": "`params` : objet attendu."}
            )
        try:
            text = labeled(render(t, params), t.name)
        except TemplateError as exc:
            raise HTTPException(400, detail={"error": "bad_params", "message": str(exc)}) from exc
        from .validation import validate_text

        report = validate_text(text, f"{t.name}/manifests.yaml", remote=True)
        if not report.ok:
            raise HTTPException(
                422,
                detail={
                    "error": "invalid",
                    "message": f"{len(report.errors)} erreur(s) de validation : rien n'a été installé.",
                    "issues": [_issue(i) for i in report.issues],
                },
            )
        dry = bool(body.get("dryRun"))
        conflicts = _state(session, t)["conflicts"]
        if conflicts and not body.get("force"):
            raise HTTPException(
                409,
                detail={
                    "error": "conflict",
                    "message": "Ressource(s) déjà présente(s), créée(s) hors de ce template : "
                    f"{', '.join(conflicts)}. L'installation les remplacerait.",
                    "hint": "Supprime ou renomme-les, ou relance avec `force` (CLI : --force).",
                    "conflicts": conflicts,
                },
            )
        results = store.apply(session, report.resources, note=f"template {t.name}")
        if dry:
            session.rollback()
        else:
            record(
                session, "template.installed", actor="admin", target=f"template/{t.name}",
                details={"params": params, "forced": conflicts if body.get("force") else [],
                         "resources": [f"{r.kind}/{r.name}:{r.action}" for r in results]},
            )  # fmt: skip
            session.commit()
            if any(r.kind in ("Tool", "Secret") for r in report.resources):
                app.state.secrets.materialize(session)
        return {
            "template": t.name,
            "dryRun": dry,
            "results": [r.as_dict() for r in results],
            "warnings": [_issue(i) for i in report.warnings],
            **_state(session, t),
        }
