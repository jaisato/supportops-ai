export type User = {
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
export type Export = { id: string; status: string; executions: number };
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
