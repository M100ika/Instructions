# ИТС НУ — контекст для Claude Code

Сайт и внутренний кабинет Инженерно-технической службы Назарбаев Университета.
Инструкции пользователя в текущей сессии важнее этого файла.

## Что в репозитории

| Путь | Что это |
| --- | --- |
| `MainPage/Main/` | Публичная главная. Свои `assets/main.css` и `main.js`, без CDN; цвета — токены в `main.css` |
| `Instruktazh/` | Инструктажи по технике безопасности и допуску к оборудованию. Хаб — `Instruktazh_main/index.html`. Tailwind и шрифты из CDN. Подтверждения уходят в Google Apps Script (`Code.gs` рядом со страницей — копия кода, развёрнутого в Google; таблицы не указывать в коде: см. свойства скрипта в `autoclaves/Code.gs`) |
| `Media/` | Логотипы и иконки |
| `python_server/` | Внутренний кабинет ИТС: FastAPI, PostgreSQL, Redis/Celery, Next.js, Docker Compose |
| `python_server/index.html`, `ets_dispatch.html`, `ets_server.py`, `assets/dispatch*`, `DISPATCH.md` | Старый HTML/Flask-макет заявок. Оставлен как демо на GitHub Pages, в Compose не входит |

Репозиторий **публичный**, ветка `main` сразу публикуется на GitHub Pages
(`https://m100ika.github.io/Instructions/...`).

## Текущая задача: развёртывание на внутреннем сервере NU

На сервере за одним HTTPS-адресом работают кабинет, главная и инструктажи.
Proxy из `python_server/compose.yml` отдаёт статические страницы из корня клона:

| Адрес | Содержимое |
| --- | --- |
| `/` | Кабинет (вход по локальным учётным записям) |
| `/MainPage/Main/index.html` | Главная |
| `/Instruktazh/Instruktazh_main/index.html` | Инструктажи |
| `/python_server/...` | Перенаправление в кабинет (ссылка «макет заявок» с главной) |

Подробный порядок — `python_server/docs/operations.md`, запуск и офлайн-образы —
`python_server/README.md`. Кратко:

1. Спроси у пользователя, не выдумывай: DNS-имя, кто настраивает TLS и корпоративный
   reverse proxy, есть ли у сервера доступ к Docker Hub, PyPI и npm (если нет —
   `docker save/load` из README), кто администратор кабинета, где хранить резервные копии.
2. Проверь Docker Engine, Docker Compose 2.24+, свободное место и что порт `127.0.0.1:8088`
   свободен (`HTTP_PORT` в `.env` меняет его).
3. Клонируй репозиторий **целиком**: Compose монтирует `../MainPage`, `../Instruktazh`, `../Media`.
4. В `python_server`: `cp .env.example .env && chmod 600 .env`. `POSTGRES_PASSWORD` сгенерируй
   на сервере (`openssl rand -hex 32`) прямо в файл, не выводя в чат. Для сервера:
   `APP_ENV=production`, `PUBLIC_ORIGIN=https://<имя>`, `COOKIE_SECURE=true`;
   Znuny и Telegram выключены. В production backend не запустится с HTTP-адресом.
   Пока TLS не готов, стек можно проверить локально на сервере с
   `APP_ENV=development`, `PUBLIC_ORIGIN=http://localhost:8088`, `COOKIE_SECURE=false`.
5. Reverse proxy: TLS, HTTP → HTTPS, upstream `http://127.0.0.1:8088`, исходный `Host`,
   лимит тела запроса не меньше 30 МБ, без кеширования `/api/`.
6. `docker compose up -d --build`, затем `docker compose ps -a` (`migrate` — код 0,
   `backend` — healthy) и `curl --fail http://127.0.0.1:8088/api/ready`.
7. Администратор: дай пользователю команду
   `docker compose exec backend python -m app.cli create-admin admin --name "Администратор ИТС"`.
   Пароль он вводит сам в своём терминале; не проси его в чате.
8. Проверки по `operations.md`, шаги 6–7: вход, выход, смена пароля, главная, инструктажи,
   отправка одного подтверждения. Затем приёмка с пилотной группой инженеров.
9. Резервные копии: `scripts/backup.sh` и `scripts/restore-check.sh`. Расписание (cron или
   systemd) и место хранения согласуй с пользователем.

После развёртывания обнови раздел «Текущее состояние» в `python_server/PROJECT_BRIEF.md`:
что сделано на сервере, чем проверено, что осталось. Имена серверов, IP и данные людей туда
не пиши.

## Правила

- Не коммить `.env`, сертификаты, резервные копии, логи, DNS-имена и IP серверов NU,
  реальные данные сотрудников и обращений. Секреты не запрашивай и не выводи в чат.
- Znuny и Telegram не включай без отдельного поручения пользователя.
- На рабочем сервере никогда не выполняй `docker compose down -v` и не удаляй тома:
  это удаляет БД и документы.
- Изменения на хосте (nginx/TLS, firewall, systemd, cron, установка пакетов) согласуй
  перед выполнением.
- Git: коммиты прямо в `main`, формат `<type>: <описание>`. `git push` — только после
  явного подтверждения пользователя: он сразу меняет публичный сайт.
- `docs/superpowers/` в `.gitignore`: локальные планы и спецификации не публикуются.

## Разработка

- Кабинет: перед изменениями прочитай `python_server/AGENTS.md` и `python_server/PROJECT_BRIEF.md`.
  Все проверки — `python_server/scripts/check.sh` (`--e2e` с браузером). Они нужны на машине
  разработки, на рабочем сервере их не запускай.
- Главная: цвета и компоненты — из `MainPage/Main/assets/main.css` (палитра как у кабинета).
- Инструктажи: новую страницу строй по образцу последней (`Instruktazh/bmt_sterilab/index.html`),
  карточку добавляй в хаб с относительной ссылкой (`../папка/index.html`).
