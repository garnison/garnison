import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, ApiError, type ApplyResult, type Issue } from "../api";
import { blank, clean, fromYaml, KIND_OF, LABEL, set, toYaml, type Kind, type Manifest } from "../manifest";
import { ErrorBox, Loading, useToast } from "../ui";
import AgentForm from "./AgentForm";
import { Field, KeyValues, Text } from "./fields";
import PolicyForm from "./PolicyForm";
import SecretForm from "./SecretForm";
import ToolForm from "./ToolForm";
import { t as tr } from "../i18n";

const BACK: Record<Kind, string> = { Agent: "/agents", Tool: "/ressources?t=tools", Secret: "/ressources?t=secrets", Policy: "/ressources?t=policies" };

/** Création (/nouveau/:plural) ou modification (/modifier/:plural/:name) de n'importe quelle
 *  ressource : formulaire ou YAML, validation puis application, comme `gsn apply`. */
export default function Editor() {
  const { plural = "", name } = useParams();
  const kind = KIND_OF[plural];
  const nav = useNavigate();
  const toast = useToast();
  const [m, setM] = useState<Manifest | null>(name ? null : blank(kind));
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<"form" | "yaml">("form");
  const [yamlText, setYamlText] = useState("");
  const [yamlError, setYamlError] = useState<string | null>(null);
  const [issues, setIssues] = useState<Issue[] | null>(null);
  const [plan, setPlan] = useState<ApplyResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [secretValue, setSecretValue] = useState("");
  const [hasValue, setHasValue] = useState(false);

  useEffect(() => {
    if (!name) return;
    api<{ manifest: Manifest; value?: unknown }>(`/v1/${plural}/${name}`)
      .then((r) => { setM(clean(r.manifest)); setHasValue(!!r.value); })
      .catch((e) => setLoadError((e as Error).message));
  }, [plural, name]);

  if (!kind) return <ErrorBox error={tr("Type inconnu : {type}", { type: plural ?? "" })} />;
  if (loadError) return <ErrorBox error={loadError} />;
  if (!m) return <Loading />;
  const current = m;

  function change(next: Manifest) { setM(next); setPlan(null); setIssues(null); }
  function switchTab(t: "form" | "yaml") {
    if (t === "yaml") { setYamlText(toYaml(current)); setYamlError(null); }
    if (t === "form" && yamlText) {
      try { change(fromYaml(yamlText)); } catch (e) { setYamlError((e as Error).message); return; }
    }
    setTab(t);
  }
  function source(): string | null {
    if (tab === "yaml") {
      try { const parsed = fromYaml(yamlText); setM(parsed); return toYaml(parsed); } catch (e) { setYamlError((e as Error).message); return null; }
    }
    return toYaml(current);
  }

  async function send(dry: boolean) {
    const y = source();
    if (y === null) return;
    setBusy(true); setIssues(null);
    try {
      const r = await api<ApplyResult>("/v1/apply", { method: "POST", yaml: y, query: dry ? { dryRun: "true" } : {} });
      if (dry) { setPlan(r); return; }
      const nm = fromYaml(y).metadata.name;
      if (kind === "Secret" && secretValue && fromYaml(y).spec.source?.store) {
        await api(`/v1/secrets/${nm}/value`, { method: "POST", body: { value: secretValue, mode: "set" } });
        setSecretValue("");
      }
      const action = r.results.find((x) => x.name === nm)?.action ?? tr("appliqué");
      toast(`${LABEL[kind]} ${nm} : ${action}`, "ok");
      nav(kind === "Agent" ? `/agents/${nm}` : kind === "Tool" ? `/outils/${nm}` : BACK[kind]);
    } catch (e) {
      const body = (e as ApiError).body as { issues?: Issue[] } | undefined;
      if (body?.issues) setIssues(body.issues);
      else toast((e as Error).message, "bad");
    } finally {
      setBusy(false);
    }
  }

  const title = name
    ? { Agent: tr("Modifier l'agent {name}", { name }), Tool: tr("Modifier l'outil {name}", { name }), Secret: tr("Modifier le secret {name}", { name }), Policy: tr("Modifier la policy {name}", { name }) }[kind]
    : { Agent: tr("Nouvel agent"), Tool: tr("Nouvel outil"), Secret: tr("Nouveau secret"), Policy: tr("Nouvelle policy") }[kind];
  const errorsAt = (path: string) => (issues ?? []).filter((i) => i.path.startsWith(path));

  return (
    <>
      <div className="head">
        <div>
          <div className="small muted"><Link to={BACK[kind]}>{{ Agent: tr("Agents"), Tool: tr("Outils"), Secret: tr("Secrets"), Policy: tr("Policies") }[kind]}</Link> /</div>
          <h1>{title}</h1>
        </div>
      </div>
      <div className="tabs" role="tablist">
        <button role="tab" className={tab === "form" ? "on" : ""} onClick={() => switchTab("form")}>{tr("Formulaire")}</button>
        <button role="tab" className={tab === "yaml" ? "on" : ""} onClick={() => switchTab("yaml")}>YAML</button>
      </div>

      {tab === "form" ? (
        <>
          <fieldset>
            <legend>{tr("Identité")}</legend>
            <div className="form">
              <Field label={tr("Nom")} hint={tr("Minuscules, chiffres et tirets ; ne change plus ensuite.")}>
                <Text value={current.metadata.name} readOnly={!!name} placeholder={kind === "Agent" ? "veille" : kind === "Tool" ? "gitea" : "mon-nom"}
                  onChange={(v) => change(set(current, ["metadata", "name"], (v ?? "").toLowerCase()))} />
              </Field>
              <Field label={tr("Description")}><Text value={current.metadata.description} onChange={(v) => change(set(current, ["metadata", "description"], v))} /></Field>
            </div>
            {errorsAt("metadata").map((i, n) => <div key={n} className="small c-bad">{i.message}</div>)}
            <div style={{ marginTop: 10 }}>
              <Field label={tr("Labels")} hint={kind === "Agent" ? tr("Servent aux sélecteurs des outils et des policies (ex. equipe=infra).") : undefined}>
                <KeyValues value={current.metadata.labels} keyPlaceholder="label" onChange={(v) => change(set(current, ["metadata", "labels"], v))} />
              </Field>
            </div>
          </fieldset>
          {kind === "Agent" && <AgentForm m={current} onChange={change} />}
          {kind === "Tool" && <ToolForm m={current} onChange={change} />}
          {kind === "Secret" && <SecretForm m={current} onChange={change} value={secretValue} onValue={setSecretValue} hasValue={hasValue} />}
          {kind === "Policy" && <PolicyForm m={current} onChange={change} />}
        </>
      ) : (
        <div className="card">
          <textarea rows={26} spellCheck={false} value={yamlText} onChange={(e) => { setYamlText(e.target.value); setPlan(null); }} />
          {yamlError && <div className="c-bad small" style={{ marginTop: 6 }}>{tr("YAML invalide : {error}", { error: yamlError })}</div>}
        </div>
      )}

      {issues && (
        <div className="banner bad">
          <b>{tr("{n} problème(s) : rien n'a été enregistré.", { n: issues.length })}</b>
          <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
            {issues.map((i, n) => <li key={n}><code>{i.path}</code> : {i.message}{i.hint && <div className="small muted">→ {i.hint}</div>}</li>)}
          </ul>
        </div>
      )}
      {plan && (
        <div className="banner ok">
          <b>{tr("Valide.")}</b> {plan.results.map((r) => `${r.kind.toLowerCase()}/${r.name} : ${r.action === "unchanged" ? tr("aucun changement") : r.action}`).join(" · ")}
          {plan.warnings.filter((w) => !/introuvable dans les fichiers|not found in the files/.test(w.message)).map((w, n) => <div key={n} className="small c-warn">{w.message}{w.hint && ` — ${w.hint}`}</div>)}
        </div>
      )}
      <div className="sticky-bar row">
        <button disabled={busy} onClick={() => send(true)}>{tr("Valider")}</button>
        <button className="primary" disabled={busy} onClick={() => send(false)}>{name ? tr("Enregistrer") : tr("Créer")}</button>
        <Link className="btn ghost" to={BACK[kind]}>{tr("Annuler")}</Link>
        {kind === "Agent" && name && <span className="small muted">{tr("Enregistrer crée une nouvelle génération : le conteneur de l'agent est recréé.")}</span>}
      </div>
    </>
  );
}

