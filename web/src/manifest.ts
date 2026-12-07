// Manifestes Garnison côté interface : nettoyage, YAML, chemins.
import { parse, stringify } from "yaml";
import { t } from "./i18n";

export type Kind = "Agent" | "Tool" | "Secret" | "Policy";
export const PLURAL: Record<Kind, string> = { Agent: "agents", Tool: "tools", Secret: "secrets", Policy: "policies" };
export const KIND_OF: Record<string, Kind> = { agents: "Agent", tools: "Tool", secrets: "Secret", policies: "Policy" };
export const LABEL: Record<Kind, string> = { Agent: t("agent"), Tool: t("outil"), Secret: t("secret"), Policy: t("policy") };

export interface Manifest {
  apiVersion: string;
  kind: Kind;
  metadata: { name: string; labels?: Record<string, string>; description?: string };
  spec: Record<string, any>;
}

/** Retire les valeurs nulles et les objets/listes vides : le YAML reste lisible et la
 *  validation applique ses valeurs par défaut. */
export function clean<T>(v: T): T {
  if (Array.isArray(v)) return v.map(clean).filter((x) => x !== undefined) as T;
  if (v && typeof v === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, x] of Object.entries(v)) {
      const c = clean(x);
      if (c === null || c === undefined || c === "") continue;
      if (typeof c === "object" && !Array.isArray(c) && Object.keys(c).length === 0) continue;
      if (Array.isArray(c) && c.length === 0) continue;
      out[k] = c;
    }
    return out as T;
  }
  return v;
}

export function toYaml(m: Manifest): string {
  const c = clean(m);
  return stringify({ apiVersion: c.apiVersion, kind: c.kind, metadata: c.metadata, spec: c.spec ?? {} }, { lineWidth: 100 });
}

export function fromYaml(text: string): Manifest {
  const m = parse(text);
  if (!m || typeof m !== "object" || Array.isArray(m)) throw new Error(t("Un seul manifeste attendu."));
  return { ...m, metadata: m.metadata ?? { name: "" }, spec: m.spec ?? {} } as Manifest;
}

export function blank(kind: Kind): Manifest {
  const base = { apiVersion: "garnison.dev/v1", kind, metadata: { name: "", labels: {} } };
  switch (kind) {
    case "Agent":
      return { ...base, spec: { model: { provider: "anthropic", name: "claude-haiku-5-5", secretRef: "anthropic-key" }, prompt: { text: "" }, tools: [], runtime: { network: "restricted" } } };
    case "Tool":
      return { ...base, spec: { type: "mcp", transport: "http", url: "" } };
    case "Secret":
      return { ...base, spec: { source: { store: true } } };
    case "Policy":
      return { ...base, spec: { selector: {} } };
  }
}

/** Copie modifiée : set(obj, ["spec", "model", "name"], "x"). */
export function set<T extends object>(obj: T, path: (string | number)[], value: unknown): T {
  const copy = structuredClone(obj) as any;
  let cur = copy;
  for (const k of path.slice(0, -1)) {
    if (cur[k] === undefined || cur[k] === null) cur[k] = typeof k === "number" ? [] : {};
    cur = cur[k];
  }
  const last = path[path.length - 1];
  if (value === undefined) delete cur[last];
  else cur[last] = value;
  return copy;
}

export function get(obj: any, path: (string | number)[]): any {
  return path.reduce((cur, k) => (cur == null ? undefined : cur[k]), obj);
}
