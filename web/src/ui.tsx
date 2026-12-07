import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { locale, t } from "./i18n";

// --- Formats -----------------------------------------------------------------------------

const eurFmt = new Intl.NumberFormat(locale, { style: "currency", currency: "EUR", maximumFractionDigits: 4 });
export function eur(v: number | null | undefined): string {
  if (v === null || v === undefined) return "–";
  if (v === 0) return "0 €";
  return v < 0.01 ? eurFmt.format(v) : new Intl.NumberFormat(locale, { style: "currency", currency: "EUR" }).format(v);
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "–";
  return new Date(iso).toLocaleString(locale, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "–";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  const fut = s < 0;
  const a = Math.abs(s);
  const d = a < 60 ? `${a} s` : a < 3600 ? `${Math.round(a / 60)} min` : a < 86400 ? `${Math.round(a / 3600)} h` : t("{n} j", { n: Math.round(a / 86400) });
  return fut ? t("dans {d}", { d }) : t("il y a {d}", { d });
}

export function tokens(u: { inputTokens: number; outputTokens: number }): string {
  return (u.inputTokens + u.outputTokens).toLocaleString(locale);
}

// --- Badges ------------------------------------------------------------------------------

export const PHASE: Record<string, [string, string]> = {
  running: ["c-ok", t("en marche")], pending: ["c-info", t("en attente")], paused: ["c-warn", t("en pause")],
  failed: ["c-bad", t("en échec")], completed: ["c-muted", t("terminé")],
  queued: ["c-info", t("en file")], succeeded: ["c-ok", t("réussi")], cancelled: ["c-muted", t("annulé")],
  pending_approval: ["c-warn", t("en attente")], approved: ["c-info", t("approuvée")], executed: ["c-ok", t("exécutée")],
  denied: ["c-bad", t("refusée")], expired: ["c-muted", t("expirée")], ok: ["c-ok", "ok"],
  delivered: ["c-ok", t("livré")], waiting: ["c-info", t("en attente")],
};

export function Status({ value, title }: { value: string; title?: string | null }) {
  const [cls, label] = PHASE[value] ?? ["c-muted", value];
  return <span className={`badge ${cls}`} title={title ?? undefined}>{label}</span>;
}

export function Budget({ spent, cap }: { spent: number; cap: number }) {
  const pct = cap > 0 ? Math.min(100, (spent / cap) * 100) : 0;
  const cls = pct >= 100 ? "bad" : pct >= 70 ? "warn" : "";
  return (
    <div title={t("{spent} sur {cap}", { spent: eur(spent), cap: eur(cap) })}>
      <div className="small num" style={{ textAlign: "left" }}>{eur(spent)} <span className="muted">/ {eur(cap)}</span></div>
      <div className={`bar ${cls}`}><div style={{ width: `${pct}%` }} /></div>
    </div>
  );
}

// --- Notifications -----------------------------------------------------------------------

type Toast = { id: number; text: string; tone: "ok" | "bad" | "warn" | "info" };
const ToastCtx = createContext<(text: string, tone?: Toast["tone"]) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const next = useRef(1);
  const push = useCallback((text: string, tone: Toast["tone"] = "info") => {
    const id = next.current++;
    setItems((xs) => [...xs.slice(-4), { id, text, tone }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), tone === "bad" ? 9000 : 5000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => <div key={t.id} className={`toast ${t.tone}`}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}

// --- Données -----------------------------------------------------------------------------

/** Charge une donnée, la recharge à la demande ou toutes les `every` ms. */
export function useData<T>(load: () => Promise<T>, deps: unknown[], every?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    let live = true;
    load().then((d) => { if (live) { setData(d); setError(null); } })
      .catch((e: Error) => { if (live) setError(e.message); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);
  useEffect(() => {
    if (!every) return;
    const h = setInterval(reload, every);
    return () => clearInterval(h);
  }, [every, reload]);
  return { data, error, reload };
}

/** Exécute une action avec retour visuel ; renvoie [lancer, en cours]. */
export function useAction() {
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const run = useCallback(async <T,>(fn: () => Promise<T>, okText?: string | ((r: T) => string)) => {
    setBusy(true);
    try {
      const r = await fn();
      if (okText) toast(typeof okText === "function" ? okText(r) : okText, "ok");
      return r;
    } catch (e) {
      const err = e as Error & { hint?: string };
      toast(err.message + (err.hint ? ` — ${err.hint}` : ""), "bad");
      return undefined;
    } finally {
      setBusy(false);
    }
  }, [toast]);
  return [run, busy] as const;
}

export function ErrorBox({ error }: { error: string | null }) {
  return error ? <div className="banner bad">{error}</div> : null;
}

export function Loading({ what = t("Chargement") }: { what?: string }) {
  return <div className="empty">{what}…</div>;
}

// --- Score de risque ---------------------------------------------------------------------

const GRADE_TONE: Record<string, string> = { A: "ok", B: "ok", C: "warn", D: "warn", E: "bad", F: "bad" };
const GRADE_LABEL: Record<string, string> = {
  A: t("risque très faible"), B: t("risque faible"), C: t("risque modéré"), D: t("risque notable"), E: t("risque élevé"), F: t("risque très élevé"),
};

/** Agent passé sur un modèle de secours (panne, clé refusée, budget du jour atteint). */
export function FallbackBadge({ fb }: { fb?: { from: string; to: string; reason: string; since: string } | null }) {
  if (!fb) return null;
  const why = fb.reason === "budget" ? t("budget du jour atteint") : fb.reason;
  return (
    <span className="chip warn" title={t("{from} indisponible ({why}) depuis {since} : appels envoyés à {to}", { from: fb.from, why, since: new Date(fb.since).toLocaleString(locale), to: fb.to })}>
      ⤵ {t("secours :")} {fb.to}
    </span>
  );
}

export function RiskBadge({ grade, points, big }: { grade?: string; points?: number; big?: boolean }) {
  if (!grade) return <span className="muted">–</span>;
  return (
    <span className={`risk risk-${GRADE_TONE[grade]} ${big ? "big" : ""}`} title={`${GRADE_LABEL[grade]}${points !== undefined ? ` (${t("{n} points", { n: points })})` : ""}`}
      aria-label={t("Note de risque {grade} : {label}", { grade, label: GRADE_LABEL[grade] })}>{grade}</span>
  );
}

export function riskLabel(grade: string) { return GRADE_LABEL[grade] ?? ""; }
