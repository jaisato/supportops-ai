"use client";
import { useState } from "react";
import type { Api, Export, Member, Ticket, User } from "../lib/models";

const tools: Record<string, string> = {
  get_operational_facts: "Comprobar el estado del informe",
  read_conversation: "Consultar la conversación",
  search_knowledge: "Buscar procedimientos",
  propose_action: "Preparar una solución",
};
const actions: Record<string, string> = {
  reply: "Responder",
  retry_export: "Generar de nuevo el informe",
  retry_webhook: "Entregar la notificación",
  ask_customer: "Pedir información",
  create_escalation: "Escalar al equipo técnico",
};

export function CaseWorkspace({
  ticket,
  user,
  members,
  exports,
  api,
  refresh,
  act,
  busy,
}: {
  ticket: Ticket;
  user: User;
  members: Member[];
  exports: Export[];
  api: Api;
  refresh: () => Promise<void>;
  act: (fn: () => Promise<void>) => Promise<void>;
  busy: boolean;
}) {
  const [messageKey, setMessageKey] = useState(() => crypto.randomUUID());
  const customer = user.role === "customer";
  const canManage =
    user.role === "supervisor" ||
    (user.role === "operator" && ticket.assigned_to === user.id);
  const base = `/tickets/${ticket.id}`;
  const owner = members.find((m) => m.id === ticket.assigned_to);
  const author = (id: string) =>
    id === user.id
      ? "Tú"
      : members.find((m) => m.id === id)?.email || "Equipo de soporte";
  return (
    <div className="case-workspace">
      <div className="divider" />
      <h3>Seguimiento del caso</h3>
      <p>
        Responsable:{" "}
        {owner?.email ||
          (ticket.assigned_to ? "Equipo de soporte" : "Por asignar")}{" "}
        · Equipo: {ticket.team} · Prioridad: {ticket.priority}
      </p>
      {ticket.due_at && (
        <p
          className={
            new Date(ticket.due_at).getTime() < Date.now() &&
            !["resolved", "confirmed"].includes(ticket.status)
              ? "overdue"
              : ""
          }
        >
          Plazo de atención: {new Date(ticket.due_at).toLocaleString("es-ES")}
        </p>
      )}
      {!customer && user.role !== "admin" && ticket.status !== "approved" && (
        <details>
          <summary>Asignación y prioridad</summary>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              act(async () => {
                await api(
                  `${base}/assignment`,
                  "POST",
                  Object.fromEntries(data),
                );
                await refresh();
              });
            }}
          >
            <label>
              Responsable del caso
              <select
                name="assignee"
                defaultValue={ticket.assigned_to || user.id}
              >
                {members
                  .filter(
                    (m) =>
                      ["operator", "supervisor"].includes(m.role) &&
                      (user.role === "supervisor" || m.id === user.id),
                  )
                  .map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.email}
                    </option>
                  ))}
              </select>
            </label>
            <label>
              Equipo
              <select name="team" defaultValue={ticket.team}>
                <option value="support">Soporte</option>
                <option value="operations">Operaciones</option>
                <option value="engineering">Ingeniería</option>
              </select>
            </label>
            <label>
              Prioridad
              <select name="priority" defaultValue={ticket.priority}>
                <option value="low">Baja · 72 h</option>
                <option value="normal">Normal · 24 h</option>
                <option value="high">Alta · 4 h</option>
              </select>
            </label>
            <button className="secondary" disabled={busy}>
              Guardar asignación
            </button>
          </form>
        </details>
      )}
      {ticket.investigation && ticket.investigation.length > 0 && (
        <details>
          <summary>Cómo se ha investigado este caso</summary>
          <ol>
            {ticket.investigation.map((step, i) => (
              <li key={i}>
                <strong>{tools[step.tool] || step.tool}</strong>
                <p className="body-copy">{step.result}</p>
              </li>
            ))}
          </ol>
          <p>
            La IA propone una solución. Los permisos se comprueban antes de
            aprobarla y de ejecutarla.
          </p>
        </details>
      )}
      {ticket.authorization && (
        <p className="notice">
          {ticket.authorization.reason}
          {user.role === "operator" && ticket.assigned_to !== user.id
            ? ". Asume el caso para poder actuar."
            : ""}
        </p>
      )}
      {canManage &&
        ticket.proposal &&
        ticket.status === "awaiting_approval" && (
          <details>
            <summary>Editar propuesta o pedir información</summary>
            <form
              key={ticket.proposal_digest}
              onSubmit={(e) => {
                e.preventDefault();
                const data = new FormData(e.currentTarget);
                act(async () => {
                  await api(`${base}/proposal`, "PATCH", {
                    digest: ticket.proposal_digest,
                    answer: data.get("answer"),
                    action: data.get("action"),
                  });
                  await refresh();
                });
              }}
            >
              <label>
                Respuesta propuesta
                <textarea
                  name="answer"
                  rows={6}
                  required
                  maxLength={12000}
                  defaultValue={ticket.proposal.answer}
                />
              </label>
              <label>
                Acción de resolución
                <select name="action" defaultValue={ticket.proposal.action}>
                  {[
                    ...new Set([
                      ticket.proposal.action,
                      "reply",
                      "ask_customer",
                      "create_escalation",
                    ]),
                  ].map((a) => (
                    <option value={a} key={a}>
                      {actions[a]}
                    </option>
                  ))}
                </select>
              </label>
              <button className="secondary" disabled={busy}>
                Guardar propuesta
              </button>
              <small>
                Guardar crea una nueva versión. Revísala antes de autorizar su
                ejecución.
              </small>
            </form>
          </details>
        )}
      {ticket.results?.map((r, i) => (
        <div className="notice" key={i}>
          <strong>Resultado comprobado: {actions[r.action] || r.action}</strong>
          {r.artifact_sha256 && (
            <p>
              <a href={`/api/exports/${r.export_id}/download`}>
                Descargar CSV generado
              </a>{" "}
              · {r.rows} filas
              <br />
              <small className="checksum">SHA-256: {r.artifact_sha256}</small>
            </p>
          )}
          {r.receipt && (
            <p>
              Notificación recibida por la integración.{" "}
              <small className="checksum">Recibo: {r.receipt}</small>
            </p>
          )}
          {r.assignee && (
            <p>
              Asignado a {author(r.assignee)} · {r.team}
            </p>
          )}
          {r.message_id && !r.artifact_sha256 && !r.receipt && !r.assignee && (
            <p>Mensaje publicado en la conversación.</p>
          )}
        </div>
      ))}
      <h3>Conversación</h3>
      {ticket.messages?.length ? (
        ticket.messages.map((m) => (
          <article className={`message ${m.visibility}`} key={m.id}>
            <small>
              {author(m.author_id)} ·{" "}
              {m.visibility === "internal" ? "Nota interna" : "Mensaje público"}{" "}
              · {new Date(m.created_at).toLocaleString("es-ES")}
            </small>
            <p className="body-copy">{m.body}</p>
          </article>
        ))
      ) : (
        <p>Aún no hay mensajes. La solicitud inicial aparece arriba.</p>
      )}
      {(customer || canManage) && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const data = new FormData(form);
            act(async () => {
              await api(`${base}/messages`, "POST", {
                body: data.get("body"),
                visibility: data.get("visibility") || "public",
                idempotency_key: messageKey,
              });
              form.reset();
              setMessageKey(crypto.randomUUID());
              await refresh();
            });
          }}
        >
          <label>
            Nuevo mensaje
            <textarea name="body" required rows={3} maxLength={12000} />
          </label>
          {!customer && (
            <label>
              Visibilidad
              <select name="visibility">
                <option value="public">
                  Público · visible para el cliente
                </option>
                <option value="internal">Nota interna · solo el equipo</option>
              </select>
            </label>
          )}
          <button className="primary" disabled={busy}>
            Enviar mensaje
          </button>
        </form>
      )}
      {ticket.status === "waiting_customer" && (customer || canManage) && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            const id = new FormData(e.currentTarget).get("export_id");
            act(async () => {
              await api(`${base}/export/${id}`, "PUT");
              await refresh();
            });
          }}
        >
          <label>
            Informe afectado
            <select
              name="export_id"
              required
              defaultValue={ticket.export_id || ""}
            >
              <option value="">Selecciona tu informe</option>
              {exports.map((report) => (
                <option key={report.id} value={report.id}>
                  {report.title}
                </option>
              ))}
            </select>
          </label>
          <button className="secondary" disabled={busy}>
            Vincular informe
          </button>
        </form>
      )}
      <div className="decision">
        {customer && ticket.status === "resolved" && (
          <button
            className="primary"
            disabled={busy}
            onClick={() =>
              act(async () => {
                await api(`${base}/confirm`, "POST");
                await refresh();
              })
            }
          >
            Confirmar resolución
          </button>
        )}
        {(customer || canManage) &&
          [
            "resolved",
            "confirmed",
            "rejected",
            "escalated",
            "waiting_customer",
            "failed",
          ].includes(ticket.status) && (
            <button
              className="secondary"
              disabled={busy}
              onClick={() =>
                act(async () => {
                  await api(`${base}/reopen`, "POST");
                  await refresh();
                })
              }
            >
              {ticket.status === "waiting_customer"
                ? "Investigar con la nueva información"
                : "Reabrir e investigar"}
            </button>
          )}
      </div>
      {ticket.timeline && (
        <details>
          <summary>Historial de decisiones y operaciones</summary>
          <ol>
            {ticket.timeline.map((event) => (
              <li key={event.id}>
                <strong>{event.event}</strong>
                <small>
                  {" "}
                  · {new Date(event.created_at).toLocaleString("es-ES")}
                </small>
              </li>
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}
