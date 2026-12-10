"use client";

import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";

export function PasswordChange() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    setError("");
    setSuccess("");
    if (data.get("new_password") !== data.get("repeat")) {
      setError("Новый пароль и повтор не совпадают");
      return;
    }
    setBusy(true);
    try {
      await api("/auth/password", {
        current_password: data.get("current_password"),
        new_password: data.get("new_password"),
      });
      form.reset();
      setSuccess("Пароль изменён. Остальные сессии завершены.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel padded stack" aria-labelledby="password-title">
      <h2 id="password-title">Смена пароля</h2>
      <form onSubmit={submit} className="stack">
        <fieldset
          disabled={busy}
          className="stack"
          style={{ border: 0, padding: 0, margin: 0 }}
        >
          <label>
            Текущий пароль
            <input
              name="current_password"
              type="password"
              required
              maxLength={256}
              autoComplete="current-password"
            />
          </label>
          <div className="grid2">
            <label>
              Новый пароль
              <input
                name="new_password"
                type="password"
                required
                minLength={12}
                maxLength={256}
                autoComplete="new-password"
              />
            </label>
            <label>
              Повтор нового пароля
              <input
                name="repeat"
                type="password"
                required
                minLength={12}
                maxLength={256}
                autoComplete="new-password"
              />
            </label>
          </div>
          <small>Не менее 12 символов. Пробелы сохраняются.</small>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          {success && (
            <p className="success" role="status">
              {success}
            </p>
          )}
          <Button disabled={busy}>
            {busy ? "Сохраняем…" : "Изменить пароль"}
          </Button>
        </fieldset>
      </form>
    </section>
  );
}
