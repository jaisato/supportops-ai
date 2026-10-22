"use client";
import type { Api, Export, User } from "../lib/models";

export function Operations({
  user,
  exports,
  api,
  refresh,
  act,
  busy,
  openCase,
}: {
  user: User;
  exports: Export[];
  api: Api;
  refresh: () => Promise<void>;
  act: (fn: () => Promise<void>) => Promise<void>;
  busy: boolean;
  openCase: (id: string) => Promise<void>;
}) {
  return (
    <section className="panel padded">
      <h2>
        {user.role === "customer" ? "Mis informes" : "Informes y entregas"}
      </h2>
      <p>
        Un informe completado contiene un CSV descargable y una huella de
        integridad. La integración confirma cada entrega con un recibo.
      </p>
      {user.role === "customer" && (
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            const form = e.currentTarget;
            const title = new FormData(form).get("title");
            act(async () => {
              await api("/exports", "POST", { title });
              form.reset();
              await refresh();
            });
          }}
        >
          <input
            name="title"
            required
            maxLength={200}
            aria-label="Título del informe"
            placeholder="Informe de actividad de octubre"
          />
          <button className="primary" disabled={busy}>
            Crear informe de ejemplo
          </button>
        </form>
      )}
      {user.role === "customer" && (
        <p className="notice">
          El ejemplo utiliza datos sintéticos y empieza con un fallo E-104
          reproducible. Solicita ayuda para recorrer su diagnóstico,
          regeneración y descarga.
        </p>
      )}
      <div className="report-grid">
        {exports.map((report) => (
          <article className="report-card" key={report.id}>
            <h3>{report.title}</h3>
            <small className="checksum">{report.id}</small>
            <p>
              {report.status === "completed"
                ? "Generado"
                : "Error de generación"}{" "}
              · {report.rows} filas · {report.executions} ejecuciones
            </p>
            {report.error_code && <p>Error: {report.error_code}</p>}
            {report.downloadable && (
              <a
                className="secondary"
                href={`/api/exports/${report.id}/download`}
              >
                Descargar CSV
              </a>
            )}
            {report.artifact_sha256 && (
              <p className="checksum">
                <small>SHA-256: {report.artifact_sha256}</small>
              </p>
            )}
            <p>
              Notificación:{" "}
              {report.delivery_status === "delivered"
                ? "Recibida"
                : "Pendiente de entrega"}
            </p>
            {report.delivery_receipt && (
              <small className="checksum">
                Recibo: {report.delivery_receipt}
              </small>
            )}
            {user.role !== "admin" && (
              <button
                className="secondary"
                disabled={busy}
                onClick={() =>
                  act(async () => {
                    const webhook = report.downloadable;
                    const ticket = await api("/tickets", "POST", {
                      subject: webhook
                        ? `Entrega webhook: ${report.title}`
                        : `Exportación E-104: ${report.title}`,
                      body: webhook
                        ? "El informe está generado pero la notificación webhook no ha llegado. Necesito reintentar la entrega y comprobar el recibo."
                        : "La exportación de mi informe ha fallado con E-104. Necesito el archivo CSV.",
                      export_id: report.id,
                    });
                    await openCase(ticket.id);
                  })
                }
              >
                {report.downloadable
                  ? "Solicitar entrega a la integración"
                  : "Solicitar ayuda con este informe"}
              </button>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
