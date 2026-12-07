"""Construit le site de Garnison (website/index.html) à partir du gabarit et du code.

    python scripts/build_website.py           écrit website/index.html et website/fr/index.html
    python scripts/build_website.py --check   échoue si une page n'est pas à jour

Gabarit commun (website/src/template.html : styles, script) + un corps par langue
(src/body.en.html, src/body.fr.html, mêmes ancres). Les sections de référence viennent des
références générées depuis le code (docs/reference/{cli,yaml,api}[.fr].md, voir
gen_reference.py), le catalogue de templates/. Anglais à la racine, français dans fr/.
Les images et vidéos vont dans website/assets/ (voir le README).
"""

from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "docs" / "reference"
SITE = ROOT / "website"

# Groupes de commandes, dans l'ordre du manuel, avec un exemple par commande.
# (titre en, présentation en, titre fr, présentation fr, commandes)
GROUPS: list[tuple[str, str, str, str, list[str]]] = [
    ("Resources", "Declare, inspect and version agents, tools, secrets and policies.",
     "Ressources", "Déclarer, inspecter et versionner agents, outils, secrets et policies.",
     ["validate", "apply", "get", "describe", "delete", "history", "diff", "rollback"]),
    ("Runs", "Start, follow, cancel and resume agent runs.",
     "Runs", "Lancer, suivre, annuler et reprendre les runs des agents.",
     ["run", "logs", "cancel", "checkpoints", "pause", "resume", "invoke", "calls"]),
    ("Approvals", "Decide on the actions that wait for a human.",
     "Approbations", "Décider des actions qui attendent un humain.", ["approvals", "approve", "deny"]),
    ("Models", "Switch models without redeploying, compare them on a task.",
     "Modèles", "Changer de modèle sans redéployer, les comparer sur une tâche.", ["set model", "bench"]),
    ("Catalogue", "Install ready-made agents, check your own templates.",
     "Catalogue", "Installer des agents prêts à l'emploi, vérifier tes propres modèles.",
     ["template list", "template install", "template check"]),
    ("Secrets", "Encrypted values, never shown again.",
     "Secrets", "Des valeurs chiffrées, jamais réaffichées.", ["secret create", "secret rotate", "secret list"]),
    ("API clients", "Keys for applications that invoke agents.",
     "Clients API", "Les clés des applications qui invoquent des agents.",
     ["apikey create", "apikey list", "apikey rotate", "apikey revoke"]),
    ("Audit", "Who did what, when, for how much.", "Audit", "Qui a fait quoi, quand, pour combien.", ["audit"]),
    ("Connection", "Contexts (server URL + token) and version.",
     "Connexion", "Contextes (URL du serveur + jeton) et version.",
     ["config set-context", "config use-context", "config get-contexts", "config current-context",
      "config delete-context", "version"]),
    ("Assistants", "Drive Garnison from Claude or any MCP client.",
     "Assistants", "Piloter Garnison depuis Claude ou tout client MCP.", ["mcp"]),
]  # fmt: skip

EXAMPLES = {
    "validate": "gsn validate -f agents/          # line numbers and a suggested fix, nothing sent",
    "apply": "gsn apply -f agents/ --dry-run\ngsn apply -f sentinel.yaml",
    "get": "gsn get agents -o wide\ngsn get runs\ngsn get agent sentinel -o yaml",
    "describe": "gsn describe agent sentinel      # effective permissions, risk, budget\ngsn describe tool gitea         # actions the server exposes",
    "delete": "gsn delete agent old-watch\ngsn delete -f agents/old.yaml",
    "history": "gsn history sentinel",
    "diff": "gsn diff sentinel 3 4",
    "rollback": "gsn rollback sentinel --to 3",
    "run": 'gsn run sentinel -f\ngsn run sentinel -i "Only check the disks" -f',
    "logs": "gsn logs sentinel -f            # latest run of the agent\ngsn logs 128",
    "cancel": "gsn cancel 131",
    "checkpoints": "gsn checkpoints 56",
    "pause": 'gsn pause sentinel\ngsn pause --all --reason "incident"   # emergency stop',
    "resume": "gsn resume sentinel\ngsn resume sentinel --from 2 --run 56   # from a checkpoint\ngsn resume --all",
    "invoke": 'gsn invoke resumeur-local "Summarize: …"\ngsn invoke watch "Quick report" --async',
    "calls": "gsn calls --agent sentinel --denied",
    "approvals": "gsn approvals\ngsn approvals --all -o json",
    "approve": 'gsn approve 12 -m "ok"',
    "deny": 'gsn deny 12 --reason "not tonight"',
    "set model": "gsn set model sentinel ollama/qwen2.5:3b\ngsn set model sentinel openai/gpt-5-mini --secret openai-key\ngsn set model sentinel --reset",
    "bench": "gsn bench sentinel --task task.yaml \\\n    --models anthropic/claude-haiku-5-5,ollama/qwen2.5:3b --json results.json",
    "template list": "gsn template list",
    "template install": "gsn template install resumeur-local\ngsn template install veille-gitea --set GITEA_HOST=https://git.example.org\ngsn template install ./my-template --dry-run",
    "template check": "gsn template check templates/",
    "secret create": "gsn secret create anthropic-key          # hidden input\necho -n \"$TOKEN\" | gsn secret create gitea-token --stdin",
    "secret rotate": "gsn secret rotate anthropic-key",
    "secret list": "gsn secret list",
    "apikey create": "gsn apikey create n8n --agents watch --rate 10/m --quota 200/d \\\n    --webhook-allow https://n8n.example.org/ --save ~/.garnison/n8n.env",
    "apikey list": "gsn apikey list",
    "apikey rotate": "gsn apikey rotate n8n",
    "apikey revoke": "gsn apikey revoke n8n",
    "audit": "gsn audit --since 24h\ngsn audit sentinel --kind tool -o csv > tools.csv\ngsn audit verify",
    "config set-context": "gsn config set-context home --url http://100.64.0.10:8740 --token \"$TOKEN\" --use",
    "config use-context": "gsn config use-context home",
    "config get-contexts": "gsn config get-contexts",
    "config current-context": "gsn config current-context",
    "config delete-context": "gsn config delete-context old",
    "version": "gsn version --server",
    "mcp": "claude mcp add garnison -- gsn mcp --allow pause,resume --name claude-code",
}  # fmt: skip

# Exemples dont un commentaire ou un argument change en français (les autres sont partagés).
EXAMPLES_FR = {
    "validate": "gsn validate -f agents/          # numéros de ligne et correction proposée, rien n'est envoyé",
    "describe": "gsn describe agent sentinelle   # droits effectifs, risque, budget\ngsn describe tool gitea         # actions exposées par le serveur",
    "apply": "gsn apply -f agents/ --dry-run\ngsn apply -f sentinelle.yaml",
    "get": "gsn get agents -o wide\ngsn get runs\ngsn get agent sentinelle -o yaml",
    "delete": "gsn delete agent ancienne-veille\ngsn delete -f agents/ancien.yaml",
    "history": "gsn history sentinelle",
    "diff": "gsn diff sentinelle 3 4",
    "rollback": "gsn rollback sentinelle --to 3",
    "run": 'gsn run sentinelle -f\ngsn run sentinelle -i "Vérifie seulement les disques" -f',
    "logs": "gsn logs sentinelle -f          # dernier run de l'agent\ngsn logs 128",
    "pause": 'gsn pause sentinelle\ngsn pause --all --reason "incident"   # arrêt d\'urgence',
    "resume": "gsn resume sentinelle\ngsn resume sentinelle --from 2 --run 56   # depuis un checkpoint\ngsn resume --all",
    "invoke": 'gsn invoke resumeur-local "Résume : …"\ngsn invoke veille "Rapport rapide" --async',
    "calls": "gsn calls --agent sentinelle --denied",
    "deny": 'gsn deny 12 --reason "pas ce soir"',
    "set model": "gsn set model sentinelle ollama/qwen2.5:3b\ngsn set model sentinelle openai/gpt-5-mini --secret openai-key\ngsn set model sentinelle --reset",
    "bench": "gsn bench sentinelle --task task.yaml \\\n    --models anthropic/claude-haiku-5-5,ollama/qwen2.5:3b --json resultats.json",
    "template install": "gsn template install resumeur-local\ngsn template install veille-gitea --set GITEA_HOST=https://git.example.org\ngsn template install ./mon-modele --dry-run",
    "secret create": "gsn secret create anthropic-key          # saisie masquée\necho -n \"$TOKEN\" | gsn secret create gitea-token --stdin",
    "apikey create": "gsn apikey create n8n --agents veille --rate 10/m --quota 200/d \\\n    --webhook-allow https://n8n.example.org/ --save ~/.garnison/n8n.env",
    "audit": "gsn audit --since 24h\ngsn audit sentinelle --kind tool -o csv > outils.csv\ngsn audit verify",
    "config set-context": "gsn config set-context maison --url http://100.64.0.10:8740 --token \"$TOKEN\" --use",
    "config use-context": "gsn config use-context maison",
    "config delete-context": "gsn config delete-context ancien",
}  # fmt: skip

# Libellés des sections générées.
LABELS = {
    "en": {"copy": "Copy", "options": "Arguments and options", "model": "Model", "needs": "needs",
           "nothing": "nothing"},
    "fr": {"copy": "Copier", "options": "Arguments et options", "model": "Modèle", "needs": "requiert",
           "nothing": "rien"},
}  # fmt: skip

DESCRIPTION = {
    "en": "Garnison is the sovereign control plane for AI agents: one machine, deny-by-default tool "
    "access, budgets, human approvals and a hash-chained audit log. No Kubernetes required.",
    "fr": "Garnison est le plan de contrôle souverain des agents IA : une machine, des outils refusés "
    "par défaut, des budgets, des approbations humaines et un journal d'audit chaîné. Sans Kubernetes.",
}

e = html.escape


def inline(md: str) -> str:
    """`code` et **gras** d'une cellule Markdown vers HTML (le reste échappé)."""
    out = []
    for i, part in enumerate(re.split(r"`([^`]*)`", md)):
        if i % 2:
            out.append(f"<code>{e(part)}</code>")
        else:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", e(part)))
    return "".join(out).replace("\\|", "|")


def table(lines: list[str], tid: str | None = None) -> str:
    rows = [[c.strip() for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))] for ln in lines]
    head, body = rows[0], [r for r in rows[2:]]
    t = f"<table{f' id={chr(34)}{tid}{chr(34)}' if tid else ''}><thead><tr>"
    t += "".join(f"<th>{inline(h)}</th>" for h in head) + "</tr></thead><tbody>"
    for r in body:
        t += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
    return f'<div class="table-wrap">{t}</tbody></table></div>'


def sections(md: str, level: str) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for ln in md.splitlines():
        if ln.startswith(level + " "):
            out.append((ln[len(level) + 1 :].strip(), []))
        elif out:
            out[-1][1].append(ln)
    return out


def term(cmd: str, lang: str = "en") -> str:
    lines = []
    for ln in cmd.splitlines():
        m = re.match(r"^(.*?)(\s+#.*)?$", ln)
        code, comment = m.group(1), m.group(2) or ""
        prompt = "" if ln.startswith("    ") else '<span class="p">$ </span>'
        lines.append(f"{prompt}{e(code)}{f'<span class=c>{e(comment)}</span>' if comment else ''}")
    return (
        f'<div class="term"><button class="copy" type="button">{LABELS[lang]["copy"]}</button><pre>'
        + "\n".join(lines)
        + "</pre></div>"
    )


def ref(name: str, lang: str) -> str:
    return (REF / f"{name}{'' if lang == 'en' else '.' + lang}.md").read_text(encoding="utf-8")


def cli_html(lang: str = "en") -> str:
    cmds = {}
    for title, body in sections(ref("cli", lang), "##"):
        name = title.removeprefix("gsn ").strip()
        text = [ln for ln in body if ln.strip() and not ln.startswith("|")]
        rows = [ln for ln in body if ln.startswith("|")]
        cmds[name] = (text[0] if text else "", rows)
    out, seen = [], set()
    for group_en, about_en, group_fr, about_fr, names in GROUPS:
        group, about = (group_fr, about_fr) if lang == "fr" else (group_en, about_en)
        out.append(
            f'<div class="cmdgroup"><h3>{e(group)}</h3><p class="small muted">{e(about)}</p>'
        )
        for n in names:
            if n not in cmds:
                sys.exit(f"Commande inconnue dans GROUPS : gsn {n}")
            seen.add(n)
            what, rows = cmds[n]
            slug = "cmd-" + n.replace(" ", "-")
            opts = (
                f"<details><summary>{LABELS[lang]['options']}</summary>{table(rows)}</details>"
                if rows
                else ""
            )
            ex = (EXAMPLES_FR.get(n) if lang == "fr" else None) or EXAMPLES.get(n)
            if not ex:
                sys.exit(f"Exemple manquant pour gsn {n} (scripts/build_website.py, EXAMPLES)")
            out.append(
                f'<article class="cmd" id="{slug}"><div class="sig"><h4><a href="#{slug}">gsn {e(n)}</a></h4>'
                f'<span class="what">{inline(what)}</span></div>{term(ex, lang)}{opts}</article>'
            )
        out.append("</div>")
    leaves = {n for n, (_, rows) in cmds.items() if rows or n in EXAMPLES}
    groups_only = {"apikey", "config", "secret", "set", "template"}
    missing = sorted(n for n in leaves - seen - groups_only)
    if missing:
        sys.exit("Commandes absentes du site (GROUPS) : " + ", ".join(missing))
    return "\n".join(out)


def yaml_html(lang: str = "en") -> str:
    md = ref("yaml", lang)
    out = []
    intro = md.split("\n## ", 1)[0]
    m = re.search(r"```yaml\n(.*?)```", intro, re.S)
    if m:
        out.append(
            f'<div class="term"><span class="label">yaml</span><pre>{e(m.group(1).rstrip())}</pre></div>'
        )
    for kind, body in sections(md, "##"):
        parts = []
        for sub, lines in sections("\n".join(body), "###"):
            rows = [ln for ln in lines if ln.startswith("|")]
            parts.append(
                f'<h4 style="margin:16px 0 8px;font:500 15px var(--font-mono)">{e(sub)}</h4>{table(rows)}'
            )
        out.append(
            f'<details class="ref"{" open" if kind == "Agent" else ""}><summary>{e(kind)}</summary><div>{"".join(parts)}</div></details>'
        )
    return "\n".join(out)


def api_html(lang: str = "en") -> str:
    rows = [ln for ln in ref("api", lang).splitlines() if ln.startswith("|")]
    return table(rows, "api-table")


def catalogue_html(lang: str = "en") -> str:
    lb = LABELS[lang]
    cards = []
    for d in sorted((ROOT / "templates").iterdir()):
        if not (d / "template.yaml").exists():
            continue
        meta = yaml.safe_load((d / "template.yaml").read_text(encoding="utf-8"))
        en = (meta.get("en") or {}) if lang == "en" else {}  # le français est la langue de base
        tags = "".join(
            f'<span class="tag">{e(t)}</span>' for t in en.get("tags", meta.get("tags", []))
        )
        secrets = meta.get("requires", {}).get("secrets") or []
        need = ", ".join(f"<code>{e(s)}</code>" for s in secrets) or lb["nothing"]
        cards.append(
            f'<div class="card"><span class="cat">{e(en.get("category", meta["category"]))}</span>'
            f"<h4>{e(en.get('title', meta['title']))}</h4><p>{e(en.get('summary', meta['summary']))}</p>"
            f'<div class="tags">{tags}</div><p class="small">{lb["model"]} <code>{e(meta.get("model") or "")}</code> · {lb["needs"]} {need}</p>'
            f"<code>gsn template install {e(meta['name'])}</code></div>"
        )
    return "\n".join(cards)


def body(lang: str) -> str:
    return (SITE / "src" / f"body.{lang}.html").read_text(encoding="utf-8")


def check_parity() -> None:
    """Les deux corps ont les mêmes ancres et les mêmes marqueurs (sinon une langue a dérivé)."""
    ids = {lang: re.findall(r'\bid="([^"]+)"', body(lang)) for lang in LANGS}
    marks = {lang: sorted(re.findall(r"<!--@\w+-->", body(lang))) for lang in LANGS}
    if ids["en"] != ids["fr"] or marks["en"] != marks["fr"]:
        diff = sorted(set(ids["en"]) ^ set(ids["fr"]))
        sys.exit(f"body.en.html et body.fr.html divergent (ancres ou marqueurs) : {diff}")


def build(lang: str = "en") -> str:
    from garnison_core import __version__

    page = (SITE / "src" / "template.html").read_text(encoding="utf-8")
    page = page.replace("<!--@BODY-->", body(lang)).replace(
        "<!--@DESCRIPTION-->", e(DESCRIPTION[lang])
    )
    for marker, content in (
        ("<!--@CLI-->", cli_html(lang)), ("<!--@YAML-->", yaml_html(lang)),
        ("<!--@API-->", api_html(lang)), ("<!--@CATALOGUE-->", catalogue_html(lang)),
        ("<!--@VERSION-->", __version__),
    ):  # fmt: skip
        if marker not in page:
            sys.exit(f"Marqueur absent du gabarit : {marker}")
        page = page.replace(marker, content)
    return page


LANGS = ("en", "fr")


SKELETON = """<!doctype html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="icon" href="assets/favicon.svg" type="image/svg+xml">
<style>:root{padding-top:env(safe-area-inset-top,0px);padding-bottom:env(safe-area-inset-bottom,0px)}body{margin:0}[hidden]{display:none!important}</style>
{head}
</head>
<body>
{body}
</body>
</html>
"""


def page(lang: str) -> str:
    fragment = build(lang)
    cut = fragment.index('<header class="topbar">')  # titre, métas, polices et styles → <head>
    head = fragment[:cut].rstrip() + (
        '\n<link rel="alternate" hreflang="fr" href="fr/">'
        if lang == "en"
        else '\n<link rel="alternate" hreflang="en" href="../">'
    )
    out = SKELETON.replace("{lang}", lang).replace("{head}", head).replace("{body}", fragment[cut:])
    if lang != "en":  # page dans fr/ : les médias restent à la racine
        out = out.replace('="assets/', '="../assets/')
    return out


TARGETS = {"en": SITE / "index.html", "fr": SITE / "fr" / "index.html"}


def main() -> None:
    check_parity()
    # index.html et fr/index.html : pages complètes, à servir telles quelles (garnison.dev) ;
    # --fragment : page anglaise sans squelette, pour un aperçu en artefact claude.ai.
    if "--fragment" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--fragment") + 1])
        out.write_text(build("en"), encoding="utf-8")
        print(f"écrit : {out}")
        return
    stale = []
    for lang, target in TARGETS.items():
        html_ = page(lang)
        if "--check" in sys.argv:
            if not target.exists() or target.read_text(encoding="utf-8") != html_:
                stale.append(str(target.relative_to(ROOT)))
            continue
        target.parent.mkdir(exist_ok=True)
        target.write_text(html_, encoding="utf-8")
        print(f"écrit : {target.relative_to(ROOT)} ({len(html_) // 1024} Ko)")
    if stale:
        sys.exit(f"{', '.join(stale)} pas à jour (python scripts/build_website.py)")


if __name__ == "__main__":
    main()
