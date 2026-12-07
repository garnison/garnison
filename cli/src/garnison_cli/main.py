import functools
import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml
from garnison_core import API_VERSION, __version__
from garnison_core.i18n import tr
from garnison_core.models import Agent
from garnison_core.validation import Report, validate_paths, validate_text

from . import config, lang
from .client import ApiError, GarnisonClient, Unreachable
from .output import KIND_ALIASES, KIND_TO_PLURAL, PLURAL_TO_KIND, age, grid, table

app = typer.Typer(
    help="Garnison — le plan de contrôle souverain pour agents IA.",
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)
config_app = typer.Typer(help="Gère les contextes de connexion (~/.garnison/config).")
app.add_typer(config_app, name="config")
secret_app = typer.Typer(help="Gère les secrets chiffrés (valeurs jamais réaffichées).")
app.add_typer(secret_app, name="secret")
apikey_app = typer.Typer(help="Clés API des clients qui invoquent des agents (n8n, scripts…).")
app.add_typer(apikey_app, name="apikey")
set_app = typer.Typer(help="Modifie un réglage d'un agent vivant, sans le redéployer.")
app.add_typer(set_app, name="set")
template_app = typer.Typer(
    help="Catalogue d'agents prêts à l'emploi : lister, vérifier, installer."
)
app.add_typer(template_app, name="template")

# Remplaçable dans les tests pour brancher un client sur une application en mémoire.
client_factory: Callable[[config.Context], GarnisonClient] = GarnisonClient


class State:
    context: str | None = None


state = State()


# --- Utilitaires -----------------------------------------------------------------------


def fail(message: str, hint: str | None = None, code: int = 1) -> None:
    typer.secho(f"erreur : {message}", fg=typer.colors.RED, bold=True, err=True)
    if hint:
        typer.echo(f"  → {hint}", err=True)
    raise typer.Exit(code)


def handle_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except config.ConfigError as exc:
            fail(str(exc), exc.hint)
        except Unreachable as exc:
            fail(
                str(exc),
                "Vérifie l'URL du contexte (gsn config get-contexts) et que le serveur tourne.",
            )
        except ApiError as exc:
            if exc.issues:
                _print_server_issues(exc.issues)
            hint = exc.hint
            if exc.status == 401:
                hint = "Jeton refusé : gsn config set-context <nom> --token <jeton>."
            fail(str(exc), hint)

    return wrapper


def client() -> GarnisonClient:
    return client_factory(config.resolve(state.context))


def resolve_kind(kind: str, name: str | None) -> tuple[str, str | None]:
    if "/" in kind and name is None:
        kind, name = kind.split("/", 1)
    plural = KIND_ALIASES.get(kind.lower())
    if plural is None:
        fail(f"Type de ressource inconnu : `{kind}`.", "Types : agents, tools, secrets, policies.")
    return plural, name or None


def _print_issue_block(head: str, message: str, hint: str | None, error: bool) -> None:
    typer.secho(head, fg=typer.colors.RED if error else typer.colors.YELLOW, bold=True, err=True)
    typer.echo(f"  {message}", err=True)
    if hint:
        typer.echo(f"  → {hint}", err=True)
    typer.echo("", err=True)


def _print_issues(report: Report) -> None:
    for issue in report.issues:
        head, *_ = issue.format().split("\n")
        _print_issue_block(head, issue.message, issue.hint, issue.severity == "error")


def _print_server_issues(issues: list[dict[str, Any]]) -> None:
    for i in issues:
        where = f"{i['source']}:{i['line']}" if i.get("line") else i["source"]
        mark = tr("erreur") if i["severity"] == "error" else tr("attention")
        head = f"{where}  {mark}" + (f"  {i['path']}" if i.get("path") else "")
        _print_issue_block(head, i["message"], i.get("hint"), i["severity"] == "error")


def _validate(files: list[str]) -> Report:
    if files == ["-"]:
        return validate_text(sys.stdin.read(), "<stdin>", Path.cwd())
    return validate_paths([Path(f) for f in files])


class _BlockDumper(yaml.SafeDumper):
    """Écrit les textes multilignes (prompts) en bloc `|`, lisible."""


def _str_presenter(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_BlockDumper.add_representer(str, _str_presenter)


def to_yaml(data: Any) -> str:
    return yaml.dump(data, Dumper=_BlockDumper, sort_keys=False, allow_unicode=True).rstrip()


def _dump(data: Any, fmt: str) -> None:
    if fmt == "json":
        typer.echo(json.dumps(data, indent=2, ensure_ascii=False))
    else:
        typer.echo(to_yaml(data))


FileOpt = Annotated[
    list[str],
    typer.Option(
        "--filename", "-f", help="Fichier ou dossier YAML (répétable). `-` : entrée standard."
    ),
]
OutputOpt = Annotated[
    str, typer.Option("--output", "-o", help="Format : table, wide, json ou yaml.")
]


# --- Commandes générales ---------------------------------------------------------------


@app.callback()
def main(
    context: Annotated[
        str | None,
        typer.Option("--context", "-c", help="Contexte à utiliser (sinon le contexte courant)."),
    ] = None,
) -> None:
    """Garnison — le plan de contrôle souverain pour agents IA."""
    state.context = context


@app.command()
@handle_errors
def version(
    server: Annotated[bool, typer.Option("--server", help="Interroge aussi le serveur.")] = False,
) -> None:
    """Affiche la version de Garnison."""
    typer.echo(f"garnison {__version__} ({API_VERSION})")
    if server:
        c = client()
        info = c.health()
        typer.echo(f"serveur  {info.get('version')} — {c.ctx.url} (base : {info.get('database')})")


@app.command()
def validate(
    files: FileOpt,
    strict: Annotated[
        bool, typer.Option("--strict", help="Les avertissements comptent comme des erreurs.")
    ] = False,
) -> None:
    """Valide des manifestes sans rien envoyer au serveur."""
    report = _validate(files)
    _print_issues(report)
    for doc in report.documents:
        res = doc.resource
        if res is not None and doc.error_count == 0:
            typer.secho(f"✓ {doc.source}  {res.kind}/{res.metadata.name}", fg=typer.colors.GREEN)
    n_ok = sum(1 for d in report.documents if d.resource is not None and d.error_count == 0)
    n_err, n_warn = len(report.errors), len(report.warnings)
    summary = tr(
        "{0} ressource(s) valide(s), {1} erreur(s), {2} avertissement(s)", n_ok, n_err, n_warn
    )
    typer.secho(summary, fg=typer.colors.RED if n_err else typer.colors.GREEN, bold=True)
    if not report.ok or (strict and report.warnings):
        raise typer.Exit(code=1)


@app.command()
@handle_errors
def apply(
    files: FileOpt,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Valide côté serveur sans rien enregistrer.")
    ] = False,
    output: Annotated[str | None, typer.Option("--output", "-o", help="json ou yaml.")] = None,
) -> None:
    """Envoie l'état voulu au plan de contrôle (création ou mise à jour)."""
    report = _validate(files)
    if report.issues:
        _print_issues(report)
    if not report.ok:
        fail(f"{len(report.errors)} erreur(s) de validation : rien n'a été envoyé.")

    manifests: list[dict[str, Any]] = []
    for doc in report.documents:
        res = doc.resource
        if res is None:
            continue
        manifest = res.model_dump(mode="json")
        if isinstance(res, Agent) and res.spec.prompt.file:
            # Le serveur ne voit pas nos fichiers : le prompt part en ligne.
            path = ((doc.base_dir or Path.cwd()) / res.spec.prompt.file).expanduser()
            manifest["spec"]["prompt"] = {"file": None, "text": path.read_text(encoding="utf-8")}
        manifests.append(manifest)

    result = client().apply(manifests, dry_run=dry_run)
    if output in ("json", "yaml"):
        _dump(result, output)
        return
    suffix = " (dry run)" if result.get("dryRun") else ""
    for r in result["results"]:
        typer.echo(f"{r['kind'].lower()}/{r['name']} {r['action']}{suffix}")


@app.command()
@handle_errors
def get(
    kind: Annotated[str, typer.Argument(help="agents, tools, secrets, policies (ou agent/nom).")],
    name: Annotated[str | None, typer.Argument(help="Nom d'une ressource.")] = None,
    selector: Annotated[
        str | None, typer.Option("--selector", "-l", help="Filtre de labels : cle=valeur,…")
    ] = None,
    output: OutputOpt = "table",
    show_labels: Annotated[
        bool, typer.Option("--show-labels", help="Ajoute une colonne LABELS.")
    ] = False,
) -> None:
    """Liste des ressources, ou une ressource par son nom (aussi : `gsn get runs`)."""
    if kind.lower() in ("run", "runs"):
        _get_runs(name, selector, output)
        return
    plural, name = resolve_kind(kind, name)
    c = client()
    if name:
        item = c.get(plural, name)
        rows = [item]
    else:
        rows = c.list(plural, selector)
    if output in ("json", "yaml"):
        if name:
            _dump(rows[0]["manifest"], output)
        else:
            _dump({"kind": f"{PLURAL_TO_KIND[plural]}List", "items": rows}, output)
        return
    if output not in ("table", "wide"):
        fail(f"Format de sortie inconnu : `{output}`.", "Formats : table, wide, json, yaml.")
    if not rows:
        typer.echo(f"Aucune ressource de type {PLURAL_TO_KIND[plural]}.", err=True)
        return
    typer.echo(table(plural, rows, show_labels=show_labels, wide=output == "wide"))


def _get_runs(agent: str | None, selector: str | None, output: str) -> None:
    from .output import runs_table

    rows = client().list_runs(agent=agent)
    if output in ("json", "yaml"):
        _dump({"kind": "RunList", "items": rows}, output)
    elif not rows:
        typer.echo("Aucun run." + (f" (agent/{agent})" if agent else ""), err=True)
    else:
        typer.echo(runs_table(rows))


@app.command()
@handle_errors
def describe(
    kind: Annotated[str, typer.Argument(help="agents, tools, secrets, policies (ou agent/nom).")],
    name: Annotated[str | None, typer.Argument(help="Nom de la ressource.")] = None,
) -> None:
    """Affiche le détail d'une ressource : statut, métadonnées et spécification."""
    plural, name = resolve_kind(kind, name)
    if not name:
        fail("Précise le nom de la ressource.", f"gsn describe {plural} <nom>")
    item = client().get(plural, name)
    manifest = item["manifest"]
    labels = ", ".join(f"{k}={v}" for k, v in item["labels"].items()) or "-"
    lines = [
        ("Nom", item["name"]),
        ("Type", item["kind"]),
        ("Labels", labels),
        ("Description", manifest["metadata"].get("description") or "-"),
        ("Génération", str(item["generation"])),
        ("Créé", f"{item['createdAt']} (il y a {age(item['createdAt'])})"),
        ("Modifié", f"{item['updatedAt']} (il y a {age(item['updatedAt'])})"),
    ]
    width = max(len(k) for k, _ in lines) + 2
    for key, value in lines:
        typer.echo(f"{key + ':':<{width}}{value}")
    status = item.get("status")
    if status:
        typer.echo("Statut:")
        typer.echo(f"  Phase:    {status['phase']}")
        typer.echo(f"  Raison:   {status.get('reason') or '-'}")
        typer.echo(f"  Depuis:   {status.get('since') or '-'} (il y a {age(status.get('since'))})")
    budget = item.get("budget")
    if budget:
        from .output import eur

        typer.echo("Budget du jour:")
        typer.echo(f"  Dépensé:  {eur(budget['spentTodayEur'])}")
        typer.echo(f"  Plafond:  {eur(budget['maxCostPerDayEur'])} ({budget['source']})")
        if budget.get("pausedUntil"):
            typer.echo(f"  Reprise:  {budget['pausedUntil']}")
    if item.get("effective"):
        _describe_effective(item["effective"])
    if item.get("risk"):
        r = item["risk"]
        typer.echo(f"Risque: {r['grade']} ({r['points']} points)")
        for d in r["details"]:
            typer.echo(f"  +{d['points']:<3} {d['reason']}")
    if plural == "tools":
        _describe_tool_catalog(name)
    typer.echo("Spec:")
    spec = to_yaml(manifest["spec"])
    typer.echo("\n".join("  " + line for line in spec.splitlines()))


def _describe_effective(eff: dict[str, Any]) -> None:
    typer.echo("Droits effectifs:")
    typer.echo(f"  Policies:   {', '.join(eff['policies']) or 'aucune'}")
    m, n = eff["model"], eff["network"]
    typer.echo(
        f"  Modèle:     {m['name']} — {'refusé : ' + m['refusal'] if m['refusal'] else 'autorisé'}"
    )
    typer.echo(
        f"  Réseau:     {n['mode']} — {'refusé : ' + n['refusal'] if n['refusal'] else 'autorisé'}"
    )
    tools = eff.get("tools") or []
    typer.echo("  Outils:" + ("     aucun" if not tools else ""))
    for t in tools:
        line = f"    {t['tool']:<14} {', '.join(t['allowed']) or '(aucune action)'}"
        if t.get("problem"):
            line += f" — {t['problem']}"
        for action, why in (t.get("denied") or {}).items():
            line += f" — {action} refusé ({why})"
        typer.echo(line)


def _describe_tool_catalog(name: str) -> None:
    try:
        cat = client().tool_catalog(name)
    except ApiError as exc:
        typer.echo(f"Catalogue:     indisponible ({exc})")
        return
    if cat.get("actions") is None:
        typer.echo(f"Catalogue:     indisponible ({cat.get('error')})")
    else:
        typer.echo(f"Actions exposées par le serveur ({len(cat['actions'])}):")
        for a in cat["actions"]:
            desc = (a.get("description") or "").strip().splitlines()
            typer.echo(f"  {a['name']:<24} {desc[0][:70] if desc else ''}".rstrip())
    access = cat.get("access") or []
    typer.echo("Agents:" + ("" if access else "        aucun agent ne demande cet outil"))
    for a in access:
        mark = "autorisé" if a["allowed"] else f"refusé ({a['reason']})"
        typer.echo(f"  {a['agent']:<20} {', '.join(a['actions'])} — {mark}")


@app.command()
@handle_errors
def delete(
    kind: Annotated[
        str | None, typer.Argument(help="agents, tools, secrets, policies (ou agent/nom).")
    ] = None,
    names: Annotated[list[str] | None, typer.Argument(help="Nom(s) des ressources.")] = None,
    files: Annotated[
        list[str] | None,
        typer.Option(
            "--filename", "-f", help="Supprime les ressources décrites dans ces fichiers."
        ),
    ] = None,
) -> None:
    """Supprime des ressources, par nom ou d'après des manifestes."""
    targets: list[tuple[str, str]] = []
    if files:
        report = _validate(files)
        if not report.ok:
            _print_issues(report)
            fail("Manifestes invalides : rien n'a été supprimé.")
        targets = [(KIND_TO_PLURAL[r.kind], r.metadata.name) for r in report.resources]
    elif kind:
        plural, first = resolve_kind(kind, None)
        rest = list(names or [])
        all_names = ([first] if first else []) + rest
        if not all_names:
            fail("Précise au moins un nom.", f"gsn delete {plural} <nom> [<nom>…]")
        targets = [(plural, n) for n in all_names]
    else:
        fail("Précise un type et un nom, ou -f <fichier>.", "gsn delete agent sentinelle")

    c = client()
    failed = 0
    for plural, name in targets:
        label = f"{PLURAL_TO_KIND[plural].lower()}/{name}"
        try:
            c.delete(plural, name)
            typer.echo(f"{label} deleted")
        except ApiError as exc:
            if exc.status != 404:
                raise
            failed += 1
            typer.secho(f"{label} introuvable", fg=typer.colors.YELLOW, err=True)
    if failed:
        raise typer.Exit(1)


# --- Contextes -------------------------------------------------------------------------


@config_app.command("set-context")
@handle_errors
def set_context(
    name: Annotated[str, typer.Argument(help="Nom du contexte, par exemple `moses`.")],
    url: Annotated[
        str | None, typer.Option("--url", help="URL de l'API, par exemple http://hote:8740.")
    ] = None,
    token: Annotated[str | None, typer.Option("--token", help="Jeton d'administration.")] = None,
    use: Annotated[bool, typer.Option("--use", help="En faire le contexte courant.")] = False,
) -> None:
    """Crée ou modifie un contexte."""
    data = config.load()
    ctx = dict(data["contexts"].get(name) or {})
    if url:
        if not url.startswith(("http://", "https://")):
            fail(f"URL invalide : `{url}`.", "Elle doit commencer par http:// ou https://.")
        ctx["url"] = url.rstrip("/")
    if token:
        ctx["token"] = token
    if not ctx.get("url") or not ctx.get("token"):
        fail("Un nouveau contexte demande --url et --token.")
    data["contexts"][name] = ctx
    if use or not data.get("current-context"):
        data["current-context"] = name
    path = config.save(data)
    current = " (courant)" if data["current-context"] == name else ""
    typer.echo(f"Contexte `{name}` enregistré{current} dans {path}.")


@config_app.command("use-context")
@handle_errors
def use_context(name: Annotated[str, typer.Argument(help="Nom du contexte.")]) -> None:
    """Change le contexte courant."""
    data = config.load()
    if name not in data["contexts"]:
        fail(
            f"Contexte `{name}` introuvable.",
            f"Contextes : {', '.join(data['contexts']) or 'aucun'}.",
        )
    data["current-context"] = name
    config.save(data)
    typer.echo(f"Contexte courant : {name}.")


@config_app.command("get-contexts")
@handle_errors
def get_contexts() -> None:
    """Liste les contextes."""
    data = config.load()
    if not data["contexts"]:
        typer.echo("Aucun contexte. gsn config set-context <nom> --url … --token … --use", err=True)
        return
    width = max(len(n) for n in data["contexts"])
    typer.echo(f"   {'NOM':<{width}}   URL")
    for name, ctx in data["contexts"].items():
        mark = "*" if name == data["current-context"] else " "
        typer.echo(f"{mark}  {name:<{width}}   {ctx.get('url', '-')}")
    if config.is_too_open(config.config_path()):
        typer.secho(
            f"attention : {config.config_path()} est lisible par d'autres (chmod 600).",
            fg=typer.colors.YELLOW,
            err=True,
        )


@config_app.command("current-context")
@handle_errors
def current_context() -> None:
    """Affiche le contexte courant."""
    ctx = config.resolve(state.context)
    typer.echo(f"{ctx.name}  {ctx.url}")


@config_app.command("delete-context")
@handle_errors
def delete_context(name: Annotated[str, typer.Argument(help="Nom du contexte.")]) -> None:
    """Supprime un contexte."""
    data = config.load()
    if data["contexts"].pop(name, None) is None:
        fail(f"Contexte `{name}` introuvable.")
    if data["current-context"] == name:
        data["current-context"] = next(iter(data["contexts"]), None)
    config.save(data)
    typer.echo(f"Contexte `{name}` supprimé.")


# --- Runs ------------------------------------------------------------------------------

FINAL = ("succeeded", "failed", "cancelled")
LEVEL_COLORS = {"warn": typer.colors.YELLOW, "error": typer.colors.RED}


def _print_event(e: dict[str, Any]) -> None:
    ts = (e.get("ts") or "")[11:19]
    color = LEVEL_COLORS.get(e.get("level", "info"))
    typer.secho(f"{ts}  {e['message']}", fg=color)


def _print_result(run: dict[str, Any]) -> None:
    status = run["status"]
    color = typer.colors.GREEN if status == "succeeded" else typer.colors.RED
    usage = run["usage"]
    typer.secho(
        f"--- run #{run['id']} {status} — {usage['inputTokens'] + usage['outputTokens']} tokens, "
        f"{usage['toolCalls']} appel(s) d'outils",
        fg=color,
        bold=True,
    )
    if run.get("output"):
        typer.echo(run["output"])
    if run.get("error"):
        typer.secho(run["error"], fg=typer.colors.RED)


def _print_gateway_calls(c: GarnisonClient, run_id: int) -> None:
    try:
        calls = c.tool_calls(run=run_id, limit=200)
    except ApiError:
        return
    if not calls:
        return
    refused = sum(1 for x in calls if not x["allowed"])
    typer.secho(
        f"--- passerelle MCP : {len(calls)} appel(s), {refused} refusé(s)",
        fg=typer.colors.YELLOW if refused else None,
    )
    for x in reversed(calls):
        mark = "✓" if x["allowed"] else "✗"
        line = f"{(x['ts'] or '')[11:19]}  {mark} {x['tool']}.{x['action']}"
        if not x["allowed"]:
            line += f" — refusé ({x.get('reason') or x['httpStatus']})"
        typer.secho(line, fg=None if x["allowed"] else typer.colors.RED)


def _follow(c: GarnisonClient, run_id: int, follow: bool, poll: float = 2.0) -> dict[str, Any]:
    import time

    after = 0
    while True:
        page = c.run_events(run_id, after)
        for e in page["items"]:
            _print_event(e)
            after = e["id"]
        run = page["run"]
        if run["status"] in FINAL or not follow:
            if run["status"] in FINAL:
                _print_gateway_calls(c, run_id)
                _print_result(run)
            elif not page["items"]:
                typer.echo(f"Run #{run_id} : {run['status']} (aucun événement pour l'instant).")
            return run
        time.sleep(poll)


@app.command()
@handle_errors
def run(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent à déclencher.")],
    input: Annotated[
        str | None, typer.Option("--input", "-i", help="Consigne pour ce run (sinon sa tâche).")
    ] = None,
    follow: Annotated[
        bool, typer.Option("--follow", "-f", help="Suit le run jusqu'à la fin.")
    ] = False,
) -> None:
    """Déclenche un run d'agent tout de suite."""
    c = client()
    r = c.start_run(agent, input)
    typer.echo(f"run #{r['id']} créé pour agent/{agent} ({r['status']})")
    if follow:
        final = _follow(c, r["id"], follow=True)
        if final["status"] != "succeeded":
            raise typer.Exit(1)


@app.command()
@handle_errors
def logs(
    target: Annotated[
        str, typer.Argument(help="Nom d'agent (dernier run) ou numéro de run (#12 ou 12).")
    ],
    follow: Annotated[
        bool, typer.Option("--follow", "-f", help="Suit le run jusqu'à la fin.")
    ] = False,
) -> None:
    """Affiche les événements et le résultat d'un run."""
    c = client()
    ident = target.lstrip("#")
    if ident.isdigit():
        run_id = int(ident)
    else:
        runs = c.list_runs(agent=target, limit=1)
        if not runs:
            fail(f"Aucun run pour agent/{target}.", f"gsn run {target} pour en déclencher un.")
        run_id = runs[0]["id"]
    _follow(c, run_id, follow)


@app.command()
@handle_errors
def cancel(run_id: Annotated[str, typer.Argument(help="Numéro du run en attente.")]) -> None:
    """Annule un run qui n'a pas encore démarré."""
    r = client().cancel_run(int(run_id.lstrip("#")))
    typer.echo(f"run #{r['id']} {r['status']}")


def _bench_table(b: dict[str, Any]) -> str:
    head = ("MODÈLE", "RÉSULTAT", "COÛT", "LATENCE", "TOKENS", "OUTILS", "DÉTAIL")
    rows = []
    for r in b["results"]:
        ok = {True: "réussi", False: "échec", None: r["status"]}[r["success"]]
        star = "★ " if r["model"] == b.get("winner") else "  "
        lat = (
            f"{r['latencyMs'] / 1000:.1f} s".replace(".", ",")
            if r["latencyMs"] is not None
            else "-"
        )
        cost = f"{r['costEur']:.4f} €".replace(".", ",")
        rows.append((star + r["model"], ok, cost, lat, str(r["tokens"]), str(r["toolCalls"]),
                     "" if r["success"] else (r["reason"] or "")[:50]))  # fmt: skip
    widths = [max(len(x[i]) for x in [head, *rows]) for i in range(len(head))]
    return "\n".join("   ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip()
                     for row in [head, *rows])  # fmt: skip


@app.command()
@handle_errors
def bench(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent qui fait la tâche.")],
    models: Annotated[
        str,
        typer.Option(
            "--models",
            help="Modèles séparés par des virgules, ex. ollama/qwen2.5:3b,anthropic/claude-haiku-5-5.",
        ),
    ],
    task: Annotated[
        Path,
        typer.Option(
            "--task",
            help="Fichier YAML : input, et expect (contains, notContains, regex, maxToolCalls).",
        ),
    ],
    json_out: Annotated[
        Path | None, typer.Option("--json", help="Écrit les résultats en JSON dans ce fichier.")
    ] = None,
    wait: Annotated[
        bool, typer.Option("--wait/--no-wait", help="Attend la fin et affiche le tableau.")
    ] = True,
    timeout: Annotated[int, typer.Option("--timeout", help="Attente maximale (secondes).")] = 3600,
) -> None:
    """Fait faire la même tâche à plusieurs modèles et désigne le moins cher qui réussit."""
    import time

    try:
        spec = yaml.safe_load(task.read_text())
    except (OSError, yaml.YAMLError) as exc:
        fail(f"Tâche illisible ({task}) : {exc}")
    refs = [m.strip() for m in models.split(",") if m.strip()]
    c = client()
    b = c.start_bench(agent, refs, spec)
    typer.echo(
        f"banc #{b['id']} : {len(b['results'])} run(s) en file ({', '.join('#' + str(r['runId']) for r in b['results'])})"
    )
    if wait:
        deadline = time.monotonic() + timeout
        seen = 0
        while not b["done"] and time.monotonic() < deadline:
            time.sleep(3)
            b = c.get_bench(b["id"])
            done = sum(1 for r in b["results"] if r["success"] is not None)
            if done != seen:
                seen = done
                typer.echo(f"  {done}/{len(b['results'])} terminé(s)", err=True)
        typer.echo(_bench_table(b))
        if b["done"]:
            typer.echo(
                f"\nLe moins cher qui réussit : {b['winner']}"
                if b["winner"]
                else "\nAucun modèle n'a réussi."
            )
        else:
            typer.echo(
                f"\nPas fini après {timeout} s : gsn bench --no-wait, puis l'onglet Bancs du tableau de bord."
            )
    if json_out:
        json_out.write_text(json.dumps(b, ensure_ascii=False, indent=2))
        typer.echo(f"résultats écrits dans {json_out}")


@set_app.command("model")
@handle_errors
def set_model(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent.")],
    model: Annotated[
        str | None,
        typer.Argument(
            help="fournisseur/modèle, ex. ollama/qwen2.5:3b ou anthropic/claude-sonnet-5-5."
        ),
    ] = None,
    secret: Annotated[
        str | None,
        typer.Option("--secret", help="Secret de la clé (sinon : héritée du même fournisseur)."),
    ] = None,
    base_url: Annotated[
        str | None, typer.Option("--base-url", help="URL du fournisseur (Ollama, vLLM).")
    ] = None,
    reset: Annotated[bool, typer.Option("--reset", help="Revient au modèle du manifeste.")] = False,
) -> None:
    """Change le modèle d'un agent au tour suivant, sans recréer son conteneur."""
    if reset == (model is not None):
        fail("Indique un modèle (fournisseur/modèle), ou --reset.")
    ref: Any = None
    if model is not None:
        provider, sep, name = model.partition("/")
        if not sep or not name:
            fail("Forme attendue : fournisseur/modèle (ex. ollama/qwen2.5:3b).")
        ref = {"provider": provider, "name": name}
        if secret:
            ref["secretRef"] = secret
        if base_url:
            ref["baseUrl"] = base_url
    r = client().set_model(agent, ref)
    if r["override"]:
        typer.echo(
            f"agent/{agent} : {r['model']} (au lieu de {r['declared']}), dès le prochain appel"
        )
    else:
        typer.echo(f"agent/{agent} : {r['model']} (modèle du manifeste)")


@template_app.command("list")
@handle_errors
def template_list(
    json_: Annotated[bool, typer.Option("--json", help="Sortie JSON.")] = False,
) -> None:
    """Liste les templates du serveur, installés ou non, et leurs prérequis."""
    items = client().templates()
    if json_:
        typer.echo(json.dumps(items, ensure_ascii=False, indent=2))
        return
    rows = []
    for t in items:
        state = "installé" if t["installed"] else ""
        need = ", ".join(t["missingSecrets"]) if t["missingSecrets"] else ""
        rows.append([t["name"], t["category"], t["model"] or "", state, need, t["summary"]])
    typer.echo(grid(["NOM", "CATÉGORIE", "MODÈLE", "ÉTAT", "SECRETS MANQUANTS", "RÉSUMÉ"], rows))


@template_app.command("check")
def template_check(
    paths: Annotated[list[Path], typer.Argument(help="Dossier(s) de template, ou templates/.")],
) -> None:
    """Vérifie des templates (fiche, README, réglages, manifestes) sans serveur : pour la CI."""
    from garnison_core import templates as T

    dirs: list[Path] = []
    for p in paths:
        if (p / "template.yaml").exists():
            dirs.append(p)
        elif p.is_dir():
            dirs += [d for d in sorted(p.iterdir()) if d.is_dir()]
        else:
            fail(f"{p} : dossier introuvable.")
    bad = 0
    for d in dirs:
        try:
            t = T.load(d)
            report = T.validate(t)
        except T.TemplateError as exc:
            typer.secho(f"✗ {exc}", fg=typer.colors.RED)
            bad += 1
            continue
        problems = [i for i in report.errors]
        agents = [n for k, n in t.resources if k == "Agent"]
        if not agents:
            problems.append(None)
        if problems:
            bad += 1
            _print_issues(report)
            if not agents:
                typer.secho(f"✗ {t.name} : aucun Agent dans manifests.yaml.", fg=typer.colors.RED)
        else:
            res = ", ".join(f"{k}/{n}" for k, n in t.resources)
            typer.secho(f"✓ {t.name}  {res}", fg=typer.colors.GREEN)
    if bad:
        typer.secho(
            f"{bad} template(s) invalide(s) sur {len(dirs)}", fg=typer.colors.RED, bold=True
        )
        raise typer.Exit(code=1)
    typer.secho(f"{len(dirs)} template(s) valide(s)", fg=typer.colors.GREEN, bold=True)


@template_app.command("install")
@handle_errors
def template_install(
    name: Annotated[str, typer.Argument(help="Nom d'un template du serveur, ou dossier local.")],
    sets: Annotated[
        list[str] | None, typer.Option("--set", help="Réglage NOM=valeur (répétable).")
    ] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Valide sans rien installer.")] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Remplace des ressources existantes du même nom.")
    ] = False,
) -> None:
    """Installe un template : `gsn template install veille-gitea --set GITEA_HOST=https://…`."""
    from garnison_core import templates as T

    try:
        params = T.parse_sets(sets or [])
        local = Path(name)
        if (local / "template.yaml").exists():
            t = T.load(local)
            docs = [d for d in yaml.safe_load_all(T.labeled(T.render(t, params), t.name)) if d]
            r = client().apply(docs, dry_run=dry_run)
            r["missingSecrets"] = []
            label = f"{t.name} (dossier local)"
        else:
            r = client().install_template(name, params, dry_run=dry_run, force=force)
            label = name
    except T.TemplateError as exc:
        fail(str(exc))
    for res in r["results"]:
        typer.echo(f"{res['kind'].lower()}/{res['name']} {res['action']}")
    prefix = "validé (rien installé)" if dry_run else "installé"
    typer.secho(f"template {label} : {prefix}", fg=typer.colors.GREEN, bold=True)
    for s in r.get("missingSecrets") or []:
        typer.secho(f"  secret à renseigner : gsn secret create {s}", fg=typer.colors.YELLOW)


@app.command()
@handle_errors
def pause(
    agent: Annotated[str | None, typer.Argument(help="Nom de l'agent.")] = None,
    all_: Annotated[
        bool, typer.Option("--all", help="Arrêt d'urgence : tous les agents, tout de suite.")
    ] = False,
    reason: Annotated[
        str | None, typer.Option("--reason", help="Motif (tracé dans l'audit).")
    ] = None,
) -> None:
    """Met un agent en pause : son conteneur est retiré, aucun run ne démarre."""
    if all_ == (agent is not None):
        fail("Indique un agent, ou --all pour l'arrêt d'urgence.")
    if all_:
        r = client().pause_all(reason)
        typer.secho(
            f"Arrêt d'urgence : {len(r['paused'])} agent(s) mis en pause, "
            f"{r['cancelledRuns']} run(s) en attente annulé(s). Les conteneurs sont retirés "
            "par le réconciliateur dans les secondes qui suivent.",
            fg=typer.colors.RED,
            bold=True,
        )
        for name in r["paused"]:
            typer.echo(f"agent/{name} paused")
        return
    r = client().pause(agent)
    typer.echo(f"agent/{agent} {r['phase']}")


@app.command()
@handle_errors
def resume(
    agent: Annotated[str | None, typer.Argument(help="Nom de l'agent.")] = None,
    all_: Annotated[bool, typer.Option("--all", help="Relance tous les agents en pause.")] = False,
    from_: Annotated[
        int | None,
        typer.Option("--from", help="Reprendre un run depuis ce checkpoint (gsn checkpoints)."),
    ] = None,
    run: Annotated[
        int | None,
        typer.Option("--run", help="Run à reprendre (défaut : le dernier avec checkpoint)."),
    ] = None,
) -> None:
    """Relance un agent en pause, ou reprend un run depuis un checkpoint (--from)."""
    if all_ == (agent is not None):
        fail("Indique un agent, ou --all.")
    if all_:
        if from_ is not None or run is not None:
            fail("--from et --run ne s'utilisent pas avec --all.")
        r = client().resume_all()
        typer.echo(f"{len(r['resumed'])} agent(s) relancé(s).")
        for name in r["resumed"]:
            typer.echo(f"agent/{name} pending")
        return
    r = client().resume(agent, from_=from_, run=run)
    if r.get("run"):
        typer.echo(
            f"run #{r['run']['id']} remis en file, "
            f"reprise depuis le checkpoint #{r['run']['resumeFrom']}"
        )
    typer.echo(f"agent/{agent} {r['phase']}")
    if r.get("warning"):
        typer.secho(f"attention : {r['warning']}", fg=typer.colors.YELLOW, err=True)


@app.command()
@handle_errors
def calls(
    agent: Annotated[str | None, typer.Option("--agent", "-a", help="Filtrer par agent.")] = None,
    denied: Annotated[bool, typer.Option("--denied", help="Seulement les appels refusés.")] = False,
    limit: Annotated[int, typer.Option("--limit", "-n", help="Nombre maximal d'appels.")] = 30,
) -> None:
    """Appels d'outils vus par la passerelle MCP (acceptés et refusés)."""
    rows = client().tool_calls(agent=agent, denied=denied, limit=limit)
    if not rows:
        typer.echo("Aucun appel d'outil.", err=True)
        return
    head = f"{'QUAND':<20} {'AGENT':<16} {'RUN':<6} {'OUTIL.ACTION':<34} RÉSULTAT"
    typer.echo(head)
    for x in rows:
        result = "ok" if x["allowed"] else f"refusé ({x.get('reason') or x['httpStatus']})"
        run = f"#{x['runId']}" if x.get("runId") else "-"
        typer.echo(
            f"{(x['ts'] or '')[:19].replace('T', ' '):<20} {x['agent']:<16} {run:<6} "
            f"{x['tool'] + '.' + x['action']:<34} {result}"
        )


# --- Secrets ---------------------------------------------------------------------------


def _read_secret_value(stdin: bool, from_env: str | None) -> str:
    import os

    if stdin and from_env:
        fail("Choisis --stdin ou --from-env, pas les deux.")
    if from_env:
        value = os.environ.get(from_env, "")
        if not value:
            fail(f"Variable `{from_env}` absente ou vide.")
        return value
    if stdin:
        value = sys.stdin.read().strip()
        if not value:
            fail("Aucune valeur reçue sur l'entrée standard.")
        return value
    return typer.prompt("Valeur", hide_input=True, confirmation_prompt="Confirme la valeur")


StdinOpt = Annotated[bool, typer.Option("--stdin", help="Lit la valeur sur l'entrée standard.")]
FromEnvOpt = Annotated[
    str | None,
    typer.Option("--from-env", help="Lit la valeur dans cette variable d'environnement."),
]


@secret_app.command("create")
@handle_errors
def secret_create(
    name: Annotated[str, typer.Argument(help="Nom du secret, par exemple `anthropic-key`.")],
    stdin: StdinOpt = False,
    from_env: FromEnvOpt = None,
    description: Annotated[str | None, typer.Option("--description", "-d")] = None,
) -> None:
    """Crée un secret et chiffre sa valeur dans Garnison (saisie masquée par défaut)."""
    r = client().put_secret(name, _read_secret_value(stdin, from_env), "create", description)
    typer.echo(
        f"secret/{name} créé (version {r['version']}). La valeur ne sera plus jamais affichée."
    )


@secret_app.command("rotate")
@handle_errors
def secret_rotate(
    name: Annotated[str, typer.Argument(help="Nom du secret.")],
    stdin: StdinOpt = False,
    from_env: FromEnvOpt = None,
) -> None:
    """Remplace la valeur d'un secret ; les passerelles l'utilisent aussitôt, sans redémarrage."""
    r = client().put_secret(name, _read_secret_value(stdin, from_env), "rotate")
    typer.echo(f"secret/{name} renouvelé (version {r['version']}).")


@secret_app.command("list")
@handle_errors
def secret_list() -> None:
    """Liste les secrets : source, version de la valeur, dernière rotation (jamais la valeur)."""
    rows = client().list("secrets")
    if not rows:
        typer.echo("Aucun secret.", err=True)
        return
    typer.echo(f"{'NOM':<20} {'SOURCE':<26} {'VALEUR':<12} {'ROTATION':<12} ÂGE")
    for r in rows:
        v = r.get("value")
        if r["source"] == "store":
            state_ = f"v{v['version']}" if v else "absente"
            rotated = age(v["rotatedAt"]) if v and v.get("rotatedAt") else "-"
        else:
            state_, rotated = "hors magasin", "-"
        typer.echo(
            f"{r['name']:<20} {r['source']:<26} {state_:<12} {rotated:<12} "
            f"{age(r.get('createdAt'))}"
        )


# --- Audit ------------------------------------------------------------------------------


def _local_time(iso: str) -> str:
    from datetime import datetime

    return datetime.fromisoformat(iso).astimezone().strftime("%d/%m %H:%M:%S")


@app.command()
@handle_errors
def audit(
    target: Annotated[
        str | None, typer.Argument(help="Nom d'un agent, ou `verify` pour vérifier la chaîne.")
    ] = None,
    since: Annotated[
        str, typer.Option("--since", "-s", help="Période : 24h, 7d, ou date ISO.")
    ] = "24h",
    kind: Annotated[
        str | None,
        typer.Option("--kind", "-k", help="Type d'événement : model, tool, run, resource…"),
    ] = None,
    run: Annotated[int | None, typer.Option("--run", help="Seulement ce run.")] = None,
    output: Annotated[str, typer.Option("--output", "-o", help="table, json ou csv.")] = "table",
    limit: Annotated[int, typer.Option("--limit", "-n")] = 1000,
) -> None:
    """Journal d'audit : qui a fait quoi, quand, pour combien (en ajout seul, chaîné)."""
    c = client()
    if target == "verify":
        r = c.audit_verify()
        if r["ok"]:
            typer.secho(
                f"Chaîne intacte : {r['checked']} événement(s) vérifié(s).", fg=typer.colors.GREEN
            )
            return
        fail(
            f"Chaîne rompue à l'événement #{r['brokenAt']} ({r['reason']}), "
            f"après {r['checked'] - 1} événement(s) intacts."
        )
    params = {"agent": target, "since": since, "kind": kind, "run": run, "limit": limit}
    if output == "csv":
        typer.echo(c.audit(**params, format="csv"), nl=False)
        return
    rows = c.audit(**params)
    if output == "json":
        _dump({"items": rows}, "json")
        return
    if not rows:
        typer.echo("Aucun événement sur la période.", err=True)
        return
    from .output import eur

    typer.echo(
        f"{'QUAND':<15} {'TYPE':<16} {'CIBLE':<30} {'RÉSULTAT':<8} {'COÛT':>11} {'DURÉE':>7}  RUN"
    )
    # L'ordre d'écriture suit la chaîne ; l'affichage suit l'heure des faits (les appels
    # d'outils sont relevés dans le journal de la passerelle avec quelques secondes de retard).
    rows = sorted(rows, key=lambda r: (r["ts"], r["id"]))
    total, models, tools, denied = 0.0, 0, 0, 0
    for r in rows:
        what = r["target"] or ""
        if r["action"] and r["kind"] in ("tool.call", "resource.apply", "secret.write"):
            what = f"{what}.{r['action']}" if r["kind"] == "tool.call" else f"{what} {r['action']}"
        elif r["action"] and not what:
            what = r["action"]
        cost = eur(r["costEur"]) if r["costEur"] else ""
        dur = f"{r['durationMs']}ms" if r["durationMs"] is not None else ""
        runs = f"#{r['runId']}" if r["runId"] else ""
        color = {"denied": typer.colors.RED, "failed": typer.colors.YELLOW}.get(r["result"])
        typer.secho(
            f"{_local_time(r['ts']):<15} {r['kind']:<16} {what[:30]:<30} {r['result']:<8} "
            f"{cost:>11} {dur:>7}  {runs}",
            fg=color,
        )
        if r["kind"] == "model.call":  # le coût d'un run est la somme de ses appels
            total += r["costEur"] or 0
        models += r["kind"] == "model.call"
        tools += r["kind"] == "tool.call"
        denied += r["result"] == "denied"
    typer.secho(
        f"--- {len(rows)} événement(s) : {models} appel(s) de modèle, {tools} appel(s) d'outils, "
        f"{denied} refus, coût total {eur(total)}",
        bold=True,
    )


@app.command()
@handle_errors
def checkpoints(run: Annotated[int, typer.Argument(help="Numéro du run.")]) -> None:
    """Checkpoints d'un run : de quoi le reprendre (gsn resume <agent> --from N)."""
    rows = client().checkpoints(run)
    if not rows:
        typer.echo(f"Le run #{run} n'a aucun checkpoint.", err=True)
        return
    typer.echo(
        f"{'N°':<5} {'QUAND':<16} {'TYPE':<10} {'ÉTAPE':>5} {'MESSAGES':>8} "
        f"{'TOKENS':>8} {'OUTILS':>6} {'TAILLE':>8}"
    )
    for c in rows:
        u = c["usage"]
        size = f"{c['sizeBytes'] / 1024:.1f} Ko"
        typer.echo(
            f"#{c['seq']:<4} {_local_time(c['createdAt'])[:14]:<16} {c['kind']:<10} {c['step']:>5} "
            f"{c['messages']:>8} {u['inputTokens'] + u['outputTokens']:>8} "
            f"{u['toolCalls']:>6} {size:>8}"
        )


# --- Approbations -------------------------------------------------------------------------


def _args_text(args: dict) -> str:
    import json as _json

    text = _json.dumps(args, ensure_ascii=False)
    return text if len(text) <= 70 else text[:67] + "…"


@app.command()
@handle_errors
def approvals(
    all_: Annotated[bool, typer.Option("--all", help="Toutes, pas seulement en attente.")] = False,
    agent: Annotated[str | None, typer.Option("--agent", "-a")] = None,
    output: Annotated[str, typer.Option("--output", "-o", help="table ou json.")] = "table",
) -> None:
    """Actions qui attendent une décision humaine (approval.required_for)."""
    rows = client().approvals("all" if all_ else "pending", agent)
    if output == "json":
        _dump({"items": rows}, "json")
        return
    if not rows:
        typer.echo("Aucune demande en attente." if not all_ else "Aucune demande.", err=True)
        return
    typer.echo(
        f"{'ID':<5} {'AGENT':<14} {'RUN':<6} {'ACTION':<28} {'STATUT':<9} {'EXPIRE':<15} ARGUMENTS"
    )
    for a in rows:
        typer.echo(
            f"#{a['id']:<4} {a['agent']:<14} #{a['runId']:<5} {a['tool'] + '.' + a['action']:<28} "
            f"{a['status']:<9} {_local_time(a['expiresAt'])[:14]:<15} {_args_text(a['arguments'])}"
        )
    pending = [a for a in rows if a["status"] == "pending"]
    if pending:
        typer.echo(
            f"\nDétail complet : gsn approvals -o json. Décider : gsn approve {pending[0]['id']} "
            f'ou gsn deny {pending[0]["id"]} --reason "…"',
            err=True,
        )


@app.command()
@handle_errors
def approve(
    approval_id: Annotated[int, typer.Argument(help="Numéro de la demande (gsn approvals).")],
    comment: Annotated[str | None, typer.Option("--comment", "-m")] = None,
) -> None:
    """Approuve une demande : l'action part aussitôt, avec exactement les arguments affichés."""
    a = client().decide(approval_id, "approve", {"comment": comment})
    color = typer.colors.GREEN if a["status"] == "executed" else typer.colors.YELLOW
    typer.secho(f"demande #{a['id']} {a['status']} : {a.get('result') or ''}", fg=color)


@app.command()
@handle_errors
def deny(
    approval_id: Annotated[int, typer.Argument(help="Numéro de la demande (gsn approvals).")],
    reason: Annotated[
        str | None, typer.Option("--reason", "-r", help="Transmis à l'agent.")
    ] = None,
) -> None:
    """Refuse une demande : l'agent reçoit le refus (et le motif) et continue sans l'action."""
    a = client().decide(approval_id, "deny", {"reason": reason})
    typer.secho(f"demande #{a['id']} {a['status']}", fg=typer.colors.RED)


# --- Clés API et invocation ---------------------------------------------------------------


def _save_key(r: dict, path) -> None:
    import os
    from pathlib import Path

    p = Path(path).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"GARNISON_API_KEY={r['key']}\nGARNISON_WEBHOOK_SECRET={r['webhookSecret']}\n")
    typer.echo(f"Clé et secret de webhook écrits dans {p} (mode 600), non affichés.")


def _apikey(name, agents, webhook_allow, rate, quota, save, rotate) -> None:
    body = {
        "name": name,
        "agents": [a.strip() for a in (agents or "").split(",") if a.strip()],
        "webhookAllow": webhook_allow or [],
        "rate": rate,
        "quota": quota,
        "rotate": rotate,
    }
    r = client().create_api_client(body)
    verb = "renouvelée" if rotate else "créée"
    typer.echo(
        f"client/{r['name']} : clé {verb} — agents {', '.join(r['agents'])}, "
        f"{r['ratePerMinute']}/min, {r['quotaPerDay']}/jour, "
        f"webhooks : {', '.join(r['webhookAllow']) or 'aucun'}"
    )
    if save:
        _save_key(r, save)
        return
    typer.secho("Clé (affichée une seule fois) :", bold=True)
    typer.echo(f"  {r['key']}")
    typer.secho("Secret de signature des webhooks (X-Garnison-Signature) :", bold=True)
    typer.echo(f"  {r['webhookSecret']}")


AgentsOpt = Annotated[
    str | None,
    typer.Option("--agents", help="Agents autorisés, séparés par des virgules (défaut : tous)."),
]
AllowOpt = Annotated[
    list[str] | None,
    typer.Option("--webhook-allow", help="Préfixe d'URL de webhook autorisé (répétable)."),
]
RateOpt = Annotated[str, typer.Option("--rate", help="Débit maximal, ex. 10/m.")]
QuotaOpt = Annotated[str, typer.Option("--quota", help="Invocations par jour, ex. 200/d.")]
SaveOpt = Annotated[
    str | None,
    typer.Option("--save", help="Écrire la clé dans ce fichier (600) au lieu de l'afficher."),
]


@apikey_app.command("create")
@handle_errors
def apikey_create(
    name: Annotated[str, typer.Argument(help="Nom du client, ex. n8n.")],
    agents: AgentsOpt = None,
    webhook_allow: AllowOpt = None,
    rate: RateOpt = "10/m",
    quota: QuotaOpt = "200/d",
    save: SaveOpt = None,
) -> None:
    """Crée la clé d'un client API (affichée une seule fois)."""
    _apikey(name, agents, webhook_allow, rate, quota, save, rotate=False)


@apikey_app.command("rotate")
@handle_errors
def apikey_rotate(
    name: Annotated[str, typer.Argument(help="Nom du client.")],
    agents: AgentsOpt = None,
    webhook_allow: AllowOpt = None,
    rate: RateOpt = "10/m",
    quota: QuotaOpt = "200/d",
    save: SaveOpt = None,
) -> None:
    """Remplace la clé (et le secret de webhook) d'un client ; l'ancienne cesse aussitôt."""
    _apikey(name, agents, webhook_allow, rate, quota, save, rotate=True)


@apikey_app.command("list")
@handle_errors
def apikey_list() -> None:
    """Clients API : agents autorisés, limites, usage du jour (jamais la clé)."""
    rows = client().api_clients()
    if not rows:
        typer.echo("Aucun client API.", err=True)
        return
    typer.echo(f"{'CLIENT':<16} {'AGENTS':<24} {'DÉBIT':>7} {'JOUR':>11}  WEBHOOKS AUTORISÉS")
    for r in rows:
        state = " (révoqué)" if r["revoked"] else ""
        typer.echo(
            f"{r['name'] + state:<16} {', '.join(r['agents'])[:24]:<24} {r['ratePerMinute']:>5}/m "
            f"{str(r['usedToday']) + '/' + str(r['quotaPerDay']):>11}  "
            f"{', '.join(r['webhookAllow']) or '-'}"
        )


@apikey_app.command("revoke")
@handle_errors
def apikey_revoke(name: Annotated[str, typer.Argument(help="Nom du client.")]) -> None:
    """Révoque la clé d'un client : ses appels sont refusés immédiatement."""
    client().revoke_api_client(name)
    typer.echo(f"client/{name} révoqué")


@app.command()
@handle_errors
def invoke(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent.")],
    text: Annotated[str, typer.Argument(help="Demande transmise à l'agent.")],
    async_: Annotated[bool, typer.Option("--async", help="Ne pas attendre le résultat.")] = False,
    webhook: Annotated[
        str | None, typer.Option("--webhook", help="URL qui recevra le résultat.")
    ] = None,
    timeout: Annotated[int, typer.Option("--timeout", help="Attente maximale (s).")] = 120,
    output: Annotated[str, typer.Option("--output", "-o", help="text ou json.")] = "text",
) -> None:
    """Invoque un agent comme le ferait un client API (sync par défaut)."""
    body = {"input": text, "mode": "async" if async_ else "sync", "timeout": timeout}
    if webhook:
        body["webhook"] = webhook
    r = client().invoke(agent, body)
    if output == "json":
        _dump(r, "json")
        return
    typer.echo(f"run #{r['id']} {r['status']}", err=True)
    if r["status"] == "succeeded":
        typer.echo(r["output"] or "")
    elif r["status"] in ("failed", "cancelled"):
        fail(r.get("error") or r["status"])
    else:
        typer.echo(f"Pas encore terminé : gsn logs {r['id']} -f, ou GET {r['poll']}", err=True)


# --- Serveur MCP ----------------------------------------------------------------------------


@app.command("mcp")
@handle_errors
def mcp_cmd(
    allow: Annotated[
        str,
        typer.Option(
            "--allow",
            help="Actions en écriture autorisées, séparées par des virgules : "
            "pause, resume, run, approve, deny. Par défaut : lecture seule.",
        ),
    ] = "",
    name: Annotated[
        str, typer.Option("--name", help="Nom de l'acteur dans l'audit (mcp:<nom>).")
    ] = "client",
) -> None:
    """Expose Garnison comme serveur MCP (stdio), pour Claude Desktop, Claude Code, etc."""
    import logging
    import re as _re

    from .mcp_server import build_server

    logging.getLogger("httpx").setLevel(logging.WARNING)  # pas de bruit dans les journaux du client

    if not _re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,40}", name):
        fail("--name : minuscules, chiffres, . _ - (40 caractères au plus).")
    c = client()
    c.http.headers["X-Garnison-Actor"] = f"mcp:{name}"
    try:
        server = build_server(c, {a.strip() for a in allow.split(",") if a.strip()})
    except ValueError as exc:
        fail(str(exc))
    server.run("stdio")


# --- Versions des agents ---------------------------------------------------------------------


def _manifest_yaml(m: dict) -> list[str]:
    import yaml as _yaml

    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if x not in (None, {}, [])}
        if isinstance(v, list):
            return [clean(x) for x in v]
        return v

    class Dumper(_yaml.SafeDumper):
        pass

    def text(dumper, value):  # textes multilignes en bloc « | » : le diff se fait ligne par ligne
        style = "|" if "\n" in value else None
        return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)

    Dumper.add_representer(str, text)
    return _yaml.dump(
        clean(m), Dumper=Dumper, allow_unicode=True, sort_keys=False, width=100
    ).splitlines()


@app.command()
@handle_errors
def history(agent: Annotated[str, typer.Argument(help="Nom de l'agent.")]) -> None:
    """Révisions d'un agent : quand, par qui, quels champs ont changé."""
    items = client()._request("GET", f"/v1/agents/{agent}/revisions")["items"]
    typer.echo(f"{'RÉV':<5} {'QUAND':<16} {'PAR':<20} CHANGEMENTS")
    for r in items:
        changes = ", ".join(c.removeprefix("spec.") for c in r["changes"])
        note = f"  ({r['note']})" if r.get("note") else ""
        when = _local_time(r["createdAt"])[:14]
        typer.echo(f"{r['revision']:<5} {when:<16} {r['actor'][:20]:<20} {changes}{note}")


@app.command()
@handle_errors
def diff(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent.")],
    a: Annotated[int, typer.Argument(help="Révision de départ.")],
    b: Annotated[
        int | None, typer.Argument(help="Révision d'arrivée (défaut : la plus récente).")
    ] = None,
) -> None:
    """Différences entre deux révisions d'un agent (configuration et consignes)."""
    import difflib

    c = client()
    if b is None:
        b = c._request("GET", f"/v1/agents/{agent}/revisions")["items"][0]["revision"]
    old = _manifest_yaml(c._request("GET", f"/v1/agents/{agent}/revisions/{a}")["manifest"])
    new = _manifest_yaml(c._request("GET", f"/v1/agents/{agent}/revisions/{b}")["manifest"])
    lines = list(difflib.unified_diff(old, new, f"révision {a}", f"révision {b}", lineterm="", n=2))
    if not lines:
        typer.echo(f"Aucune différence entre les révisions {a} et {b}.")
        return
    for line in lines:
        color = (
            typer.colors.GREEN
            if line.startswith("+")
            else typer.colors.RED
            if line.startswith("-")
            else None
        )
        if line.startswith(("+++", "---")):
            color = None
        typer.secho(line, fg=color, bold=line.startswith("@@"))


@app.command()
@handle_errors
def rollback(
    agent: Annotated[str, typer.Argument(help="Nom de l'agent.")],
    to: Annotated[int, typer.Option("--to", help="Révision à restaurer.")],
) -> None:
    """Revient au contenu d'une révision (crée une nouvelle révision, rien n'est effacé)."""
    r = client()._request("POST", f"/v1/agents/{agent}/rollback", json={"to": to})
    if r["action"] == "unchanged":
        typer.echo(f"agent/{agent} est déjà identique à la révision {to}.")
    else:
        typer.echo(f"agent/{agent} restauré depuis la révision {to} → révision {r['generation']}.")


lang.patch_echo()
lang.localize(app)
