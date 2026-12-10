"use client";

import { useCallback, useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, date, type Command } from "@/lib/api";

const kinds: Record<Command["kind"], string> = {
  znuny_close: "Закрытие обращения Znuny",
  telegram_message: "Сообщение Telegram",
};
const statuses: Record<Command["status"], string> = {
  pending: "Ожидает отправки",
  sending: "Отправляется",
  unknown: "Результат неизвестен",
  succeeded: "Выполнена",
  failed: "Ошибка",
  cancelled: "Отменена",
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

export function IntegrationJournal() {
  const [attention, setAttention] = useState(true);
  const [list, setList] = useState<{ items: Command[]; total: number } | null>(
    null,
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      setList(
        await api<{ items: Command[]; total: number }>(
          `/integration-commands?attention=${attention}`,
        ),
      );
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, [attention]);
  useEffect(() => {
    void load();
  }, [load]);
  async function act(command: Command, action: "retry" | "cancel") {
    setBusy(true);
    setError("");
    try {
      await api(`/integration-commands/${command.id}/${action}`, {});
      await load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel" aria-labelledby="journal-title">
      <div className="padded stack">
        <div className="row spread">
          <div>
            <h2 id="journal-title">Внешние команды</h2>
            <p className="muted">
              Закрытие обращений Znuny и сообщения отправляются в фоне после
              сохранения. Временные сбои повторяются автоматически.
            </p>
          </div>
          <Button variant="outline" onClick={() => void load()}>
            <RefreshCw />
            Обновить
          </Button>
        </div>
        <label>
          <input
            type="checkbox"
            checked={attention}
            onChange={(e) => setAttention(e.target.checked)}
          />
          Только требующие решения (ошибка или неизвестный результат)
        </label>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </div>
      {list?.items.length ? (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Команда</th>
                <th>Состояние</th>
                <th>Действия</th>
              </tr>
            </thead>
            <tbody>
              {list.items.map((c) => (
                <tr key={c.id}>
                  <td>
                    {kinds[c.kind]}
                    <br />
                    <small>
                      № {c.id}
                      {c.task_id && ` · задача № ${c.task_id}`} ·{" "}
                      {date(c.updated_at)}
                    </small>
                  </td>
                  <td>
                    {statuses[c.status]}
                    <br />
                    <small>
                      Попыток: {c.attempts}
                      {c.last_error && ` · ${c.last_error}`}
                    </small>
                  </td>
                  <td>
                    <div className="row">
                      {["failed", "unknown"].includes(c.status) && (
                        <Button disabled={busy} onClick={() => act(c, "retry")}>
                          Повторить
                        </Button>
                      )}
                      {["pending", "failed", "unknown"].includes(c.status) && (
                        <Button
                          variant="outline"
                          disabled={busy}
                          onClick={() => act(c, "cancel")}
                        >
                          Отменить
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty">
          <h3>
            {list
              ? attention
                ? "Команд, требующих решения, нет"
                : "Внешних команд пока нет"
              : "Загружаем…"}
          </h3>
        </div>
      )}
    </section>
  );
}
