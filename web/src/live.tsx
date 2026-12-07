import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { AuditEvent } from "./api";
import { useToast } from "./ui";
import { t } from "./i18n";

// Flux d'événements en direct (SSE /v1/events) partagé par toutes les pages.
interface Live {
  events: AuditEvent[]; // les plus récents d'abord
  connected: boolean;
  version: number; // s'incrémente à chaque événement : les pages s'en servent pour recharger
}
const LiveCtx = createContext<Live>({ events: [], connected: false, version: 0 });
export const useLive = () => useContext(LiveCtx);

const TOAST: Record<string, (e: AuditEvent) => [string, "ok" | "bad" | "warn" | "info"] | null> = {
  "approval.requested": (e) => [t("{agent} demande une approbation : {target}", { agent: e.agent, target: e.target }), "warn"],
  "agent.pause": (e) => (e.action === "budget" ? [t("{agent} mis en pause : budget du jour atteint", { agent: e.agent }), "warn"] : null),
  "emergency.stop": () => [t("Arrêt d'urgence : tous les agents sont en pause"), "bad"],
  "run.finished": (e) => (e.result === "failed" ? [t("Run #{id} de {agent} en échec", { id: e.runId, agent: e.agent }), "bad"] : null),
  "run.interrupted": (e) => [t("Run #{id} de {agent} interrompu ({why})", { id: e.runId, agent: e.agent, why: e.action === "requeued" ? t("reprise prévue") : t("échec") }), "warn"],
};

export function LiveProvider({ children }: { children: ReactNode }) {
  const toast = useToast();
  const [state, setState] = useState<Live>({ events: [], connected: false, version: 0 });
  const toastRef = useRef(toast);
  toastRef.current = toast;
  useEffect(() => {
    const es = new EventSource("/v1/events", { withCredentials: true });
    es.onopen = () => setState((s) => ({ ...s, connected: true }));
    es.onerror = () => setState((s) => ({ ...s, connected: false }));
    es.addEventListener("audit", (m) => {
      const e = JSON.parse((m as MessageEvent).data) as AuditEvent;
      setState((s) => ({ events: [e, ...s.events].slice(0, 300), connected: true, version: s.version + 1 }));
      const t = TOAST[e.kind]?.(e);
      if (t) toastRef.current(t[0], t[1]);
    });
    return () => es.close();
  }, []);
  return <LiveCtx.Provider value={state}>{children}</LiveCtx.Provider>;
}
