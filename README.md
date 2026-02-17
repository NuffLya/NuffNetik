# NuffNetik — OSINT Toolkit
# Комментарии были написанны с помощью ИИ, прошу прощения но у меня нет сил и времени делать это вручную.
# В остальном код полностью и целиком был написан вручную без применения ИИ.

Веб-приложение для сбора открытой информации (OSINT): поиск по IP, никнеймам, email, доменам, веб-поиск с интеграцией Maigret/Sherlock/Wayback, AI-агент с LLM, граф связей, анализ изображений и IP Logger с интеграцией Telegra.ph.

---

## ⚠ Статус проекта

**Проект не завершён и по сути заброшен.** Разработка остановлена из‑за нехватки времени. Код и функциональность могут быть несовершенны: возможны баги, неоптимальные решения, незавершённые фичи и устаревшие зависимости. Репозиторий выложен "как есть" — для ознакомления и возможного использования или доработки.

---

## Стек и структура

| Часть      | Технологии |
|-----------|------------|
| Backend   | Python 3, FastAPI, uvicorn |
| Frontend  | React 18, Create React App |
| Поиск     | duckduckgo-search, googlesearch-python, Maigret, Sherlock, Holehe, Wayback |
| AI        | Groq, HuggingFace, OpenRouter, Ollama (локально) |
| Хранение  | ChromaDB (RAG), JSON (конфиг, сессии IP Logger) |

### Корневая структура (без служебных папок)

```
NuffNetik/
├── backend/           # FastAPI-приложение, вся логика OSINT
├── frontend/          # React SPA (Поиск, Файлы, Логи, IP Logger, Настройки)
├── RenderFiles/       # Отдельное минимальное приложение для деплоя на Render (IP Logger)
├── .env.example       # Шаблон переменных окружения
├── .gitignore
├── requirements.txt   # Зависимости Python (корневой список)
├── setup.ps1          # Проверка Ollama
├── start.ps1          # Запуск backend + frontend
└── start.bat          # Обёртка для start.ps1
```

- **frontend/** — React SPA (поиск, настройки, IP Logger, логи, файлы).
- **RenderFiles/** — отдельное минимальное приложение для деплоя IP Logger на Render.
- **backend/data/** — конфиг, сессии IP Logger, кэш, база знаний для RAG (`osint_knowledge.md`), ChromaDB. При клонировании есть только `config.json.example`; остальное создаётся при запуске или генерируется скриптами `backend/knowledge/ingest_manuals` / `ingest_local` (база знаний для AI).
- **backend/** — также содержит `package.json` (force-graph для графа связей).

---

## Возможности

### Поиск (Search)

- **IP** — геолокация (IPInfo).
- **Username** — поиск по нику (в т.ч. через внешние API).
- **Email** — проверка утечек (Holehe и др.).
- **LeakOSINT** — поиск в базах утечек (нужен токен LeakOSINT).
- **Subdomain** — перечисление поддоменов.
- **Extract** — извлечение из текста: email, телефоны, IP, домены.
- **Web** — веб-поиск с каскадом: DuckDuckGo → Yandex → Google → Bing; для никнеймов/имён — Maigret, Sherlock, опционально Wayback.
- **GitHub** — репозитории, пользователи, код.
- **Pastebin** — поиск по вставкам.
- **Social** — соцсети + Maigret.

### AI-поиск

- Итеративный OSINT с LLM: генерация запросов, скрейпинг URL, анализ, цепочки по найденным сущностям, финальный отчёт.
- SSE-поток ответа.
- Провайдеры: Groq, HuggingFace, OpenRouter, Ollama. Настройка и ключи — в конфиге или через UI (Настройки → AI Поиск).

### Граф связей

- Эндпоинт `/api/osint/graph/{target}` — данные для графа связей по цели (узлы/рёбра).
- Frontend использует граф (например, react-force-graph-2d) для визуализации.

### Анализ изображений

- POST `/api/osint/image` — анализ по URL или base64: EXIF и метаданные.

### IP Logger

- Создание страницы на Telegra.ph с внедрённым трекингом (картинка 1×1 или iframe).
- Хиты: IP, User-Agent, Referer, геолокация (если настроен IPInfo), определение ботов.
- Короткие ссылки вида `/s/{short_code}` — редирект на Telegra.ph с логированием клика.
- Сессии хранятся локально; при указании `public_url` возможна синхронизация с удалённым сервером (например, инстансом RenderFiles на Render).

### Конфигурация

- **Приоритет:** переменные окружения > `backend/data/config.json` > встроенные дефолты.
- Через UI: вкладка «Настройки» — `public_url`, порт, CORS, токены (IPInfo, LeakOSINT, Pipl, OSINT Industries), настройки AI (провайдер, ключи, модели).
- Файл-пример: `backend/data/config.json.example`. Рабочий `config.json` в `.gitignore`.

---

## Требования

- Python 3.10+ (рекомендуется 3.11+)
- Node.js и npm (для frontend)
- Для AI: хотя бы один провайдер (Groq/HF/OpenRouter — API-ключи; Ollama — локально)
- Для геолокации IP в логгере: IPInfo token
- Для LeakOSINT: токен LeakOSINT API

---

## Установка и запуск

### 1. Клонирование и зависимости

```bash
git clone <repo-url>
cd NuffNetik
```

**Backend:**

```bash
cd backend
pip install -r requirements.txt
```

Корневой `requirements.txt` можно использовать для установки в venv на уровень выше, но логика приложения рассчитана на запуск из `backend/` (импорты, пути к `data/`, `output/`).

**Frontend:**

```bash
cd frontend
npm install
```

### 2. Конфигурация

- Скопировать `.env.example` в `.env` и при необходимости задать переменные (см. комментарии в файле).
- Скопировать `backend/data/config.json.example` в `backend/data/config.json` и при необходимости отредактировать (или создать `config.json` через UI после первого запуска).

### 3. Запуск (Windows)

**Вариант 1 — скрипты из корня:**

```powershell
.\start.ps1
```

Или через `start.bat`. Скрипт при необходимости ставит зависимости и открывает два окна: backend (uvicorn, порт 8000) и frontend (npm start, порт 3000).

**Вариант 2 — вручную:**

Терминал 1 (backend):

```bash
cd backend
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Терминал 2 (frontend):

```bash
cd frontend
npm start
```

- Backend: http://localhost:8000  
- Frontend: http://localhost:3000  
- API Docs: http://localhost:8000/docs  

### 4. Проверка Ollama (опционально)

```powershell
.\setup.ps1
```

Проверяет, запущен ли Ollama и есть ли модель (например, phi3). Для локального AI-поиска без облачных ключей нужен запущенный Ollama и выбранный в настройках AI провайдер Ollama.

---

## Переменные окружения (кратко)

| Переменная | Назначение |
|------------|------------|
| `PUBLIC_URL` | Публичный URL сервера (для IP Logger, коротких ссылок) |
| `PORT` | Порт бэкенда (по умолчанию 8000) |
| `IPINFO_TOKEN` | Геолокация IP (ipinfo.io) |
| `LEAKOSINT_TOKEN` | LeakOSINT API |
| `PIPL_API_KEY` | Pipl (поиск людей) |
| `OSINT_INDUSTRIES_API_KEY` | OSINT Industries |
| `GROQ_API_KEYS` / `GROQ_API_KEY` | Groq (несколько ключей через запятую для ротации) |
| `HF_API_KEYS` / `HF_API_KEY` | HuggingFace Inference API |
| `OPENROUTER_API_KEY` / `OPENROUTER_API_KEYS` | OpenRouter |
| `OLLAMA_URL` | URL Ollama (по умолчанию http://localhost:11434) |

Полный список и комментарии — в `.env.example`.

---

## API (основные эндпоинты)

| Метод | Путь | Описание |
|-------|------|----------|
| GET | `/` | Статус API |
| GET | `/api/config` | Текущая конфиг (токены замаскированы) |
| PUT | `/api/config` | Обновление конфига |
| POST | `/api/config/test-connection` | Проверка доступности `public_url` |
| POST | `/api/search/ai` | AI-поиск (SSE) |
| POST | `/api/search/ip` | Геолокация IP |
| POST | `/api/search/username` | Поиск по username |
| POST | `/api/search/email` | Проверка email (утечки и т.п.) |
| POST | `/api/search/leakosint` | LeakOSINT |
| POST | `/api/search/subdomain` | Поддомены |
| POST | `/api/search/extract` | Извлечение сущностей из текста |
| POST | `/api/search/web` | Веб-поиск (каскад + Maigret/Sherlock/Wayback) |
| POST | `/api/search/github` | GitHub (репо, юзеры, код) |
| POST | `/api/search/pastebin` | Pastebin |
| POST | `/api/search/social` | Соцсети + Maigret |
| GET | `/api/osint/graph/{target}` | Граф связей по цели |
| POST | `/api/osint/image` | Анализ изображения |
| POST | `/api/iplogger/create` | Создать IP Logger (Telegra.ph + сессия) |
| POST | `/api/iplogger/track/{session_id}` | Зарегистрировать хит |
| GET | `/hit/{session_id}` | Трекинг (iframe) |
| GET | `/track/{session_id}.png` | Трекинг (1×1 PNG) |
| GET | `/s/{short_code}` | Короткая ссылка → Telegra.ph |
| GET | `/api/iplogger/sessions` | Список сессий |
| GET | `/api/iplogger/session/{session_id}` | Детали сессии (в т.ч. хиты с удалённого сервера) |
| DELETE | `/api/iplogger/session/{session_id}` | Удалить сессию |
| GET | `/api/files`, `/api/files/{filename}` | Список/чтение файлов из `backend/data` |
| GET | `/api/output`, `/api/output/{filename}` | Список/чтение файлов из `backend/output` |

---

## Деплой (Render и аналоги)

- **RenderFiles/** — отдельное минимальное FastAPI-приложение (только IP Logger: хиты, сессии, пинг для keep-alive). Может использоваться как удалённый инстанс для сбора хитов при заданном `PUBLIC_URL` в основном приложении.
- Основное приложение можно поднимать как один сервис (backend раздаёт и API, и при желании статику frontend после `npm run build` через FastAPI static files), либо backend и frontend — двумя сервисами.

---

## Важно

- **Юридическая и этическая ответственность** за использование инструментов OSINT и IP Logger лежит на пользователе. Соблюдайте законодательство и правила платформ.
- Токены и ключи не коммитить: хранить в `.env` или в `backend/data/config.json` (файл в `.gitignore`).
- Проект не поддерживается и может содержать уязвимости и устаревшие зависимости — при использовании рекомендуется аудит и обновления.

---

## Лицензия

Проект распространяется под лицензией **MIT**. См. файл [LICENSE](LICENSE).
