import { test, expect } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Correo electrónico").fill("supervisor@demo1.test");
  await page
    .getByLabel("Contraseña", { exact: true })
    .fill(process.env.SUPPORTOPS_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "Entrar al espacio" }).click();
  await expect(
    page.getByRole("heading", { name: "Casos de soporte", exact: true }),
  ).toBeVisible();
});

test("investigate, approve and verify a ticket through the real worker", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Nuevo caso", exact: false }).click();
  const title = `Consulta de cuota ${Date.now()}`;
  await page.getByLabel("Asunto", { exact: true }).fill(title);
  await page
    .getByLabel("Describe la incidencia")
    .fill("¿Cuál es la cuota del plan Pro para exportar documentos?");
  await page.getByRole("button", { name: "Crear e investigar" }).click();
  await expect(
    page.getByRole("button", { name: "Aprobar y ejecutar" }),
  ).toBeVisible();
  await expect(page.getByText("Fuentes consultadas")).toBeVisible();
  await page.getByRole("button", { name: "Aprobar y ejecutar" }).click();
  await expect(page.locator(".detail .badge")).toHaveText("Resuelto");
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: "test-results/desktop.png", fullPage: true });
  await page.getByRole("button", { name: "Auditoría", exact: false }).click();
  await expect(
    page.getByText("action.executed", { exact: true }).first(),
  ).toBeVisible();
});

test("reject a proposal without executing it and browse knowledge", async ({
  page,
}) => {
  await page.getByRole("button", { name: "Nuevo caso", exact: false }).click();
  await page
    .getByLabel("Asunto", { exact: true })
    .fill(`Permiso de acceso ${Date.now()}`);
  await page
    .getByLabel("Describe la incidencia")
    .fill("Necesito permisos para acceder al panel de administración.");
  await page.getByRole("button", { name: "Crear e investigar" }).click();
  await page.getByRole("button", { name: "Rechazar", exact: true }).click();
  await expect(page.locator(".detail .badge")).toHaveText("Rechazado");
  await page
    .getByRole("button", { name: "Conocimiento", exact: false })
    .click();
  await expect(
    page.getByRole("heading", { name: "Biblioteca documental" }),
  ).toBeVisible();
  await page.getByLabel("Consulta documental").fill("E-104 exportación");
  await page.getByRole("button", { name: "Buscar", exact: true }).click();
  await expect(page.locator("details").first()).toBeVisible();
});

test("dashboard is readable on mobile", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "Casos de soporte", exact: true }),
  ).toBeVisible();
  const overflowing = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  );
  expect(overflowing).toBeFalsy();
  await page.screenshot({ path: "test-results/mobile.png", fullPage: true });
});
