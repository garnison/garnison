import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { Markdown } from "../markdown";
import { ErrorBox, Loading, useAction, useData } from "../ui";
import { t as tr } from "../i18n";

type Param = { name: string; label: string; default: string | null; required: boolean; description?: string | null };
export interface TemplateItem {
  name: string; title: string; summary: string; category: string; tags: string[]; model: string | null;
  requires: { secrets: string[]; notes: string[] }; params: Param[]; readme: string;
  resources: { kind: string; name: string }[]; installed: boolean; agents: string[]; missingSecrets: string[]; conflicts: string[];
}

function Card({ t, onDone }: { t: TemplateItem; onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [values, setValues] = useState<Record<string, string>>({});
  const [act, busy] = useAction();
  const missing = t.params.filter((p) => p.required && !(values[p.name] ?? "").trim());
  const local = t.model?.startsWith("ollama/");

  const conflict = t.conflicts.length > 0;
  async function install() {
    const force = conflict;
    if (force && !window.confirm(tr("Remplacer {list} ?\n\nCes ressources existent déjà et n'ont pas été installées depuis ce template : leur configuration actuelle sera remplacée par celle du template (une nouvelle version, réversible depuis l'onglet Versions pour un agent).", { list: t.conflicts.join(", ") }))) return;
    const r = await act(
      () => api<{ results: { kind: string; name: string; action: string }[] }>(`/v1/templates/${t.name}/install`, { method: "POST", body: { params: values, force } }),
      (r) => {
        const changed = r.results.filter((x) => x.action !== "unchanged").length;
        return changed ? tr("{title} installé ({n} ressource(s))", { title: t.title, n: changed }) : tr("{title} : déjà à jour", { title: t.title });
      },
    );
    if (r) onDone();
  }

  return (
    <article className="card tpl">
      <div className="tpl-head">
        <div>
          <div className="small muted">{t.category}</div>
          <h2>{t.title}</h2>
        </div>
        {t.installed && <span className="badge c-ok">{tr("installé")}</span>}
      </div>
      <p className="tpl-summary">{t.summary}</p>
      <div className="row" style={{ gap: 4 }}>
        {local && <span className="chip ok">{tr("100 % local")}</span>}
        {t.tags.filter((x) => !(local && x === "local")).map((x) => <span key={x} className="chip">{x}</span>)}
      </div>
      <div className="small muted tpl-meta">
        <span className="mono">{t.model}</span> · {t.resources.map((r) => `${r.kind} ${r.name}`).join(" · ")}
      </div>
      {t.params.length > 0 && (
        <div className="form tpl-params">
          {t.params.map((p) => (
            <label key={p.name} className="field">{p.label}{p.required && " *"}
              <input value={values[p.name] ?? ""} placeholder={p.default ?? ""} aria-required={p.required}
                onChange={(e) => setValues({ ...values, [p.name]: e.target.value })} />
            </label>
          ))}
        </div>
      )}
      {t.missingSecrets.length > 0 && (
        <div className="small c-warn tpl-secrets">
          {tr("Secret(s) à renseigner :")} {t.missingSecrets.map((s) => <code key={s}>gsn secret create {s}</code>).reduce<React.ReactNode[]>((a, b, i) => (i ? [...a, " ", b] : [b]), [])}
          {" "}{tr("(ou page Ressources). L'installation fonctionne sans, mais l'agent échouera tant qu'il manque.")}
        </div>
      )}
      {conflict && (
        <div className="small c-bad tpl-secrets">
          {tr("Déjà présent, créé hors de ce template :")} {t.conflicts.map((c) => <code key={c}>{c}</code>).reduce<React.ReactNode[]>((a, b, i) => (i ? [...a, " ", b] : [b]), [])}.
          L'installer remplacerait sa configuration actuelle.
        </div>
      )}
      {t.requires.notes.map((n, i) => <div key={i} className="small muted"><Markdown text={n} /></div>)}
      <div className="row tpl-actions">
        <button disabled={busy || missing.length > 0} title={missing.length ? tr("À remplir : {list}", { list: missing.map((p) => p.label).join(", ") }) : undefined}
          onClick={install} className={conflict ? "danger" : "primary"}>{conflict ? tr("Remplacer…") : t.installed ? tr("Réinstaller") : tr("Installer")}</button>
        {(t.installed || conflict) && t.agents.map((a) => <Link key={a} className="btn" to={`/agents/${a}`}>{tr("Ouvrir {name}", { name: a })}</Link>)}
        <button className="ghost" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? tr("Masquer le README") : tr("Lire le README")}</button>
      </div>
      {open && <div className="tpl-readme"><Markdown text={t.readme} /></div>}
    </article>
  );
}

export default function CataloguePage() {
  const data = useData(() => api<{ items: TemplateItem[] }>("/v1/templates"), []);
  const [cat, setCat] = useState("");
  if (data.error) return <ErrorBox error={data.error} />;
  if (!data.data) return <Loading />;
  const items = data.data.items;
  const cats = [...new Set(items.map((t) => t.category))].sort();
  const shown = items.filter((t) => !cat || t.category === cat);
  return (
    <>
      <div className="head">
        <div>
          <h1>{tr("Catalogue")}</h1>
          <div className="small muted">{tr("Des agents prêts à l'emploi : réglages, secrets à prévoir, garde-fous déjà en place. Installer = un")} <code>apply</code> {tr("tracé dans l'audit.")}</div>
        </div>
      </div>
      <div className="tabs" role="tablist" aria-label={tr("Catégories")}>
        {["", ...cats].map((c) => (
          <button key={c || "tout"} role="tab" aria-selected={cat === c} className={cat === c ? "on" : ""} onClick={() => setCat(c)}>
            {c || tr("Tout")} <span className="small muted">{c ? items.filter((t) => t.category === c).length : items.length}</span>
          </button>
        ))}
      </div>
      {items.length === 0 ? <div className="card empty">{tr("Aucun template : le dossier")} <code>templates/</code> {tr("est vide ou absent.")}</div> : (
        <div className="tpl-grid">{shown.map((t) => <Card key={t.name} t={t} onDone={data.reload} />)}</div>
      )}
      <p className="small muted" style={{ marginTop: 16 }}>
        {tr("En ligne de commande :")} <code>gsn template list</code>, <code>gsn template install &lt;name&gt; --set NAME=value</code>.
        {tr("Proposer un template : voir « Contribuer un template » dans la documentation.")}
      </p>
    </>
  );
}
