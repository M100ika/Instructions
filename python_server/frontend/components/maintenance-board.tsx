"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import {
  api,
  date,
  type Asset,
  type ChecklistTemplate,
  type Direction,
  type Plan,
  type User,
} from "@/lib/api";

const WEEKDAYS = [
  "Понедельник",
  "Вторник",
  "Среда",
  "Четверг",
  "Пятница",
  "Суббота",
  "Воскресенье",
];
const MODES = {
  senior: "Назначит старший",
  on_duty: "Дежурный на начало периода",
  fixed: "Постоянный исполнитель",
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

// "Line" is required, "?Line" is optional.
function parseItems(text: string) {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) =>
      line.startsWith("?")
        ? { text: line.slice(1).trim(), required: false }
        : { text: line, required: true },
    );
}

export function MaintenanceBoard({
  user,
  users,
  directions,
  openTask,
}: {
  user: User;
  users: User[];
  directions: Direction[];
  openTask: (id: number) => Promise<void>;
}) {
  const [plans, setPlans] = useState<Plan[] | null>(null);
  const [templates, setTemplates] = useState<ChecklistTemplate[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [detail, setDetail] = useState<Plan | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const manageable = directions.filter(
    (d) =>
      user.role === "admin" ||
      (user.role === "senior" && user.direction_ids.includes(d.id)),
  );
  const [direction, setDirection] = useState(manageable[0]?.id ?? "");
  const [frequency, setFrequency] = useState("daily");
  const [mode, setMode] = useState("senior");
  const load = useCallback(async () => {
    try {
      const [p, t, a] = await Promise.all([
        api<Plan[]>("/maintenance/plans"),
        api<ChecklistTemplate[]>("/checklists"),
        api<{ items: Asset[] }>("/assets?limit=200"),
      ]);
      setPlans(p);
      setTemplates(t);
      setAssets(a.items);
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  async function run<T>(
    action: () => Promise<T>,
    message: string | ((result: T) => string),
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await action();
      await load();
      setNotice(typeof message === "function" ? message(result) : message);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  const name = (id: string | null) =>
    users.find((u) => u.id === id)?.full_name || "—";
  const members = (roles: string[]) =>
    users.filter(
      (u) =>
        u.active &&
        roles.includes(u.role) &&
        u.direction_ids.includes(direction),
    );
  async function openPlan(id: number) {
    try {
      setDetail(await api<Plan>(`/maintenance/plans/${id}`));
    } catch (e) {
      setError(errorText(e));
    }
  }
  async function createPlan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const v = new FormData(form);
    const text = (key: string) => String(v.get(key) || "");
    const ok = await run(
      () =>
        api("/maintenance/plans", {
          title: text("title"),
          asset_id: Number(text("asset")),
          direction_id: direction,
          frequency,
          weekday: frequency === "weekly" ? Number(text("weekday")) : null,
          month_day: frequency === "monthly" ? Number(text("month_day")) : null,
          start_time: text("start_time"),
          starts_on: text("starts_on"),
          due_hours: Number(text("due_hours")),
          assignee_mode: mode,
          assignee_id: mode === "fixed" ? text("assignee") || null : null,
          reviewer_id: text("reviewer") || null,
          responsible_senior_id: text("senior"),
          template_id: text("template") ? Number(text("template")) : null,
          missed_policy: text("missed_policy"),
        }),
      "План создан",
    );
    if (ok) form.reset();
  }
  async function createTemplate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const v = new FormData(form);
    const ok = await run(
      () =>
        api("/checklists", {
          name: v.get("name"),
          direction_id: v.get("direction"),
          items: parseItems(String(v.get("items"))),
        }),
      "Шаблон чек-листа создан",
    );
    if (ok) form.reset();
  }
  return (
    <div className="stack">
      {notice && (
        <p className="success" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <section className="panel" aria-labelledby="plans-title">
        <div className="padded row spread">
          <h2 id="plans-title">Планы ТО</h2>
          {user.role === "admin" && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={() =>
                run(
                  () => api<{ created: number }>("/maintenance/generate", {}),
                  (result) => `Создано задач: ${result.created}`,
                )
              }
            >
              Сформировать сейчас
            </Button>
          )}
        </div>
        {plans && !plans.length && (
          <p className="empty muted">Планов пока нет.</p>
        )}
        {!!plans?.length && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>План</th>
                  <th>Расписание</th>
                  <th>Действия</th>
                </tr>
              </thead>
              <tbody>
                {plans.map((p) => (
                  <tr key={p.id}>
                    <td>
                      <button
                        className="task-link"
                        onClick={() => openPlan(p.id)}
                      >
                        {p.title}
                      </button>
                      <small>
                        {p.asset_name} · {MODES[p.assignee_mode]}
                      </small>
                    </td>
                    <td>
                      {p.schedule}
                      <br />
                      <small>
                        {p.paused
                          ? "Приостановлен"
                          : p.next_at
                            ? `Следующий период: ${date(p.next_at)}`
                            : ""}
                      </small>
                    </td>
                    <td>
                      {p.can_manage && (
                        <Button
                          variant="outline"
                          disabled={busy}
                          onClick={() =>
                            run(
                              () =>
                                api(`/maintenance/plans/${p.id}/pause`, {
                                  paused: !p.paused,
                                }),
                              p.paused
                                ? "План возобновлён"
                                : "План приостановлен",
                            )
                          }
                        >
                          {p.paused ? "Возобновить" : "Приостановить"}
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {detail && (
          <div className="padded stack">
            <div className="row spread">
              <h3>История периодов · {detail.title}</h3>
              <Button variant="ghost" onClick={() => setDetail(null)}>
                Скрыть
              </Button>
            </div>
            {!detail.runs?.length && (
              <p className="muted">Периодов ещё не было.</p>
            )}
            <ol className="history">
              {detail.runs?.map((r) => (
                <li key={r.id}>
                  <strong>
                    {r.period.split("-").reverse().join(".")} ·{" "}
                    {r.status === "created" ? "Задача создана" : "Пропущен"}
                  </strong>
                  {r.reason && <small>{r.reason}</small>}
                  {r.task_id && (
                    <button
                      className="task-link"
                      onClick={() => openTask(r.task_id!)}
                    >
                      Открыть задачу № {r.task_id}
                    </button>
                  )}
                </li>
              ))}
            </ol>
          </div>
        )}
      </section>
      {manageable.length > 0 && (
        <section className="panel padded stack" aria-labelledby="new-plan">
          <h2 id="new-plan">Новый план</h2>
          <form onSubmit={createPlan} className="stack">
            <div className="grid2">
              <label>
                Название
                <input name="title" required minLength={3} maxLength={250} />
              </label>
              <label>
                Направление
                <select
                  value={direction}
                  onChange={(e) => setDirection(e.target.value)}
                >
                  {manageable.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Объект
                <select
                  name="asset"
                  required
                  defaultValue=""
                  key={`asset-${direction}`}
                >
                  <option value="">Выберите объект</option>
                  {assets
                    .filter(
                      (a) =>
                        a.direction_id === direction || a.direction_id === null,
                    )
                    .map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.name}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                Периодичность
                <select
                  value={frequency}
                  onChange={(e) => setFrequency(e.target.value)}
                >
                  <option value="daily">Ежедневно</option>
                  <option value="weekly">Еженедельно</option>
                  <option value="monthly">Ежемесячно</option>
                </select>
              </label>
              {frequency === "weekly" && (
                <label>
                  День недели
                  <select name="weekday" defaultValue="0">
                    {WEEKDAYS.map((d, i) => (
                      <option key={d} value={i}>
                        {d}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {frequency === "monthly" && (
                <label>
                  Число месяца
                  <input
                    name="month_day"
                    type="number"
                    min={1}
                    max={31}
                    defaultValue={1}
                    required
                  />
                </label>
              )}
              <label>
                Начало периода
                <input
                  name="start_time"
                  type="time"
                  defaultValue="08:00"
                  required
                />
              </label>
              <label>
                Действует с
                <input name="starts_on" type="date" required />
              </label>
              <label>
                Срок, часов
                <input
                  name="due_hours"
                  type="number"
                  min={1}
                  max={744}
                  defaultValue={24}
                  required
                />
              </label>
              <label>
                Исполнитель
                <select value={mode} onChange={(e) => setMode(e.target.value)}>
                  {Object.entries(MODES).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </label>
              {mode === "fixed" && (
                <label>
                  Сотрудник
                  <select
                    name="assignee"
                    required
                    defaultValue=""
                    key={`assignee-${direction}`}
                  >
                    <option value="">Выберите</option>
                    {members(["senior", "engineer", "technician", "lab"]).map(
                      (u) => (
                        <option key={u.id} value={u.id}>
                          {u.full_name}
                        </option>
                      ),
                    )}
                  </select>
                </label>
              )}
              <label>
                Проверяющий
                <select
                  name="reviewer"
                  defaultValue=""
                  key={`reviewer-${direction}`}
                >
                  <option value="">Без контроля</option>
                  {members(["senior", "engineer"]).map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Ответственный старший
                <select
                  name="senior"
                  required
                  defaultValue=""
                  key={`senior-${direction}`}
                >
                  <option value="">Выберите</option>
                  {members(["senior"]).map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Чек-лист
                <select
                  name="template"
                  defaultValue=""
                  key={`template-${direction}`}
                >
                  <option value="">Без чек-листа</option>
                  {templates
                    .filter((t) => t.direction_id === direction)
                    .map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name} (v{t.version})
                      </option>
                    ))}
                </select>
              </label>
              <label>
                Пропущенные периоды
                <select name="missed_policy" defaultValue="latest">
                  <option value="latest">Только последний</option>
                  <option value="all">Все (до 31 за раз)</option>
                </select>
              </label>
            </div>
            <small>
              Время — Asia/Qyzylorda. Задача создаётся в начале периода, одна на
              план и период. 29–31-е число в коротком месяце — последний день
              месяца.
            </small>
            <Button disabled={busy}>Создать план</Button>
          </form>
        </section>
      )}
      <section className="panel padded stack" aria-labelledby="templates-title">
        <h2 id="templates-title">Шаблоны чек-листов</h2>
        {!templates.length && <p className="muted">Шаблонов пока нет.</p>}
        {templates.map((t) => (
          <details key={t.id}>
            <summary>
              {t.name} · версия {t.version} ·{" "}
              {directions.find((d) => d.id === t.direction_id)?.name}
            </summary>
            <ol className="checklist">
              {t.items.map((item, i) => (
                <li key={i}>
                  {item.text}
                  {!item.required && <small> · необязательно</small>}
                </li>
              ))}
            </ol>
            {t.can_manage && (
              <form
                className="stack"
                onSubmit={async (e) => {
                  e.preventDefault();
                  const form = e.currentTarget;
                  const items = parseItems(
                    String(new FormData(form).get("items")),
                  );
                  if (
                    await run(
                      () => api(`/checklists/${t.id}/versions`, { items }),
                      "Новая версия шаблона сохранена; выданные чек-листы не меняются",
                    )
                  )
                    form.reset();
                }}
              >
                <label>
                  Новая версия (пункт на строку, «?» в начале — необязательный)
                  <textarea
                    name="items"
                    required
                    defaultValue={t.items
                      .map((i) => (i.required ? i.text : `?${i.text}`))
                      .join("\n")}
                  />
                </label>
                <Button variant="outline" disabled={busy}>
                  Сохранить версию
                </Button>
              </form>
            )}
          </details>
        ))}
        {manageable.length > 0 && (
          <form onSubmit={createTemplate} className="section stack">
            <h3>Новый шаблон</h3>
            <div className="grid2">
              <label>
                Название шаблона
                <input name="name" required minLength={2} maxLength={250} />
              </label>
              <label>
                Направление шаблона
                <select name="direction" defaultValue={manageable[0]?.id}>
                  {manageable.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              Пункты (по одному на строку, «?» в начале — необязательный)
              <textarea name="items" required />
            </label>
            <Button disabled={busy}>Создать шаблон</Button>
          </form>
        )}
      </section>
    </div>
  );
}
