"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import {
  api,
  date,
  documentCategories,
  upload,
  type Direction,
  type DocumentItem,
} from "@/lib/api";

const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";
const size = (bytes: number) =>
  bytes > 1024 * 1024
    ? `${(bytes / 1024 / 1024).toFixed(1)} МБ`
    : `${Math.max(1, Math.round(bytes / 1024))} КБ`;
const ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp,.txt,.docx,.xlsx";

export function DocumentsPanel({
  assetId,
  scopes,
  canUpload,
}: {
  // Documents of one asset, or the whole knowledge base when undefined.
  assetId?: number;
  // Directions where the user may add documents; "" means "for everyone" (administrator).
  scopes: (Direction | { id: ""; name: string })[];
  canUpload: boolean;
}) {
  const [items, setItems] = useState<DocumentItem[] | null>(null);
  const [q, setQ] = useState("");
  const [category, setCategory] = useState("");
  const [archived, setArchived] = useState(false);
  const [open, setOpen] = useState<DocumentItem | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    const params = new URLSearchParams({ q, archived: String(archived) });
    if (category) params.set("category", category);
    if (assetId) params.set("asset_id", String(assetId));
    try {
      setItems(
        (await api<{ items: DocumentItem[] }>(`/documents?${params}`)).items,
      );
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, [q, category, archived, assetId]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => clearTimeout(timer);
  }, [load]);
  async function run(action: () => Promise<unknown>, message: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      await load();
      setNotice(message);
      return true;
    } catch (e) {
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const file = values.get("file") as File;
    const params: Record<string, string> = {
      title: String(values.get("title")),
      category: String(values.get("category")),
      note: String(values.get("note") || ""),
    };
    if (assetId) params.asset_id = String(assetId);
    else if (values.get("scope"))
      params.direction_id = String(values.get("scope"));
    if (
      await run(() => upload("/documents", params, file), "Документ добавлен")
    )
      form.reset();
  }
  async function openDocument(id: number) {
    try {
      setOpen(await api<DocumentItem>(`/documents/${id}`));
    } catch (e) {
      setError(errorText(e));
    }
  }
  async function newVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!open) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const ok = await run(
      () =>
        upload(
          `/documents/${open.id}/versions`,
          { note: String(values.get("note") || "") },
          values.get("file") as File,
        ),
      "Новая версия загружена",
    );
    if (ok) {
      form.reset();
      await openDocument(open.id);
    }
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
      <div className="inbox-filters">
        <label style={{ flex: 1 }}>
          Поиск документа
          <input value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label>
          Категория
          <select
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">Все</option>
            {Object.entries(documentCategories).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={archived}
            onChange={(e) => setArchived(e.target.checked)}
          />
          Архив
        </label>
      </div>
      {items && !items.length && <p className="muted">Документов нет.</p>}
      {!!items?.length && (
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Документ</th>
                <th>Последняя версия</th>
              </tr>
            </thead>
            <tbody>
              {items.map((d) => (
                <tr key={d.id}>
                  <td>
                    <small>{documentCategories[d.category]}</small>
                    <button
                      className="task-link"
                      onClick={() => openDocument(d.id)}
                    >
                      {d.title}
                    </button>
                  </td>
                  <td>
                    {d.latest ? (
                      <>
                        <a
                          href={`/api/documents/${d.id}/versions/${d.latest.id}/file`}
                          download
                        >
                          {d.latest.filename}
                        </a>
                        <br />
                        <small>
                          v{d.latest.number} · {size(d.latest.size)} ·{" "}
                          {date(d.latest.uploaded_at)}
                        </small>
                      </>
                    ) : (
                      "—"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && (
        <section
          className="section stack"
          aria-label={`Документ ${open.title}`}
        >
          <div className="row spread">
            <h3>{open.title}</h3>
            <Button variant="ghost" onClick={() => setOpen(null)}>
              Скрыть
            </Button>
          </div>
          <ol className="history">
            {open.versions?.map((v) => (
              <li key={v.id}>
                <a
                  href={`/api/documents/${open.id}/versions/${v.id}/file`}
                  download
                >
                  Версия {v.number}: {v.filename}
                </a>
                <small>
                  {size(v.size)} · {date(v.uploaded_at)}
                </small>
                {v.note && <p>{v.note}</p>}
              </li>
            ))}
          </ol>
          {open.can_manage && !open.archived && (
            <form onSubmit={newVersion} className="stack">
              <label>
                Новая версия
                <input name="file" type="file" accept={ACCEPT} required />
              </label>
              <label>
                Что изменилось
                <input name="note" maxLength={500} />
              </label>
              <Button disabled={busy}>Загрузить версию</Button>
            </form>
          )}
          {open.can_manage && (
            <Button
              variant="outline"
              disabled={busy}
              onClick={async () => {
                if (
                  await run(
                    () =>
                      api(`/documents/${open.id}/archive`, {
                        archived: !open.archived,
                      }),
                    open.archived
                      ? "Документ восстановлен"
                      : "Документ в архиве",
                  )
                )
                  setOpen(null);
              }}
            >
              {open.archived ? "Вернуть из архива" : "Перенести в архив"}
            </Button>
          )}
        </section>
      )}
      {canUpload && (
        <form onSubmit={create} className="section stack">
          <h3>Новый документ</h3>
          <div className="grid2">
            <label>
              Название
              <input name="title" required minLength={2} maxLength={250} />
            </label>
            <label>
              Категория
              <select name="category" defaultValue="instruction">
                {Object.entries(documentCategories).map(([v, l]) => (
                  <option key={v} value={v}>
                    {l}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {!assetId && (
            <label>
              Кому доступен
              <select name="scope" defaultValue={scopes[0]?.id ?? ""}>
                {scopes.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Файл
            <input name="file" type="file" accept={ACCEPT} required />
          </label>
          <label>
            Комментарий
            <input name="note" maxLength={500} />
          </label>
          <small>
            PDF, изображения, TXT, DOCX, XLSX до 25 МБ. Файлы скачиваются только
            после входа в кабинет.
          </small>
          <Button disabled={busy}>
            {busy ? "Загружаем…" : "Добавить документ"}
          </Button>
        </form>
      )}
    </div>
  );
}
