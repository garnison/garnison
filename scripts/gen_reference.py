"""Génère les pages de référence de la documentation à partir du code.

    python scripts/gen_reference.py           écrit docs/reference/*.md
    python scripts/gen_reference.py --check   échoue si les pages ne sont pas à jour (CI)

- YAML : champs des modèles Pydantic (types, défauts) + descriptions ci-dessous. Un champ
  sans description fait échouer le script : la doc ne peut pas prendre de retard sur le code.
- CLI : aide de chaque commande `gsn`.
- API : routes de l'API (méthode, chemin, première ligne de la docstring).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import typing
from pathlib import Path

# L'aide de la CLI ne doit pas suivre la langue de la machine : fixée ici (fr par défaut, en
# pour la référence anglaise, produite dans un sous-processus).
os.environ.setdefault("GARNISON_LANG", "fr")

LANG = os.environ["GARNISON_LANG"]
EN = json.loads((Path(__file__).with_name("reference_en.json")).read_text(encoding="utf-8"))


def L(fr: str, en: str) -> str:  # noqa: N802
    return en if LANG == "en" else fr


def D(fr: str) -> str:  # noqa: N802
    """Description (champ, route) dans la langue de la page."""
    return EN.get(fr, fr) if LANG == "en" else fr


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "reference"

DESCRIPTIONS = {
    "Metadata.name": "Nom unique dans son type : minuscules, chiffres et `-` (63 caractères).",
    "Metadata.labels": "Étiquettes libres, utilisées par les sélecteurs (`allowedAgents`, Policy).",
    "Metadata.description": "Description libre, affichée par `gsn describe`.",
    "AgentSpec.model": "Modèle utilisé, toujours appelé via la passerelle modèles.",
    "AgentSpec.prompt": "Consignes système de l'agent (texte ou fichier).",
    "AgentSpec.runtime": "Conteneur de l'agent : image, ressources, réseau.",
    "AgentSpec.tools": "Outils accordés, action par action. Tout le reste est refusé.",
    "AgentSpec.limits": "Garde-fous du run et budget du jour.",
    "AgentSpec.trigger": "Déclenchement automatique (cron).",
    "AgentSpec.checkpoint": "Sauvegarde de l'état pour reprendre après une coupure.",
    "AgentSpec.approval": "Actions qui attendent une décision humaine.",
    "AgentSpec.publicStatus": "Publication sur la page de statut publique (désactivée par défaut).",
    "PublicStatus.enabled": "Affiche l'agent sur `/status`. Défaut : non.",
    "PublicStatus.name": "Nom affiché publiquement (obligatoire si publié ; le nom interne n'apparaît jamais).",
    "PublicStatus.description": "Courte description publique (200 caractères).",
    "Model.provider": "`anthropic`, `openai`, `ollama` ou `vllm` (compatibles OpenAI via baseUrl).",
    "Model.name": "Identifiant du modèle chez le fournisseur, ex. `claude-haiku-5-5`.",
    "Model.secretRef": "Secret qui contient la clé du fournisseur (jamais vue par l'agent).",
    "Model.baseUrl": "URL d'un fournisseur compatible OpenAI ou d'un Ollama.",
    "Model.fallback": "Modèles de secours, essayés dans l'ordre : `fournisseur/modèle` ou objet "
    "(provider, name, secretRef, baseUrl). Bascule sur erreur, délai dépassé, clé refusée, ou "
    "budget du jour atteint (secours gratuit seulement).",
    "Model.fallbackRetryAfter": "Secondes avant de réessayer le modèle principal après une bascule.",
    "ModelRef.provider": "Fournisseur du modèle de secours.",
    "ModelRef.name": "Identifiant du modèle de secours.",
    "ModelRef.secretRef": "Secret de la clé du fournisseur de secours.",
    "ModelRef.baseUrl": "URL du fournisseur de secours (Ollama, vLLM, compatible OpenAI).",
    "Prompt.text": "Consignes en ligne.",
    "Prompt.file": "Chemin d'un fichier de consignes (relatif au manifeste).",
    "Runtime.image": "Image du runtime d'agent.",
    "Runtime.cpu": "Part de CPU (ex. `0.5`).",
    "Runtime.memory": "Mémoire maximale (ex. `256Mi`).",
    "Runtime.network": "`restricted` (API et passerelles seulement), `open` ou `none`.",
    "ToolGrant.ref": "Nom du Tool.",
    "ToolGrant.actions": "Actions accordées (noms exposés par le serveur MCP).",
    "Limits.maxTokensPerRun": "Tokens maximum par run (entrée + sortie). Défaut : 200 000.",
    "Limits.maxCostPerDay": "Plafond de dépense par jour, ex. `0.50 EUR` ; pause au dépassement.",
    "Limits.timeout": "Durée maximale d'un run, ex. `10m` (hors attente d'approbation).",
    "Limits.maxToolCallsPerRun": "Appels d'outils maximum par run. Défaut : 50.",
    "Limits.maxRepeatedCalls": "Même outil + mêmes arguments : arrêt au N-ième appel. Défaut : 3.",
    "Trigger.schedule": "Expression cron (fuseau GARNISON_TIMEZONE), ex. `0 7 * * *`.",
    "Trigger.webhook": "Réservé.",
    "Checkpoint.every": "`tool_call`, `step` ou `manual` (pas de reprise automatique).",
    "Checkpoint.retain": "Nombre de checkpoints gardés par run.",
    "Checkpoint.maxResumes": "Reprises automatiques maximum d'un run interrompu.",
    "Approval.required_for": "Actions soumises à approbation (doivent être accordées dans tools).",
    "Approval.timeout": "Délai de décision ; au-delà, refus. Défaut : 1h.",
    "ToolSpec.type": "Toujours `mcp`.",
    "ToolSpec.transport": "`http` (serveur MCP HTTP) ou `stdio` (lancé dans le pont MCP).",
    "ToolSpec.url": "Serveur MCP externe déjà en place (sinon image ou command).",
    "ToolSpec.image": "Image d'un serveur MCP HTTP lancé et géré par Garnison.",
    "ToolSpec.port": "Port du serveur MCP géré.",
    "ToolSpec.path": "Chemin MCP du serveur géré.",
    "ToolSpec.command": "Commande du serveur (stdio, ou surcharge de l'image).",
    "ToolSpec.env": "Variables d'environnement du serveur (pas de secret ici : secretRef).",
    "ToolSpec.mounts": "Dossiers de l'hôte montés, toujours en lecture seule.",
    "ToolSpec.secretRef": "Secret ajouté par la passerelle MCP (Authorization: Bearer).",
    "ToolSpec.allowedAgents": "Agents autorisés à demander cet outil (par labels).",
    "AllowedAgents.selector": "Labels exigés de l'agent.",
    "Mount.hostPath": "Dossier sur la machine hôte.",
    "Mount.path": "Chemin dans le conteneur du serveur MCP.",
    "SecretSpec.source": "D'où vient la valeur.",
    "SecretSource.store": "Valeur chiffrée dans Garnison (`gsn secret create`). Recommandé.",
    "SecretSource.env": "Variable d'environnement des passerelles.",
    "SecretSource.file": "Fichier lu par les passerelles.",
    "SecretSource.value": "Interdit : une valeur ne s'écrit jamais dans un manifeste.",
    "PolicySpec.selector": "Agents concernés (par labels ; vide = tous).",
    "PolicySpec.models": "Modèles autorisés.",
    "PolicySpec.tools": "Actions interdites, quel que soit l'agent.",
    "PolicySpec.network": "Modes réseau autorisés.",
    "PolicySpec.limits": "Plafonds imposés (le plus restrictif l'emporte).",
    "ModelRules.allow": "Modèles autorisés, `fournisseur/nom` (jokers `*` acceptés).",
    "ToolRules.deny": "Actions interdites.",
    "ToolDeny.ref": "Nom du Tool.",
    "ToolDeny.actions": "Actions interdites.",
}

ROUTES = {
    "POST /v1/apply": "Applique des manifestes YAML (`?dryRun=true` : validation seule).",
    "POST /v1/agents/{name}/runs": "Lance un run manuel.",
    "POST /v1/agents/resume-all": "Relance tous les agents en pause.",
    "POST /v1/agents/{name}/pause": "Met un agent en pause (conteneur arrêté aussitôt).",
    "POST /v1/agents/{name}/resume": "Relance un agent ; `?from=N&run=R` reprend un run depuis un checkpoint.",
    "GET /v1/tool-calls": "Appels d'outils vus par la passerelle MCP.",
    "GET /v1/runs": "Liste des runs (`?agent=`).",
    "GET /v1/runs/{run_id}": "Détail d'un run.",
    "GET /v1/runs/{run_id}/events": "Fil des actions d'un run (`?after=` pour la suite).",
    "POST /v1/runs/{run_id}/cancel": "Annule un run en file.",
    "POST /v1/agent/runs/next": "Le worker prend le prochain run (avec son checkpoint de reprise).",
    "POST /v1/agent/runs/{run_id}/checkpoint": "Le worker enregistre un checkpoint.",
    "GET /v1/runs/{run_id}/checkpoints": "Checkpoints d'un run.",
    "POST /v1/agent/runs/{run_id}/events": "Le worker envoie des événements.",
    "POST /v1/agent/runs/{run_id}/finish": "Le worker clôt le run (résultat, consommation).",
    "GET /v1/audit/verify": "Vérifie la chaîne d'empreintes de l'audit.",
    "GET /v1/audit": "Journal d'audit (`?agent=&kind=&since=&run=&format=csv|json`).",
    "POST /v1/secrets/{name}/value": "Crée ou renouvelle la valeur chiffrée d'un secret.",
    "POST /v1/agent/mcp-token": "Jeton MCP court de l'agent (ancienne route, voir /v1/agent/tokens).",
    "GET /v1/tools/{name}/catalog": "Actions exposées par un serveur MCP, et qui y a accès.",
    "POST /v1/agent/runs/{run_id}/approvals": "Le runtime demande une approbation (arguments exacts).",
    "GET /v1/agent/approvals/{approval_id}": "Le runtime suit une demande d'approbation.",
    "GET /v1/approvals": "Demandes d'approbation (`?status=pending|all`).",
    "POST /v1/approvals/{approval_id}/approve": "Approuve : Garnison exécute l'appel validé.",
    "POST /v1/approvals/{approval_id}/deny": "Refuse (le motif est transmis à l'agent).",
    "POST /v1/agents/{name}/invoke": "Invoque un agent (`mode: sync|async`, `webhook`).",
    "GET /v1/invocations/{run_id}": "Suit une invocation (un client ne voit que les siennes).",
    "POST /v1/api-clients": "Crée ou renouvelle la clé d'un client API (affichée une fois).",
    "GET /v1/api-clients": "Clients API, limites et usage du jour.",
    "DELETE /v1/api-clients/{name}": "Révoque un client API.",
    "POST /v1/session": "Ouvre une session du tableau de bord (jeton admin → cookie).",
    "GET /v1/session": "Session ouverte ?",
    "DELETE /v1/session": "Ferme la session.",
    "GET /v1/{plural}": "Liste des ressources (`agents`, `tools`, `secrets`, `policies`).",
    "GET /v1/{plural}/{name}": "Détail d'une ressource (droits effectifs pour un agent).",
    "DELETE /v1/{plural}/{name}": "Supprime une ressource.",
}


def _type(t) -> str:
    origin = typing.get_origin(t)
    args = [a for a in typing.get_args(t) if a is not type(None)]
    if origin in (typing.Union, getattr(__import__("types"), "UnionType", None)):
        return " \\| ".join(_type(a) for a in args)
    if origin is typing.Literal:
        return " \\| ".join(f"`{a}`" for a in typing.get_args(t))
    if origin is typing.Annotated:
        return _type(typing.get_args(t)[0])
    if origin in (list,):
        return L("liste de ", "list of ") + _type(args[0])
    if origin in (dict,):
        return L("dictionnaire", "mapping")
    name = getattr(t, "__name__", str(t))
    names = {"str": L("texte", "text"), "int": L("entier", "integer"), "float": L("nombre", "number"),
             "bool": L("booléen", "boolean"), "Any": "–"}  # fmt: skip
    return names.get(name, name)


def _default(f) -> str:
    from pydantic_core import PydanticUndefined

    if f.is_required():
        return L("**requis**", "**required**")
    if f.default_factory is not None:
        v = f.default_factory()
        return "–" if v in ({}, [], None) or hasattr(type(v), "model_fields") else f"`{v}`"
    if f.default is None or f.default is PydanticUndefined:
        return "–"
    return f"`{f.default}`"


def yaml_reference() -> str:
    from garnison_core import models as M

    missing: list[str] = []
    seen: set[str] = set()
    out = [
        L("# Référence YAML", "# YAML reference"),
        "",
        L(
            "Généré depuis le code (`scripts/gen_reference.py`). Toutes les ressources commencent par :",
            "Generated from the code (`scripts/gen_reference.py`). Every resource starts with:",
        ),
        "",
        "```yaml",
        "apiVersion: garnison.dev/v1",
        "kind: Agent        # Agent | Tool | Secret | Policy",
        "metadata:",
        L("  name: mon-agent", "  name: my-agent"),
        "spec: …",
        "```",
        "",
    ]

    def table(cls, title: str) -> None:
        if cls.__name__ in seen:
            return
        seen.add(cls.__name__)
        out.extend(
            [
                f"### {title}",
                "",
                L(
                    "| Champ | Type | Défaut | Description |",
                    "| Field | Type | Default | Description |",
                ),
                "|---|---|---|---|",
            ]
        )
        nested = []
        for name, f in cls.model_fields.items():
            key = f"{cls.__name__}.{name}"
            desc = DESCRIPTIONS.get(key)
            if desc is None:
                missing.append(key)
                desc = ""
            desc = D(desc).replace("|", "\\|")
            out.append(f"| `{name}` | {_type(f.annotation)} | {_default(f)} | {desc} |")
            for t in [f.annotation, *typing.get_args(f.annotation)]:
                for inner in [t, *typing.get_args(t)]:
                    if isinstance(inner, type) and issubclass(inner, M.Strict):
                        nested.append((inner, f"{title}.{name}"))
        out.append("")
        for inner, path in nested:
            table(inner, path)

    for kind, spec in (("Agent", M.AgentSpec), ("Tool", M.ToolSpec), ("Secret", M.SecretSpec),
                       ("Policy", M.PolicySpec)):  # fmt: skip
        out.extend([f"## {kind}", ""])
        table(spec, f"{kind.lower()}.spec")
    out.extend([L("## metadata (toutes les ressources)", "## metadata (every resource)"), ""])
    table(M.Metadata, "metadata")
    if missing:
        sys.exit("Champs sans description dans scripts/gen_reference.py : " + ", ".join(missing))
    return "\n".join(out).rstrip() + "\n"


def cli_reference() -> str:
    """Depuis la structure des commandes (Click), pas depuis l'aide affichée : le rendu de Rich
    dépend du terminal, ce qui rendrait la vérification instable en CI."""
    import typer
    from garnison_cli.main import app

    root = typer.main.get_command(app)
    out = [
        L("# Référence de la CLI", "# CLI reference"),
        "",
        L(
            "Généré depuis le code. `gsn` est l'alias court de `garnison`.",
            "Generated from the code. `gsn` is the short alias of `garnison`.",
        ),
        "",
    ]

    def is_arg(p) -> bool:
        return getattr(p, "param_type_name", "") == "argument"

    def opt_row(p) -> str:
        if is_arg(p):
            name = f"`{p.name.upper()}`"
        else:
            name = ", ".join(f"`{o}`" for o in p.opts + p.secondary_opts)
        help_ = (getattr(p, "help", None) or "").replace("|", "\\|").replace("\n", " ")
        default = ""
        shown = not is_arg(p) and not getattr(p, "is_flag", False)
        if shown and p.default not in (None, "", [], ()) and not callable(p.default):
            default = f"`{p.default}`"
        required = L(" (requis)", " (required)") if p.required else ""
        return f"| {name}{required} | {help_} | {default} |"

    def walk(cmd, path: list[str]) -> None:
        if path:
            doc = (cmd.help or "").strip().split("\n\n")[0].replace("\n", " ")
            out.extend([f"## gsn {' '.join(path)}", "", doc, ""])
            params = [
                p for p in cmd.params if p.name not in ("help",) and not getattr(p, "hidden", False)
            ]
            if params:
                out.extend(
                    [
                        L(
                            "| Argument / option | Rôle | Défaut |",
                            "| Argument / option | Role | Default |",
                        ),
                        "|---|---|---|",
                    ]
                )
                out.extend(opt_row(p) for p in params)
                out.append("")
        if hasattr(cmd, "commands"):
            for name in sorted(cmd.commands):
                sub = cmd.commands[name]
                if not getattr(sub, "hidden", False):
                    walk(sub, [*path, name])

    walk(root, [])
    return "\n".join(out).rstrip() + "\n"


def api_reference() -> str:
    from garnison_core.api import create_app
    from garnison_core.settings import Settings

    app = create_app(
        Settings(database_url="postgresql+psycopg://x@localhost/x", admin_token="t" * 32), None
    )
    rows, missing = [], []
    for r in app.routes:
        methods = sorted((getattr(r, "methods", None) or set()) - {"HEAD"})
        if not methods or not r.path.startswith("/v1"):
            continue
        raw = (getattr(r, "endpoint", None).__doc__ or "").strip().split("\n\n")[0]
        doc = [" ".join(line.strip() for line in raw.splitlines())] if raw else []
        key = f"{' '.join(methods)} {r.path}"
        if not doc:
            doc = [ROUTES[key]] if key in ROUTES else []
        if not doc:
            missing.append(key)
        who = "agent" if r.path.startswith("/v1/agent/") else "admin"
        if r.path in ("/v1/session",):
            who = "public"
        if r.path.startswith(("/v1/agents/{name}/invoke", "/v1/invocations", "/v1/chat")):
            who = L("admin ou clé API", "admin or API key")
        desc = D(doc[0] if doc else "").replace("|", "\\|")
        rows.append(f"| {', '.join(methods)} | `{r.path}` | {who} | {desc} |")
    if missing:
        sys.exit("Routes sans description dans scripts/gen_reference.py : " + ", ".join(missing))
    head = L(
        "# Référence de l'API\n\nGénéré depuis le code. Spécification OpenAPI complète et interactive : "
        "`/docs` sur ton serveur.\n\nAuthentification : `Authorization: Bearer <jeton admin>`, "
        "clé API `gsk.…` (invocation), jeton d'agent (routes `/v1/agent/…`, réservées au runtime), "
        "ou session du tableau de bord.\n\n| Méthode | Chemin | Accès | Rôle |\n|---|---|---|---|\n",
        "# API reference\n\nGenerated from the code. Full, interactive OpenAPI specification: "
        "`/docs` on your server.\n\nAuthentication: `Authorization: Bearer <admin token>`, "
        "API key `gsk.…` (invocation), agent token (`/v1/agent/…` routes, reserved for the runtime), "
        "or a dashboard session.\n\n| Method | Path | Access | Role |\n|---|---|---|---|\n",
    )
    return head + "\n".join(rows) + "\n"


def pages_for(lang: str) -> dict[str, str]:
    """Les trois pages dans une langue (sous-processus : la CLI lit sa langue au chargement)."""
    env = {**os.environ, "GARNISON_LANG": lang}
    out = subprocess.run([sys.executable, __file__, "--emit"], env=env, capture_output=True,
                         text=True, check=True)  # fmt: skip
    return json.loads(out.stdout)


def main() -> None:
    if "--emit" in sys.argv:
        print(
            json.dumps({"yaml": yaml_reference(), "cli": cli_reference(), "api": api_reference()})
        )
        return
    pages = {}
    for lang, suffix in (
        ("en", ".md"),
        ("fr", ".fr.md"),
    ):  # anglais par défaut (mkdocs-static-i18n)
        for name, content in pages_for(lang).items():
            pages[name + suffix] = content
    OUT.mkdir(parents=True, exist_ok=True)
    stale = []
    for name, content in pages.items():
        path = OUT / name
        if "--check" in sys.argv:
            if not path.exists() or path.read_text() != content:
                stale.append(name)
        else:
            path.write_text(content)
            print(f"écrit : {path.relative_to(ROOT)}")
    if stale:
        sys.exit(f"Référence pas à jour : {', '.join(stale)} (python scripts/gen_reference.py)")


if __name__ == "__main__":
    main()
