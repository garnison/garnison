import { useEffect, useState } from "react";
import { api, type ResourceItem } from "../api";
import { get, set, type Manifest } from "../manifest";
import { Command, Field, KeyValues, Num, Select, Text } from "./fields";
import { t } from "../i18n";

type Mode = "url" | "image" | "stdio";

function modeOf(s: Record<string, any>): Mode {
  if (s.transport === "stdio") return "stdio";
  return s.image ? "image" : "url";
}

export default function ToolForm({ m, onChange }: { m: Manifest; onChange: (m: Manifest) => void }) {
  const s = m.spec;
  const up = (path: (string | number)[], v: unknown) => onChange(set(m, ["spec", ...path], v));
  const [secrets, setSecrets] = useState<string[]>([]);
  useEffect(() => { api<{ items: ResourceItem[] }>("/v1/secrets").then((r) => setSecrets(r.items.map((x) => x.name))).catch(() => {}); }, []);
  // Le mode est retenu ici : on ne peut pas le déduire d'un champ image encore vide.
  const [mode, setModeState] = useState<Mode>(() => modeOf(s));

  function setMode(next: Mode) {
    setModeState(next);
    const keep = { type: "mcp", env: s.env, secretRef: s.secretRef, allowedAgents: s.allowedAgents, mounts: s.mounts };
    const spec = next === "url" ? { ...keep, transport: "http", url: s.url ?? "" }
      : next === "image" ? { ...keep, transport: "http", image: s.image ?? "", port: s.port, path: s.path, command: s.command }
      : { ...keep, transport: "stdio", command: s.command ?? [] };
    onChange(set(m, ["spec"], spec));
  }
  const mounts: { hostPath: string; path: string }[] = s.mounts ?? [];

  return (
    <>
      <fieldset>
        <legend>{t("Serveur MCP")}</legend>
        <div className="choice" style={{ marginBottom: 12 }}>
          {([["url", t("Serveur existant (URL)")], ["image", t("Image Docker gérée par Garnison")], ["stdio", t("Commande stdio (npx, uvx…)")]] as [Mode, string][]).map(([k, l]) => (
            <label key={k} className={mode === k ? "on" : ""}><input type="radio" checked={mode === k} onChange={() => setMode(k)} /> {l}</label>
          ))}
        </div>
        <div className="form">
          {mode === "url" && (
            <Field label={t("URL MCP")} wide hint={t("Joignable depuis la passerelle MCP (réseau garnison-tools), ex. http://mon-serveur:8000/mcp")}>
              <Text value={s.url} placeholder="http://server:8000/mcp" onChange={(v) => up(["url"], v)} />
            </Field>
          )}
          {mode === "image" && (
            <>
              <Field label={t("Image")} wide hint={t("Téléchargée et lancée par le réconciliateur (conteneur garnison-tool-<nom>).")}>
                <Text value={s.image} placeholder="docker.gitea.com/gitea-mcp-server:1.13.0" onChange={(v) => up(["image"], v)} />
              </Field>
              <Field label={t("Port")}><Num value={s.port} placeholder="8000" onChange={(v) => up(["port"], v)} /></Field>
              <Field label={t("Chemin MCP")}><Text value={s.path} placeholder="/mcp" onChange={(v) => up(["path"], v)} /></Field>
              <Field label={t("Commande (facultatif)")} wide hint={t("Surcharge le CMD de l'image.")}>
                <Command value={s.command} placeholder='/app/gitea-mcp -t http -p 8000 -r' onChange={(v) => up(["command"], v)} />
              </Field>
            </>
          )}
          {mode === "stdio" && (
            <Field label={t("Commande")} wide hint={t("Lancée dans le pont MCP de Garnison (Node 24 et Python disponibles).")}>
              <Command value={s.command} placeholder="npx -y @modelcontextprotocol/server-filesystem@2.4.0 /data" onChange={(v) => up(["command"], v)} />
            </Field>
          )}
        </div>
      </fieldset>

      {mode !== "url" && (
        <fieldset>
          <legend>{t("Environnement et dossiers")}</legend>
          <Field label={t("Variables d'environnement")} hint={t("Pas de secret ici : utilise le champ Secret ci-dessous.")}>
            <KeyValues value={s.env} keyPlaceholder="VARIABLE" onChange={(v) => up(["env"], v)} />
          </Field>
          <div style={{ marginTop: 12 }}>
            <div className="small muted" style={{ marginBottom: 4 }}>{t("Dossiers de l'hôte, montés en lecture seule")}</div>
            {mounts.map((mt, i) => (
              <div className="row" key={i} style={{ marginBottom: 6 }}>
                <input placeholder={t("/srv/partage (hôte)")} value={mt.hostPath} onChange={(e) => up(["mounts", i, "hostPath"], e.target.value)} style={{ flex: 1 }} />
                <span className="muted">→</span>
                <input placeholder={t("/data (conteneur)")} value={mt.path} onChange={(e) => up(["mounts", i, "path"], e.target.value)} style={{ flex: 1 }} />
                <button type="button" className="ghost small" onClick={() => up(["mounts"], mounts.filter((_, j) => j !== i))}>✕</button>
              </div>
            ))}
            <button type="button" className="small" onClick={() => up(["mounts"], [...mounts, { hostPath: "", path: "" }])}>{t("Ajouter un dossier")}</button>
          </div>
        </fieldset>
      )}

      <fieldset>
        <legend>{t("Accès")}</legend>
        <div className="form">
          <Field label={t("Secret de l'outil")} hint={t("Ajouté par la passerelle (Authorization: Bearer) ; jamais donné au conteneur ni à l'agent.")}>
            <Select value={s.secretRef} options={secrets} empty={t("— aucun —")} onChange={(v) => up(["secretRef"], v)} />
          </Field>
        </div>
        <div style={{ marginTop: 12 }}>
          <Field label={t("Agents autorisés (labels exigés)")} hint={t("Vide : tout agent peut demander cet outil (déconseillé).")}>
            <KeyValues value={get(m, ["spec", "allowedAgents", "selector"])} keyPlaceholder="label" onChange={(v) => up(["allowedAgents", "selector"], v)} />
          </Field>
        </div>
      </fieldset>
    </>
  );
}
