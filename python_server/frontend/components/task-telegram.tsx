"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, date, messageStatuses, type Task } from "@/lib/api";

export function TaskTelegram({
  task,
  name,
  onDone,
}: {
  task: Task;
  name: (id: string | null) => string;
  onDone: () => Promise<void>;
}) {
  const [recipient, setRecipient] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const latestDone = useRef(onDone);
  useEffect(() => {
    latestDone.current = onDone;
  }, [onDone]);
  const inFlight = !!task.telegram?.messages.some((m) =>
    ["pending", "sending"].includes(m.status),
  );
  useEffect(() => {
    // Follow a message being sent for up to two minutes.
    if (!inFlight) return;
    let polls = 0;
    const timer = setInterval(() => {
      polls += 1;
      if (polls > 24) clearInterval(timer);
      else if (document.visibilityState === "visible")
        void latestDone.current().catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
  }, [inFlight]);
  const telegram = task.telegram;
  if (!telegram) return null;
  const manager = telegram.recipients !== null;
  if (!manager && telegram.messages.length === 0) return null;
  async function act(path: string, body: unknown = {}) {
    setBusy(true);
    setError("");
    try {
      await api(path, body);
      setRecipient("");
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="section stack" aria-label="Уведомления Telegram">
      <h3>Telegram</h3>
      {telegram.messages.length > 0 && (
        <ul className="history">
          {telegram.messages.map((m) => (
            <li key={m.id}>
              <strong>
                {name(m.recipient_id)} · {messageStatuses[m.status]}
              </strong>
              <small>
                {date(m.updated_at)} · попыток: {m.attempts}
              </small>
              {m.last_error && <p>{m.last_error}</p>}
              {manager && m.status === "unknown" && (
                <p className="warning">
                  Сообщение могло дойти. Повторная отправка может создать
                  дубликат.
                </p>
              )}
              {manager && ["unknown", "failed"].includes(m.status) && (
                <div className="row">
                  <Button
                    disabled={busy}
                    onClick={() => act(`/integration-commands/${m.id}/retry`)}
                  >
                    Отправить повторно
                  </Button>
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() => act(`/integration-commands/${m.id}/cancel`)}
                  >
                    Не отправлять
                  </Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      {manager &&
        (telegram.issue ? (
          <small>Telegram недоступен: {telegram.issue}</small>
        ) : (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void act(`/tasks/${task.id}/notify`, { recipient_id: recipient });
            }}
          >
            <label>
              Получатель
              <select
                value={recipient}
                onChange={(e) => setRecipient(e.target.value)}
                required
              >
                <option value="">Выберите участника задачи</option>
                {telegram.recipients!.map((r) => (
                  <option key={r.id} value={r.id} disabled={!r.linked}>
                    {name(r.id)}
                    {r.linked ? "" : " — Telegram не подключён"}
                  </option>
                ))}
              </select>
            </label>
            <Button disabled={busy || !recipient}>
              {busy ? "Отправляем…" : "Отправить в Telegram"}
            </Button>
            <small>
              Текст формирует сервер: номер, тема, помещение и ссылка на задачу.
            </small>
          </form>
        ))}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
