export type User = {
  id: string;
  email: string;
  role: string;
  tenant_id: string;
  csrf_token: string;
  provider?: string;
  embedding?: string;
};
export type Evidence = {
  id: string;
  title: string;
  text: string;
  score: number;
};
export type Ticket = {
  id: string;
  subject: string;
  body: string;
  status: string;
  created_at: string;
  export_id: string | null;
  requester_id: string | null;
  assigned_to: string | null;
  team: string;
  priority: string;
  due_at: string | null;
  cycle: number;
  investigation?: { tool: string; result: string }[];
  messages?: {
    id: string;
    author_id: string;
    body: string;
    visibility: string;
    created_at: string;
  }[];
  timeline?: Audit[];
  results?: Record<string, string>[];
  authorization?: {
    can_decide: boolean;
    reason: string;
    requires_supervisor: boolean;
  };
  proposal_digest: string | null;
  proposal: null | {
    answer: string;
    category: string;
    action: string;
    arguments: Record<string, string>;
    evidence: Evidence[];
    provider: string;
    model: string;
  };
  jobs?: {
    id: string;
    kind: string;
    status: string;
    error: string | null;
    attempts: number;
  }[];
};
export type Export = {
  id: string;
  title: string;
  status: string;
  executions: number;
  rows: number;
  downloadable: boolean;
  artifact_sha256: string | null;
  error_code: string | null;
  delivery_status: string;
  delivery_receipt: string | null;
};
export type Member = { id: string; email: string; role: string };
export type Api = (
  path: string,
  method?: string,
  data?: unknown,
) => Promise<any>;
export type Document = { id: string; title: string; source: string };
export type Audit = {
  id: string;
  event: string;
  actor: string;
  created_at: string;
  details: Record<string, unknown>;
};
export type Metrics = {
  runs: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  p50_ms: number | null;
  p95_ms: number | null;
  provider: string;
  embedding: string;
  tickets: Record<string, number>;
};
export type SlaReport = {
  summary: {
    breached: number;
    at_risk: number;
    ok: number;
    completed: number;
  };
  total: number;
  limit: number;
  offset: number;
  items: {
    ticket_id: string;
    subject: string;
    status: string;
    priority: string;
    team: string;
    assigned_to: string | null;
    deadline: string;
    sla_status: "breached" | "at_risk" | "ok" | "completed";
    remaining_seconds: number;
  }[];
};
