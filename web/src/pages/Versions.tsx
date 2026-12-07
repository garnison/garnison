import { useMemo, useState } from "react";
import { stringify } from "yaml";
import { api } from "../api";
import { diffLines } from "../diff";
import { clean } from "../manifest";
import { ago, ErrorBox, Loading, useAction, useData, when } from "../ui";
import { t } from "../i18n";

interface Rev { revision: number; createdAt: string; actor: string; note: string | null; changes: string[] }

// Ordre habituel des clés (la base les renvoie triées autrement) et aucun repli des longues
// lignes : la comparaison se fait ligne à ligne, comme gsn diff.
const yamlLines = (m: unknown) => {
  const c = clean(m) as Record<string, unknown>;
  const ordered = { apiVersion: c.apiVersion, kind: c.kind, metadata: c.metadata, spec: c.spec };
  return stringify(ordered, { lineWidth: 0 }).trimEnd().split("\n");
};

export default function Versions({ agent, current, onRestored }: { agent: string; current: number; onRestored: () => void }) {
  const hist = useData(() => api<{ items: Rev[] }>(`/v1/agents/${agent}/revisions`), [agent, current]);
  const items = hist.data?.items ?? [];
  const [sel, setSel] = useState<number | null>(null);
  const right = sel ?? items[0]?.revision;
  const idx = items.findIndex((r) => r.revision === right);
  const left = items[idx + 1]?.revision;
  const [act, busy] = useAction();
  const pair = useData(async () => {
    if (right === undefined) return null;
    const get = (n: number) => api<{ manifest: unknown }>(`/v1/agents/${agent}/revisions/${n}`).then((r) => r.manifest);
    const [b, a] = await Promise.all([get(right), left !== undefined ? get(left) : Promise.resolve(null)]);
    return { a, b };
  }, [agent, right, left]);
  const rows = useMemo(() => (pair.data ? diffLines(pair.data.a ? yamlLines(pair.data.a) : [], yamlLines(pair.data.b)) : []), [pair.data]);
  const changed = rows.filter((r) => r.kind !== "same").length;

  if (hist.error) return <ErrorBox error={hist.error} />;
  if (!hist.data) return <Loading />;

  async function restore(n: number) {
    if (!window.confirm(t("Revenir au contenu de la révision {n} ? Une nouvelle révision est créée (rien n'est effacé) et le conteneur de l'agent est recréé.", { n }))) return;
    const r = await act(() => api<{ action: string; generation: number }>(`/v1/agents/${agent}/rollback`, { method: "POST", body: { to: n } }),
      (x) => (x.action === "unchanged" ? t("Déjà identique à cette révision.") : t("Révision {n} restaurée → révision {g}", { n, g: x.generation })));
    if (r) { setSel(null); onRestored(); }
  }

  return (
    <div className="grid2" style={{ gridTemplateColumns: "minmax(240px, 1fr) minmax(0, 2.4fr)" }}>
      <div className="card" style={{ padding: 0 }}>
        <table>
          <thead><tr><th>{t("Révision")}</th><th>{t("Changements")}</th></tr></thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.revision} className={`click ${r.revision === right ? "selected" : ""}`} onClick={() => setSel(r.revision)}>
                <td><b>r{r.revision}</b>{r.revision === current && <span className="badge c-ok plain" style={{ marginLeft: 6 }}>{t("actuelle")}</span>}
                  <div className="small muted">{ago(r.createdAt)} · {r.actor}</div></td>
                <td className="small">{r.changes.map((c) => c.replace(/^spec\./, "")).join(", ")}{r.note && <div className="muted">{r.note}</div>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h2 style={{ margin: 0 }}>{left !== undefined ? `r${left} → r${right}` : t("r{n} (création)", { n: right ?? "" })}</h2>
          <div className="row">
            <span className="small muted">{right !== undefined && when(items[idx]?.createdAt)} · {t("{n} ligne(s) modifiée(s)", { n: changed })}</span>
            {right !== undefined && right !== current && <button className="primary" disabled={busy} onClick={() => restore(right)}>{t("Revenir à r{n}", { n: right })}</button>}
          </div>
        </div>
        {!pair.data ? <Loading /> : (
          <div className="diff" role="table" aria-label={t("Différences entre les deux révisions")}>
            {rows.map((r, i) => (
              <div key={i} className={`diff-row ${r.kind}`} role="row">
                <pre className="l" role="cell">{r.kind === "add" ? "" : r.left}</pre>
                <pre className="r" role="cell">{r.kind === "del" ? "" : r.right}</pre>
              </div>
            ))}
          </div>
        )}
        <div className="small muted" style={{ marginTop: 8 }}>{t("À gauche la révision précédente, à droite la révision choisie. En ligne de commande :")} <code>gsn diff {agent} {left ?? right} {right}</code>, <code>gsn rollback {agent} --to N</code>.</div>
      </div>
    </div>
  );
}
