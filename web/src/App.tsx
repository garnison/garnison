import { useEffect, useRef, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { api, setUnauthorizedHandler, type Approval } from "./api";
import { LiveProvider, useLive } from "./live";
import AccessPage from "./pages/Access";
import BenchPage from "./pages/Bench";
import CataloguePage from "./pages/Catalogue";
import OverviewPage from "./pages/Overview";
import AgentPage from "./pages/Agent";
import AgentsPage from "./pages/Agents";
import ApprovalsPage from "./pages/Approvals";
import AuditPage from "./pages/Audit";
import ResourcesPage from "./pages/Resources";
import RunPage from "./pages/Run";
import ToolPage from "./pages/Tool";
import Editor from "./editor/Editor";
import ReplayPage, { PublicReplay } from "./pages/Replay";
import { useAction, useData } from "./ui";
import { getChoice, setChoice, THEMES, type ThemeChoice } from "./theme";
import { lang, LANGS, setLang, t, type Lang } from "./i18n";

function ThemePicker() {
  const [c, setC] = useState<ThemeChoice>(getChoice);
  return (
    <label className="theme-pick">{t("Thème")}
      <select value={c} onChange={(e) => { const v = e.target.value as ThemeChoice; setC(v); setChoice(v); }}>
        {THEMES.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
    </label>
  );
}

function LangPicker() {
  return (
    <label className="theme-pick">{t("Langue")}
      <select value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
        {LANGS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
      </select>
    </label>
  );
}

function Crest() {
  return (
    <svg width="22" height="22" viewBox="0 0 32 32" aria-hidden="true">
      <path d="M16 2 4 7v8c0 7.5 5.1 13.4 12 15 6.9-1.6 12-7.5 12-15V7z" fill="var(--accent)" />
      <path d="M11 12h10v3H11zm2 3h6v8h-6z" fill="var(--accent-ink)" opacity=".85" />
    </svg>
  );
}

function Login({ onDone }: { onDone: () => void }) {
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    try {
      await api("/v1/session", { method: "POST", body: { token } });
      setToken("");
      onDone();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="login">
      <form className="card" onSubmit={submit}>
        <div className="brand" style={{ padding: 0 }}><Crest /> Garnison</div>
        <label className="field">
          {t("Jeton d'administration")}
          <input type="password" autoFocus autoComplete="current-password" value={token}
                 onChange={(e) => setToken(e.target.value)} />
        </label>
        {error && <div className="c-bad small">{error}</div>}
        <button className="primary" disabled={!token || busy}>{t("Se connecter")}</button>
        <div className="muted small">{t("Le jeton n'est pas conservé : une session de 12 h est ouverte (cookie httpOnly).")}</div>
      </form>
    </div>
  );
}

function Shell({ onLogout }: { onLogout: () => void }) {
  const live = useLive();
  const [run, busy] = useAction();
  const pending = useData(() => api<{ items: Approval[] }>("/v1/approvals"), [live.version]);
  const count = pending.data?.items.length ?? 0;

  async function emergency() {
    const reason = window.prompt(t("Arrêt d'urgence : TOUS les agents sont coupés immédiatement.\nMotif (tracé dans l'audit) :"));
    if (reason === null) return;
    await run(() => api<{ paused: string[] }>("/v1/agents/pause-all", { method: "POST", query: { reason } }),
      (r) => t("Arrêt d'urgence : {n} agent(s) en pause", { n: r.paused.length }));
  }

  // Menu du téléphone : burger, fermeture par Échap, par le voile ou en changeant de page.
  const [menu, setMenu] = useState(false);
  const loc = useLocation();
  const burger = useRef<HTMLButtonElement>(null);
  const firstLink = useRef<HTMLAnchorElement>(null);
  useEffect(() => { setMenu(false); }, [loc.pathname, loc.search]);
  useEffect(() => {
    if (!menu) return;
    const timer = setTimeout(() => firstLink.current?.focus(), 30); // après l'affichage du tiroir
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") { setMenu(false); burger.current?.focus(); } };
    window.addEventListener("keydown", onKey);
    return () => { clearTimeout(timer); window.removeEventListener("keydown", onKey); };
  }, [menu]);

  return (
    <div className="layout">
      <header className="topbar">
        <button ref={burger} className="ghost burger" aria-label={t("Ouvrir le menu")} aria-expanded={menu} aria-controls="menu"
          onClick={() => setMenu((m) => !m)}>☰</button>
        <div className="brand"><Crest /> Garnison</div>
        {count > 0 && <NavLink to="/approbations" className="badge c-warn plain" aria-label={t("{n} approbation(s) en attente", { n: count })}>{count}</NavLink>}
        <span className="small muted live-dot">{live.connected ? <span className="dot-live" title={t("en direct")} /> : t("hors ligne")}</span>
      </header>
      {menu && <div className="scrim" onClick={() => setMenu(false)} />}
      <nav id="menu" className={`side ${menu ? "open" : ""}`} aria-label="Navigation"
        onClick={(e) => { if ((e.target as HTMLElement).closest("a")) setMenu(false); }}>
        <div className="brand"><Crest /> Garnison</div>
        <NavLink to="/" end ref={firstLink}>{t("Vue d'ensemble")}</NavLink>
        <NavLink to="/agents">Agents</NavLink>
        <NavLink to="/approbations">{t("Approbations")} {count > 0 && <span className="badge c-warn plain">{count}</span>}</NavLink>
        <NavLink to="/acces">{t("Carte des accès")}</NavLink>
        <NavLink to="/bancs">{t("Bancs d'essai")}</NavLink>
        <NavLink to="/catalogue">{t("Catalogue")}</NavLink>
        <NavLink to="/audit">Audit</NavLink>
        <NavLink to="/ressources">{t("Ressources")}</NavLink>
        <div className="spacer" />
        <div className="small muted" style={{ padding: "6px 10px" }} title={t("Flux d'événements en direct")}>
          {live.connected ? <><span className="dot-live" /> {t("en direct")}</> : t("hors ligne")}
        </div>
        <ThemePicker />
        <LangPicker />
        <button className="danger solid" onClick={emergency} disabled={busy}>{t("Arrêt d'urgence")}</button>
        <button className="ghost small" onClick={onLogout}>{t("Se déconnecter")}</button>
      </nav>
      <main className="main">
        <div className="page">
        <Routes>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/agents/:name" element={<AgentPage />} />
          <Route path="/runs/:id" element={<RunPage />} />
          <Route path="/approbations" element={<ApprovalsPage />} />
          <Route path="/acces" element={<AccessPage />} />
          <Route path="/bancs" element={<BenchPage />} />
          <Route path="/catalogue" element={<CataloguePage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="/ressources" element={<ResourcesPage />} />
          <Route path="/outils/:name" element={<ToolPage />} />
          <Route path="/rejouer/:kind/:id" element={<ReplayPage />} />
          <Route path="/nouveau/:plural" element={<Editor key="new" />} />
          <Route path="/modifier/:plural/:name" element={<Editor />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        </div>
      </main>
    </div>
  );
}

export default function App() {
  const loc = useLocation();
  // Replay partagé : page publique, sans connexion ni menu.
  if (loc.pathname.startsWith("/partage/")) {
    return <Routes><Route path="/partage/:token" element={<PublicReplay />} /></Routes>;
  }
  return <AuthedApp />;
}

function AuthedApp() {
  const [auth, setAuth] = useState<boolean | null>(null);
  useEffect(() => {
    setUnauthorizedHandler(() => setAuth(false));
    api<{ authenticated: boolean }>("/v1/session").then((r) => setAuth(r.authenticated)).catch(() => setAuth(false));
  }, []);
  if (auth === null) return null;
  if (!auth) return <Login onDone={() => setAuth(true)} />;
  return (
    <LiveProvider>
      <Shell onLogout={() => api("/v1/session", { method: "DELETE" }).finally(() => setAuth(false))} />
    </LiveProvider>
  );
}
