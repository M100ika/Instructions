import { test, expect, type Page } from "@playwright/test";

const password = "browser-tests-only-2026";
async function login(page: Page, username: string, secret = password) {
  await page.goto("/");
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль", { exact: true }).fill(secret);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Выйти", exact: true }),
  ).toBeVisible();
}
async function logout(page: Page) {
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Вход в кабинет" }),
  ).toBeVisible();
}

test("старший передаёт задачу из Электрики в АСУ, инженер видит назначение", async ({
  page,
  request,
}) => {
  const nonce = Date.now().toString();
  const origin = new URL(
    process.env.ETS_TEST_BASE_URL || "http://127.0.0.1:3000",
  ).origin;
  const response = await request.post("/api/auth/login", {
    headers: { Origin: origin },
    data: { username: "e2e_admin", password },
  });
  expect(response.ok()).toBeTruthy();
  const auth = await response.json();
  const headers = { Origin: origin, "X-CSRF-Token": auth.csrf };
  const post = async (path: string, data: unknown) => {
    const result = await request.post(`/api${path}`, { headers, data });
    expect(result.ok(), await result.text()).toBeTruthy();
    return result.json();
  };
  const a = await post("/directions", { name: `Электрика ${nonce}` });
  const b = await post("/directions", { name: `АСУ ${nonce}` });
  await post("/users", {
    username: `sa${nonce}`,
    full_name: "Старший Электрики",
    password,
    role: "senior",
    direction_ids: [a.id],
  });
  await post("/users", {
    username: `sb${nonce}`,
    full_name: "Старший АСУ",
    password,
    role: "senior",
    direction_ids: [b.id],
  });
  await post("/users", {
    username: `eb${nonce}`,
    full_name: "Инженер АСУ",
    password,
    role: "engineer",
    direction_ids: [b.id],
  });
  const title = `Проверить управление вентиляцией ${nonce}`;
  await login(page, `sa${nonce}`);
  await page.getByRole("button", { name: "Новая задача", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await drawer.getByLabel("Тема", { exact: true }).fill(title);
  await drawer
    .getByLabel("Описание", { exact: true })
    .fill("Проблема в контроллере АСУ, питание исправно.");
  await drawer
    .getByRole("combobox", { name: "Направление", exact: true })
    .selectOption(a.id);
  await drawer
    .getByRole("button", { name: "Создать задачу", exact: true })
    .click();
  await expect(drawer).not.toBeVisible();
  await page.getByRole("button", { name: title, exact: true }).click();
  await drawer
    .getByRole("combobox", { name: "Новое направление", exact: true })
    .selectOption(b.id);
  await drawer
    .getByRole("combobox", { name: "Принимающий старший", exact: true })
    .selectOption({ label: "Старший АСУ · Старший инженер" });
  await drawer
    .getByLabel("Причина передачи", { exact: true })
    .fill("Электропитание исправно, требуется проверить контроллер АСУ");
  await drawer
    .getByRole("button", { name: "Передать заявку", exact: true })
    .click();
  await expect(
    drawer.getByText("Передано старшему инженеру", { exact: true }),
  ).toBeVisible();
  await expect(
    drawer.getByRole("heading", { name: "Назначение исполнителя" }),
  ).not.toBeVisible();
  await drawer.getByRole("button", { name: "Закрыть карточку" }).click();
  await logout(page);
  await login(page, `sb${nonce}`);
  await page.getByRole("button", { name: title, exact: true }).click();
  await drawer
    .getByRole("combobox", { name: "Исполнитель", exact: true })
    .selectOption({ label: "Инженер АСУ · Инженер" });
  await drawer
    .getByRole("button", { name: "Назначить исполнителя", exact: true })
    .click();
  await expect(
    drawer.getByText("Исполнитель назначен", { exact: true }),
  ).toBeVisible();
  await drawer.getByRole("button", { name: "Закрыть карточку" }).click();
  await logout(page);
  await login(page, `eb${nonce}`);
  await page.reload();
  await page.getByRole("button", { name: title, exact: true }).click();
  await expect(
    drawer.getByRole("heading", { name: "Передать старшему инженеру" }),
  ).not.toBeVisible();
  await drawer
    .getByRole("button", { name: "Сохранить статус", exact: true })
    .click();
  await expect(drawer.locator(".badge").first()).toHaveText("В работе");
  await drawer
    .getByLabel("Отчёт / результат проверки", { exact: true })
    .fill("Настройки контроллера восстановлены, работа проверена.");
  await drawer
    .getByRole("button", { name: "Сохранить статус", exact: true })
    .click();
  await expect(drawer.locator(".badge").first()).toHaveText("Выполнена");
  await drawer.getByRole("button", { name: "Закрыть карточку" }).click();
  await page.setViewportSize({ width: 375, height: 812 });
  await expect(
    page.getByRole("button", { name: title, exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await page.screenshot({ path: "/tmp/ets-mobile.png", fullPage: true });
  await logout(page);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await login(page, `sa${nonce}`);
  await page.getByRole("button", { name: title, exact: true }).click();
  await expect(
    drawer.getByText("Передано старшему инженеру", { exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-desktop.png", fullPage: true });
});

test("администратор создаёт направление и сотрудника через интерфейс", async ({
  page,
}) => {
  const nonce = Date.now().toString();
  await login(page, "e2e_admin");
  await page
    .getByRole("button", { name: "Администрирование", exact: true })
    .click();
  await page
    .getByLabel("Название направления", { exact: true })
    .fill(`КИП ${nonce}`);
  await page
    .getByRole("button", { name: "Добавить направление", exact: true })
    .click();
  await expect(
    page.getByText("Изменения сохранены", { exact: true }),
  ).toBeVisible();
  await page.getByLabel("ФИО", { exact: true }).fill(`Инженер КИП ${nonce}`);
  await page.getByLabel("Логин", { exact: true }).fill(`kip${nonce}`);
  await page.getByLabel("Начальный пароль", { exact: true }).fill(password);
  await page
    .getByRole("checkbox", { name: `КИП ${nonce}`, exact: true })
    .check();
  await page
    .getByRole("button", { name: "Создать учётную запись", exact: true })
    .click();
  const row = page.getByRole("row").filter({ hasText: `Инженер КИП ${nonce}` });
  await expect(row).toBeVisible();

  // Editing an existing employee and resetting the password in the interface.
  await row
    .getByRole("button", {
      name: `Изменить: Инженер КИП ${nonce}`,
      exact: true,
    })
    .click();
  const editor = page.getByRole("dialog");
  await editor
    .getByLabel("ФИО", { exact: true })
    .fill(`Инженер КИП ${nonce} (ведущий)`);
  await editor
    .getByRole("button", { name: "Сохранить изменения", exact: true })
    .click();
  await expect(
    page.getByText("Данные сотрудника сохранены", { exact: true }),
  ).toBeVisible();
  await expect(row).toContainText(`Инженер КИП ${nonce} (ведущий)`);
  await row
    .getByRole("button", {
      name: `Изменить: Инженер КИП ${nonce} (ведущий)`,
      exact: true,
    })
    .click();
  const temporary = `temporary-${nonce}`;
  await editor
    .getByLabel("Новый временный пароль", { exact: true })
    .fill(temporary);
  await editor
    .getByRole("button", { name: "Сбросить пароль", exact: true })
    .click();
  await expect(
    page.getByText("Пароль сброшен; все сессии сотрудника завершены", {
      exact: true,
    }),
  ).toBeVisible();

  // The employee signs in with the temporary password and replaces it in the profile.
  await logout(page);
  await login(page, `kip${nonce}`, temporary);
  await page.getByRole("button", { name: "Профиль", exact: true }).click();
  await page.getByLabel("Текущий пароль", { exact: true }).fill(temporary);
  await page
    .getByLabel("Новый пароль", { exact: true })
    .fill(`own-${nonce}-secret`);
  await page
    .getByLabel("Повтор нового пароля", { exact: true })
    .fill(`own-${nonce}-secret`);
  await page
    .getByRole("button", { name: "Изменить пароль", exact: true })
    .click();
  await expect(
    page.getByText("Пароль изменён. Остальные сессии завершены.", {
      exact: true,
    }),
  ).toBeVisible();
  await logout(page);
  await login(page, `kip${nonce}`, `own-${nonce}-secret`);
  await logout(page);
  await login(page, "e2e_admin");
  await page
    .getByRole("button", { name: "Администрирование", exact: true })
    .click();
  await row.getByRole("button", { name: "Отключить", exact: true }).click();
  await expect(
    row.getByRole("button", { name: "Включить", exact: true }),
  ).toBeVisible();
});
