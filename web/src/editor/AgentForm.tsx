import { useEffect, useState } from "react";
import { api, type ResourceItem } from "../api";
import { get, set, type Manifest } from "../manifest";
import { Field, Num, Select, Text } from "./fields";
import { dayFmt, useCronPreview } from "../pages/Schedule";
import { t as tr } from "../i18n";

type Catalog = { actions: { name: string; description: string }[] | null; error: string | null };

const PRESETS: [string, string][] = [
  ["", tr("manuel (pas de planification)")], ["0 7 * * *", tr("tous les jours à 7 h")],
  ["0 */6 * * *", tr("toutes les 6 heures")], ["0 8 * * 1", tr("le lundi à 8 h")], ["*/30 * * * *", tr("toutes les 30 minutes")],
];

export default function AgentForm({ m, onChange }: { m: Manifest; onChange: (m: Manifest) => void }) {
  const s = m.spec;
  const up = (path: (string | number)[], v: unknown) => onChange(set(m, ["spec", ...path], v));
  const [secrets, setSecrets] = useState<string[]>([]);
  const [tools, setTools] = useState<ResourceItem[]>([]);
  const [catalogs, setCatalogs] = useState<Record<string, Catalog>>({});

  useEffect(() => {
    api<{ items: ResourceItem[] }>("/v1/secrets").then((r) => setSecrets(r.items.map((x) => x.name))).catch(() => {});
    api<{ items: ResourceItem[] }>("/v1/tools").then((r) => setTools(r.items)).catch(() => {});
  }, []);
  const grants: { ref: string; actions: string[] }[] = s.tools ?? [];
  const gated: string[] = s.approval?.required_for ?? [];
  const cron = useCronPreview(String(get(m, ["spec", "trigger", "schedule"]) ?? ""));

  useEffect(() => {
    for (const g of grants) {
      if (catalogs[g.ref]) continue;
      setCatalogs((c) => ({ ...c, [g.ref]: { actions: null, error: "chargement…" } }));
      api<Catalog>(`/v1/tools/${g.ref}/catalog`).then((r) => setCatalogs((c) => ({ ...c, [g.ref]: r })))
        .catch((e) => setCatalogs((c) => ({ ...c, [g.ref]: { actions: null, error: (e as Error).message } })));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [grants.map((g) => g.ref).join(",")]);

  function toggleTool(ref: string, on: boolean) {
    up(["tools"], on ? [...grants, { ref, actions: [] }] : grants.filter((g) => g.ref !== ref));
  }
  function toggleAction(ref: string, action: string, on: boolean) {
    const next = grants.map((g) => (g.ref === ref ? { ...g, actions: on ? [...g.actions, action] : g.actions.filter((a) => a !== action) } : g));
    let m2 = set(m, ["spec", "tools"], next);
    if (!on) m2 = set(m2, ["spec", "approval", "required_for"], gated.filter((a) => a !== action));
    onChange(m2);
  }
  function toggleGate(action: string, on: boolean) {
    up(["approval", "required_for"], on ? [...gated, action] : gated.filter((a) => a !== action));
  }
  const provider = get(m, ["spec", "model", "provider"]);

  return (
    <>
      <fieldset>
        <legend>{tr("Modèle")}</legend>
        <div className="form">
          <Field label={tr("Fournisseur")}>
            <Select value={provider} options={[["anthropic", "Anthropic (Claude)"], ["openai", "OpenAI"], ["ollama", tr("Ollama (local)")], ["vllm", "vLLM"]]} onChange={(v) => up(["model", "provider"], v)} />
          </Field>
          <Field label={tr("Modèle")} hint={provider === "anthropic" ? tr("ex. claude-haiku-5-5, claude-sonnet-5-5") : provider === "ollama" ? tr("ex. qwen3.5:4b") : undefined}>
            <Text value={get(m, ["spec", "model", "name"])} onChange={(v) => up(["model", "name"], v)} />
          </Field>
          {provider !== "ollama" && (
            <Field label={tr("Clé du fournisseur (secret)")} hint={tr("Jamais vue par l'agent : utilisée par la passerelle.")}>
              <Select value={get(m, ["spec", "model", "secretRef"])} options={secrets} empty={tr("— aucun —")} onChange={(v) => up(["model", "secretRef"], v)} />
            </Field>
          )}
          {provider !== "anthropic" && (
            <Field label={tr("URL du fournisseur")} hint={tr("Ollama sur la machine : http://host.docker.internal:11434")}>
              <Text value={get(m, ["spec", "model", "baseUrl"])} onChange={(v) => up(["model", "baseUrl"], v)} />
            </Field>
          )}
          <Field label={tr("Modèles de secours")} hint={tr("Essayés dans l'ordre si le principal tombe ou si le budget est atteint (secours gratuit). Ex. ollama/qwen2.5:3b")}>
            <FallbackInput value={get(m, ["spec", "model", "fallback"])} onChange={(v) => up(["model", "fallback"], v)} />
          </Field>
        </div>
      </fieldset>

      <fieldset>
        <legend>{tr("Consignes")}</legend>
        <textarea rows={8} value={get(m, ["spec", "prompt", "text"]) ?? ""} placeholder={tr("Tu es…  (rôle, étapes, format de sortie, critères précis)")}
          onChange={(e) => up(["prompt", "text"], e.target.value)} />
      </fieldset>

      <fieldset>
        <legend>{tr("Outils et actions")}</legend>
        <div className="small muted" style={{ marginBottom: 8 }}>{tr("Tout ce qui n'est pas coché est refusé par la passerelle MCP. « Approbation » : l'action attend ta validation.")}</div>
        {tools.length === 0 && <div className="muted">{tr("Aucun outil déclaré. Crée-en un depuis Ressources → Outils.")}</div>}
        {tools.map((t) => {
          const g = grants.find((x) => x.ref === t.name);
          const cat = catalogs[t.name];
          const known = new Set(cat?.actions?.map((a) => a.name) ?? []);
          const extra = (g?.actions ?? []).filter((a) => !known.has(a));
          return (
            <div key={t.name} className={`grant ${g ? "on" : ""}`}>
              <label className="row"><input type="checkbox" checked={!!g} onChange={(e) => toggleTool(t.name, e.target.checked)} /> <b>{t.name}</b> <span className="small muted">{String(t.endpoint ?? "")}</span></label>
              {g && (
                <>
                  {cat?.actions ? (
                    <div className="actions-grid">
                      {[...cat.actions.map((a) => a.name), ...extra].map((a) => (
                        <div key={a} className="row" title={cat.actions?.find((x) => x.name === a)?.description}>
                          <label><input type="checkbox" checked={g.actions.includes(a)} onChange={(e) => toggleAction(t.name, a, e.target.checked)} /> <code>{a}</code></label>
                          {g.actions.includes(a) && <label className="small c-warn"><input type="checkbox" checked={gated.includes(a)} onChange={(e) => toggleGate(a, e.target.checked)} /> {tr("approbation")}</label>}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <div style={{ marginTop: 8 }}>
                      <div className="small c-warn">{tr("Catalogue indisponible ({error}) : saisis les actions, séparées par des virgules.", { error: cat?.error ?? "…" })}</div>
                      <input style={{ width: "100%" }} className="mono" value={g.actions.join(", ")}
                        onChange={(e) => up(["tools"], grants.map((x) => (x.ref === t.name ? { ...x, actions: e.target.value.split(",").map((a) => a.trim()).filter(Boolean) } : x)))} />
                    </div>
                  )}
                </>
              )}
            </div>
          );
        })}
        {gated.length > 0 && (
          <div className="form" style={{ marginTop: 8 }}>
            <Field label={tr("Délai de décision")} hint={tr("Sans réponse : refus. Défaut 1h.")}>
              <Text value={get(m, ["spec", "approval", "timeout"])} placeholder="30m" onChange={(v) => up(["approval", "timeout"], v)} />
            </Field>
          </div>
        )}
      </fieldset>

      <fieldset>
        <legend>{tr("Déclenchement et limites")}</legend>
        <div className="form">
          <Field label={tr("Planification")} hint={<>{tr("cron, fuseau du serveur.")} <code>{get(m, ["spec", "trigger", "schedule"]) ?? tr("manuel")}</code></>}>
            <Select value={PRESETS.some(([v]) => v === (get(m, ["spec", "trigger", "schedule"]) ?? "")) ? (get(m, ["spec", "trigger", "schedule"]) ?? "") : "autre"}
              options={[...PRESETS, ["autre", tr("autre (saisir ci-dessous)")]] as [string, string][]}
              onChange={(v) => v !== "autre" && up(["trigger", "schedule"], v || undefined)} />
          </Field>
          <Field label={tr("Expression cron")} hint={cron.error ? <span className="c-bad">{cron.error}</span> : cron.ok ? <>{cron.ok.description} · {tr("prochaine :")} {dayFmt(cron.ok.next[0], cron.ok.timezone)}</> : undefined}>
            <Text value={get(m, ["spec", "trigger", "schedule"])} placeholder="0 7 * * *" onChange={(v) => up(["trigger", "schedule"], v)} />
          </Field>
          <Field label={tr("Plafond par jour")} hint={tr("ex. 0.50 EUR (défaut du serveur sinon)")}>
            <Text value={get(m, ["spec", "limits", "maxCostPerDay"])} placeholder="0.50 EUR" onChange={(v) => up(["limits", "maxCostPerDay"], v)} />
          </Field>
          <Field label={tr("Durée max d'un run")}><Text value={get(m, ["spec", "limits", "timeout"])} placeholder="15m" onChange={(v) => up(["limits", "timeout"], v)} /></Field>
          <Field label={tr("Appels d'outils max / run")}><Num value={get(m, ["spec", "limits", "maxToolCallsPerRun"])} placeholder="50" onChange={(v) => up(["limits", "maxToolCallsPerRun"], v)} /></Field>
          <Field label={tr("Tokens max / run")}><Num value={get(m, ["spec", "limits", "maxTokensPerRun"])} placeholder="200000" onChange={(v) => up(["limits", "maxTokensPerRun"], v)} /></Field>
          <Field label={tr("Boucle : arrêt au N-ième appel identique")}><Num value={get(m, ["spec", "limits", "maxRepeatedCalls"])} placeholder="3" onChange={(v) => up(["limits", "maxRepeatedCalls"], v)} /></Field>
        </div>
      </fieldset>

      <fieldset>
        <legend>{tr("Exécution")}</legend>
        <div className="form">
          <Field label={tr("Réseau")} hint={tr("restricted : passerelles et API seulement (recommandé).")}>
            <Select value={get(m, ["spec", "runtime", "network"]) ?? "restricted"} options={[["restricted", "restricted"], ["open", tr("open (Internet)")], ["none", "none"]]} onChange={(v) => up(["runtime", "network"], v)} />
          </Field>
          <Field label={tr("Mémoire")}><Text value={memText(get(m, ["spec", "runtime", "memory"]))} placeholder="512Mi" onChange={(v) => up(["runtime", "memory"], v)} /></Field>
          <Field label="CPU"><Text value={get(m, ["spec", "runtime", "cpu"])?.toString()} placeholder="1" onChange={(v) => up(["runtime", "cpu"], v)} /></Field>
          <Field label={tr("Image du runtime")}><Text value={get(m, ["spec", "runtime", "image"])} placeholder="garnison/runtime-python:0.7" onChange={(v) => up(["runtime", "image"], v)} /></Field>
          <Field label={tr("Checkpoints")}>
            <Select value={get(m, ["spec", "checkpoint", "every"]) ?? "tool_call"} options={[["tool_call", tr("après chaque appel d'outil")], ["step", tr("après chaque étape")], ["manual", tr("aucun (pas de reprise)")]]} onChange={(v) => up(["checkpoint", "every"], v)} />
          </Field>
          <Field label={tr("Checkpoints gardés / run")}><Num value={get(m, ["spec", "checkpoint", "retain"])} placeholder="10" onChange={(v) => up(["checkpoint", "retain"], v)} /></Field>
          <Field label={tr("Reprises automatiques max")}><Num value={get(m, ["spec", "checkpoint", "maxResumes"])} placeholder="3" onChange={(v) => up(["checkpoint", "maxResumes"], v)} /></Field>
        </div>
      </fieldset>
    </>
  );
}

function memText(v: unknown): string | undefined {
  if (typeof v === "number") return v % 1024 ** 3 === 0 ? `${v / 1024 ** 3}Gi` : `${Math.round(v / 1024 ** 2)}Mi`;
  return v as string | undefined;
}

type FallbackRef = string | { provider: string; name: string; [k: string]: unknown };

/** Liste « fournisseur/modèle » séparée par des virgules ; garde les objets détaillés existants. */
function FallbackInput({ value, onChange }: { value: unknown; onChange: (v: FallbackRef[] | undefined) => void }) {
  const list = (Array.isArray(value) ? value : []) as FallbackRef[];
  const label = (f: FallbackRef) => (typeof f === "string" ? f : `${f.provider}/${f.name}`);
  const [text, setText] = useState(list.map(label).join(", "));
  return (
    <input
      value={text}
      placeholder="ollama/qwen2.5:3b"
      onChange={(e) => setText(e.target.value)}
      onBlur={() => {
        const parts = text.split(",").map((x) => x.trim()).filter(Boolean);
        const next = parts.map((p) => list.find((f) => label(f) === p) ?? p);
        onChange(next.length ? next : undefined);
      }}
    />
  );
}
