import { get, set, type Manifest } from "../manifest";
import { Field, Text } from "./fields";
import { t } from "../i18n";

type Source = "store" | "env" | "file";

export default function SecretForm({ m, onChange, value, onValue, hasValue }: {
  m: Manifest; onChange: (m: Manifest) => void; value: string; onValue: (v: string) => void; hasValue: boolean;
}) {
  const src = m.spec.source ?? {};
  const kind: Source = src.env ? "env" : src.file ? "file" : "store";
  const setKind = (k: Source) => onChange(set(m, ["spec", "source"], k === "store" ? { store: true } : { [k]: "" }));
  return (
    <fieldset>
      <legend>{t("Valeur")}</legend>
      <div className="choice" style={{ marginBottom: 12 }}>
        {([["store", t("Chiffrée dans Garnison (recommandé)")], ["env", t("Variable d'environnement")], ["file", t("Fichier")]] as [Source, string][]).map(([k, l]) => (
          <label key={k} className={kind === k ? "on" : ""}><input type="radio" checked={kind === k} onChange={() => setKind(k)} /> {l}</label>
        ))}
      </div>
      <div className="form">
        {kind === "store" && (
          <Field label={hasValue ? t("Nouvelle valeur (laisser vide pour ne pas changer)") : t("Valeur")} wide
            hint={t("Chiffrée (AES-256-GCM) à l'enregistrement, jamais réaffichée. Les passerelles l'utilisent aussitôt.")}>
            <input type="password" autoComplete="new-password" value={value} onChange={(e) => onValue(e.target.value)} />
          </Field>
        )}
        {kind === "env" && (
          <Field label={t("Variable")} hint={t("Lue par les passerelles (secrets.env).")}>
            <Text className="mono" value={get(m, ["spec", "source", "env"])} placeholder="ANTHROPIC_API_KEY" onChange={(v) => onChange(set(m, ["spec", "source", "env"], v ?? ""))} />
          </Field>
        )}
        {kind === "file" && (
          <Field label={t("Fichier")} hint={t("Lu par les passerelles.")}>
            <Text className="mono" value={get(m, ["spec", "source", "file"])} placeholder="/run/secrets/cle" onChange={(v) => onChange(set(m, ["spec", "source", "file"], v ?? ""))} />
          </Field>
        )}
      </div>
    </fieldset>
  );
}
