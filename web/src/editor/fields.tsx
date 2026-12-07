// Petits éditeurs réutilisables.
import { useState, type ReactNode } from "react";
import { t } from "../i18n";

export function Field({ label, hint, children, wide }: { label: string; hint?: ReactNode; children: ReactNode; wide?: boolean }) {
  return (
    <label className="field" style={wide ? { gridColumn: "1 / -1" } : undefined}>
      {label}
      {children}
      {hint && <span className="small muted" style={{ fontWeight: 400 }}>{hint}</span>}
    </label>
  );
}

export function Text({ value, onChange, ...rest }: { value: string | undefined; onChange: (v: string | undefined) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  return <input {...rest} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value)} />;
}

export function Num({ value, onChange, ...rest }: { value: number | undefined; onChange: (v: number | undefined) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  return <input type="number" {...rest} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))} />;
}

export function Select<T extends string>({ value, options, onChange, empty }: { value: T | undefined; options: readonly (T | [T, string])[]; onChange: (v: T | undefined) => void; empty?: string }) {
  return (
    <select value={value ?? ""} onChange={(e) => onChange((e.target.value || undefined) as T | undefined)}>
      {empty !== undefined && <option value="">{empty}</option>}
      {options.map((o) => {
        const [v, l] = Array.isArray(o) ? o : [o, o];
        return <option key={v} value={v}>{l}</option>;
      })}
    </select>
  );
}

/** Dictionnaire clé → valeur (labels, variables d'environnement, sélecteurs). */
export function KeyValues({ value, onChange, keyPlaceholder = t("clé"), valuePlaceholder = t("valeur") }: { value: Record<string, string> | undefined; onChange: (v: Record<string, string>) => void; keyPlaceholder?: string; valuePlaceholder?: string }) {
  const entries = Object.entries(value ?? {});
  const [k, setK] = useState("");
  const [v, setV] = useState("");
  const update = (list: [string, string][]) => onChange(Object.fromEntries(list.filter(([a]) => a)));
  return (
    <div className="kvedit">
      {entries.map(([key, val], i) => (
        <div className="row" key={key}>
          <input value={key} onChange={(e) => update(entries.map((x, j) => (j === i ? [e.target.value, x[1]] : x)))} />
          <input value={val} onChange={(e) => update(entries.map((x, j) => (j === i ? [x[0], e.target.value] : x)))} style={{ flex: 1 }} />
          <button type="button" className="ghost small" onClick={() => update(entries.filter((_, j) => j !== i))} aria-label={t("Retirer")}>✕</button>
        </div>
      ))}
      <div className="row">
        <input placeholder={keyPlaceholder} value={k} onChange={(e) => setK(e.target.value)} />
        <input placeholder={valuePlaceholder} value={v} onChange={(e) => setV(e.target.value)} style={{ flex: 1 }} />
        <button type="button" className="small" disabled={!k} onClick={() => { update([...entries, [k, v]]); setK(""); setV(""); }}>{t("Ajouter")}</button>
      </div>
    </div>
  );
}

/** Liste de textes, un par ligne. */
export function Lines({ value, onChange, rows = 3, placeholder }: { value: string[] | undefined; onChange: (v: string[] | undefined) => void; rows?: number; placeholder?: string }) {
  const [text, setText] = useState((value ?? []).join("\n"));
  return (
    <textarea rows={rows} placeholder={placeholder} value={text}
      onChange={(e) => { setText(e.target.value); const l = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean); onChange(l.length ? l : undefined); }} />
  );
}

/** Commande : liste d'arguments, saisie comme une ligne de shell simple (guillemets acceptés). */
export function Command({ value, onChange, placeholder }: { value: string[] | undefined; onChange: (v: string[] | undefined) => void; placeholder?: string }) {
  const [text, setText] = useState(join(value));
  return <input className="mono" style={{ width: "100%" }} placeholder={placeholder} value={text}
    onChange={(e) => { setText(e.target.value); const a = split(e.target.value); onChange(a.length ? a : undefined); }} />;
}

function join(a?: string[]) {
  return (a ?? []).map((x) => (/[\s"]/.test(x) ? JSON.stringify(x) : x)).join(" ");
}
function split(s: string): string[] {
  const out: string[] = [];
  const re = /"((?:[^"\\]|\\.)*)"|(\S+)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(s))) out.push(m[1] !== undefined ? m[1].replace(/\\(.)/g, "$1") : m[2]);
  return out;
}
