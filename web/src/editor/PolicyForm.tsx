import { useEffect, useState } from "react";
import { api, type ResourceItem } from "../api";
import { get, set, type Manifest } from "../manifest";
import { Field, KeyValues, Lines, Num, Text } from "./fields";
import { t } from "../i18n";

const NETWORKS = ["restricted", "open", "none"] as const;

export default function PolicyForm({ m, onChange }: { m: Manifest; onChange: (m: Manifest) => void }) {
  const up = (path: (string | number)[], v: unknown) => onChange(set(m, ["spec", ...path], v));
  const [tools, setTools] = useState<string[]>([]);
  useEffect(() => { api<{ items: ResourceItem[] }>("/v1/tools").then((r) => setTools(r.items.map((x) => x.name))).catch(() => {}); }, []);
  const deny: { ref: string; actions: string[] }[] = get(m, ["spec", "tools", "deny"]) ?? [];
  const network: string[] | undefined = m.spec.network;

  return (
    <>
      <fieldset>
        <legend>{t("Agents concernés")}</legend>
        <Field label={t("Labels exigés")} hint={t("Vide : la policy s'applique à tous les agents.")}>
          <KeyValues value={m.spec.selector} keyPlaceholder="label" onChange={(v) => up(["selector"], v)} />
        </Field>
      </fieldset>
      <fieldset>
        <legend>{t("Modèles autorisés")}</legend>
        <Field label={t("Un par ligne, fournisseur/nom, jokers acceptés")} hint={t("Vide : pas de restriction.")}>
          <Lines value={get(m, ["spec", "models", "allow"])} placeholder={"anthropic/claude-haiku-*\nollama/*"} onChange={(v) => up(["models"], v ? { allow: v } : undefined)} />
        </Field>
      </fieldset>
      <fieldset>
        <legend>{t("Actions interdites")}</legend>
        {deny.map((d, i) => (
          <div className="row" key={i} style={{ marginBottom: 6 }}>
            <select value={d.ref} onChange={(e) => up(["tools", "deny", i, "ref"], e.target.value)}>
              {[...new Set([d.ref, ...tools])].filter(Boolean).map((x) => <option key={x}>{x}</option>)}
            </select>
            <input className="mono" style={{ flex: 1 }} placeholder="delete_file, create_release" value={d.actions.join(", ")}
              onChange={(e) => up(["tools", "deny", i, "actions"], e.target.value.split(",").map((a) => a.trim()).filter(Boolean))} />
            <button type="button" className="ghost small" onClick={() => up(["tools"], deny.length > 1 ? { deny: deny.filter((_, j) => j !== i) } : undefined)}>✕</button>
          </div>
        ))}
        <button type="button" className="small" disabled={!tools.length} onClick={() => up(["tools", "deny"], [...deny, { ref: tools[0], actions: [] }])}>{t("Interdire des actions d'un outil")}</button>
      </fieldset>
      <fieldset>
        <legend>{t("Réseau et plafonds")}</legend>
        <div className="small muted" style={{ marginBottom: 6 }}>{t("Modes réseau autorisés (aucun coché : pas de restriction)")}</div>
        <div className="choice" style={{ marginBottom: 12 }}>
          {NETWORKS.map((n) => {
            const on = network?.includes(n) ?? false;
            return (
              <label key={n} className={on ? "on" : ""}>
                <input type="checkbox" checked={on} onChange={(e) => {
                  const next = e.target.checked ? [...(network ?? []), n] : (network ?? []).filter((x) => x !== n);
                  up(["network"], next.length ? next : undefined);
                }} /> {n}
              </label>
            );
          })}
        </div>
        <div className="form">
          <Field label={t("Plafond par jour")}><Text value={get(m, ["spec", "limits", "maxCostPerDay"])} placeholder="2 EUR" onChange={(v) => up(["limits", "maxCostPerDay"], v)} /></Field>
          <Field label={t("Durée max d'un run")}><Text value={get(m, ["spec", "limits", "timeout"])} placeholder="1h" onChange={(v) => up(["limits", "timeout"], v)} /></Field>
          <Field label={t("Appels d'outils max / run")}><Num value={get(m, ["spec", "limits", "maxToolCallsPerRun"])} onChange={(v) => up(["limits", "maxToolCallsPerRun"], v)} /></Field>
          <Field label={t("Tokens max / run")}><Num value={get(m, ["spec", "limits", "maxTokensPerRun"])} onChange={(v) => up(["limits", "maxTokensPerRun"], v)} /></Field>
        </div>
      </fieldset>
    </>
  );
}
