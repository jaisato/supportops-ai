"use client";
import { useCallback, useEffect, useState } from "react";

import type {
  User,
  Evidence,
  Ticket,
  Export,
  Document,
  Audit,
  Metrics,
  Member,
  SlaReport,
} from "../lib/models";
import { Login } from "../components/Login";
import { CaseWorkspace } from "../components/CaseWorkspace";
import { Operations } from "../components/Operations";
import { Organization } from "../components/Organization";

const labels: Record<string, string> = {
  new: "En investigación",
  awaiting_approval: "Pendiente de aprobación",
  approved: "Acción en cola",
  resolved: "Resuelto",
  escalated: "Escalado",
  rejected: "Rechazado",
  failed: "Error",
  waiting_customer: "Esperando al cliente",
  confirmed: "Confirmado por el cliente",
  ask_customer: "Pedir información",
  retry_webhook: "Entregar notificación",
  retry_export: "Reintentar exportación",
  create_escalation: "Escalar a especialista",
  reply: "Publicar respuesta",
};
const tabs = [
  { id: "tickets", icon: "◫", name: "Casos de soporte" },
  { id: "knowledge", icon: "▤", name: "Conocimiento" },
  { id: "operations", icon: "⇄", name: "Operaciones" },
  { id: "audit", icon: "◷", name: "Auditoría" },
  { id: "metrics", icon: "◈", name: "Calidad y consumo" },
  { id: "settings", icon: "⚙", name: "Organización" },
];
const status = (s: string) => (
  <span className={`badge ${s}`}>{labels[s] || s}</span>
);
const date = (s: string) =>
  new Date(s).toLocaleString("es-ES", {
    dateStyle: "short",
    timeStyle: "short",
  });

export default function Dashboard() {
  const [user, setUser] = useState<User | null>(null),
    [loading, setLoading] = useState(true),
    [error, setError] = useState("");
  const [tab, setTab] = useState("tickets"),
    [tickets, setTickets] = useState<Ticket[]>([]),
    [selected, setSelected] = useState<Ticket | null>(null);
  const [exports, setExports] = useState<Export[]>([]),
    [documents, setDocuments] = useState<Document[]>([]),
    [audit, setAudit] = useState<Audit[]>([]),
    [metrics, setMetrics] = useState<Metrics | null>(null),
    [sla, setSla] = useState<SlaReport | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const visibleTabs = tabs.filter((t) =>
    user?.role === "customer"
      ? ["tickets", "operations"].includes(t.id)
      : t.id !== "settings" || user?.role === "admin",
  );
  const [creating, setCreating] = useState(false),
    [busy, setBusy] = useState(false),
    [filter, setFilter] = useState(""),
    [results, setResults] = useState<Evidence[]>([]);

  const api = useCallback(
    async (path: string, method = "GET", data?: unknown) => {
      const response = await fetch(`/api${path}`, {
        method,
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          ...(user ? { "X-CSRF-Token": user.csrf_token } : {}),
        },
        ...(data !== undefined ? { body: JSON.stringify(data) } : {}),
      });
      if (response.status === 401) {
        setUser(null);
        if (path !== "/auth/me")
          throw new Error("Inicia sesión con tus credenciales");
        return null;
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(
          typeof body.detail === "string"
            ? body.detail
            : "Comprueba los datos y vuelve a intentarlo",
        );
      }
      return response.status === 204 ? null : response.json();
    },
    [user],
  );

  useEffect(() => {
    fetch("/api/auth/me")
      .then(async (r) => {
        if (r.ok) setUser(await r.json());
      })
      .catch(() => setError("No se puede conectar con el servidor"))
      .finally(() => setLoading(false));
  }, []);
  const refresh = useCallback(async () => {
    if (!user) return;
    const [ts, es, ms, team] = await Promise.all([
      api("/tickets"),
      api("/exports"),
      user.role === "customer" ? Promise.resolve(null) : api("/metrics"),
      user.role === "customer" ? Promise.resolve([]) : api("/team"),
    ]);
    setTickets(ts || []);
    setExports(es || []);
    setMetrics(ms);
    setMembers(team || []);
    if (selected) {
      const detail = await api(`/tickets/${selected.id}`);
      setSelected((current) => (current?.id === detail?.id ? detail : current));
    }
  }, [user, api, selected?.id]); // Refresh detail without resubscribing on every poll.
  useEffect(() => {
    if (!user) return;
    refresh().catch((e) => setError(e.message));
    const timer = setInterval(
      () => refresh().catch((e) => setError(e.message)),
      3000,
    );
    return () => clearInterval(timer);
  }, [refresh, user]);
  // The SLA summary is an aggregate over the whole organization; the inbox only shows
  // its counters, so one item is enough and 30 s is plenty.
  const refreshSla = useCallback(async () => {
    if (!user || user.role === "customer") return;
    setSla(await api("/tickets/sla?limit=1"));
  }, [user, api]);
  useEffect(() => {
    if (!user || user.role === "customer") return;
    refreshSla().catch((e) => setError(e.message));
    const timer = setInterval(
      () => refreshSla().catch((e) => setError(e.message)),
      30000,
    );
    return () => clearInterval(timer);
  }, [refreshSla, user]);
  useEffect(() => {
    if (!user) return;
    if (tab === "knowledge")
      api("/knowledge")
        .then(setDocuments)
        .catch((e) => setError(e.message));
    if (tab === "audit")
      api("/audit")
        .then(setAudit)
        .catch((e) => setError(e.message));
  }, [tab, user, api]);

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Se ha producido un error");
    } finally {
      setBusy(false);
    }
  };
  const login = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    act(async () => {
      const result = await api("/auth/login", "POST", {
        email: data.get("email"),
        password: data.get("password"),
      });
      if (result) {
        setTickets([]);
        setExports([]);
        setDocuments([]);
        setAudit([]);
        setMetrics(null);
        setSla(null);
        setSelected(null);
        setResults([]);
        setUser(result);
        setTab("tickets");
      }
    });
  };
  const create = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    act(async () => {
      const result = await api("/tickets", "POST", {
        subject: data.get("subject"),
        body: data.get("body"),
        export_id: data.get("export_id") || null,
      });
      setCreating(false);
      await refresh();
      setSelected(await api(`/tickets/${result.id}`));
    });
  };
  const decision = (choice: "approve" | "reject") =>
    act(async () => {
      if (!selected) return;
      setSelected(
        await api(`/tickets/${selected.id}/decision`, "POST", {
          decision: choice,
          digest: selected.proposal_digest,
        }),
      );
      await refresh();
    });

  if (loading)
    return <main className="loading">Conectando con SupportOps…</main>;
  if (!user) return <Login login={login} busy={busy} error={error} />;

  return (
    <div className="shell">
      <aside>
        <div className="brand">
          <span className="brand-mark">S</span>SupportOps <b>AI</b>
        </div>
        <div className="workspace">
          <span className="avatar">{user.email[0].toUpperCase()}</span>
          <div>
            <strong>Espacio de soporte</strong>
            <small>
              {
                (
                  {
                    supervisor: "Supervisor",
                    operator: "Agente de soporte",
                    customer: "Cliente",
                    admin: "Administrador",
                  } as Record<string, string>
                )[user.role]
              }
            </small>
          </div>
        </div>
        <p className="nav-label">WORKSPACE</p>
        <nav>
          {visibleTabs.map((t) => (
            <button
              key={t.id}
              className={tab === t.id ? "active" : ""}
              onClick={() => {
                setTab(t.id);
                setError("");
              }}
            >
              <span>{t.icon}</span>
              {t.name}
              {t.id === "tickets" && (
                <b>
                  {
                    tickets.filter((t) => t.status === "awaiting_approval")
                      .length
                  }
                </b>
              )}
            </button>
          ))}
        </nav>
        <div className="sidebar-footer">
          <span className="dot" /> Sesión protegida<p>{user.email}</p>
          <button
            onClick={() =>
              act(async () => {
                await api("/auth/logout", "POST");
                setUser(null);
                setSelected(null);
              })
            }
          >
            Cerrar sesión ↗
          </button>
        </div>
      </aside>
      <div className="main">
        <header>
          <span>
            Workspace <i>/</i> {tabs.find((t) => t.id === tab)?.name}
          </span>
          <span className="mode">
            {(metrics?.provider || user.provider) === "gemini"
              ? "✦ Gemini · IA real"
              : "◉ Demo · reglas deterministas"}
          </span>
        </header>
        <main className="content">
          <div className="heading">
            <div>
              <p className="eyebrow">CENTRO DE OPERACIONES</p>
              <h1>{tabs.find((t) => t.id === tab)?.name}</h1>
              <p>
                {tab === "tickets"
                  ? "Evidencias claras. Acciones supervisadas. Casos que avanzan."
                  : "Información de tu organización, con trazabilidad de principio a fin."}
              </p>
            </div>
            {tab === "tickets" && user.role !== "admin" && (
              <button className="primary" onClick={() => setCreating(true)}>
                ＋ Nuevo caso
              </button>
            )}
          </div>
          {error && (
            <div className="error" role="alert">
              {error}
              <button aria-label="Cerrar error" onClick={() => setError("")}>
                ×
              </button>
            </div>
          )}
          {tab === "tickets" && (
            <>
              <p className="notice">
                {user.role === "customer"
                  ? "Solicita ayuda con tus informes, conversa con soporte y confirma la solución cuando puedas descargar el resultado."
                  : "Investiga el problema del cliente, asume el caso y ejecuta una solución. Cada operación deja un resultado comprobable y un historial."}
              </p>
              <div className="stats">
                <article>
                  <span>Casos registrados</span>
                  <strong>{tickets.length}</strong>
                  <small>
                    {user.role === "customer"
                      ? "Tus solicitudes"
                      : sla
                        ? `SLA: ${sla.summary.breached} vencidos · ${sla.summary.at_risk} en riesgo · ${sla.summary.ok} en plazo`
                        : "En esta organización"}
                  </small>
                </article>
                <article>
                  <span>
                    {user.role === "customer"
                      ? "En revisión por soporte"
                      : "Revisión humana"}
                  </span>
                  <strong>
                    {
                      tickets.filter((t) => t.status === "awaiting_approval")
                        .length
                    }
                    <i className="amber-dot" />
                  </strong>
                  <small>
                    {user.role === "customer"
                      ? "El equipo está revisando la solución"
                      : "Pendientes de autorización del equipo"}
                  </small>
                </article>
                <article>
                  <span>Casos resueltos</span>
                  <strong>
                    {
                      tickets.filter((t) =>
                        ["resolved", "confirmed"].includes(t.status),
                      ).length
                    }
                  </strong>
                  <small>Resultado verificado</small>
                </article>
              </div>
              <div className={`ticket-layout ${selected ? "with-detail" : ""}`}>
                <section className="panel">
                  <div className="panel-header">
                    <h2>Bandeja de casos</h2>
                    <input
                      aria-label="Buscar casos"
                      placeholder="Buscar por asunto…"
                      value={filter}
                      onChange={(e) => setFilter(e.target.value)}
                    />
                  </div>
                  <div className="ticket-list">
                    {tickets
                      .filter((t) =>
                        t.subject.toLowerCase().includes(filter.toLowerCase()),
                      )
                      .map((t) => (
                        <button
                          className={`ticket-row ${selected?.id === t.id ? "chosen" : ""}`}
                          key={t.id}
                          onClick={() =>
                            act(async () =>
                              setSelected(await api(`/tickets/${t.id}`)),
                            )
                          }
                        >
                          <div>
                            <small>
                              #{t.id.slice(0, 8)} · {date(t.created_at)}
                            </small>
                            <h3>{t.subject}</h3>
                            <p>{t.body.slice(0, 100)}</p>
                          </div>
                          {status(t.status)}
                          <span className="arrow">↗</span>
                        </button>
                      ))}
                    {tickets.length === 0 && (
                      <div className="empty">
                        <span>◫</span>
                        <h3>Tu primera resolución empieza aquí</h3>
                        <p>
                          Crea un caso para investigar sus causas y preparar una
                          solución.
                        </p>
                        <button
                          className="secondary"
                          onClick={() => setCreating(true)}
                        >
                          Crear primer caso
                        </button>
                      </div>
                    )}
                  </div>
                </section>
                {selected && (
                  <section className="panel detail">
                    <div className="panel-header">
                      <span>CASO #{selected.id.slice(0, 8)}</span>
                      <button
                        aria-label="Cerrar detalle"
                        onClick={() => setSelected(null)}
                      >
                        ×
                      </button>
                    </div>
                    <div className="detail-body">
                      {status(selected.status)}
                      <h2>{selected.subject}</h2>
                      <p className="body-copy">{selected.body}</p>
                      {selected.proposal ? (
                        <>
                          <div className="divider" />
                          <p className="eyebrow">PROPUESTA DE RESOLUCIÓN</p>
                          <p className="answer">{selected.proposal.answer}</p>
                          <div className="action-box">
                            <small>ACCIÓN PROPUESTA</small>
                            <strong>{labels[selected.proposal.action]}</strong>
                            {Object.entries(selected.proposal.arguments).map(
                              ([k, v]) => (
                                <code key={k}>
                                  {k}: {v}
                                </code>
                              ),
                            )}
                          </div>
                          <h3>Fuentes consultadas</h3>
                          {selected.proposal.evidence.length === 0 ? (
                            <p>
                              Sin evidencia suficiente: revisión especializada.
                            </p>
                          ) : (
                            selected.proposal.evidence.map((e) => (
                              <details key={e.id}>
                                <summary>{e.title}</summary>
                                <p>{e.text}</p>
                                <small>Referencia {e.id}</small>
                              </details>
                            ))
                          )}
                          <small className="muted">
                            {selected.proposal.provider} ·{" "}
                            {selected.proposal.model}
                          </small>
                          {selected.status === "awaiting_approval" &&
                            (selected.authorization?.can_decide ? (
                              <div className="decision">
                                <button
                                  disabled={busy}
                                  className="primary"
                                  onClick={() => decision("approve")}
                                >
                                  Aprobar y ejecutar
                                </button>
                                <button
                                  disabled={busy}
                                  className="secondary"
                                  onClick={() => decision("reject")}
                                >
                                  Rechazar
                                </button>
                                <small>
                                  Tu decisión autoriza únicamente esta
                                  propuesta.
                                </small>
                              </div>
                            ) : (
                              <p>
                                {selected.authorization?.reason ||
                                  "Asume el caso para revisar la propuesta."}
                              </p>
                            ))}
                        </>
                      ) : user.role !== "customer" ? (
                        <div className="investigating">
                          <span className="pulse" /> Investigando documentación
                          y datos del cliente…
                        </div>
                      ) : null}
                      <CaseWorkspace
                        key={selected.id}
                        ticket={selected}
                        user={user}
                        members={members}
                        exports={exports}
                        api={api}
                        refresh={refresh}
                        act={act}
                        busy={busy}
                      />
                      {selected.jobs?.some(
                        (j) =>
                          j.status === "failed" &&
                          Number(j.kind.split(":")[1] || "1") ===
                            selected.cycle,
                      ) && (
                        <div className="error">
                          El procesamiento necesita atención.
                          {user.role === "supervisor" && (
                            <button
                              onClick={() =>
                                act(async () => {
                                  await api(
                                    `/tickets/${selected.id}/retry`,
                                    "POST",
                                  );
                                  await refresh();
                                })
                              }
                            >
                              Reintentar procesamiento
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </section>
                )}
              </div>
            </>
          )}
          {tab === "knowledge" && (
            <div className="two-columns">
              <section className="panel padded">
                <h2>Biblioteca documental</h2>
                <p>
                  Los documentos solo están disponibles para tu organización.
                </p>
                <form
                  className="inline-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    const value = new FormData(e.currentTarget).get("query");
                    act(async () =>
                      setResults(
                        await api("/knowledge/search", "POST", {
                          query: value,
                        }),
                      ),
                    );
                  }}
                >
                  <input
                    name="query"
                    required
                    placeholder="Buscar en el conocimiento"
                    aria-label="Consulta documental"
                  />
                  <button className="secondary">Buscar</button>
                </form>
                {results.map((r) => (
                  <details key={r.id}>
                    <summary>{r.title}</summary>
                    <p>{r.text}</p>
                  </details>
                ))}
                <div className="document-list">
                  {documents.map((d) => (
                    <article key={d.id}>
                      <span>▤</span>
                      <div>
                        <strong>{d.title}</strong>
                        <small>{d.source}</small>
                      </div>
                    </article>
                  ))}
                </div>
              </section>
              <section className="panel padded">
                <h2>Añadir conocimiento</h2>
                {user.role === "supervisor" ? (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      const form = e.currentTarget;
                      const data = new FormData(form);
                      act(async () => {
                        await api(
                          "/knowledge",
                          "POST",
                          Object.fromEntries(data),
                        );
                        setDocuments(await api("/knowledge"));
                        form.reset();
                      });
                    }}
                  >
                    <label>
                      Título
                      <input name="title" required maxLength={200} />
                    </label>
                    <label>
                      Identificador de fuente
                      <input
                        name="source"
                        required
                        maxLength={200}
                        placeholder="manual/exportaciones"
                      />
                    </label>
                    <label>
                      Contenido
                      <textarea
                        name="content"
                        required
                        rows={12}
                        maxLength={100000}
                      />
                    </label>
                    <button className="primary" disabled={busy}>
                      Guardar e indexar
                    </button>
                    <small>
                      Al reutilizar un identificador, el documento se reemplaza
                      de forma atómica.
                    </small>
                  </form>
                ) : (
                  <p>
                    La publicación de documentos requiere el rol supervisor.
                  </p>
                )}
              </section>
            </div>
          )}
          {tab === "operations" && (
            <Operations
              user={user}
              exports={exports}
              api={api}
              refresh={refresh}
              act={act}
              busy={busy}
              openCase={async (id) => {
                await refresh();
                setSelected(await api(`/tickets/${id}`));
                setTab("tickets");
              }}
            />
          )}
          {tab === "settings" && user.role === "admin" && (
            <Organization
              api={api}
              members={members}
              act={act}
              busy={busy}
              refresh={refresh}
            />
          )}
          {tab === "audit" && (
            <section className="panel padded">
              <h2>Registro de actividad</h2>
              <div className="timeline">
                {audit.map((e) => (
                  <article key={e.id}>
                    <span className="timeline-dot" />
                    <div>
                      <strong>{e.event}</strong>
                      <small>
                        {date(e.created_at)} · {e.actor}
                      </small>
                      <details>
                        <summary>Ver datos del evento</summary>
                        <pre>{JSON.stringify(e.details, null, 2)}</pre>
                      </details>
                    </div>
                  </article>
                ))}
              </div>
            </section>
          )}
          {tab === "metrics" && metrics && (
            <>
              <div className="stats">
                <article>
                  <span>Investigaciones</span>
                  <strong>{metrics.runs}</strong>
                  <small>Con métricas registradas</small>
                </article>
                <article>
                  <span>Latencia p95</span>
                  <strong>
                    {metrics.p95_ms !== null
                      ? `${(metrics.p95_ms / 1000).toFixed(2)}s`
                      : "—"}
                  </strong>
                  <small>Investigación completa</small>
                </article>
                <article>
                  <span>Coste estimado</span>
                  <strong>
                    {metrics.cost_usd !== null
                      ? `$${metrics.cost_usd.toFixed(4)}`
                      : "—"}
                  </strong>
                  <small>
                    {metrics.cost_usd === null
                      ? "Tarifas sin configurar"
                      : "Según tarifas configuradas"}
                  </small>
                </article>
              </div>
              <section className="panel padded">
                <h2>Consumo y configuración</h2>
                <div className="metric-grid">
                  <div>
                    <span>Tokens de entrada</span>
                    <strong>{metrics.input_tokens}</strong>
                  </div>
                  <div>
                    <span>Tokens de salida</span>
                    <strong>{metrics.output_tokens}</strong>
                  </div>
                  <div>
                    <span>Proveedor</span>
                    <strong>{metrics.provider}</strong>
                  </div>
                  <div>
                    <span>Embeddings</span>
                    <strong>{metrics.embedding}</strong>
                  </div>
                </div>
                <p className="notice">
                  La calidad se evalúa con el conjunto de casos versionado y sus
                  respuestas esperadas. El modo demo valida el flujo y sus
                  reglas; las mediciones del modelo real se ejecutan por
                  separado.
                </p>
              </section>
            </>
          )}
        </main>
        <footer>
          SupportOps AI <span>Soporte con evidencias y control humano.</span>
        </footer>
      </div>
      {creating && (
        <div className="modal-backdrop">
          <section
            className="modal"
            role="dialog"
            aria-modal="true"
            aria-label="Nuevo caso"
          >
            <div className="panel-header">
              <h2>Nuevo caso de soporte</h2>
              <button
                aria-label="Cerrar formulario"
                onClick={() => setCreating(false)}
              >
                ×
              </button>
            </div>
            <form onSubmit={create}>
              <label>
                Asunto
                <input
                  name="subject"
                  required
                  maxLength={200}
                  placeholder="La exportación falla con E-104"
                  autoFocus
                />
              </label>
              <label>
                Describe la incidencia
                <textarea
                  name="body"
                  required
                  maxLength={10000}
                  rows={5}
                  placeholder="Qué ocurrió y qué resultado esperabas"
                />
              </label>
              <label>
                Exportación relacionada
                <select name="export_id">
                  <option value="">Sin exportación asociada</option>
                  {exports.map((e) => (
                    <option value={e.id} key={e.id}>
                      {e.id.slice(0, 8)} · {e.status}
                    </option>
                  ))}
                </select>
              </label>
              <p className="muted">
                Se investigará el caso y se preparará una propuesta para
                revisión.
              </p>
              <button className="primary" disabled={busy}>
                {busy ? "Creando…" : "Crear e investigar"}
              </button>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
