"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  date,
  statuses,
  type Direction,
  type ExternalTicket,
  type Task,
  type User,
} from "@/lib/api";

type Run = {
  id: number;
  status: string;
  processed: number;
  total: number | null;
  error: string;
  attempts: number;
  updated_at: string;
  next_attempt_at: string;
};
type Integration = {
  enabled: boolean;
  ready: boolean;
  issue: string;
  instance: string;
  cursor: string | null;
  auto_sync: boolean;
  run: Run | null;
  unavailable: number;
};
const labels: Record<string, string> = {
  queued: "В очереди",
  running: "Импорт выполняется",
  retry: "Ожидает повторной попытки",
  succeeded: "Импорт завершён",
  failed: "Импорт остановлен с ошибкой",
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

export function ExternalSource({ ticket }: { ticket: ExternalTicket }) {
  return (
    <section className="section stack">
      <h3>Обращение Znuny № {ticket.number || ticket.external_id}</h3>
      {ticket.reopened_at && (
        <p className="warning" role="status">
          Обращение переоткрыто в Znuny {date(ticket.reopened_at)} после
          завершения работ и ожидает решения старшего во «Входящих Znuny».
        </p>
      )}
      {ticket.unavailable_since && (
        <p className="warning" role="status">
          Znuny не отдаёт это обращение с {date(ticket.unavailable_since)} (
          {ticket.unavailable_reason}). Показаны последние полученные данные;
          обращение проверяется при каждой синхронизации.
        </p>
      )}
      <dl className="details">
        <div>
          <dt>Статус в Znuny</dt>
          <dd>{ticket.state || "Не указан"}</dd>
        </div>
        <div>
          <dt>Услуга</dt>
          <dd>{ticket.service || "Не указана"}</dd>
        </div>
        <div>
          <dt>Очередь</dt>
          <dd>{ticket.queue || "Не указана"}</dd>
        </div>
        <div>
          <dt>Заявитель</dt>
          <dd>{ticket.customer || "Не указан"}</dd>
        </div>
        <div>
          <dt>Помещение / оборудование</dt>
          <dd>
            {[ticket.location, ticket.asset].filter(Boolean).join(" / ") ||
              "Не указано"}
          </dd>
        </div>
        <div>
          <dt>Последнее чтение</dt>
          <dd>{date(ticket.synced_at)}</dd>
        </div>
      </dl>
      <p className="prose">
        {ticket.description || "В Znuny нет доступного описания"}
      </p>
      {ticket.description_truncated && (
        <p className="warning">Описание сокращено из-за размера.</p>
      )}
      {ticket.agent_url && (
        <a href={ticket.agent_url} target="_blank" rel="noopener noreferrer">
          Открыть в Znuny
        </a>
      )}
      <small>
        Статус Znuny и статус рабочей задачи учитываются отдельно. Завершение
        задачи не закрывает обращение автоматически.
      </small>
    </section>
  );
}

export function ExternalInbox({
  user,
  users,
  directions,
  openTask,
  onAuthError,
}: {
  user: User;
  users: User[];
  directions: Direction[];
  openTask: (id: number) => Promise<void>;
  onAuthError: (error: unknown) => void;
}) {
  const [status, setStatus] = useState<Integration | null>(null);
  const [list, setList] = useState<{
    items: ExternalTicket[];
    total: number;
  } | null>(null);
  const [query, setQuery] = useState("");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [unassigned, setUnassigned] = useState(true);
  const [selected, setSelected] = useState<ExternalTicket | null>(null);
  const [direction, setDirection] = useState("");
  const [senior, setSenior] = useState("");
  const [error, setError] = useState("");
  const [formError, setFormError] = useState("");
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) onAuthError(e);
      else setError(errorText(e));
    },
    [onAuthError],
  );
  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(query);
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  useEffect(() => {
    let alive = true;
    let request = 0;
    setList(null);
    async function refresh() {
      const id = ++request;
      try {
        const [integration, items] = await Promise.all([
          api<Integration>("/integrations/znuny"),
          api<{ items: ExternalTicket[]; total: number }>(
            `/external-tickets?${new URLSearchParams({ q, page: String(page), unassigned: String(unassigned) })}`,
          ),
        ]);
        if (alive && id === request) {
          setStatus(integration);
          setList(items);
          setError("");
        }
      } catch (e) {
        if (alive && id === request) {
          setList(null);
          fail(e);
        }
      }
    }
    void refresh();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 15000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [q, page, unassigned, revision, fail]);
  async function sync() {
    setBusy(true);
    try {
      const run = await api<Run>("/integrations/znuny/sync", {});
      setStatus((previous) => (previous ? { ...previous, run } : previous));
      setRevision((r) => r + 1);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  }
  async function open(id: number) {
    try {
      const ticket = await api<ExternalTicket>(`/external-tickets/${id}`);
      const route = ticket.route;
      // Prefill from the matching rule; the senior still reviews it before saving.
      const suggested = route?.direction_id || "";
      setSelected(ticket);
      setFormError("");
      setDirection(suggested);
      setSenior(
        users.some(
          (u) =>
            u.id === route?.responsible_senior_id &&
            u.active &&
            u.role === "senior" &&
            u.direction_ids.includes(suggested),
        )
          ? route!.responsible_senior_id!
          : "",
      );
    } catch (e) {
      fail(e);
    }
  }
  async function dispatch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true);
    setFormError("");
    const data = new FormData(event.currentTarget);
    try {
      const task = await api<Task>(
        `/external-tickets/${selected.id}/dispatch`,
        {
          direction_id: direction,
          responsible_senior_id: senior,
          reason: data.get("reason"),
        },
      );
      setSelected(null);
      setRevision((r) => r + 1);
      await openTask(task.id);
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) onAuthError(e);
      else setFormError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  const activeRun =
    status?.run && ["queued", "running", "retry"].includes(status.run.status);
  return (
    <div className="stack">
      <section className="panel padded stack" aria-label="Состояние импорта">
        <div className="row spread">
          <div>
            <h2>Синхронизация Znuny</h2>
            <p className="muted">
              {status
                ? status.issue ||
                  (status.auto_sync
                    ? "Автоматический импорт включён"
                    : "Импорт запускается администратором")
                : "Проверяем настройки…"}
            </p>
          </div>
          <div className="row">
            <Button variant="outline" onClick={() => setRevision((r) => r + 1)}>
              <RefreshCw />
              Обновить
            </Button>
            {user.role === "admin" && (
              <Button
                disabled={busy || !status?.ready || !!activeRun}
                onClick={sync}
              >
                Запустить импорт
              </Button>
            )}
          </div>
        </div>
        {status?.run && (
          <div
            className={status.run.error ? "warning" : "notice"}
            role="status"
          >
            <strong>{labels[status.run.status]}</strong>
            <p>
              Обработано: {status.run.processed}
              {status.run.total === null
                ? " · собираем список обращений"
                : ` из ${status.run.total}`}
            </p>
            {status.run.error && <p>{status.run.error}</p>}
            {status.run.status === "retry" && (
              <small>
                Следующая попытка: {date(status.run.next_attempt_at)}
              </small>
            )}
          </div>
        )}
        {!!status?.unavailable && (
          <p className="warning" role="status">
            Znuny отказывает в доступе к обращениям: {status.unavailable}. Они
            не блокируют импорт, сохраняются локально и перепроверяются в каждом
            цикле. Проверьте права учётной записи GenericInterface.
          </p>
        )}
        <small>
          {status?.cursor
            ? `Изменения обработаны по ${date(status.cursor)} (UTC+5)`
            : "Успешных синхронизаций пока нет"}
          . Данные ниже читаются из локальной БД.
        </small>
      </section>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <section className="panel">
        <div className="inbox-filters padded">
          <label style={{ flex: 1 }}>
            Поиск обращений
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Номер или тема"
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={unassigned}
              onChange={(e) => {
                setUnassigned(e.target.checked);
                setPage(1);
              }}
            />
            Требуют распределения
          </label>
        </div>
        <div className="list-meta">
          {list
            ? `Найдено: ${list.total}`
            : error
              ? "Данные недоступны"
              : "Загружаем…"}
        </div>
        {list?.items.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Обращение</th>
                  <th>Статус Znuny</th>
                  <th className="desktop-only">Услуга / очередь</th>
                  <th className="desktop-only">Рабочая задача</th>
                </tr>
              </thead>
              <tbody>
                {list.items.map((ticket) => (
                  <tr key={ticket.id}>
                    <td>
                      <small>
                        № {ticket.number || ticket.external_id}
                        {ticket.unavailable_since && " · нет доступа в Znuny"}
                      </small>
                      <button
                        className="task-link"
                        onClick={() => open(ticket.id)}
                      >
                        {ticket.title || "Без темы"}
                      </button>
                    </td>
                    <td>{ticket.state || "Не указан"}</td>
                    <td className="desktop-only">
                      {ticket.service || "Без услуги"}
                      <br />
                      <small>{ticket.queue}</small>
                    </td>
                    <td className="desktop-only">
                      {ticket.reopened_at ? (
                        <>
                          <span className="badge">Переоткрыто в Znuny</span>
                          <br />
                          <small>после завершения работ</small>
                        </>
                      ) : ticket.task_id ? (
                        <Button
                          variant="ghost"
                          onClick={() => openTask(ticket.task_id!)}
                        >
                          № {ticket.task_id}
                        </Button>
                      ) : (
                        <>
                          <span className="badge">Требует распределения</span>
                          {ticket.route?.reason && (
                            <>
                              <br />
                              <small>{ticket.route.reason}</small>
                            </>
                          )}
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="empty">
            <h3>
              {list ? "Обращений по выбранным условиям нет" : "Ожидаем данные"}
            </h3>
            <p className="muted">
              {status?.ready
                ? "Запустите импорт или измените фильтры."
                : "Настройку подключения выполняет администратор на сервере."}
            </p>
          </div>
        )}
        <div className="pagination">
          <small>Страница {page}</small>
          <div className="row">
            <Button
              variant="outline"
              disabled={page === 1}
              onClick={() => setPage((p) => p - 1)}
            >
              Назад
            </Button>
            <Button
              variant="outline"
              disabled={!list || page * 25 >= list.total}
              onClick={() => setPage((p) => p + 1)}
            >
              Далее
            </Button>
          </div>
        </div>
      </section>
      <Dialog.Root
        open={!!selected}
        onOpenChange={(open) => {
          if (!open) setSelected(null);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="overlay" />
          <Dialog.Content className="dialog stack">
            <Dialog.Title className="dialog-title">
              {selected?.title || "Обращение Znuny"}
            </Dialog.Title>
            <Dialog.Description className="muted">
              Исходное обращение и распределение работ
            </Dialog.Description>
            <Dialog.Close asChild>
              <Button
                className="dialog-close"
                variant="ghost"
                aria-label="Закрыть обращение"
              >
                <X />
              </Button>
            </Dialog.Close>
            {selected && (
              <>
                <ExternalSource ticket={selected} />
                {!!selected.tasks?.length && (
                  <div className="row">
                    {selected.tasks.map((t) => (
                      <Button
                        key={t.id}
                        variant={selected.can_dispatch ? "outline" : "default"}
                        onClick={async () => {
                          setSelected(null);
                          await openTask(t.id);
                        }}
                      >
                        {t.primary ? "Рабочая задача" : "Дополнительная задача"}{" "}
                        № {t.id} · {statuses[t.status]}
                      </Button>
                    ))}
                  </div>
                )}
                {selected.can_dispatch && (
                  <section className="section stack">
                    <h3>
                      {selected.reopened_at
                        ? "Дополнительная задача"
                        : "Распределить обращение"}
                    </h3>
                    {selected.reopened_at && (
                      <p className="warning">
                        Обращение переоткрыто в Znuny{" "}
                        {date(selected.reopened_at)} после завершения всех
                        работ. Новая задача не меняет прежние задачи и отчёты.
                        Причину переоткрытия смотрите в Znuny: кабинет получает
                        только исходное описание.
                      </p>
                    )}
                    {selected.route && (
                      <p className="warning">
                        Автоматическая маршрутизация не выполнена.{" "}
                        {selected.route.reason}.
                        {selected.route.direction_id &&
                          " Поля заполнены по правилу — проверьте их перед сохранением."}
                      </p>
                    )}
                    <form onSubmit={dispatch} className="stack">
                      <label>
                        Целевое направление
                        <select
                          value={direction}
                          onChange={(e) => {
                            setDirection(e.target.value);
                            setSenior("");
                          }}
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
                        <select
                          value={senior}
                          onChange={(e) => setSenior(e.target.value)}
                          required
                        >
                          <option value="">Выберите старшего</option>
                          {users
                            .filter(
                              (u) =>
                                u.active &&
                                u.role === "senior" &&
                                u.direction_ids.includes(direction),
                            )
                            .map((u) => (
                              <option key={u.id} value={u.id}>
                                {u.full_name}
                              </option>
                            ))}
                        </select>
                      </label>
                      <label>
                        Обоснование направления
                        <textarea
                          name="reason"
                          required
                          minLength={3}
                          maxLength={2000}
                        />
                      </label>
                      {formError && (
                        <p className="error" role="alert">
                          {formError}
                        </p>
                      )}
                      <Button disabled={busy}>
                        {busy
                          ? "Сохраняем…"
                          : selected.reopened_at
                            ? "Создать дополнительную задачу"
                            : "Создать рабочую задачу"}
                      </Button>
                      <small>
                        Задача сохранится в кабинете. Назначения в Znuny этим
                        действием не меняются.
                      </small>
                    </form>
                  </section>
                )}
              </>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
