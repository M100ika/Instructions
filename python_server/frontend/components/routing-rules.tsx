"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { api, type Direction, type RoutingRule, type User } from "@/lib/api";

type Rules = { items: RoutingRule[]; queues: string[]; services: string[] };
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

export function RoutingRules({
  users,
  directions,
}: {
  users: User[];
  directions: Direction[];
}) {
  const [rules, setRules] = useState<Rules | null>(null);
  const [direction, setDirection] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<{
    id: number;
    direction: string;
    senior: string;
  } | null>(null);
  const load = useCallback(async () => {
    try {
      setRules(await api<Rules>("/routing-rules"));
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const name = (id: string) =>
    users.find((u) => u.id === id)?.full_name || "Сотрудник";
  const group = (id: string) =>
    directions.find((d) => d.id === id)?.name || "Направление";
  async function save(path: string, body: unknown, form?: HTMLFormElement) {
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const result = await api<{ rule: RoutingRule; routed: number }>(
        path,
        body,
      );
      form?.reset();
      if (form) setDirection("");
      setSuccess(
        result.rule.active
          ? `Правило сохранено. Распределено обращений: ${result.routed}`
          : "Правило отключено. Созданные задачи не изменены",
      );
      await load();
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void save(
      "/routing-rules",
      {
        queue: data.get("queue"),
        service: data.get("service"),
        direction_id: direction,
        responsible_senior_id: data.get("senior"),
      },
      event.currentTarget,
    );
  }
  function toggle(rule: RoutingRule) {
    void save(`/routing-rules/${rule.id}`, {
      queue: rule.queue,
      service: rule.service,
      direction_id: rule.direction_id,
      responsible_senior_id: rule.responsible_senior_id,
      active: !rule.active,
      version: rule.version,
    });
  }
  const seniors = users.filter(
    (u) =>
      u.active && u.role === "senior" && u.direction_ids.includes(direction),
  );
  return (
    <section className="panel" aria-labelledby="routing-title">
      <div className="padded stack">
        <div>
          <h2 id="routing-title">Маршрутизация Znuny</h2>
          <p className="muted">
            Открытое обращение без задачи получает задачу, если ему подходит
            одно правило. Правило с очередью и услугой важнее правила с одним
            полем. Спорные и закрытые обращения остаются во «Входящих Znuny».
          </p>
        </div>
        {success && (
          <p className="success" role="status">
            {success}
          </p>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <form onSubmit={create} className="stack">
          <fieldset
            disabled={busy}
            className="stack"
            style={{ border: 0, padding: 0, margin: 0 }}
          >
            <div className="grid2">
              <label>
                Очередь Znuny
                <input
                  name="queue"
                  list="routing-queues"
                  maxLength={250}
                  placeholder="Любая очередь"
                  autoComplete="off"
                />
              </label>
              <label>
                Услуга Znuny
                <input
                  name="service"
                  list="routing-services"
                  maxLength={250}
                  placeholder="Любая услуга"
                  autoComplete="off"
                />
              </label>
              <label>
                Направление
                <select
                  value={direction}
                  onChange={(e) => setDirection(e.target.value)}
                  required
                >
                  <option value="">Выберите направление</option>
                  {directions.map((d) => (
                    <option key={d.id} value={d.id}>
                      {d.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Ответственный старший
                <select name="senior" key={direction} defaultValue="" required>
                  <option value="">Выберите старшего</option>
                  {seniors.map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.full_name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <datalist id="routing-queues">
              {rules?.queues.map((v) => (
                <option key={v} value={v} />
              ))}
            </datalist>
            <datalist id="routing-services">
              {rules?.services.map((v) => (
                <option key={v} value={v} />
              ))}
            </datalist>
            <small>
              Укажите очередь, услугу или оба поля. Названия сравниваются точно;
              подсказки взяты из импортированных обращений. Подходящие открытые
              обращения распределяются сразу после сохранения.
            </small>
            <Button disabled={busy}>
              {busy ? "Сохраняем…" : "Добавить правило"}
            </Button>
          </fieldset>
        </form>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Очередь / услуга</th>
              <th>Получатель</th>
              <th>Состояние</th>
            </tr>
          </thead>
          <tbody>
            {rules?.items.map((rule) => (
              <tr key={rule.id}>
                <td>
                  {rule.queue || "Любая очередь"}
                  <br />
                  <small>{rule.service || "Любая услуга"}</small>
                </td>
                <td>
                  {editing?.id === rule.id ? (
                    <div className="stack">
                      <select
                        aria-label="Новое направление"
                        value={editing.direction}
                        onChange={(e) =>
                          setEditing({
                            ...editing,
                            direction: e.target.value,
                            senior: "",
                          })
                        }
                      >
                        {directions.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.name}
                          </option>
                        ))}
                      </select>
                      <select
                        aria-label="Новый ответственный старший"
                        value={editing.senior}
                        onChange={(e) =>
                          setEditing({ ...editing, senior: e.target.value })
                        }
                      >
                        <option value="">Выберите старшего</option>
                        {users
                          .filter(
                            (u) =>
                              u.active &&
                              u.role === "senior" &&
                              u.direction_ids.includes(editing.direction),
                          )
                          .map((u) => (
                            <option key={u.id} value={u.id}>
                              {u.full_name}
                            </option>
                          ))}
                      </select>
                      <div className="row">
                        <Button
                          disabled={busy || !editing.senior}
                          onClick={() =>
                            void save(`/routing-rules/${rule.id}`, {
                              queue: rule.queue,
                              service: rule.service,
                              direction_id: editing.direction,
                              responsible_senior_id: editing.senior,
                              active: rule.active,
                              version: rule.version,
                            }).then((ok) => ok && setEditing(null))
                          }
                        >
                          Сохранить
                        </Button>
                        <Button
                          variant="outline"
                          disabled={busy}
                          onClick={() => setEditing(null)}
                        >
                          Отмена
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <>
                      {group(rule.direction_id)}
                      <br />
                      <small>{name(rule.responsible_senior_id)}</small>
                    </>
                  )}
                </td>
                <td>
                  {editing?.id !== rule.id && (
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() =>
                        setEditing({
                          id: rule.id,
                          direction: rule.direction_id,
                          senior: rule.responsible_senior_id,
                        })
                      }
                    >
                      Изменить получателя
                    </Button>
                  )}
                  <Button
                    variant={rule.active ? "outline" : "default"}
                    disabled={busy}
                    onClick={() => toggle(rule)}
                    aria-label={`${rule.active ? "Отключить" : "Включить"} правило ${rule.queue || "любая очередь"} / ${rule.service || "любая услуга"}`}
                  >
                    {rule.active ? "Отключить" : "Включить"}
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {rules && !rules.items.length && (
          <div className="empty">
            <h3>Правил пока нет</h3>
            <p className="muted">
              Все обращения распределяются старшими вручную.
            </p>
          </div>
        )}
      </div>
    </section>
  );
}
