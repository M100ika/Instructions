import { test, expect, type Page } from "@playwright/test";

const password = "browser-tests-only-2026";

async function signIn(page: Page, username: string) {
  await page.goto("/");
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
}

test("план ТО создаёт задачу с чек-листом, без обязательных пунктов её не сдать", async ({
  page,
  request,
}) => {
  test.setTimeout(150000);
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
  const direction = await post("/directions", { name: `ТО ${nonce}` });
  const person = (login: string, name: string, role: string) =>
    post("/users", {
      username: `${login}${nonce}`,
      full_name: `${name} ${nonce}`,
      password,
      role,
      direction_ids: [direction.id],
    });
  const senior = await person("msenior", "Старший ТО", "senior");
  const engineer = await person("mengineer", "Инженер ТО", "engineer");
  const asset = await post("/assets", {
    name: `Вентустановка ${nonce}`,
    kind: "system",
    direction_id: direction.id,
  });
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Qyzylorda",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());

  // The senior prepares a checklist template and a daily plan starting today.
  await signIn(page, senior.username);
  await page.getByRole("button", { name: "Плановое ТО", exact: true }).click();
  await page
    .getByLabel("Название шаблона", { exact: true })
    .fill("ТО вентиляции");
  await page
    .getByLabel("Пункты (по одному на строку, «?» в начале — необязательный)", {
      exact: true,
    })
    .fill("Проверить фильтры\n?Сделать фото");
  await page
    .getByRole("button", { name: "Создать шаблон", exact: true })
    .click();
  await expect(
    page.getByText("Шаблон чек-листа создан", { exact: true }),
  ).toBeVisible();
  const form = page.locator("form").filter({ hasText: "Создать план" });
  await form.getByLabel("Название", { exact: true }).fill(`Фильтры ${nonce}`);
  await form
    .getByRole("combobox", { name: "Объект", exact: true })
    .selectOption(String(asset.id));
  await form.getByLabel("Начало периода", { exact: true }).fill("00:00");
  await form.getByLabel("Действует с", { exact: true }).fill(today);
  await form
    .getByRole("combobox", { name: "Исполнитель", exact: true })
    .selectOption("fixed");
  await form
    .getByRole("combobox", { name: "Сотрудник", exact: true })
    .selectOption(engineer.id);
  await form
    .getByRole("combobox", { name: "Ответственный старший", exact: true })
    .selectOption(senior.id);
  await form
    .getByRole("combobox", { name: "Чек-лист", exact: true })
    .selectOption({ label: "ТО вентиляции (v1)" });
  await form.getByRole("button", { name: "Создать план", exact: true }).click();
  await expect(page.getByText("План создан", { exact: true })).toBeVisible();

  // The real scheduler (Celery beat, every 60 s) issues today's period.
  const plans = await (await request.get("/api/maintenance/plans")).json();
  const plan = plans.find(
    (p: { title: string }) => p.title === `Фильтры ${nonce}`,
  );
  await expect
    .poll(
      async () =>
        (await (await request.get(`/api/maintenance/plans/${plan.id}`)).json())
          .runs?.[0]?.task_id ?? null,
      { timeout: 100000, intervals: [2000, 5000] },
    )
    .not.toBeNull();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();

  // The engineer cannot hand in the work until the required item is checked.
  await signIn(page, engineer.username);
  await page.getByRole("button", { name: "Мои задачи", exact: true }).click();
  await page
    .getByRole("button", { name: new RegExp(`^ТО: Фильтры ${nonce}`) })
    .click();
  const card = page.getByRole("dialog");
  await expect(
    card.getByText("Проверить фильтры", { exact: true }),
  ).toBeVisible();
  await card
    .getByRole("combobox", { name: "Перевести в статус", exact: true })
    .selectOption("in_progress");
  await card
    .getByRole("button", { name: "Сохранить статус", exact: true })
    .click();
  await expect(
    card.getByText("В работе", { exact: true }).first(),
  ).toBeVisible();
  await card
    .getByRole("combobox", { name: "Перевести в статус", exact: true })
    .selectOption("completed");
  await card
    .getByLabel("Отчёт / результат проверки", { exact: true })
    .fill("Фильтры заменены");
  await card
    .getByRole("button", { name: "Сохранить статус", exact: true })
    .click();
  await expect(
    card.getByText(/Отметьте обязательные пункты чек-листа/),
  ).toBeVisible();
  await card.getByRole("checkbox", { name: "Проверить фильтры" }).check();
  await card
    .getByRole("button", { name: "Сохранить чек-лист", exact: true })
    .click();
  await expect(
    card.getByText("Все обязательные пункты отмечены.", { exact: true }),
  ).toBeVisible();
  await card
    .getByRole("combobox", { name: "Перевести в статус", exact: true })
    .selectOption("completed");
  await card
    .getByLabel("Отчёт / результат проверки", { exact: true })
    .fill("Фильтры заменены");
  await card
    .getByRole("button", { name: "Сохранить статус", exact: true })
    .click();
  await expect(
    card.getByText("Выполнена", { exact: true }).first(),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-maintenance.png", fullPage: true });
});
