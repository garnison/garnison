import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type SchedulePreview, type ScheduleView } from "../api";
import { useLive } from "../live";
import { eur, Status, useAction, useData } from "../ui";
import { locale, t } from "../i18n";

// Planifier un agent sans écrire d'expression cron : presets, constructeur, ou cron libre.

type Mode = "jour" | "semaine" | "hebdo" | "mois" | "heures" | "minutes" | "cron";
type Form = { mode: Mode; time: string; dow: string; dom: string; every: string; cron: string };

const DAYS: [string, string][] = [["1", t("lundi")], ["2", t("mardi")], ["3", t("mercredi")], ["4", t("jeudi")], ["5", t("vendredi")], ["6", t("samedi")], ["0", t("dimanche")]];
const PRESETS: [string, string][] = [
  ["0 8 * * *", t("Chaque matin à 8 h")], ["0 8 * * 1-5", t("En semaine à 8 h")], ["0 * * * *", t("Chaque heure")],
  ["*/15 * * * *", t("Toutes les 15 min")], ["0 9 * * 1", t("Chaque lundi à 9 h")], ["0 6 1 * *", t("Le 1er du mois")],
];
const EMPTY: Form = { mode: "jour", time: "08:00", dow: "1", dom: "1", every: "6", cron: "" };

export function toCron(f: Form): string {
  const [h, m] = f.time.split(":").map((x) => String(Number(x)));
  switch (f.mode) {
    case "jour": return `${m} ${h} * * *`;
    case "semaine": return `${m} ${h} * * 1-5`;
    case "hebdo": return `${m} ${h} * * ${f.dow}`;
    case "mois": return `${m} ${h} ${f.dom} * *`;
    case "heures": return f.every === "1" ? "0 * * * *" : `0 */${f.every} * * *`;
    case "minutes": return `*/${f.every} * * * *`;
    default: return f.cron.trim();
  }
}

export function fromCron(expr: string | null): Form {
  if (!expr) return EMPTY;
  const p = expr.split(" ");
  const num = (x: string) => /^\d+$/.test(x);
  const time = (h: string, m: string) => `${h.padStart(2, "0")}:${m.padStart(2, "0")}`;
  const [mi, ho, dom, mon, dow] = p;
  if (p.length === 5 && num(mi) && num(ho) && mon === "*") {
    if (dom === "*" && dow === "*") return { ...EMPTY, mode: "jour", time: time(ho, mi) };
    if (dom === "*" && dow === "1-5") return { ...EMPTY, mode: "semaine", time: time(ho, mi) };
    if (dom === "*" && /^[0-6]$/.test(dow)) return { ...EMPTY, mode: "hebdo", time: time(ho, mi), dow };
    if (num(dom) && dow === "*") return { ...EMPTY, mode: "mois", time: time(ho, mi), dom };
  }
  if (expr === "0 * * * *") return { ...EMPTY, mode: "heures", every: "1" };
  let g = /^0 \*\/(\d+) \* \* \*$/.exec(expr);
  if (g && ["2", "3", "4", "6", "8", "12"].includes(g[1])) return { ...EMPTY, mode: "heures", every: g[1] };
  g = /^\*\/(\d+) \* \* \* \*$/.exec(expr);
  if (g && ["5", "10", "15", "30"].includes(g[1])) return { ...EMPTY, mode: "minutes", every: g[1] };
  return { ...EMPTY, mode: "cron", cron: expr };
}

// Heures affichées dans le fuseau du serveur (celui du planificateur), pas celui du navigateur.
export const dayFmt = (iso: string, timeZone?: string) =>
  new Date(iso).toLocaleString(locale, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone });
const secs = (s: number | null) => (s == null ? "–" : s < 60 ? `${Math.round(s)} s` : `${Math.round(s / 60)} min`);

/** Traduction et prochaines échéances d'une expression, calculées par le serveur (même fuseau). */
export function useCronPreview(expr: string) {
  const [state, setState] = useState<{ ok: SchedulePreview | null; error: string | null }>({ ok: null, error: null });
  useEffect(() => {
    if (!expr.trim()) { setState({ ok: null, error: null }); return; }
    let live = true;
    const timer = setTimeout(() => {
      api<SchedulePreview>("/v1/schedule/preview", { query: { expr } })
        .then((ok) => live && setState({ ok, error: null }))
        .catch((e: Error & { hint?: string }) => live && setState({ ok: null, error: e.message + (e.hint ? ` ${e.hint}` : "") }));
    }, 250);
    return () => { live = false; clearTimeout(timer); };
  }, [expr]);
  return state;
}

export default function Schedule({ agent, onChanged }: { agent: string; onChanged?: () => void }) {
  const live = useLive();
  const view = useData(() => api<ScheduleView>(`/v1/agents/${agent}/schedule`), [agent, live.version]);
  const [form, setForm] = useState<Form | null>(null);
  const [act, busy] = useAction();
  const v = view.data;
  useEffect(() => { if (v && form === null) setForm(fromCron(v.schedule)); }, [v, form]);
  const f = form ?? EMPTY;
  const expr = toCron(f);
  const preview = useCronPreview(expr);
  const up = (p: Partial<Form>) => setForm({ ...f, ...p });
  const dirty = v != null && expr !== (v.schedule ?? "");

  async function save(schedule: string | null) {
    const r = await act(() => api<ScheduleView & { action: string }>(`/v1/agents/${agent}/schedule`, { method: "PUT", body: { schedule } }),
      (r) => (r.action === "unchanged" ? t("Aucun changement") : schedule ? t("Planifié : {d}", { d: r.description }) : t("Planification retirée")));
    if (r) { setForm(fromCron(r.schedule)); view.reload(); onChanged?.(); }
  }

  if (!v) return null;
  return (
    <div className="card" style={{ gridColumn: "1 / -1" }}>
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2 style={{ margin: 0 }}>{t("Planification")}</h2>
        <button className="primary" disabled={busy || v.paused} title={v.paused ? t("Agent en pause") : undefined}
          onClick={() => act(() => api<{ id: number }>(`/v1/agents/${agent}/runs`, { method: "POST", body: {} }), (r) => t("Run #{id} lancé", { id: r.id }))}>
          {t("Lancer maintenant")}
        </button>
      </div>
      <p className="small muted" style={{ margin: "4px 0 12px" }}>
        {v.schedule ? <>{t("Actuellement :")} <b>{v.description}</b> <code>{v.schedule}</code></> : t("Pas de planification : l'agent ne tourne que lancé à la main ou par l'API.")}
        {" "}{t("Fuseau : {tz}.", { tz: v.timezone })}{v.paused && <span className="c-warn"> {t("Agent en pause : les échéances sont ignorées.")}</span>}
      </p>

      <div className="row presets" role="group" aria-label={t("Préréglages")}>
        {PRESETS.map(([c, label]) => (
          <button key={c} className={`small ${expr === c ? "on" : ""}`} aria-pressed={expr === c} onClick={() => setForm(fromCron(c))}>{label}</button>
        ))}
      </div>

      <div className="form" style={{ marginTop: 12 }}>
        <label className="field">{t("Fréquence")}
          <select value={f.mode} onChange={(e) => {
            const mode = e.target.value as Mode;
            up({ mode, every: mode === "minutes" ? "15" : mode === "heures" ? "6" : f.every, cron: mode === "cron" ? expr : f.cron });
          }}>
            <option value="jour">{t("Chaque jour")}</option>
            <option value="semaine">{t("En semaine (lundi → vendredi)")}</option>
            <option value="hebdo">{t("Une fois par semaine")}</option>
            <option value="mois">{t("Une fois par mois")}</option>
            <option value="heures">{t("Toutes les N heures")}</option>
            <option value="minutes">{t("Toutes les N minutes")}</option>
            <option value="cron">{t("Expression cron (avancé)")}</option>
          </select>
        </label>
        {f.mode === "hebdo" && (
          <label className="field">{t("Jour")}
            <select value={f.dow} onChange={(e) => up({ dow: e.target.value })}>{DAYS.map(([v2, l]) => <option key={v2} value={v2}>{l}</option>)}</select>
          </label>
        )}
        {f.mode === "mois" && (
          <label className="field">{t("Jour du mois")}
            <select value={f.dom} onChange={(e) => up({ dom: e.target.value })}>
              {Array.from({ length: 28 }, (_, i) => String(i + 1)).map((d) => <option key={d} value={d}>{d === "1" ? t("1er") : d}</option>)}
            </select>
          </label>
        )}
        {["jour", "semaine", "hebdo", "mois"].includes(f.mode) && (
          <label className="field">{t("Heure")}<input type="time" value={f.time} required onChange={(e) => e.target.value && up({ time: e.target.value })} /></label>
        )}
        {f.mode === "heures" && (
          <label className="field">Intervalle
            <select value={f.every} onChange={(e) => up({ every: e.target.value })}>{["1", "2", "3", "4", "6", "8", "12"].map((n) => <option key={n} value={n}>{n === "1" ? t("chaque heure") : t("toutes les {n} heures", { n })}</option>)}</select>
          </label>
        )}
        {f.mode === "minutes" && (
          <label className="field">Intervalle
            <select value={f.every} onChange={(e) => up({ every: e.target.value })}>{["5", "10", "15", "30"].map((n) => <option key={n} value={n}>{t("toutes les {n} minutes", { n })}</option>)}</select>
          </label>
        )}
        {f.mode === "cron" && (
          <label className="field">{t("Expression cron (5 champs)")}
            <input className="mono" value={f.cron} placeholder="0 7 * * 1-5" onChange={(e) => up({ cron: e.target.value })} />
          </label>
        )}
      </div>

      <div className="schedule-preview" aria-live="polite">
        {preview.error ? <span className="c-bad small">{preview.error}</span> : preview.ok ? (
          <>
            <div><b>{preview.ok.description[0].toUpperCase() + preview.ok.description.slice(1)}</b> <code className="small">{preview.ok.schedule}</code></div>
            <div className="small muted">{t("Prochaines exécutions :")} {preview.ok.next.map((d) => dayFmt(d, preview.ok!.timezone)).join(" · ")}</div>
          </>
        ) : null}
      </div>
      <div className="row" style={{ marginTop: 10 }}>
        <button className="primary" disabled={busy || !dirty || !!preview.error || !expr} onClick={() => save(expr)}>{t("Enregistrer la planification")}</button>
        {v.schedule && <button className="ghost" disabled={busy} onClick={() => save(null)}>{t("Retirer la planification")}</button>}
        {dirty && <button className="ghost" onClick={() => setForm(fromCron(v.schedule))}>{t("Annuler")}</button>}
        <span className="small muted">{t("Enregistrer crée une nouvelle version de l'agent (onglet Versions), tracée dans l'audit.")}</span>
      </div>

      <h3 style={{ marginTop: 20 }}>{t("Exécutions planifiées")}</h3>
      {v.history.length === 0 ? <div className="empty">{t("Aucune exécution planifiée pour l'instant.")}</div> : (
        <table>
          <thead><tr><th>{t("Échéance")}</th><th>{t("Run")}</th><th>{t("Statut")}</th><th className="num">{t("Retard")}</th><th className="num">{t("Durée")}</th><th className="num">{t("Coût")}</th></tr></thead>
          <tbody>
            {v.history.map((h) => (
              <tr key={h.runId}>
                <td className="small">{dayFmt(h.scheduledFor, v.timezone)}</td>
                <td><Link to={`/runs/${h.runId}`}>#{h.runId}</Link></td>
                <td><Status value={h.status} title={h.error} /></td>
                <td className="num small" title={t("Entre l'échéance et le démarrage")}>{secs(h.delaySeconds)}</td>
                <td className="num small">{secs(h.durationSeconds)}</td>
                <td className="num small">{eur(h.costEur)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
