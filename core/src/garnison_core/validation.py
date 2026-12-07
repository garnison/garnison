"""Chargement et validation des manifestes YAML, avec des erreurs lisibles.

Chaque problème indique le fichier, la ligne, le champ (`spec.tools[0].actions`),
ce qui ne va pas et comment le corriger.
"""

from __future__ import annotations

import difflib
import fnmatch
import types
import typing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ValidationError

from . import API_VERSION
from .models import KINDS, Agent, Policy, Resource, Secret, Tool

Severity = Literal["error", "warning"]
Loc = tuple[str | int, ...]


@dataclass(frozen=True)
class Issue:
    severity: Severity
    source: str
    line: int | None
    path: str
    message: str
    hint: str | None = None

    def format(self) -> str:
        where = f"{self.source}:{self.line}" if self.line else self.source
        from .i18n import tr

        mark = tr("erreur") if self.severity == "error" else tr("attention")
        head = f"{where}  {mark}" + (f"  {self.path}" if self.path else "")
        out = [head, f"  {self.message}"]
        if self.hint:
            out.append(f"  → {self.hint}")
        return "\n".join(out)


@dataclass
class Document:
    source: str
    index: int
    line: int | None
    lines: dict[Loc, int]
    resource: Resource | None = None
    base_dir: Path | None = None
    error_count: int = 0
    remote: bool = False  # reçu par l'API : aucun accès aux fichiers du client


@dataclass
class Report:
    documents: list[Document] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)

    @property
    def errors(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[Issue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def resources(self) -> list[Resource]:
        return [d.resource for d in self.documents if d.resource is not None]


# --- Chemins et lignes ---------------------------------------------------------------


def format_loc(loc: Loc) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}" if out else str(part)
    return out


def _line_for(doc: Document, loc: Loc) -> int | None:
    """Ligne du champ, ou de son parent le plus proche s'il n'existe pas."""
    for end in range(len(loc), 0, -1):
        if loc[:end] in doc.lines:
            return doc.lines[loc[:end]]
    return doc.line


def _map_lines(node: yaml.Node, loc: Loc, lines: dict[Loc, int], dupes: list[tuple[Loc, int]]):
    if isinstance(node, yaml.MappingNode):
        seen: set[str] = set()
        for key_node, value_node in node.value:
            key = str(key_node.value)
            child = (*loc, key)
            line = key_node.start_mark.line + 1
            if key in seen:
                dupes.append((child, line))
            seen.add(key)
            lines[child] = line
            _map_lines(value_node, child, lines, dupes)
    elif isinstance(node, yaml.SequenceNode):
        for i, item in enumerate(node.value):
            child = (*loc, i)
            lines[child] = item.start_mark.line + 1
            _map_lines(item, child, lines, dupes)


# --- Introspection des modèles (pour suggérer les bons champs) -----------------------


def _unwrap(tp: Any) -> Any:
    while True:
        origin = typing.get_origin(tp)
        if origin is typing.Annotated:
            tp = typing.get_args(tp)[0]
        elif origin in (typing.Union, types.UnionType):
            arms = [a for a in typing.get_args(tp) if a is not type(None)]
            models = [a for a in arms if isinstance(a, type) and issubclass(a, BaseModel)]
            tp = models[0] if models else arms[0]
        else:
            return tp


def _model_at(root: type[BaseModel], loc: Loc) -> type[BaseModel] | None:
    current: Any = root
    for part in loc:
        current = _unwrap(current)
        if isinstance(part, int):
            if typing.get_origin(current) is not list:
                return None
            current = typing.get_args(current)[0]
        elif isinstance(current, type) and issubclass(current, BaseModel):
            info = current.model_fields.get(part)
            if info is None:
                return None
            current = info.annotation
        elif typing.get_origin(current) is dict:
            current = typing.get_args(current)[1]
        else:
            return None
    current = _unwrap(current)
    return current if isinstance(current, type) and issubclass(current, BaseModel) else None


def _suggest(word: str, choices: list[str]) -> str | None:
    match = difflib.get_close_matches(word, choices, n=1, cutoff=0.6)
    if not match:
        lowered = {c.lower(): c for c in choices}
        return lowered.get(word.lower().replace("_", ""))
    return match[0]


def _show(value: Any) -> str:
    if isinstance(value, (dict, list)):
        return "(structure)"
    text = repr(value) if not isinstance(value, str) else value
    return text if len(text) <= 60 else text[:57] + "…"


# --- Traduction des erreurs pydantic -------------------------------------------------

_SIMPLE = {
    "int_parsing": ("Doit être un nombre entier.", None),
    "int_type": ("Doit être un nombre entier.", None),
    "int_from_float": ("Doit être un nombre entier, sans décimales.", None),
    "string_type": ("Doit être un texte.", "Mets la valeur entre guillemets si besoin."),
    "bool_type": ("Doit être `true` ou `false`.", None),
    "bool_parsing": ("Doit être `true` ou `false`.", None),
    "list_type": ("Doit être une liste.", "Exemple : `[a, b]` ou une ligne `- a` par élément."),
    "dict_type": ("Doit être un dictionnaire (clé: valeur).", None),
    "model_type": ("Doit être un bloc de champs (clé: valeur).", None),
    "model_attributes_type": ("Doit être un bloc de champs (clé: valeur).", None),
}


def _translate(err: dict[str, Any], model: type[BaseModel]) -> tuple[str, str | None]:
    kind = err["type"]
    loc: Loc = tuple(err["loc"])
    ctx = err.get("ctx") or {}
    name = str(loc[-1]) if loc else ""
    parent = format_loc(loc[:-1]) or "la racine"

    if kind == "garnison":
        return err["msg"], ctx.get("hint")
    if kind == "missing":
        return f"Champ requis manquant : `{name}`.", f"Ajoute `{name}:` sous `{parent}`."
    if kind == "extra_forbidden":
        owner = _model_at(model, loc[:-1])
        allowed = list(owner.model_fields) if owner else []
        guess = _suggest(name, allowed) if allowed else None
        if guess:
            return f"Champ inconnu : `{name}`.", f"Voulais-tu dire `{guess}` ?"
        hint = f"Champs acceptés ici : {', '.join(allowed)}." if allowed else None
        return f"Champ inconnu : `{name}`.", hint
    if kind == "literal_error":
        expected = [
            e.strip().strip("'\"")
            for e in str(ctx.get("expected", "")).replace(" or ", ",").split(",")
        ]
        expected = [e for e in expected if e]
        value = err.get("input")
        guess = _suggest(str(value), expected) if expected else None
        hint = f"Valeurs possibles : {', '.join(expected)}."
        if guess:
            hint = f"Voulais-tu dire `{guess}` ? " + hint
        return f"Valeur invalide : `{_show(value)}`.", hint
    if kind in ("greater_than", "greater_than_equal"):
        sign = ">" if kind == "greater_than" else "≥"
        bound = ctx.get("gt", ctx.get("ge"))
        return f"Doit être {sign} {bound} (reçu : `{_show(err.get('input'))}`).", None
    if kind in ("too_short", "string_too_short"):
        return "Ne peut pas être vide.", None
    if kind in _SIMPLE:
        msg, hint = _SIMPLE[kind]
        return f"{msg} Reçu : `{_show(err.get('input'))}`.", hint
    return err["msg"], None


# --- Contrôles sémantiques -----------------------------------------------------------


class _Checker:
    def __init__(self, report: Report, doc: Document):
        self.report, self.doc = report, doc

    def add(self, severity: Severity, loc: Loc, message: str, hint: str | None = None) -> None:
        if severity == "error":
            self.doc.error_count += 1
        self.report.issues.append(
            Issue(
                severity, self.doc.source, _line_for(self.doc, loc), format_loc(loc), message, hint
            )
        )

    def error(self, loc: Loc, message: str, hint: str | None = None) -> None:
        self.add("error", loc, message, hint)

    def warn(self, loc: Loc, message: str, hint: str | None = None) -> None:
        self.add("warning", loc, message, hint)


def _check_agent(c: _Checker, agent: Agent) -> None:
    spec = agent.spec
    prompt = spec.prompt
    if (prompt.file is None) == (prompt.text is None):
        c.error(
            ("spec", "prompt"),
            "Le prompt doit avoir soit `file`, soit `text` (un seul des deux).",
            "Exemple : `file: ./prompts/agent.md`.",
        )
    elif prompt.file and c.doc.remote:
        c.error(
            ("spec", "prompt", "file"),
            "L'API ne peut pas lire un fichier de prompt local.",
            "Remplace `file:` par `text:` avec le contenu du prompt. "
            "La CLI `gsn apply` le fera automatiquement.",
        )
    elif prompt.file and c.doc.base_dir is not None:
        target = (c.doc.base_dir / prompt.file).expanduser()
        if not target.is_file():
            c.error(
                ("spec", "prompt", "file"),
                f"Fichier de prompt introuvable : `{prompt.file}`.",
                "Le chemin est relatif au fichier YAML.",
            )

    if spec.model.provider in ("anthropic", "openai") and not spec.model.secretRef:
        c.error(
            ("spec", "model"),
            f"Le fournisseur `{spec.model.provider}` demande une clé d'API.",
            "Ajoute `secretRef: <nom du Secret>` sous `spec.model`.",
        )

    seen: set[str] = set()
    actions: set[str] = set()
    for i, grant in enumerate(spec.tools):
        if grant.ref in seen:
            c.error(
                ("spec", "tools", i, "ref"),
                f"Outil `{grant.ref}` déclaré deux fois.",
                "Regroupe ses actions dans une seule entrée.",
            )
        seen.add(grant.ref)
        actions.update(grant.actions)

    for i, action in enumerate(spec.approval.required_for):
        if action not in actions:
            guess = _suggest(action, sorted(actions))
            hint = (
                f"Voulais-tu dire `{guess}` ?"
                if guess
                else "Ajoute d'abord cette action à un outil dans `spec.tools[].actions`."
            )
            c.error(
                ("spec", "approval", "required_for", i),
                f"L'action `{action}` n'est autorisée par aucun outil de l'agent.",
                hint,
            )

    if spec.runtime.network == "none" and spec.tools:
        c.warn(
            ("spec", "runtime", "network"),
            "`network: none` coupe aussi la passerelle : l'agent ne pourra ni appeler "
            "son modèle ni ses outils.",
            "Utilise `restricted` : seule la passerelle Garnison reste joignable.",
        )


def _check_tool(c: _Checker, tool: Tool) -> None:
    spec = tool.spec
    if spec.transport == "http":
        if spec.url and spec.image:
            c.error(
                ("spec",),
                "Un outil http a soit une `url` (serveur externe), "
                "soit une `image` (géré par Garnison).",
                "Garde l'un des deux.",
            )
        elif not spec.url and not spec.image:
            c.error(
                ("spec",),
                "Le transport `http` demande une `url` ou une `image`.",
                "Exemple : `url: http://mon-serveur-mcp:8080/mcp`, "
                "ou `image:` pour que Garnison le lance.",
            )
        elif spec.url and not spec.url.startswith(("http://", "https://")):
            c.error(
                ("spec", "url"),
                f"URL invalide : `{spec.url}`.",
                "Elle doit commencer par `http://` ou `https://`.",
            )
        if spec.url and (spec.command or spec.mounts):
            c.error(
                ("spec",),
                "`command` et `mounts` ne s'utilisent qu'avec un outil géré (`image`).",
            )
    else:
        if not spec.command:
            c.error(
                ("spec",),
                "Le transport `stdio` demande une `command`.",
                'Exemple : `command: ["npx", "-y", '
                '"@modelcontextprotocol/server-filesystem", "/data"]`.',
            )
        if spec.url or spec.image:
            c.error(
                ("spec",),
                "Un outil `stdio` n'a ni `url` ni `image` : "
                "il tourne dans le pont garnison/mcp-bridge.",
            )
    if not spec.path.startswith("/"):
        c.error(("spec", "path"), f"Chemin invalide : `{spec.path}`.", "Exemple : `/mcp`.")
    for i, m in enumerate(spec.mounts):
        for field_name in ("hostPath", "path"):
            value = getattr(m, field_name)
            if not value.startswith("/"):
                c.error(
                    ("spec", "mounts", i, field_name),
                    f"Chemin absolu attendu : `{value}`.",
                    "Les montages sont toujours en lecture seule.",
                )
    if not spec.allowedAgents.selector:
        c.warn(
            ("spec", "allowedAgents"),
            "Aucun `allowedAgents.selector` : tous les agents pourront demander cet outil.",
            "Restreins avec des labels, par exemple `selector: { team: support }`.",
        )


def _check_secret(c: _Checker, secret: Secret) -> None:
    src = secret.spec.source
    if src.value is not None:
        c.error(
            ("spec", "source", "value"),
            "Une valeur de secret en clair dans un manifeste est interdite.",
            "Utilise `store: true` puis `gsn secret create <nom>` : la valeur est chiffrée dans "
            "Garnison et ne finit jamais dans Git.",
        )
        return
    chosen = [k for k, v in (("store", src.store), ("env", src.env), ("file", src.file)) if v]
    if len(chosen) != 1:
        c.error(
            ("spec", "source"),
            "La source doit avoir un seul choix parmi `store`, `env` et `file`.",
            "Recommandé : `store: true`, puis `gsn secret create <nom>`.",
        )


_KNOWN_PROVIDERS = ("anthropic", "openai", "ollama", "vllm")


def _check_policy(c: _Checker, policy: Policy) -> None:
    spec = policy.spec
    if spec.models:
        for i, pattern in enumerate(spec.models.allow):
            provider, sep, name = pattern.partition("/")
            if not sep or not name:
                c.error(
                    ("spec", "models", "allow", i),
                    f"Motif de modèle invalide : `{pattern}`.",
                    "Format `fournisseur/modèle`, jokers acceptés : "
                    "`ollama/*`, `anthropic/claude-*`.",
                )
            elif provider != "*" and not any(
                fnmatch.fnmatch(p, provider) for p in _KNOWN_PROVIDERS
            ):
                c.error(
                    ("spec", "models", "allow", i),
                    f"Fournisseur inconnu : `{provider}`.",
                    f"Fournisseurs : {', '.join(_KNOWN_PROVIDERS)}.",
                )
    if not any((spec.models, spec.tools and spec.tools.deny, spec.limits, spec.network)):
        c.warn(
            ("spec",),
            "Cette Policy ne restreint rien.",
            "Ajoute au moins une règle : `models`, `tools.deny`, `limits` ou `network`.",
        )
    if not spec.selector:
        c.warn(("spec", "selector"), "Sélecteur vide : la Policy s'applique à tous les agents.")


_CHECKS = {Agent: _check_agent, Tool: _check_tool, Secret: _check_secret, Policy: _check_policy}


def _check_references(report: Report) -> None:
    by_kind: dict[tuple[str, str], Document] = {}
    for doc in report.documents:
        res = doc.resource
        if res is None:
            continue
        key = (res.kind, res.metadata.name)
        if key in by_kind:
            first = by_kind[key]
            c = _Checker(report, doc)
            where = f"{first.source}:{first.line}" if first.line else first.source
            c.error(
                ("metadata", "name"),
                f"{res.kind} `{res.metadata.name}` est déjà défini ({where}).",
                "Chaque ressource d'un même type doit avoir un nom unique.",
            )
        else:
            by_kind[key] = doc

    def missing(c: _Checker, loc: Loc, kind: str, name: str) -> None:
        if (kind, name) not in by_kind:
            c.warn(
                loc,
                f"{kind} `{name}` introuvable dans les fichiers fournis.",
                "Normal s'il existe déjà sur le serveur ; sinon ajoute son manifeste.",
            )

    for doc in report.documents:
        res, c = doc.resource, _Checker(report, doc)
        if isinstance(res, Agent):
            if res.spec.model.secretRef:
                missing(c, ("spec", "model", "secretRef"), "Secret", res.spec.model.secretRef)
            for i, grant in enumerate(res.spec.tools):
                missing(c, ("spec", "tools", i, "ref"), "Tool", grant.ref)
        elif isinstance(res, Tool) and res.spec.secretRef:
            missing(c, ("spec", "secretRef"), "Secret", res.spec.secretRef)
        elif isinstance(res, Policy) and res.spec.tools:
            for i, deny in enumerate(res.spec.tools.deny):
                missing(c, ("spec", "tools", "deny", i, "ref"), "Tool", deny.ref)


# --- Point d'entrée ------------------------------------------------------------------


def _validate_document(report: Report, doc: Document, data: Any) -> None:
    c = _Checker(report, doc)
    if not isinstance(data, dict):
        c.error((), "Un document doit être un bloc de champs (apiVersion, kind, metadata, spec).")
        return
    api = data.get("apiVersion")
    if api != API_VERSION:
        if api is None:
            c.error(
                (), "Champ requis manquant : `apiVersion`.", f"Ajoute `apiVersion: {API_VERSION}`."
            )
        else:
            c.error(
                ("apiVersion",),
                f"Version d'API inconnue : `{_show(api)}`.",
                f"Utilise `apiVersion: {API_VERSION}`.",
            )
        return
    kind = data.get("kind")
    if kind not in KINDS:
        if kind is None:
            c.error((), "Champ requis manquant : `kind`.", f"Types : {', '.join(KINDS)}.")
        else:
            guess = _suggest(str(kind), list(KINDS))
            hint = f"Voulais-tu dire `{guess}` ? " if guess else ""
            c.error(
                ("kind",),
                f"Type de ressource inconnu : `{_show(kind)}`.",
                hint + f"Types : {', '.join(KINDS)}.",
            )
        return
    model = KINDS[kind]
    try:
        resource = model.model_validate(data)
    except ValidationError as exc:
        translated = [
            (tuple(err["loc"]), err["type"], *_translate(err, model)) for err in exc.errors()
        ]
        # Une faute de frappe (`promt`) donne aussi « `prompt` manquant » : on ne garde
        # que l'erreur « champ inconnu », qui porte déjà la suggestion.
        typos = {
            (*loc[:-1], hint.split("`")[1])
            for loc, kind, _, hint in translated
            if kind == "extra_forbidden" and hint and hint.startswith("Voulais-tu dire")
        }
        for loc, kind, message, hint in translated:
            if kind == "missing" and loc in typos:
                continue
            c.error(loc, message, hint)
        return
    doc.resource = resource  # type: ignore[assignment]
    _CHECKS[type(resource)](c, resource)


def validate_text(
    text: str, source: str = "<stdin>", base_dir: Path | None = None, *, remote: bool = False
) -> Report:
    report = Report()
    _validate_into(report, text, source, base_dir, remote=remote)
    _check_references(report)
    return report


def validate_objects(objects: list[Any], source: str = "<json>", *, remote: bool = False) -> Report:
    """Valide des manifestes déjà décodés (JSON). Pas de numéros de ligne."""
    report = Report()
    if not objects:
        report.issues.append(Issue("error", source, None, "", "Aucune ressource à valider."))
    for index, data in enumerate(objects):
        doc = Document(f"{source}#{index}", index, None, {}, remote=remote)
        report.documents.append(doc)
        _validate_document(report, doc, data)
    _check_references(report)
    return report


def validate_paths(paths: list[Path]) -> Report:
    report = Report()
    for path in expand_paths(paths, report):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            report.issues.append(
                Issue("error", str(path), None, "", f"Lecture impossible : {exc}.")
            )
            continue
        _validate_into(report, text, str(path), path.parent)
    _check_references(report)
    return report


def expand_paths(paths: list[Path], report: Report) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        if p.is_dir():
            found = sorted([*p.glob("*.yaml"), *p.glob("*.yml")])
            if not found:
                report.issues.append(
                    Issue("error", str(p), None, "", "Aucun fichier .yaml dans ce dossier.")
                )
            out.extend(found)
        elif p.exists():
            out.append(p)
        else:
            report.issues.append(Issue("error", str(p), None, "", "Fichier introuvable."))
    return out


def _validate_into(
    report: Report, text: str, source: str, base_dir: Path | None, *, remote: bool = False
) -> None:
    try:
        nodes = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
        datas = list(yaml.safe_load_all(text))
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark or exc.context_mark
        line = mark.line + 1 if mark else None
        problem = exc.problem or "syntaxe incorrecte"
        report.issues.append(
            Issue(
                "error",
                source,
                line,
                "",
                f"YAML invalide : {problem}.",
                "Vérifie l'indentation (espaces uniquement, pas de tabulations) et les `:`.",
            )
        )
        return
    except yaml.YAMLError as exc:
        report.issues.append(Issue("error", source, None, "", f"YAML invalide : {exc}."))
        return

    real = [(n, d) for n, d in zip(nodes, datas, strict=True) if n is not None]
    if not real:
        report.issues.append(Issue("error", source, None, "", "Aucune ressource dans ce fichier."))
        return
    for index, (node, data) in enumerate(real):
        lines: dict[Loc, int] = {}
        dupes: list[tuple[Loc, int]] = []
        _map_lines(node, (), lines, dupes)
        doc = Document(
            source, index, node.start_mark.line + 1, lines, base_dir=base_dir, remote=remote
        )
        report.documents.append(doc)
        if dupes:
            for loc, line in dupes:
                report.issues.append(
                    Issue(
                        "error",
                        source,
                        line,
                        format_loc(loc),
                        f"Champ `{loc[-1]}` présent deux fois.",
                        "Garde une seule occurrence : la seconde écraserait la première.",
                    )
                )
            continue
        _validate_document(report, doc, data)
