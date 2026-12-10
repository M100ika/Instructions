"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, date } from "@/lib/api";

type Me = {
  ready: boolean;
  issue: string;
  bot_username: string | null;
  linked: boolean;
  linked_at: string | null;
};
type Code = { code: string; expires_at: string; deep_link: string | null };
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

export function TelegramLink() {
  const [me, setMe] = useState<Me | null>(null);
  const [code, setCode] = useState<Code | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try {
      const value = await api<Me>("/telegram");
      setMe(value);
      if (value.linked) setCode(null);
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  useEffect(() => {
    // Waiting for the bot to confirm the code: follow the link state until it expires.
    if (!code) return;
    const timer = setInterval(() => {
      if (new Date(code.expires_at) < new Date()) {
        setCode(null);
        clearInterval(timer);
      } else if (document.visibilityState === "visible") void load();
    }, 3000);
    return () => clearInterval(timer);
  }, [code, load]);
  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel padded stack" aria-labelledby="telegram-title">
      <div>
        <h2 id="telegram-title">Уведомления в Telegram</h2>
        <p className="muted">
          Старший может отправить вам ссылку на задачу из её карточки. Сообщение
          содержит номер, тему, помещение и ссылку на кабинет; отчёты и файлы
          остаются в кабинете. Telegram — внешний сервис.
        </p>
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {!me ? (
        <p className="muted">Проверяем подключение…</p>
      ) : me.linked ? (
        <>
          <p className="success" role="status">
            Telegram подключён{me.linked_at && ` ${date(me.linked_at)}`}.
          </p>
          <Button
            variant="outline"
            disabled={busy}
            onClick={() =>
              run(async () => {
                await api("/telegram/unlink", {});
                await load();
              })
            }
          >
            Отключить Telegram
          </Button>
        </>
      ) : !me.ready ? (
        <p className="notice">{me.issue}</p>
      ) : code ? (
        <div className="notice stack" role="status">
          <p>
            Отправьте боту
            {me.bot_username ? ` @${me.bot_username}` : ""} сообщение:
          </p>
          <strong className="telegram-code">/start {code.code}</strong>
          {code.deep_link && (
            <a href={code.deep_link} target="_blank" rel="noopener noreferrer">
              Открыть бота в Telegram
            </a>
          )}
          <small>
            Код одноразовый и действует до {date(code.expires_at)}. Страница
            обновится после подтверждения.
          </small>
        </div>
      ) : (
        <Button
          disabled={busy}
          onClick={() =>
            run(async () => setCode(await api<Code>("/telegram/code", {})))
          }
        >
          Получить код подключения
        </Button>
      )}
    </section>
  );
}
