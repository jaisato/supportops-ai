import { test, expect, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";

async function login(page: Page, role: string) {
  await page.goto("/");
  const logout = page.getByRole("button", {
    name: "Cerrar sesión",
    exact: false,
  });
  await expect(logout.or(page.getByLabel("Correo electrónico"))).toBeVisible();
  if (await logout.isVisible()) await logout.click();
  await page.getByLabel("Correo electrónico").fill(`${role}@demo1.test`);
  await page
    .getByLabel("Contraseña", { exact: true })
    .fill(process.env.SUPPORTOPS_DEMO_PASSWORD!);
  await page.getByRole("button", { name: "Entrar al espacio" }).click();
  await expect(
    page.getByRole("heading", { name: "Casos de soporte", exact: true }),
  ).toBeVisible();
}

async function resolve(page: Page, title: string) {
  await login(page, "operator");
  await page.getByRole("button", { name: new RegExp(title) }).click();
  await page.getByText("Asignación y prioridad", { exact: true }).click();
  await page.getByRole("button", { name: "Guardar asignación" }).click();
  await expect(
    page.getByRole("button", { name: "Aprobar y ejecutar" }),
  ).toBeVisible();
  await page
    .getByLabel("Nuevo mensaje")
    .fill("Nota privada de diagnóstico E2E");
  await page
    .getByRole("combobox", { name: "Visibilidad", exact: true })
    .selectOption("internal");
  await page
    .getByRole("button", { name: "Enviar mensaje", exact: true })
    .click();
  await expect(
    page.getByText("Nota privada de diagnóstico E2E", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Aprobar y ejecutar" }).click();
  await expect(page.locator(".detail .badge")).toHaveText("Resuelto");
}

test("customer, agent, real CSV and verified webhook delivery", async ({
  page,
}) => {
  test.setTimeout(120000);
  const title = `Informe E2E ${Date.now()}`;
  await login(page, "customer");
  await expect(page.getByRole("button", { name: "Auditoría" })).toHaveCount(0);
  await page.getByRole("button", { name: "Operaciones", exact: false }).click();
  await page.getByLabel("Título del informe").fill(title);
  await page.getByRole("button", { name: "Crear informe de ejemplo" }).click();
  await page
    .locator(".report-card")
    .filter({ hasText: title })
    .getByRole("button", { name: "Solicitar ayuda con este informe" })
    .click();
  await expect(page.locator(".detail h2")).toContainText(title);
  await resolve(page, `Exportación E-104: ${title}`);
  await login(page, "customer");
  await page
    .getByRole("button", { name: new RegExp(`Exportación E-104: ${title}`) })
    .click();
  await expect(
    page.getByText("Nota privada de diagnóstico E2E", { exact: true }),
  ).toHaveCount(0);
  const waitingForDownload = page.waitForEvent("download");
  await page.getByRole("link", { name: "Descargar CSV generado" }).click();
  const download = await waitingForDownload;
  const content = await readFile((await download.path())!, "utf8");
  expect(content).toContain("fecha,concepto,importe");
  expect(content.trim().split("\n")).toHaveLength(3);
  await page.getByRole("button", { name: "Confirmar resolución" }).click();
  await expect(page.locator(".detail .badge")).toHaveText(
    "Confirmado por el cliente",
  );
  await page.screenshot({
    path: "test-results/customer-resolution.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "Operaciones", exact: false }).click();
  await page
    .locator(".report-card")
    .filter({ hasText: title })
    .getByRole("button", { name: "Solicitar entrega a la integración" })
    .click();
  await resolve(page, `Entrega webhook: ${title}`);
  await expect(
    page.getByText("Notificación recibida por la integración.", {
      exact: false,
    }),
  ).toBeVisible();
  await login(page, "customer");
  await page.getByRole("button", { name: "Operaciones", exact: false }).click();
  await expect(
    page.locator(".report-card").filter({ hasText: title }),
  ).toContainText("Notificación: Recibida");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth,
    ),
  ).toBeFalsy();
});

test("organization administrator can see policy and team without business approval", async ({
  page,
}) => {
  await login(page, "admin");
  await page
    .getByRole("button", { name: "Organización", exact: false })
    .click();
  await expect(
    page.getByRole("heading", { name: "Política de resolución" }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Miembros y permisos" }),
  ).toBeVisible();
  await expect(
    page.getByLabel("Máximo de filas por informe para soporte"),
  ).toHaveValue("1000");
});
