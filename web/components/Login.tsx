"use client";
import type { FormEventHandler } from "react";

export function Login({
  login,
  busy,
  error,
}: {
  login: FormEventHandler<HTMLFormElement>;
  busy: boolean;
  error: string;
}) {
  return (
    <main className="login">
      <section className="login-story">
        <div className="brand">
          <span className="brand-mark">S</span>SupportOps <b>AI</b>
        </div>
        <div>
          <p className="eyebrow">OPERACIONES CON EVIDENCIAS</p>
          <h1>
            Cada caso,
            <br />
            un siguiente paso
            <br />
            <em>bien fundamentado.</em>
          </h1>
          <p>
            Investiga incidencias, contrasta la documentación y supervisa cada
            acción desde un único espacio.
          </p>
          <div className="story-stats">
            <span>01 · Investigar</span>
            <span>02 · Revisar</span>
            <span>03 · Resolver</span>
          </div>
        </div>
        <small>La decisión permanece en tu equipo.</small>
      </section>
      <section className="login-form">
        <p className="eyebrow">TU ESPACIO DE TRABAJO</p>
        <h2>Bienvenido de nuevo</h2>
        <p>Accede con la cuenta de tu organización.</p>
        <form onSubmit={login}>
          <label>
            Correo electrónico
            <input name="email" type="email" required autoComplete="username" />
          </label>
          <label>
            Contraseña
            <input
              name="password"
              type="password"
              required
              autoComplete="current-password"
            />
          </label>
          <button className="primary" disabled={busy}>
            {busy ? "Conectando…" : "Entrar al espacio →"}
          </button>
        </form>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <small>Solicita acceso al administrador de tu organización.</small>
      </section>
    </main>
  );
}
