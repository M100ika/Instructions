"use client";

import { useEffect, useState } from "react";
import { api, date } from "@/lib/api";

type Status = {
  ready: boolean;
  issue: string;
  bot_username: string | null;
  seen_at: string | null;
  error: string;
  linked: number;
};

export function TelegramStatus() {
  const [status, setStatus] = useState<Status | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Status>("/telegram/status")
      .then(setStatus)
      .catch((e) =>
        setError(e instanceof Error ? e.message : "Сервер недоступен"),
      );
  }, []);
  // The poller writes a heartbeat after every long-poll cycle (at most ~40 s apart).
  const stale =
    !!status?.seen_at &&
    Date.now() - new Date(status.seen_at).getTime() > 2 * 60 * 1000;
  return (
    <section className="panel padded stack" aria-labelledby="bot-title">
      <h2 id="bot-title">Бот Telegram</h2>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {status &&
        (!status.ready ? (
          <p className="notice">{status.issue}</p>
        ) : (
          <>
            <p className={status.error || stale ? "warning" : "success"}>
              {status.error
                ? `Ошибка опроса: ${status.error}`
                : !status.seen_at
                  ? "Сервис опроса ещё не запускался"
                  : stale
                    ? `Сервис опроса не отвечает с ${date(status.seen_at)}`
                    : `Сервис опроса работает · ${date(status.seen_at)}`}
            </p>
            <small>
              {status.bot_username ? `@${status.bot_username} · ` : ""}
              Подключили Telegram: {status.linked}
            </small>
          </>
        ))}
    </section>
  );
}
