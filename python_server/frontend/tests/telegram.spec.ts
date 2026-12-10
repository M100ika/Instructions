import { test, expect, type Page } from "@playwright/test";

const BOT_API = "http://127.0.0.1:8098";

async function signIn(page: Page, username: string, password: string) {
  await page.getByLabel("Логин", { exact: true }).fill(username);
  await page.getByLabel("Пароль", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Войти", exact: true }).click();
}

test("привязка Telegram кодом и отправка задачи через outbox", async ({
  page,
  request,
}) => {
  test.skip(
    !process.env.ETS_TEST_TELEGRAM,
    "Requires the local Bot API fixture, Telegram poller and worker",
  );
  test.setTimeout(120000);
  const origin = new URL(
    process.env.ETS_TEST_BASE_URL || "http://127.0.0.1:3000",
  ).origin;
  const password = "browser-tests-only-2026";
  const nonce = Date.now();
  const chatId = nonce % 1_000_000_000;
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
  const direction = await post("/directions", { name: `Telegram ${nonce}` });
  const senior = await post("/users", {
    username: `tgsenior${nonce}`,
    full_name: `Старший Telegram ${nonce}`,
    password,
    role: "senior",
    direction_ids: [direction.id],
  });
  const engineer = await post("/users", {
    username: `tgengineer${nonce}`,
    full_name: `Инженер Telegram ${nonce}`,
    password,
    role: "engineer",
    direction_ids: [direction.id],
  });
  const task = await post("/tasks", {
    title: `Проверить насос ${nonce}`,
    location: "Лаборатория 3",
    description: "Внутренние подробности не уходят в Telegram",
    direction_id: direction.id,
    responsible_senior_id: senior.id,
  });
  await post(`/tasks/${task.id}/assign`, {
    version: task.version,
    assignee_id: engineer.id,
  });

  // The engineer links Telegram with a one-time code sent to the bot.
  await page.goto("/");
  await signIn(page, engineer.username, password);
  await page.getByRole("button", { name: "Профиль", exact: true }).click();
  await page
    .getByRole("button", { name: "Получить код подключения", exact: true })
    .click();
  const command = await page.locator(".telegram-code").innerText();
  expect(command).toMatch(/^\/start [A-Z2-9]{10}$/);
  await expect(
    page.getByRole("link", { name: "Открыть бота в Telegram", exact: true }),
  ).toHaveAttribute("href", /^https:\/\/t\.me\/ets_fixture_bot\?start=/);
  await request.post(`${BOT_API}/test/message`, {
    data: { chat_id: chatId, text: command },
  });
  await expect(page.getByText(/^Telegram подключён/)).toBeVisible({
    timeout: 30000,
  });
  const replies = async () =>
    (
      (await (await request.get(`${BOT_API}/test/sent`)).json()) as {
        chat_id: number;
        text: string;
      }[]
    ).filter((m) => m.chat_id === chatId);
  expect((await replies())[0].text).toContain("подключены");
  await page.screenshot({ path: "/tmp/ets-telegram-link.png", fullPage: true });

  // The senior opens the task from a message link and sends it to the engineer.
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await page.goto(`/?task=${task.id}`);
  await signIn(page, senior.username, password);
  const card = page.getByRole("dialog");
  await expect(
    card.getByRole("heading", { name: task.title, exact: true }),
  ).toBeVisible();
  expect(new URL(page.url()).search).toBe("");
  await card
    .getByRole("combobox", { name: "Получатель", exact: true })
    .selectOption(engineer.id);
  await card
    .getByRole("button", { name: "Отправить в Telegram", exact: true })
    .click();
  await expect(
    card.getByText(`${engineer.full_name} · Telegram принял сообщение`, {
      exact: true,
    }),
  ).toBeVisible({ timeout: 60000 });
  const [, delivered] = await replies();
  expect(delivered.text).toContain(`задача № ${task.id}`);
  expect(delivered.text).toContain(`${origin}/?task=${task.id}`);
  expect(delivered.text).not.toContain("Внутренние подробности");
  await page.screenshot({ path: "/tmp/ets-telegram-sent.png", fullPage: true });
});
