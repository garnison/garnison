// Lecteur de replay : rejoue une chronologie étape par étape (lecture, pause, pas à pas, ×1/×4).
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Markdown } from "./markdown";
import { eur } from "./ui";
import { locale, t } from "./i18n";

export interface Step {
  i: number; ts: string | null; offsetMs: number; runId: number; type: string; role?: string; text?: string;
  tool?: string; args?: unknown; error?: boolean | string | null; status?: string; approval?: number;
  costEur?: number; tokens?: number; toolCalls?: number; level?: string;
  checkpoint?: { runId: number; seq: number } | null;
}
export interface Replay { kind: string; id: number; agent: string; title: string; steps: Step[]; durationMs: number; costEur: number; toolCalls: number }

const MIN_GAP = 180, MAX_GAP = 2500; // les longs silences (approbation, réflexion) sont raccourcis

function fmtMs(ms: number) {
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")}`;
}

export default function Player({ data, shared }: { data: Replay; shared?: boolean }) {
  const n = data.steps.length;
  const [shown, setShown] = useState(Math.min(1, n)); // nombre d'étapes affichées
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<1 | 4>(1);
  const cur = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!playing) return;
    if (shown >= n) { setPlaying(false); return; }
    const gap = data.steps[shown].offsetMs - data.steps[shown - 1].offsetMs;
    const t = setTimeout(() => setShown((s) => s + 1), Math.min(MAX_GAP, Math.max(MIN_GAP, gap)) / speed);
    return () => clearTimeout(t);
  }, [playing, shown, speed, n, data.steps]);

  useEffect(() => { cur.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [shown]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT" || (e.target as HTMLElement).tagName === "TEXTAREA") return;
      if (e.key === " ") { e.preventDefault(); setPlaying((p) => !p); }
      if (e.key === "ArrowRight") setShown((s) => Math.min(n, s + 1));
      if (e.key === "ArrowLeft") setShown((s) => Math.max(1, s - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [n]);

  const at = data.steps[shown - 1];
  return (
    <div className="card player">
      <div className="player-bar">
        <div className="row" role="toolbar" aria-label={t("Lecture")}>
          <button className="ghost" aria-label={t("Début")} onClick={() => { setPlaying(false); setShown(1); }}>⏮</button>
          <button className="ghost" aria-label={t("Étape précédente")} onClick={() => setShown((s) => Math.max(1, s - 1))}>◀</button>
          <button className="primary" aria-label={playing ? t("Pause") : t("Lecture")} onClick={() => { if (shown >= n) setShown(1); setPlaying((p) => !p); }}>{playing ? `⏸ ${t("Pause")}` : `▶ ${t("Lecture")}`}</button>
          <button className="ghost" aria-label={t("Étape suivante")} onClick={() => setShown((s) => Math.min(n, s + 1))}>▶</button>
          <button className="ghost" aria-label={t("Fin")} onClick={() => { setPlaying(false); setShown(n); }}>⏭</button>
          <button aria-label={t("Vitesse")} onClick={() => setSpeed((v) => (v === 1 ? 4 : 1))}>×{speed}</button>
        </div>
        <input type="range" min={1} max={Math.max(1, n)} value={shown} aria-label={t("Position")}
          onChange={(e) => { setPlaying(false); setShown(+e.target.value); }} style={{ flex: 1 }} />
        <span className="small muted mono">{shown}/{n} · {fmtMs(at?.offsetMs ?? 0)} / {fmtMs(data.durationMs)}</span>
      </div>
      <div className="chat-log replay-log">
        {data.steps.slice(0, shown).map((s, k) => (
          <div key={s.i} ref={k === shown - 1 ? cur : undefined} className={`replay-step ${k === shown - 1 ? "current" : ""}`}>
            <StepView s={s} />
            {k === shown - 1 && s.checkpoint && (
              <div className="small muted replay-ckpt">
                {shared ? <>checkpoint #{s.checkpoint.seq}</> : <Link to={`/runs/${s.checkpoint.runId}`}>{t("checkpoint #{seq} du run #{run}", { seq: s.checkpoint.seq, run: s.checkpoint.runId })}</Link>}
                {" "}· {s.ts ? new Date(s.ts).toLocaleTimeString(locale) : ""}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function StepView({ s }: { s: Step }) {
  if (s.type === "message") return <div className={`bubble ${s.role === "user" ? "user" : "agent"}`}>{s.role === "user" ? <div className="msg">{s.text}</div> : <Markdown text={s.text ?? ""} />}</div>;
  if (s.type === "tool_call") return <div className="tool-line">🔧 <code>{s.tool}</code> {s.args ? <span className="muted">{JSON.stringify(s.args).slice(0, 140)}</span> : null}</div>;
  if (s.type === "tool_result") return (
    <details className={`tool-line ${s.error ? "bad" : ""}`} open={!!s.error}>
      <summary>{s.error ? `⛔ ${t("refusé ou en échec")}` : `↳ ${t("résultat")}`} <code>{s.tool}</code></summary><pre>{s.text}</pre>
    </details>
  );
  if (s.type === "approval") return <div className="chat-notice warn">{s.text}</div>;
  if (s.type === "notice") return <div className={`chat-notice ${s.level === "error" ? "bad" : ""}`}>{s.text}</div>;
  if (s.type === "turn_end") return (
    <div className="turn-meta small muted">{t("fin du run #{id} : {status}", { id: s.runId, status: s.status ?? "" })}{s.error ? ` (${s.error})` : ""} · {t("{n} tokens", { n: (s.tokens ?? 0).toLocaleString(locale) })} · {t("{n} appel(s) d'outils", { n: s.toolCalls ?? 0 })} · {eur(s.costEur)}</div>
  );
  return null;
}
