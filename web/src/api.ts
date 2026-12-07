// Client de l'API Garnison : même origine, session cookie, en-tête anti-CSRF.
import { lang, t } from "./i18n";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public hint?: string,
    public body?: unknown,
  ) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T = unknown>(
  path: string,
  opts: { method?: string; body?: unknown; yaml?: string; query?: Record<string, unknown> } = {},
): Promise<T> {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.query ?? {})) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const url = path + (q.size ? `?${q}` : "");
  const headers: Record<string, string> = { "X-Garnison-UI": "1", "Accept-Language": lang };
  let body: BodyInit | undefined;
  if (opts.yaml !== undefined) {
    headers["Content-Type"] = "application/yaml";
    body = opts.yaml;
  } else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const r = await fetch(url, { method: opts.method ?? "GET", headers, body, credentials: "same-origin" });
  const text = await r.text();
  let data: any = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!r.ok) {
    if (r.status === 401 && path !== "/v1/session") onUnauthorized();
    const msg = (data && (data.message || data.error?.message)) || t("Erreur {status}", { status: r.status });
    throw new ApiError(r.status, msg, data?.hint, data);
  }
  return data as T;
}

// --- Types (reflet des réponses de l'API) ------------------------------------------------

export type Phase = "pending" | "running" | "paused" | "failed" | "completed" | string;

export interface AgentSummary {
  name: string;
  labels: Record<string, string>;
  generation: number;
  createdAt: string;
  updatedAt: string;
  model: string;
  tools: string[];
  schedule: string | null;
  status: { phase: Phase; reason: string | null; since: string | null };
  budget: { spentTodayEur: number; maxCostPerDayEur: number; source: string; pausedUntil: string | null };
  risk?: Risk;
  fallback?: { from: string; to: string; reason: string; since: string } | null;
  modelOverride?: { model: string; declared: string };
}

export interface Risk {
  grade: "A" | "B" | "C" | "D" | "E" | "F";
  points: number;
  details: { points: number; reason: string; category: string }[];
}

export interface ToolAccess {
  tool: string;
  requested: string[];
  allowed: string[];
  denied: Record<string, string>;
  problem: string | null;
}

export interface AgentDetail extends AgentSummary {
  effective: {
    policies: string[];
    model: { name: string; refusal: string | null };
    network: { mode: string; refusal: string | null };
    maxCostPerDayEur: number;
    maxCostPerDaySource: string;
    tools: ToolAccess[];
  };
  manifest: Record<string, any>;
}

export interface Run {
  id: number;
  agent: string;
  generation: number;
  trigger: "manual" | "schedule" | "api" | "chat" | "bench";
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  model: string | null;
  input: string | null;
  output: string | null;
  error: string | null;
  usage: { inputTokens: number; outputTokens: number; toolCalls: number };
  scheduledFor: string | null;
  queuedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  durationSeconds: number | null;
  costEur: number;
  resumes: number;
  resumeFrom: number | null;
  client: string | null;
  webhook: { status: string; attempts: number } | null;
  sessionId?: number | null;
}

export interface RunEvent {
  id: number;
  ts: string;
  type: string;
  level: "info" | "warn" | "error" | string;
  message: string;
  data: Record<string, unknown> | null;
}

export interface Checkpoint {
  seq: number;
  createdAt: string;
  kind: string;
  step: number;
  usage: { inputTokens: number; outputTokens: number; toolCalls: number };
  sizeBytes: number;
  messages: number;
}

export interface Approval {
  id: number;
  runId: number;
  agent: string;
  tool: string;
  action: string;
  arguments: Record<string, unknown>;
  status: "pending" | "approved" | "denied" | "expired" | "executed" | "failed";
  requestedAt: string;
  expiresAt: string;
  decidedAt: string | null;
  decidedBy: string | null;
  comment: string | null;
  result: string | null;
  isError: boolean;
}

export interface AuditEvent {
  id: number;
  ts: string;
  actor: string;
  agent: string | null;
  kind: string;
  target: string | null;
  action: string | null;
  result: "ok" | "denied" | "failed" | string;
  costEur: number | null;
  durationMs: number | null;
  runId: number | null;
  details: Record<string, unknown> | null;
  hash: string;
}

export interface AccessMap {
  agents: { name: string; phase: Phase; network: string }[];
  tools: { name: string; managed: boolean; phase: Phase }[];
  links: {
    agent: string;
    tool: string;
    allowed: string[];
    approval: string[];
    denied: Record<string, string>;
    problem: string | null;
  }[];
}

export interface Issue {
  severity: "error" | "warning";
  source: string;
  line: number | null;
  path: string;
  message: string;
  hint: string | null;
}

export interface ApplyResult {
  dryRun: boolean;
  results: { kind: string; name: string; action: string; generation: number }[];
  warnings: Issue[];
}

export interface SecretItem {
  name: string;
  source: string;
  updatedAt: string;
  value: { version: number; createdAt: string; rotatedAt: string | null } | null;
  description?: string;
}

export interface ApiClient {
  name: string;
  agents: string[];
  webhookAllow: string[];
  ratePerMinute: number;
  quotaPerDay: number;
  createdAt: string;
  revoked: boolean;
  usedToday?: number;
}

export interface ResourceItem {
  kind: string;
  name: string;
  labels: Record<string, string>;
  generation: number;
  updatedAt: string;
  [k: string]: unknown;
}

export interface SchedulePreview {
  schedule: string;
  description: string;
  timezone: string;
  next: string[];
}

export interface ScheduleView {
  agent: string;
  schedule: string | null;
  description: string | null;
  timezone: string;
  paused: boolean;
  next: string[];
  history: {
    runId: number; scheduledFor: string; status: Run["status"]; startedAt: string | null;
    finishedAt: string | null; delaySeconds: number | null; durationSeconds: number | null;
    error: string | null; costEur: number;
  }[];
}
