import { test, expect, type Page } from "@playwright/test";

const password = "browser-tests-only-2026";

// Wall-clock time in the duty zone, as a datetime-local value.
function local(hours: number) {
  const value = new Date(Date.now() + hours * 3600 * 1000);
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Qyzylorda",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  })
    .format(value)
    .replace(" ", "T");
}

async function signIn(page: Page, username: string) {
  await page.goto("/");
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page.getByRole("button", { name: "Дежурства", exact: true }).click();
}

async function signOut(page: Page) {
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
}

test("график дежурств, отметка на смене и передача смены", async ({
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
  const direction = await post("/directions", { name: `Дежурство ${nonce}` });
  const person = async (login: string, name: string, role: string) =>
    post("/users", {
      username: `${login}${nonce}`,
      full_name: `${name} ${nonce}`,
      password,
      role,
      direction_ids: [direction.id],
    });
  const senior = await person("dsenior", "Старший смены", "senior");
  const first = await person("dfirst", "Первый дежурный", "engineer");
  const second = await person("dsecond", "Второй дежурный", "engineer");

  // The senior builds a schedule with a hole between two shifts.
  await signIn(page, senior.username);
  await page
    .getByRole("combobox", { name: "Направление", exact: true })
    .selectOption(direction.id);
  const addShift = async (
    who: { id: string; full_name: string },
    from: number,
    to: number,
  ) => {
    await page
      .getByRole("combobox", { name: "Дежурный", exact: true })
      .selectOption(who.id);
    await page.getByLabel("Начало", { exact: true }).fill(local(from));
    await page.getByLabel("Окончание", { exact: true }).fill(local(to));
    await page
      .getByRole("button", { name: "Добавить смену", exact: true })
      .click();
    await expect(
      page.getByRole("row").filter({ hasText: who.full_name }),
    ).toBeVisible();
  };
  await addShift(first, -1, 6);
  await addShift(second, 9, 15);
  await expect(page.getByText(/^Не заполнено:/)).toBeVisible();
  const now = page.locator(".duty-card").filter({ hasText: direction.name });
  await expect(now).toContainText(first.full_name);
  await expect(now).toContainText("Не отметился");
  await signOut(page);

  // The engineer checks in and asks a colleague to take over.
  await signIn(page, first.username);
  await page.getByRole("button", { name: /^Отметиться на смене/ }).click();
  await expect(now).toContainText("На смене");
  await page
    .getByRole("row")
    .filter({ hasText: "ваша смена" })
    .getByRole("button", { name: "Передать", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Кому", exact: true })
    .selectOption(second.id);
  await page
    .getByLabel("Причина", { exact: true })
    .fill("Срочный вызов на другой объект");
  await page
    .getByRole("button", { name: "Запросить передачу", exact: true })
    .click();
  await expect(page.getByText(/^Запрос отправлен/)).toBeVisible();
  // Until the colleague accepts, the engineer stays on duty.
  await expect(now).toContainText(first.full_name);
  await signOut(page);

  // The colleague accepts: from now on they are on duty.
  await signIn(page, second.username);
  await page
    .getByRole("button", { name: "Принять смену", exact: true })
    .click();
  await expect(page.getByText("Смена принята", { exact: true })).toBeVisible();
  await expect(now).toContainText(second.full_name);
  await expect(now).toContainText("Не отметился");
  await page
    .getByRole("button", { name: "Показать историю направления", exact: true })
    .click();
  await expect(
    page.getByText("Передача принята", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Отметка «На смене»", { exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-duty.png", fullPage: true });

  // An emergency in the direction calls whoever is on duty now, on any tab.
  const seniorLogin = await request.post("/api/auth/login", {
    headers: { Origin: origin },
    data: { username: senior.username, password },
  });
  const emergency = await request.post("/api/tasks", {
    headers: {
      Origin: origin,
      "X-CSRF-Token": (await seniorLogin.json()).csrf,
    },
    data: {
      title: `Авария ${nonce}`,
      kind: "emergency",
      direction_id: direction.id,
      responsible_senior_id: senior.id,
    },
  });
  expect(emergency.ok(), await emergency.text()).toBeTruthy();
  const task = await emergency.json();
  await page.getByRole("button", { name: "Мои задачи", exact: true }).click();
  const banner = page.getByRole("alert", { name: "Аварийные вызовы" });
  await expect(banner).toContainText(`задача № ${task.id}`, { timeout: 30000 });
  await banner
    .getByRole("button", { name: "Принять вызов", exact: true })
    .click();
  const card = page.getByRole("dialog");
  await expect(
    card.getByText(`Основной дежурный: ${second.full_name} · Вызов принят`, {
      exact: true,
    }),
  ).toBeVisible();
  await expect(card.getByText("Назначена", { exact: true })).toBeVisible();
  await expect(banner).toHaveCount(0);
  await page.screenshot({ path: "/tmp/ets-duty-call.png", fullPage: true });
  await card
    .getByRole("button", { name: "Закрыть карточку", exact: true })
    .click();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await page.screenshot({ path: "/tmp/ets-duty-mobile.png", fullPage: true });
});
