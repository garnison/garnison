import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api";
import Player, { type Replay } from "../player";
import { ErrorBox, eur, Loading, useAction, useData } from "../ui";
import { locale, t } from "../i18n";

export default function ReplayPage() {
  const { kind = "session", id = "" } = useParams();
  const path = kind === "run" ? `/v1/runs/${id}/replay` : `/v1/sessions/${id}/replay`;
  const r = useData(() => api<Replay>(path), [path]);
  const [link, setLink] = useState<{ id: number; url: string; expiresAt: string } | null>(null);
  const [act, busy] = useAction();
  if (r.error) return <ErrorBox error={r.error} />;
  if (!r.data) return <Loading />;
  const d = r.data;

  async function share() {
    const res = await act(() => api<{ id: number; path: string; expiresAt: string }>("/v1/replays", { method: "POST", body: { kind, id: Number(id), days: 7 } }));
    if (res) setLink({ id: res.id, url: window.location.origin + res.path, expiresAt: res.expiresAt });
  }
  async function revoke() {
    if (link && (await act(() => api(`/v1/replays/${link.id}`, { method: "DELETE" }), t("Lien révoqué")))) setLink(null);
  }

  return (
    <>
      <div className="head">
        <div>
          <div className="small muted"><Link to="/agents">{t("Agents")}</Link> / <Link to={`/agents/${d.agent}`}>{d.agent}</Link> /</div>
          <h1>{t("Replay : {title}", { title: d.title })}</h1>
          <div className="small muted">{t("{n} étapes", { n: d.steps.length })} · {t("{n} appel(s) d'outils", { n: d.toolCalls })} · {eur(d.costEur)} · {t("espace : lecture/pause, ← → : pas à pas")}</div>
        </div>
        <button disabled={busy} onClick={share}>{t("Partager…")}</button>
      </div>
      {link && (
        <div className="banner warn">
          <b>{t("Lien de partage (lecture seule, secrets expurgés), valable jusqu'au {date}.", { date: new Date(link.expiresAt).toLocaleDateString(locale) })}</b>
          <div className="row" style={{ marginTop: 8 }}>
            <code style={{ wordBreak: "break-all" }}>{link.url}</code>
            <button className="small" onClick={() => navigator.clipboard.writeText(link.url)}>{t("Copier")}</button>
            <button className="small danger" disabled={busy} onClick={revoke}>{t("Révoquer")}</button>
          </div>
          <div className="small muted" style={{ marginTop: 6 }}>{t("Toute personne qui a le lien et peut joindre ce serveur voit la conversation, sans connexion. Le lien n'est affiché qu'une fois.")}</div>
        </div>
      )}
      <Player data={d} />
    </>
  );
}

export function PublicReplay() {
  const { token = "" } = useParams();
  const r = useData(() => api<Replay & { expiresAt: string }>(`/v1/public/replays/${token}`), [token]);
  return (
    <div className="main"><div className="page">
      <div className="head">
        <div className="brand" style={{ padding: 0 }}>{t("Garnison · replay partagé")}</div>
        {r.data && <span className="small muted">{t("lecture seule · secrets expurgés · lien valable jusqu'au {date}", { date: new Date(r.data.expiresAt).toLocaleDateString(locale) })}</span>}
      </div>
      {r.error ? <div className="card empty">{t("Ce lien de partage est inconnu, expiré ou révoqué.")}</div> : !r.data ? <Loading /> : (
        <>
          <h1>{r.data.title} <span className="small muted">— {t("agent {name}", { name: r.data.agent })}</span></h1>
          <Player data={r.data} shared />
        </>
      )}
    </div></div>
  );
}
