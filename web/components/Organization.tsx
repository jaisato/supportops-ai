"use client";
import { useEffect, useState } from "react";
import type { Api, Member } from "../lib/models";

export function Organization({
  api,
  members,
  act,
  busy,
  refresh,
}: {
  api: Api;
  members: Member[];
  act: (fn: () => Promise<void>) => Promise<void>;
  busy: boolean;
  refresh: () => Promise<void>;
}) {
  const [policy, setPolicy] = useState<{
    max_export_rows: number;
    operator_retries: number;
    webhook_enabled: boolean;
  } | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("/settings")
      .then((data) => setPolicy(data.policy))
      .catch((e) => setError(e.message));
  }, [api]);
  return (
    <div className="two-columns">
      <section className="panel padded">
        <h2>Política de resolución</h2>
        <p>
          Define los límites que puede ejecutar soporte sin revisión del
          supervisor. Los cambios se auditan y se vuelven a comprobar al
          ejecutar.
        </p>
        {error && <p role="alert">{error}</p>}
        {policy && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const data = new FormData(e.currentTarget);
              act(async () => {
                await api("/settings", "PUT", {
                  max_export_rows: Number(data.get("max_export_rows")),
                  operator_retries: Number(data.get("operator_retries")),
                  webhook_enabled: data.get("webhook_enabled") === "on",
                });
              });
            }}
          >
            <label>
              Máximo de filas por informe para soporte
              <input
                name="max_export_rows"
                type="number"
                min={1}
                max={10000}
                required
                defaultValue={policy.max_export_rows}
              />
            </label>
            <label>
              Máximo de reintentos para soporte
              <input
                name="operator_retries"
                type="number"
                min={0}
                max={3}
                required
                defaultValue={policy.operator_retries}
              />
            </label>
            <label>
              <input
                type="checkbox"
                name="webhook_enabled"
                defaultChecked={policy.webhook_enabled}
              />{" "}
              Habilitar entrega al receptor privado
            </label>
            <button className="primary" disabled={busy}>
              Guardar política
            </button>
          </form>
        )}
      </section>
      <section className="panel padded">
        <h2>Miembros y permisos</h2>
        <p>
          Cliente: sus casos. Agente: resolución de casos asignados. Supervisor:
          revisión y equipo. Administrador: configuración.
        </p>
        {members.map((member) => (
          <form
            className="member-row"
            key={member.id}
            onSubmit={(e) => {
              e.preventDefault();
              const role = new FormData(e.currentTarget).get("role");
              act(async () => {
                await api(`/team/${member.id}/role`, "PUT", { role });
                await refresh();
              });
            }}
          >
            <label>
              {member.email}
              <select name="role" defaultValue={member.role}>
                <option value="customer">Cliente</option>
                <option value="operator">Agente de soporte</option>
                <option value="supervisor">Supervisor</option>
                <option value="admin">Administrador</option>
              </select>
            </label>
            <button className="secondary" disabled={busy}>
              Cambiar rol
            </button>
          </form>
        ))}
        <small>
          Un cambio de rol cierra las sesiones del usuario afectado. Debe
          permanecer al menos un administrador.
        </small>
      </section>
    </div>
  );
}
