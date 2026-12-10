import { test, expect } from "@playwright/test";

const password = "browser-tests-only-2026";
const pdf = Buffer.from("%PDF-1.4\n% ETS browser test\n");

test("реестр объектов, документы с версиями и история работ", async ({
  page,
  request,
}) => {
  const origin = new URL(
    process.env.ETS_TEST_BASE_URL || "http://127.0.0.1:3000",
  ).origin;
  const nonce = Date.now();
  const login = await request.post("/api/auth/login", {
    headers: { Origin: origin },
    data: { username: "e2e_admin", password },
  });
  const headers = { Origin: origin, "X-CSRF-Token": (await login.json()).csrf };
  const post = async (path: string, data: unknown) => {
    const response = await request.post(`/api${path}`, { headers, data });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const direction = await post("/directions", { name: `Объекты ${nonce}` });
  const senior = await post("/users", {
    username: `asenior${nonce}`,
    full_name: `Старший объектов ${nonce}`,
    password,
    role: "senior",
    direction_ids: [direction.id],
  });

  await page.goto("/");
  await page.getByLabel("Логин", { exact: true }).fill(senior.username);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.getByRole("button", { name: "Объекты", exact: true }).click();

  // A new asset of the senior's direction.
  const name = `Насос ${nonce}`;
  const form = page.locator("form").filter({ hasText: "Добавить объект" });
  await form.getByLabel("Название", { exact: true }).fill(name);
  await form
    .getByLabel("Инвентарный номер", { exact: true })
    .fill(`INV-${nonce}`);
  await form
    .getByLabel("Расположение", { exact: true })
    .fill("Корпус 7, лаборатория 3");
  await form
    .getByRole("button", { name: "Добавить объект", exact: true })
    .click();
  await expect(
    page.getByText("Объект добавлен", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name, exact: true }).click();
  const card = page.getByRole("dialog");
  await expect(
    card.getByText("Корпус 7, лаборатория 3", { exact: true }),
  ).toBeVisible();

  // A document attached to the asset, downloaded through the authorized route.
  await card
    .getByLabel("Название", { exact: true })
    .first()
    .fill("Паспорт насоса");
  await card.getByLabel("Файл", { exact: true }).setInputFiles({
    name: "Паспорт.pdf",
    mimeType: "application/pdf",
    buffer: pdf,
  });
  await card
    .getByRole("button", { name: "Добавить документ", exact: true })
    .click();
  await expect(
    card.getByText("Документ добавлен", { exact: true }),
  ).toBeVisible();
  const link = card.getByRole("link", { name: "Паспорт.pdf", exact: true });
  const href = await link.getAttribute("href");
  const file = await page.request.get(href!);
  expect(file.status()).toBe(200);
  expect(Buffer.from(await file.body()).equals(pdf)).toBeTruthy();
  expect(file.headers()["content-disposition"]).toContain("attachment");
  await card
    .getByRole("button", { name: "Закрыть объект", exact: true })
    .click();

  // A task linked to the asset appears in its history.
  await page.getByRole("button", { name: "Все заявки", exact: true }).click();
  await page.getByRole("button", { name: "Новая задача", exact: true }).click();
  const create = page.getByRole("dialog");
  await create
    .getByLabel("Тема", { exact: true })
    .fill(`Замена уплотнения ${nonce}`);
  await create
    .getByRole("combobox", { name: "Объект из реестра", exact: true })
    .selectOption({ label: `${name} · INV-${nonce}` });
  await create
    .getByRole("button", { name: "Создать задачу", exact: true })
    .click();
  await expect(create).not.toBeVisible();
  await page.getByRole("button", { name: "Объекты", exact: true }).click();
  await page.getByRole("button", { name, exact: true }).click();
  await expect(
    card.getByRole("button", {
      name: new RegExp(`Замена уплотнения ${nonce}$`),
    }),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-asset.png", fullPage: true });
  await card
    .getByRole("button", { name: "Закрыть объект", exact: true })
    .click();

  // The knowledge base keeps versions of the same document.
  await page.getByRole("button", { name: "База знаний", exact: true }).click();
  await page
    .getByRole("button", { name: "Паспорт насоса", exact: true })
    .click();
  await page.getByLabel("Новая версия", { exact: true }).setInputFiles({
    name: "Паспорт v2.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.concat([pdf, Buffer.from("% v2\n")]),
  });
  await page
    .getByLabel("Что изменилось", { exact: true })
    .fill("Новые допуски");
  await page
    .getByRole("button", { name: "Загрузить версию", exact: true })
    .click();
  await expect(
    page.getByText("Новая версия загружена", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Версия 2: Паспорт v2.pdf", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Версия 1: Паспорт.pdf", exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-knowledge.png", fullPage: true });
});
