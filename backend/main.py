from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import httpx
import os
import time
import asyncio
import uuid
from pathlib import Path
from urllib.parse import urlparse
from utils.logger import api_logger
from config import get_config

from ip_network.osint_tools import (
    ip_geolocation, username_search,
    email_breach_check, subdomain_enumeration,
    extract_emails, extract_phones, extract_ips, extract_domains
)
from web_search.web_search import (
    duckduckgo_search, github_search, pastebin_search,
    shodan_search, social_search, collect_osint_data,
    yandex_search, bing_search
)
from knowledge.knowledge_rag import get_knowledge_context
from image_osint.image_osint import analyze_image_from_url, analyze_image_from_base64

app = FastAPI(title="NuffNetik API")

app_config = get_config()
_BACKEND_DIR = Path(__file__).resolve().parent
app.add_middleware(
    CORSMiddleware,
    allow_origins=app_config.get("cors_origins", ["*"]),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_event():
    public_url = app_config.get("public_url", "")
    api_logger.info(f"🚀 IP LOGGER | PUBLIC_URL установлен: {public_url or '(не задан — настройте в Настройках)'}")
    if public_url:
        api_logger.info(f"🔗 Трекинг будет работать по адресу: {public_url}/hit/{{session_id}}")

@app.middleware("http")
async def log_requests(request: Request, call_next):
    start_time = time.time()
    
    client_ip = request.client.host if request.client else "unknown"
    method = request.method
    path = request.url.path
    query_params = str(request.query_params) if request.query_params else ""
    
    api_logger.info(f"REQUEST | {method} {path} | IP: {client_ip} | Query: {query_params}")
    
    try:
        response = await call_next(request)
        process_time = time.time() - start_time
        
        api_logger.info(f"RESPONSE | {method} {path} | Status: {response.status_code} | Time: {process_time:.3f}s")
        
        return response
    except Exception as e:
        process_time = time.time() - start_time
        api_logger.error(f"ERROR | {method} {path} | Exception: {str(e)} | Time: {process_time:.3f}s", exc_info=True)
        raise

DATA_DIR = _BACKEND_DIR / "data"
KNOWLEDGE_FILE = DATA_DIR / "osint_knowledge.md"
OUTPUT_DIR = _BACKEND_DIR / "output"

# Загрузка базы знаний в память
OSINT_KNOWLEDGE = ""
if KNOWLEDGE_FILE.exists():
    try:
        OSINT_KNOWLEDGE = KNOWLEDGE_FILE.read_text(encoding="utf-8")
        api_logger.info(f"KNOWLEDGE | Загружена база знаний OSINT ({len(OSINT_KNOWLEDGE)} символов)")
    except Exception as e:
        api_logger.error(f"KNOWLEDGE | Ошибка загрузки базы знаний: {e}")

OUTPUT_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)

class SearchRequest(BaseModel):
    query: str
    search_type: str

class LeakOSINTRequest(BaseModel):
    query: str
    limit: int = 100
    lang: str = "ru"
    token: Optional[str] = None

class WebSearchRequest(BaseModel):
    query: str
    max_results: int = 20
    use_wayback: bool = False
    wayback_years: int = 5
    use_sherlock: bool = False

class ImageAnalysisRequest(BaseModel):
    image_url: Optional[str] = None
    image_base64: Optional[str] = None

class IPLoggerRequest(BaseModel):
    title: str
    content: str
    tracking_image_url: Optional[str] = None
    session_id: Optional[str] = None

class AISearchRequest(BaseModel):
    """Модель для AI-поиска."""
    query: str
    target_type: str = "auto"
    max_iterations: Optional[int] = None


class ConfigUpdateRequest(BaseModel):
    """Модель для обновления конфигурации через UI."""
    public_url: Optional[str] = None
    backend_port: Optional[int] = None
    cors_origins: Optional[List[str]] = None
    tokens: Optional[Dict[str, str]] = None
    ai: Optional[Dict[str, Any]] = None


@app.get("/api/config")
async def get_app_config():
    """Получить текущую конфигурацию (токены замаскированы)."""
    return app_config.to_safe_dict()


@app.put("/api/config")
async def update_app_config(req: ConfigUpdateRequest):
    """Обновить конфигурацию и сохранить в config.json."""
    try:
        update_data: Dict[str, Any] = {}

        if req.public_url is not None:
            url = req.public_url.rstrip("/")
            update_data["public_url"] = url

        if req.backend_port is not None:
            if not (1 <= req.backend_port <= 65535):
                raise HTTPException(status_code=400, detail="Порт должен быть от 1 до 65535")
            update_data["backend_port"] = req.backend_port

        if req.cors_origins is not None:
            update_data["cors_origins"] = req.cors_origins

        if req.tokens is not None:
            current_tokens = app_config.to_dict().get("tokens", {})
            for key, value in req.tokens.items():
                if key in current_tokens:
                    if value and not value.endswith("****"):
                        current_tokens[key] = value
                else:
                    api_logger.warning(f"CONFIG | Неизвестный ключ токена: {key}")
            update_data["tokens"] = current_tokens

        if req.ai is not None:
            # Мержим AI-конфиг: если ключи не переданы — сохраняем текущие
            current_ai = app_config.to_dict().get("ai", {})
            new_ai = req.ai.copy()

            # Для каждого провайдера: сохраняем api_keys если не передали новые
            for provider_key in ("groq", "huggingface", "openrouter"):
                if provider_key in new_ai:
                    new_provider = new_ai[provider_key]
                    current_provider = current_ai.get(provider_key, {})
                    # Если ключи не переданы или пустой массив — оставляем старые
                    if "api_keys" not in new_provider or not new_provider.get("api_keys"):
                        new_provider["api_keys"] = current_provider.get("api_keys", [])

            update_data["ai"] = new_ai

        if update_data:
            app_config.update(update_data)
            app_config.save()
            api_logger.info(f"CONFIG | Конфигурация обновлена: {list(update_data.keys())}")

        return {"success": True, "config": app_config.to_safe_dict()}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"CONFIG | Ошибка обновления: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Ошибка обновления конфигурации: {str(e)}")


@app.post("/api/config/test-connection")
async def test_public_url(request: Request):
    """Проверить доступность public_url."""
    try:
        body = await request.json()
        url = body.get("url", "").rstrip("/")

        if not url:
            return {"success": False, "error": "URL не указан"}

        if not url.startswith(("http://", "https://")):
            return {"success": False, "error": "URL должен начинаться с http:// или https://"}

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{url}/")
            return {
                "success": resp.status_code < 500,
                "status_code": resp.status_code,
                "url": url
            }
    except httpx.ConnectError:
        return {"success": False, "error": "Не удалось подключиться к серверу"}
    except httpx.TimeoutException:
        return {"success": False, "error": "Таймаут подключения (10 сек)"}
    except Exception as e:
        return {"success": False, "error": str(e)[:200]}


@app.get("/")
async def root():
    return {"status": "ok", "service": "NuffNetik API"}


@app.post("/api/search/ai")
async def ai_search(req: AISearchRequest):
    """AI-поиск: итеративный OSINT с LLM-анализом. Возвращает SSE-поток."""
    from starlette.responses import StreamingResponse
    import json as _json

    api_logger.info(f"AI SEARCH | Запрос: {req.query} (тип: {req.target_type})")

    try:
        from ai_agent.llm_client import create_llm_client_from_config
        from ai_agent.search_agent import OsintSearchAgent

        llm = create_llm_client_from_config()
        # Приоритет: параметр запроса → конфиг → дефолт
        max_iter = req.max_iterations or app_config.get("ai.max_iterations", 5)
        max_iter = max(1, min(max_iter, 20))  # Ограничение 1-20
        agent = OsintSearchAgent(llm=llm, max_iterations=max_iter)
    except ValueError as e:
        return JSONResponse(
            status_code=400,
            content={"error": str(e), "hint": "Настройте API-ключ в Настройках (вкладка AI Поиск)"}
        )
    except Exception as e:
        api_logger.error(f"AI SEARCH | Ошибка инициализации: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"error": f"Ошибка инициализации AI-агента: {str(e)[:200]}"}
        )

    async def event_generator():
        try:
            async for event in agent.run(req.query, req.target_type):
                yield f"data: {_json.dumps(event, ensure_ascii=False, default=str)}\n\n"
        except Exception as e:
            api_logger.error(f"AI SEARCH | Ошибка агента: {e}", exc_info=True)
            error_event = {"type": "error", "error": str(e)[:300]}
            yield f"data: {_json.dumps(error_event, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


@app.get("/api/files")
async def list_files():
    files = []
    if DATA_DIR.exists():
        for f in DATA_DIR.iterdir():
            if f.is_file() and f.suffix in [".txt", ".log", ".csv", ".md"]:
                files.append({"name": f.name, "size": f.stat().st_size})
    return {"files": files}

def _resolve_under(base: Path, filename: str) -> Path:
    """Разрешает путь под base; при path traversal выбрасывает ValueError."""
    resolved = (base / filename).resolve()
    base_resolved = base.resolve()
    try:
        resolved.relative_to(base_resolved)
    except ValueError:
        raise HTTPException(status_code=404, detail="Файл не найден")
    return resolved


@app.get("/api/files/{filename}")
async def get_file(filename: str):
    try:
        file_path = _resolve_under(DATA_DIR, filename)
    except HTTPException:
        raise
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Файл не найден")
    try:
        content = file_path.read_text(encoding="utf-8")
        return {"filename": file_path.name, "content": content}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка чтения файла: {str(e)}")

@app.get("/api/output")
async def list_output():
    files = []
    if OUTPUT_DIR.exists():
        for f in OUTPUT_DIR.iterdir():
            if f.is_file():
                files.append({
                    "name": f.name,
                    "size": f.stat().st_size,
                    "modified": f.stat().st_mtime
                })
    return {"files": sorted(files, key=lambda x: x["modified"], reverse=True)}

@app.get("/api/output/{filename}")
async def get_output(filename: str):
    try:
        file_path = _resolve_under(OUTPUT_DIR, filename)
    except HTTPException:
        raise
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Файл не найден")
    try:
        content = file_path.read_text(encoding="utf-8")
        return {"filename": file_path.name, "content": content}
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка чтения файла: {str(e)}")

@app.post("/api/search/ip")
async def search_ip(req: SearchRequest):
    result = await ip_geolocation(req.query)
    return result

@app.post("/api/search/username")
async def search_username(req: SearchRequest):
    result = await username_search(req.query)
    return result

@app.post("/api/search/email")
async def search_email(req: SearchRequest):
    result = await email_breach_check(req.query)
    return result

@app.post("/api/search/leakosint")
async def search_leakosint(req: LeakOSINTRequest):
    """Поиск через LeakOSINT API"""
    try:
        from leak_osint.leakosint_api import leakosint_search
        # Используем токен из запроса, если передан, иначе из переменных окружения
        result = await leakosint_search(req.query, limit=req.limit, lang=req.lang, token=req.token)
        return result
    except ImportError:
        raise HTTPException(status_code=503, detail="LeakOSINT модуль не найден. Установите модуль leakosint_api.py")
    except Exception as e:
        api_logger.error(f"LEAKOSINT SEARCH ERROR | Query: {req.query} | Error: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ошибка LeakOSINT: {str(e)[:100]}")

@app.post("/api/search/subdomain")
async def search_subdomain(req: SearchRequest):
    result = await subdomain_enumeration(req.query)
    return result

@app.post("/api/search/extract")
async def search_extract(req: SearchRequest):
    text = req.query
    return {
        "emails": extract_emails(text),
        "phones": extract_phones(text),
        "ips": extract_ips(text),
        "domains": extract_domains(text)
    }

@app.post("/api/search/web")
async def web_search(req: WebSearchRequest):
    from web_search.web_search import detect_target_type
    from web_search.people_osint import username_osint
    
    api_logger.info(f"WEB SEARCH | Query: {req.query} | Max results: {req.max_results}")
    start_time = time.time()
    try:
        # Определяем тип цели для более точного поиска
        target_type = detect_target_type(req.query)
        # Используем региональный поиск для никнеймов (ru-ru для русскоязычного контента)
        region = "ru-ru" if target_type == "nickname" else "wt-wt"
        results = await duckduckgo_search(req.query, req.max_results, target_type, region=region)
        
        # Yandex fallback для русскоязычного контента (особенно для ников)
        if (not results or len(results) == 0) and target_type in ["nickname", "name"]:
            api_logger.info(f"WEB SEARCH | DuckDuckGo пуст, пробуем Yandex как fallback...")
            from web_search.web_search import yandex_search
            results = await yandex_search(req.query, req.max_results, target_type)
        
        # Fallback на Google Search, если DuckDuckGo/Yandex не вернул результатов
        if not results or len(results) == 0:
            api_logger.info(f"WEB SEARCH | DuckDuckGo/Yandex пуст, пробуем Google Search как fallback...")
            from web_search.web_search import google_search_lib
            results = await google_search_lib(req.query, req.max_results)
        
        # Bing fallback: последний резерв
        if not results or len(results) == 0:
            api_logger.info(f"WEB SEARCH | Google пуст, пробуем Bing как fallback...")
            from web_search.web_search import bing_search
            results = await bing_search(req.query, req.max_results, target_type)
        
        # Добавляем Maigret + Sherlock для никнеймов и имен (параллельно, без Wayback для скорости)
        target_type = detect_target_type(req.query)
        if target_type in ["nickname", "name"]:
            try:
                api_logger.info(f"WEB SEARCH | Запуск Maigret + Sherlock для {req.query} (тип: {target_type})")
                
                # Запускаем Maigret и Sherlock параллельно (без Wayback для скорости)
                maigret_task = username_osint(
                    req.query, 
                    use_maigret=True, 
                    use_github_email=False,
                    use_wayback=False,
                    wayback_years=req.wayback_years,
                    use_sherlock=True
                )
                
                try:
                    maigret_data = await asyncio.wait_for(maigret_task, timeout=120.0)
                except asyncio.TimeoutError:
                    api_logger.warning(f"WEB SEARCH | Таймаут Maigret/Sherlock для {req.query}")
                    maigret_data = {
                        "maigret": {},
                        "total_profiles": 0
                    }
                
                maigret_profiles = maigret_data.get("maigret", {}).get("results", {})
                total_maigret = maigret_data.get("total_profiles", 0)
                
                # Преобразуем результаты Maigret в формат веб-поиска
                for site, site_data in maigret_profiles.items():
                    if site_data.get("exists"):
                        url = site_data.get("url", "")
                        if url:
                            maigret_item = {
                                "title": f"{req.query} на {site}",
                                "url": url,
                                "snippet": f"Профиль {req.query} найден на {site}",
                                "domain": urlparse(url).netloc if url else site,
                                "source": "maigret",
                                "confidence": site_data.get("confidence", 80)
                            }
                            if not any(r.get("url") == url for r in results):
                                results.append(maigret_item)
                
                if total_maigret > 0:
                    api_logger.info(f"WEB SEARCH | Maigret: найдено {total_maigret} профилей, добавлено в результаты")
                
                # Wayback поиск архивных версий профилей
                if req.use_wayback:
                    try:
                        from web_search.people_osint import wayback_username_search
                        api_logger.info(f"WEB SEARCH | Запуск Wayback для {req.query}")
                        wayback_data = await wayback_username_search(req.query, years=req.wayback_years)
                        wayback_snapshots = wayback_data.get("snapshots", [])
                        if wayback_snapshots:
                            api_logger.info(f"WEB SEARCH | Wayback: найдено {len(wayback_snapshots)} архивных версий")
                            # Преобразуем снапшоты Wayback в формат результатов веб-поиска
                            for snapshot in wayback_snapshots:
                                wayback_item = {
                                    "title": f"Wayback: {req.query} на {snapshot.get('site', 'unknown')} ({snapshot.get('date', '')})",
                                    "url": snapshot.get("url", ""),
                                    "snippet": f"Архивная версия профиля {req.query} на {snapshot.get('site', 'unknown')} от {snapshot.get('date', '')}",
                                    "domain": urlparse(snapshot.get("original_url", "")).netloc if snapshot.get("original_url") else "wayback.archive.org",
                                    "source": "wayback",
                                    "confidence": 85,
                                    "wayback_date": snapshot.get("date", ""),
                                    "original_url": snapshot.get("original_url", "")
                                }
                                # Проверяем, нет ли уже такого URL в результатах
                                if not any(r.get("url") == wayback_item["url"] for r in results):
                                    results.append(wayback_item)
                    except Exception as e:
                        api_logger.warning(f"WEB SEARCH | Ошибка Wayback: {str(e)[:100]}")
                    
            except Exception as e:
                api_logger.warning(f"WEB SEARCH | Ошибка Maigret: {str(e)[:100]}")
        
        elapsed = time.time() - start_time
        api_logger.info(f"WEB SEARCH | Query: {req.query} | Found: {len(results)} | Time: {elapsed:.2f}s")
        
        if not results or len(results) == 0:
            return {
                "query": req.query,
                "results": [],
                "error": "Результаты не найдены. Попробуйте другой запрос.",
                "debug": f"{elapsed:.1f}s"
            }
        return {"query": req.query, "results": results, "debug": f"{elapsed:.1f}s"}
    except Exception as e:
        elapsed = time.time() - start_time
        api_logger.error(f"WEB SEARCH ERROR | Query: {req.query} | Error: {str(e)} | Time: {elapsed:.2f}s")
        return {
            "query": req.query,
            "results": [],
            "error": f"Ошибка: {str(e)[:100]}",
            "debug": f"{elapsed:.1f}s"
        }

@app.post("/api/search/github")
async def github_search_api(req: WebSearchRequest):
    repos = await github_search(req.query, "repositories")
    users = await github_search(req.query, "users")
    code = await github_search(req.query, "code")
    return {
        "query": req.query,
        "repositories": repos,
        "users": users,
        "code": code
    }

@app.post("/api/search/pastebin")
async def pastebin_search_api(req: WebSearchRequest):
    results = await pastebin_search(req.query)
    return {"query": req.query, "results": results}

@app.post("/api/search/social")
async def social_search_api(req: WebSearchRequest):
    from web_search.web_search import detect_target_type
    from web_search.people_osint import username_osint
    
    target_type = detect_target_type(req.query)
    results = await social_search(req.query)
    
    # Добавляем Maigret для никнеймов и имен
    if target_type in ["nickname", "name"]:
        try:
            api_logger.info(f"SOCIAL SEARCH | Запуск Maigret для {req.query}")
            use_wayback = getattr(req, 'use_wayback', False)
            wayback_years = getattr(req, 'wayback_years', 5)
            maigret_data = await username_osint(
                req.query, 
                use_maigret=True, 
                use_github_email=False,
                use_wayback=use_wayback,
                wayback_years=wayback_years
            )
            maigret_results = maigret_data.get("maigret", {}).get("results", {})
            total_maigret = maigret_data.get("total_profiles", 0)
            
            # Объединяем результаты Maigret с social_search
            if isinstance(results, dict) and "results" in results:
                for site, site_data in maigret_results.items():
                    if site_data.get("exists"):
                        # Добавляем результаты Maigret, если их нет в social
                        if site not in results["results"]:
                            results["results"][site] = site_data
                        elif not results["results"][site].get("exists"):
                            # Обновляем если нашли через Maigret
                            results["results"][site] = site_data
                
                api_logger.info(f"SOCIAL SEARCH | Maigret: найдено {total_maigret} профилей, объединено с social")
        except Exception as e:
            api_logger.warning(f"SOCIAL SEARCH | Ошибка Maigret: {str(e)[:100]}")
    
    return results

@app.get("/api/osint/graph/{target}")
async def get_graph_data(target: str):
    """Возвращает данные графа связей для цели."""
    api_logger.info(f"GRAPH | Запрос графа для: {target}")
    
    try:
        # Собираем базовые данные для построения графа
        collected = await collect_osint_data(target, ["web", "social"], wayback_years=2, wayback_enabled=False)
        
        connections_data = collected.get("connections")
        if not connections_data or not connections_data.get("connection_graph"):
            return {
                "target": target,
                "graph": {
                    "nodes": [{"id": target, "label": target, "type": "target"}],
                    "edges": []
                },
                "message": "Граф связей не найден"
            }
        
        return {
            "target": target,
            "graph": connections_data["connection_graph"],
            "connections": connections_data.get("potential_connections", [])
        }
    except Exception as e:
        api_logger.error(f"GRAPH | Ошибка получения графа: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Ошибка получения графа: {str(e)}")

@app.post("/api/osint/image")
async def analyze_image(req: ImageAnalysisRequest):
    """Анализирует изображение: EXIF, метаданные."""
    api_logger.info(f"IMAGE OSINT | Запрос анализа изображения")
    
    try:
        if req.image_url:
            result = await analyze_image_from_url(req.image_url)
        elif req.image_base64:
            result = await analyze_image_from_base64(req.image_base64)
        else:
            raise HTTPException(status_code=400, detail="Необходимо указать image_url или image_base64")
        
        return result
    except Exception as e:
        api_logger.error(f"IMAGE OSINT | Ошибка анализа: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Ошибка анализа изображения: {str(e)}")

@app.post("/api/iplogger/create")
async def create_ip_logger(req: IPLoggerRequest, request: Request):
    """Создает Telegraph страницу с IP-трекером."""
    api_logger.info(f"IP LOGGER | Создание страницы: {req.title}")
    
    try:
        from ip_logger.telegraph_logger import create_ip_logger_page
        from ip_logger.tracker import get_tracker_manager, IPTrackerSession
        from fastapi.responses import RedirectResponse
        import secrets
        
        tracker = get_tracker_manager()
        session_id = req.session_id or str(uuid.uuid4())
        
        if not req.tracking_image_url:
            public_url = app_config.get("public_url", "")
            if not public_url:
                public_url = str(request.base_url).rstrip("/")
            tracking_url = f"{public_url}/hit/{session_id}"
            api_logger.info(f"IP LOGGER | Используется PUBLIC_URL для трекинга: {tracking_url}")
        else:
            tracking_url = req.tracking_image_url
            api_logger.info(f"IP LOGGER | Используется переданный tracking_image_url: {tracking_url}")
        
        result = await create_ip_logger_page(
            title=req.title,
            content=req.content,
            tracking_url=tracking_url,
            session_id=session_id
        )
        
        if not result:
            raise HTTPException(status_code=500, detail="Не удалось создать Telegraph страницу")
        
        session = tracker.get_session(session_id)
        if not session:
            session = IPTrackerSession(session_id, req.title, tracking_url, result["page_url"])
            tracker.sessions[session_id] = session
            tracker.save_sessions()
            api_logger.info(f"IP TRACKER | Создана сессия: {session_id} | {req.title}")
        
        # Генерируем уникальную короткую ссылку для внешнего браузера
        max_attempts = 10
        short_code = None
        for _ in range(max_attempts):
            candidate = secrets.token_urlsafe(6)
            existing = tracker.get_session_by_short_code(candidate)
            if not existing:
                short_code = candidate
                break
        
        if not short_code:
            short_code = secrets.token_urlsafe(8)
        
        base_url = app_config.get("public_url", "") or str(request.base_url).rstrip('/')
        short_url = f"{base_url}/s/{short_code}"
        session.short_code = short_code
        session.short_url = short_url
        tracker.save_sessions()
        
        try:
            remote_url = app_config.get("public_url", "")
            if remote_url:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    await client.post(
                        f"{remote_url}/api/register",
                        params={"session_id": session_id, "title": req.title}
                    )
                    api_logger.info(f"IP LOGGER | Сессия зарегистрирована на удалённом сервере: {session_id}")
        except Exception as e:
            api_logger.warning(f"IP LOGGER | Не удалось зарегистрировать сессию на удалённом сервере: {e}")
        
        current_public_url = app_config.get("public_url", "")
        api_logger.info(f"IP LOGGER | Страница создана успешно | Page: {result['page_url']} | Tracking: {tracking_url} | Short: {short_url} | Public URL: {current_public_url}")
        
        return {
            "success": True,
            "page_url": result["page_url"],
            "session_id": session.session_id,
            "tracking_url": tracking_url,
            "short_url": short_url,
            "public_url": current_public_url,
            "created_at": result["created_at"]
        }
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка создания: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Ошибка создания IP-логгера: {str(e)}")

@app.post("/api/iplogger/track/{session_id}")
async def track_ip_hit(session_id: str, request: Request):
    """Регистрирует посещение IP-логгера."""
    try:
        from ip_logger.tracker import get_tracker_manager
        from ip_logger.utils import get_real_ip
        
        client_address = (request.client.host, request.client.port) if request.client else ("unknown", 0)
        client_ip = get_real_ip(dict(request.headers), client_address)
        user_agent = request.headers.get("user-agent", "unknown")
        referer = request.headers.get("referer")
        
        tracker = get_tracker_manager()
        tracker.add_hit(session_id, client_ip, user_agent, referer, dict(request.headers))
        
        return {"success": True, "ip": client_ip}
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка трекинга: {str(e)}")
        return {"success": False, "error": str(e)}

@app.get("/hit/{session_id}")
async def track_iframe(session_id: str, request: Request):
    """Обрабатывает запрос на трекинг через iframe и возвращает пустой HTML."""
    from fastapi.responses import HTMLResponse
    from ip_logger.tracker import get_tracker_manager
    from ip_logger.utils import get_real_ip, is_bot_tracker
    
    try:
        client_address = (request.client.host, request.client.port) if request.client else ("unknown", 0)
        client_ip = get_real_ip(dict(request.headers), client_address)
        user_agent = request.headers.get("user-agent", "unknown")
        referer = request.headers.get("referer")
        
        api_logger.info(f"IP LOGGER | Hit iframe запрос | Session: {session_id} | IP: {client_ip} | UA: {user_agent[:100]}")
        
        is_bot = is_bot_tracker(user_agent)
        
        if is_bot:
            api_logger.info(f"IP LOGGER | Бот обнаружен (iframe), пропускаем логирование | Session: {session_id} | IP: {client_ip}")
            empty_html = "<html><body style='margin:0;padding:0;background:transparent;'></body></html>"
            return HTMLResponse(content=empty_html)
        
        tracker = get_tracker_manager()
        tracker.add_hit(session_id, client_ip, user_agent, referer, dict(request.headers))
        api_logger.info(f"IP LOGGER | Hit зарегистрирован (iframe) | Session: {session_id} | IP: {client_ip}")
        
        empty_html = "<html><body style='margin:0;padding:0;background:transparent;'></body></html>"
        return HTMLResponse(content=empty_html)
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка трекинга iframe: {str(e)}", exc_info=True)
        empty_html = "<html><body style='margin:0;padding:0;background:transparent;'></body></html>"
        return HTMLResponse(content=empty_html)

@app.get("/track/{session_id}.png")
async def track_image(session_id: str, request: Request):
    """Обрабатывает запрос на трекинг изображения и возвращает 1x1 PNG."""
    from fastapi.responses import Response
    from ip_logger.tracker import get_tracker_manager
    from ip_logger.utils import get_real_ip, is_bot_tracker, create_tracking_image
    
    try:
        client_address = (request.client.host, request.client.port) if request.client else ("unknown", 0)
        client_ip = get_real_ip(dict(request.headers), client_address)
        user_agent = request.headers.get("user-agent", "unknown")
        referer = request.headers.get("referer")
        
        api_logger.info(f"IP LOGGER | Track запрос | Session: {session_id} | IP: {client_ip} | UA: {user_agent[:100]}")
        
        is_bot = is_bot_tracker(user_agent)
        
        if is_bot:
            api_logger.info(f"IP LOGGER | Бот обнаружен, пропускаем логирование | Session: {session_id} | IP: {client_ip}")
            bio = create_tracking_image('png')
            resp = Response(content=bio.getvalue(), media_type="image/png")
            # Ставим visitor_id даже ботам — но без учета в статистике
            visitor_id = request.cookies.get("visitor_id")
            if not visitor_id:
                visitor_id = str(uuid.uuid4())
            resp.set_cookie(key="visitor_id", value=visitor_id, httponly=True, samesite="Lax")
            return resp
        
        tracker = get_tracker_manager()
        tracker.add_hit(session_id, client_ip, user_agent, referer, dict(request.headers))
        api_logger.info(f"IP LOGGER | Hit зарегистрирован | Session: {session_id} | IP: {client_ip}")
        
        bio = create_tracking_image('png')
        resp = Response(content=bio.getvalue(), media_type="image/png")
        visitor_id = request.cookies.get("visitor_id")
        if not visitor_id:
            visitor_id = str(uuid.uuid4())
        resp.set_cookie(key="visitor_id", value=visitor_id, httponly=True, samesite="Lax")
        return resp
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка трекинга изображения: {str(e)}", exc_info=True)
        bio = create_tracking_image('png')
        resp = Response(content=bio.getvalue(), media_type="image/png")
        visitor_id = request.cookies.get("visitor_id")
        if not visitor_id:
            visitor_id = str(uuid.uuid4())
        resp.set_cookie(key="visitor_id", value=visitor_id, httponly=True, samesite="Lax")
        return resp

@app.get("/s/{short_code}")
async def short_redirect(short_code: str, request: Request):
    """Короткая ссылка: логирование и 302 редирект на Telegra.ph для открытия во внешнем браузере."""
    from fastapi.responses import RedirectResponse
    from ip_logger.tracker import get_tracker_manager
    from ip_logger.utils import get_real_ip, is_bot_tracker

    tracker = get_tracker_manager()
    session = tracker.get_session_by_short_code(short_code)
    if not session:
        raise HTTPException(status_code=404, detail="Короткая ссылка не найдена")

    client_address = (request.client.host, request.client.port) if request.client else ("unknown", 0)
    client_ip = get_real_ip(dict(request.headers), client_address)
    user_agent = request.headers.get("user-agent", "unknown")
    referer = request.headers.get("referer")

    if is_bot_tracker(user_agent):
        api_logger.info(f"IP LOGGER | ShortLink бот-редирект без логирования | Code: {short_code} | IP: {client_ip}")
        resp = RedirectResponse(url=session.page_url, status_code=302)
        visitor_id = request.cookies.get("visitor_id") or str(uuid.uuid4())
        resp.set_cookie(key="visitor_id", value=visitor_id, httponly=True, samesite="Lax")
        return resp

    # Логируем клик по короткой ссылке как отдельный хит
    tracker.add_hit(session.session_id, client_ip, user_agent, referer, dict(request.headers))
    api_logger.info(f"IP LOGGER | ShortLink клик зарегистрирован | Code: {short_code} | IP: {client_ip}")

    resp = RedirectResponse(url=session.page_url, status_code=302)
    visitor_id = request.cookies.get("visitor_id") or str(uuid.uuid4())
    resp.set_cookie(key="visitor_id", value=visitor_id, httponly=True, samesite="Lax")
    return resp

@app.get("/api/iplogger/sessions")
async def list_ip_logger_sessions():
    """Возвращает список всех сессий IP-логгера."""
    try:
        from ip_logger.tracker import get_tracker_manager
        
        tracker = get_tracker_manager()
        sessions = tracker.get_all_sessions()
        
        return {
            "sessions": sessions,
            "total": len(sessions)
        }
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка получения сессий: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ошибка получения сессий: {str(e)}")

@app.get("/api/iplogger/session/{session_id}")
async def get_ip_logger_session(session_id: str):
    """Возвращает детальную информацию о сессии IP-логгера с синхронизацией с Render."""
    try:
        from ip_logger.tracker import get_tracker_manager
        import httpx
        
        tracker = get_tracker_manager()
        session = tracker.get_session(session_id)
        
        if not session:
            raise HTTPException(status_code=404, detail="Сессия не найдена")
        
        remote_hits = []
        remote_url = app_config.get("public_url", "")
        if remote_url:
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(f"{remote_url}/api/session/{session_id}")
                    if resp.status_code == 200:
                        remote_data = resp.json()
                        remote_hits = remote_data.get("hits", [])
                        api_logger.info(f"IP LOGGER | Получено {len(remote_hits)} хитов с удалённого сервера")
            except Exception as e:
                api_logger.warning(f"IP LOGGER | Не удалось получить данные с удалённого сервера: {e}")
        
        local_hits = session.hits.copy()
        local_timestamps = {h.get("timestamp") for h in local_hits}
        
        new_hits = []
        for hit in remote_hits:
            if hit.get("timestamp") not in local_timestamps:
                new_hits.append(hit)
        
        if new_hits:
            session.hits.extend(new_hits)
            tracker.save_sessions()
            api_logger.info(f"IP LOGGER | Добавлено {len(new_hits)} новых хитов из Render")
        
        stats = tracker.get_session_stats(session_id)
        return stats
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка получения сессии: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ошибка получения сессии: {str(e)}")

@app.delete("/api/iplogger/session/{session_id}")
async def delete_ip_logger_session(session_id: str):
    """Удаляет сессию IP-логгера."""
    try:
        from ip_logger.tracker import get_tracker_manager
        
        tracker = get_tracker_manager()
        deleted = tracker.delete_session(session_id)
        
        if not deleted:
            raise HTTPException(status_code=404, detail="Сессия не найдена")
        
        return {"success": True, "message": "Сессия удалена"}
    except HTTPException:
        raise
    except Exception as e:
        api_logger.error(f"IP LOGGER | Ошибка удаления сессии: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Ошибка удаления сессии: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    port = int(app_config.get("backend_port", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
