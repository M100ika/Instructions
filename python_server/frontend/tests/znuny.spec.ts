import { test, expect } from "@playwright/test";

test("фоновый импорт 65 обращений Znuny и распределение старшим", async ({
  page,
  request,
}) => {
  test.skip(
    !process.env.ETS_TEST_ZNUNY,
    "Requires the isolated local Znuny fixture and worker",
  );
  test.setTimeout(120000);
  const origin = new URL(
    process.env.ETS_TEST_BASE_URL || "http://127.0.0.1:3000",
  ).origin;
  const password = "browser-tests-only-2026";
  const nonce = Date.now();
  const login = await request.post("/api/auth/login", {
    headers: { Origin: origin },
    data: { username: "e2e_admin", password },
  });
  expect(login.ok()).toBeTruthy();
  const headers = { Origin: origin, "X-CSRF-Token": (await login.json()).csrf };
  const post = async (path: string, data: unknown) => {
    const response = await request.post(`/api${path}`, { headers, data });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  const direction = await post("/directions", { name: `АСУ импорт ${nonce}` });
  const senior = await post("/users", {
    username: `import${nonce}`,
    full_name: `Старший импорта ${nonce}`,
    password,
    role: "senior",
    direction_ids: [direction.id],
  });
  await page.goto("/");
  await page.getByLabel("Логин", { exact: true }).fill("e2e_admin");
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page
    .getByRole("button", { name: "Входящие Znuny", exact: true })
    .click();
  const submitted = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/integrations/znuny/sync") &&
      response.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  const requested = await (await submitted).json();
  await expect
    .poll(
      async () => {
        const integration = await (
          await request.get("/api/integrations/znuny")
        ).json();
        return integration.run?.id === requested.id
          ? integration.run.status
          : null;
      },
      { timeout: 90000, intervals: [1000, 2000, 5000] },
    )
    .toBe("succeeded");
  await page.getByRole("button", { name: "Обновить", exact: true }).click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 90000,
  });
  await expect(
    page.getByText("Обработано: 65 из 65", { exact: true }),
  ).toBeVisible();
  const incoming = await (await request.get("/api/external-tickets")).json();
  const ticket = incoming.items.find(
    (item: { state_type: string }) => item.state_type === "open",
  );
  expect(ticket).toBeTruthy();
  const remaining = incoming.total - 1;
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.getByLabel("Логин", { exact: true }).fill(senior.username);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page
    .getByRole("button", { name: "Входящие Znuny", exact: true })
    .click();
  await page.getByLabel("Поиск обращений", { exact: true }).fill(ticket.number);
  await page.getByRole("button", { name: ticket.title, exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(
    drawer.getByText(
      "Проверить контроллер. Данные из локального тестового источника.",
      { exact: true },
    ),
  ).toBeVisible();
  await drawer
    .getByRole("combobox", { name: "Целевое направление", exact: true })
    .selectOption(direction.id);
  await drawer
    .getByRole("combobox", { name: "Ответственный старший", exact: true })
    .selectOption(senior.id);
  await drawer
    .getByLabel("Обоснование направления", { exact: true })
    .fill("Контроллер относится к направлению АСУ");
  await drawer
    .getByRole("button", { name: "Создать рабочую задачу", exact: true })
    .click();
  await expect(
    drawer.getByRole("heading", {
      name: `Обращение Znuny № ${ticket.number}`,
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    drawer.getByRole("heading", { name: "История изменений", exact: true }),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-znuny-task.png", fullPage: true });
  await drawer
    .getByRole("button", { name: "Закрыть карточку", exact: true })
    .click();
  await page.getByRole("button", { name: "Обновить", exact: true }).click();
  await expect(
    page.getByRole("button", { name: ticket.title, exact: true }),
  ).not.toBeVisible();
  await page.getByLabel("Поиск обращений", { exact: true }).fill("");
  await expect(
    page.getByText(`Найдено: ${remaining}`, { exact: true }),
  ).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
  await page.screenshot({ path: "/tmp/ets-znuny-inbox.png", fullPage: true });

  // A service rule routes the remaining open tickets; closed history stays manual.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.getByLabel("Логин", { exact: true }).fill("e2e_admin");
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await page
    .getByRole("button", { name: "Администрирование", exact: true })
    .click();
  const rules = page.getByRole("region", { name: "Маршрутизация Znuny" });
  await rules.getByLabel("Услуга Znuny", { exact: true }).fill("АСУ");
  await rules
    .getByRole("combobox", { name: "Направление", exact: true })
    .selectOption(direction.id);
  await rules
    .getByRole("combobox", { name: "Ответственный старший", exact: true })
    .selectOption(senior.id);
  await rules
    .getByRole("button", { name: "Добавить правило", exact: true })
    .click();
  // 64 waiting tickets minus the closed one.
  await expect(
    rules.getByText(
      `Правило сохранено. Распределено обращений: ${remaining - 1}`,
      { exact: true },
    ),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/ets-routing-rules.png", fullPage: true });
  await page
    .getByRole("button", { name: "Входящие Znuny", exact: true })
    .click();
  await expect(page.getByText("Найдено: 1", { exact: true })).toBeVisible();
  await expect(
    page.getByText("Обращение закрыто в Znuny или тип статуса не получен", {
      exact: true,
    }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Тест импорта Znuny 65" }).click();
  const closed = page.getByRole("dialog");
  await expect(
    closed.getByRole("combobox", { name: "Целевое направление", exact: true }),
  ).toHaveValue(direction.id);
  await expect(
    closed.getByRole("combobox", {
      name: "Ответственный старший",
      exact: true,
    }),
  ).toHaveValue(senior.id);
  await page.screenshot({
    path: "/tmp/ets-routing-closed.png",
    fullPage: true,
  });
  await page.keyboard.press("Escape");

  // Closing the ticket: the senior finishes the work (API; the UI path is in workflow.spec),
  // the administrator requests the close, the real outbox worker sends it to the fixture.
  const taskId = (
    await (await request.get(`/api/external-tickets/${ticket.id}`)).json()
  ).task_id;
  const seniorLogin = await request.post("/api/auth/login", {
    headers: { Origin: origin },
    data: { username: senior.username, password },
  });
  const seniorHeaders = {
    Origin: origin,
    "X-CSRF-Token": (await seniorLogin.json()).csrf,
  };
  const act = async (path: string, data: unknown) => {
    const response = await request.post(`/api${path}`, {
      headers: seniorHeaders,
      data,
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    return response.json();
  };
  let work = await (await request.get(`/api/tasks/${taskId}`)).json();
  work = await act(`/tasks/${taskId}/assign`, {
    version: work.version,
    assignee_id: senior.id,
  });
  work = await act(`/tasks/${taskId}/status`, {
    version: work.version,
    status: "in_progress",
  });
  await act(`/tasks/${taskId}/status`, {
    version: work.version,
    status: "completed",
    note: "Контроллер проверен, работа выполнена",
  });
  await page.getByRole("button", { name: "Все заявки", exact: true }).click();
  await page.getByLabel("Поиск задач", { exact: true }).fill(ticket.title);
  await expect(page.getByText("Найдено: 1", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: ticket.title, exact: true }).click();
  const card = page.getByRole("dialog");
  await card
    .getByRole("button", { name: "Закрыть обращение в Znuny", exact: true })
    .click();
  await card
    .getByRole("button", { name: "Подтвердить закрытие", exact: true })
    .click();
  await expect(
    card.getByText(/^Закрытие в Znuny (ожидается|выполняется|подтверждено)$/),
  ).toBeVisible();
  // The card follows the in-flight command by itself (outbox tick 10 s + card poll 5 s).
  await expect(
    card.getByText("Закрытие в Znuny подтверждено", { exact: true }),
  ).toBeVisible({ timeout: 60000 });
  await expect(
    card.getByText("closed successful", { exact: true }),
  ).toBeVisible();
  await expect(
    card.getByText("Znuny подтвердил закрытие обращения", { exact: true }),
  ).toBeVisible();
  await expect(
    card.getByRole("link", { name: "Открыть в Znuny", exact: true }),
  ).toHaveAttribute("href", new RegExp(`TicketID=${ticket.external_id}$`));
  await page.screenshot({ path: "/tmp/ets-znuny-close.png", fullPage: true });

  // The requester reopens the ticket in Znuny: the next import returns it to the inbox.
  await request.post(`http://127.0.0.1:8097/test/reopen/${ticket.external_id}`);
  await card
    .getByRole("button", { name: "Закрыть карточку", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Входящие Znuny", exact: true })
    .click();
  const reimport = page.waitForResponse(
    (response) =>
      response.url().endsWith("/api/integrations/znuny/sync") &&
      response.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  const second = await (await reimport).json();
  await expect
    .poll(
      async () => {
        const integration = await (
          await request.get("/api/integrations/znuny")
        ).json();
        return integration.run?.id === second.id
          ? integration.run.status
          : null;
      },
      { timeout: 90000, intervals: [1000, 2000, 5000] },
    )
    .toBe("succeeded");
  await page.getByRole("button", { name: "Обновить", exact: true }).click();
  await expect(
    page.getByText("Переоткрыто в Znuny", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: ticket.title, exact: true }).click();
  const reopened = page.getByRole("dialog");
  await expect(
    reopened.getByRole("heading", {
      name: "Дополнительная задача",
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    reopened.getByRole("button", {
      name: `Рабочая задача № ${taskId} · Выполнена`,
      exact: true,
    }),
  ).toBeVisible();
  await reopened
    .getByRole("combobox", { name: "Целевое направление", exact: true })
    .selectOption(direction.id);
  await reopened
    .getByRole("combobox", { name: "Ответственный старший", exact: true })
    .selectOption(senior.id);
  await reopened
    .getByLabel("Обоснование направления", { exact: true })
    .fill("Заявитель сообщил о повторной неисправности");
  await reopened
    .getByRole("button", { name: "Создать дополнительную задачу", exact: true })
    .click();
  await expect(
    reopened.getByText("Дополнительная задача после переоткрытия.", {
      exact: true,
    }),
  ).toBeVisible();
  const linked = await (
    await request.get(`/api/external-tickets/${ticket.id}`)
  ).json();
  expect(linked.tasks).toHaveLength(2);
  expect(linked.tasks[0]).toMatchObject({ id: taskId, status: "completed" });
  expect(linked.can_dispatch).toBe(false);
  await page.screenshot({ path: "/tmp/ets-znuny-reopen.png", fullPage: true });
});
