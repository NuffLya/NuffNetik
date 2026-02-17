import httpx
import re
import asyncio
from typing import Dict, List, Optional
from urllib.parse import quote, urlparse
from utils.logger import api_logger
from ddgs import DDGS
from googlesearch import search as google_search_sync
from concurrent.futures import ThreadPoolExecutor
import waybackpy
from datetime import datetime, timedelta
from web_search.code_analyzer import analyze_github_repo
from web_search.connection_analyzer import analyze_connections
from utils.confidence_scorer import add_confidence_to_entity
from utils.http_client import get_with_retry, create_http_client
from utils.proxy_manager import get_proxy_manager
from web_search.search_filter import filter_results, is_relevant
from web_search.search_cache import get_search_cache
from web_search.search_engine import get_search_engine

executor = ThreadPoolExecutor(max_workers=3)

_google_last_request = 0
_google_blocked = False
_google_request_delay = 7.0

_proxy_manager = None

def get_proxy_manager_instance():
    global _proxy_manager
    if _proxy_manager is None:
        _proxy_manager = get_proxy_manager()
    return _proxy_manager

def get_next_proxy():
    manager = get_proxy_manager_instance()
    return manager.get_next_proxy() if manager else None

def get_proxy_config(proxy_string: str):
    manager = get_proxy_manager_instance()
    return manager.get_proxy_config(proxy_string) if manager else None

PROXY_ENABLED = get_proxy_manager_instance().enabled if get_proxy_manager_instance() else False
PROXY_LIST = get_proxy_manager_instance().proxies if get_proxy_manager_instance() else []

async def wayback_search(url: str, years: int = 2, max_snapshots: int = 5) -> List[Dict]:
    api_logger.info(f"WAYBACK | Поиск архивов за {years} лет для: {url}")
    results = []
    
    def run_wayback():
        try:
            user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) OSINT-Bot/1.0"
            cdx = waybackpy.WaybackMachineCDXServerAPI(url, user_agent=user_agent)
            
            snapshots = []
            current_year = datetime.now().year
            start_year = current_year - years
            
            if years > 5:
                years = 5
                start_year = current_year - 5
            
            for year in range(start_year, current_year + 1):
                try:
                    snapshot = cdx.near(year=year, month=6, day=15)
                    if snapshot:
                        snapshots.append(snapshot)
                        if len(snapshots) >= max_snapshots:
                            break
                except:
                    continue
                    
            return list(set(snapshots))
        except Exception as e:
            return []

    try:
        loop = asyncio.get_running_loop()
        try:
            snapshots = await asyncio.wait_for(
                loop.run_in_executor(executor, run_wayback),
                timeout=30.0
            )
        except asyncio.TimeoutError:
            api_logger.warning(f"WAYBACK | Таймаут для {url} (30s), пропускаем")
            print(f"[WAYBACK] ⚠ Таймаут для {url}, пропускаем")
            return []
        
        for snap in snapshots:
            results.append({
                "date": snap.timestamp.strftime("%Y-%m-%d"),
                "url": snap.archive_url,
                "original_url": url
            })
            
        if results:
            api_logger.info(f"WAYBACK | Найдено {len(results)} исторических снапшотов за {years} лет")
            print(f"[WAYBACK] ✓ Найдено {len(results)} снапшотов для {url}")
        else:
            api_logger.info(f"WAYBACK | Исторических данных не найдено для {url}")
            print(f"[WAYBACK] Исторических данных не найдено для {url}")
            
    except Exception as e:
        api_logger.warning(f"WAYBACK | Ошибка для {url}: {str(e)[:100]}")
        print(f"[WAYBACK] ✗ Ошибка для {url}: {str(e)[:100]}")
        
    return results

async def duckduckgo_search(query: str, max_results: int = 50, target_type: str = "other", region: str = "wt-wt") -> List[Dict]:

    search_engine = get_search_engine(use_cache=True, use_proxy=True)
    results = await search_engine.search_duckduckgo(query, max_results, target_type, region)
    
    if results and target_type in ["nickname", "name"]:
        try:
            from deep_parser import parse_multiple_pages
            top_urls = [r.get("url") for r in results[:5] if r.get("url")]
            if top_urls:
                api_logger.info(f"ВЕБ-ПОИСК | Глубокий парсинг {len(top_urls)} URL...")
                proxy_manager = get_proxy_manager_instance()
                proxy_configs = []
                if proxy_manager and proxy_manager.enabled:
                    for _ in range(min(len(top_urls), len(proxy_manager.proxies) or 1)):
                        proxy = proxy_manager.get_next_proxy()
                        if proxy:
                            proxy_config = proxy_manager.get_proxy_config(proxy)
                            if proxy_config:
                                proxy_configs.append(proxy_config)
                try:
                    parsed_data = await asyncio.wait_for(
                        parse_multiple_pages(
                            top_urls, 
                            query, 
                            proxy_configs=proxy_configs if proxy_configs else None,
                            max_concurrent=3
                        ),
                        timeout=15.0
                    )
                    for parsed in parsed_data:
                        url = parsed.get("url")
                        if not url:
                            continue
                        for result in results:
                            if result.get("url") == url:
                                if parsed.get("emails"):
                                    emails = parsed["emails"]
                                    result["extracted_emails"] = emails
                                    if not result.get("snippet"):
                                        result["snippet"] = f"Найдено email: {', '.join(emails[:2])}"
                                if parsed.get("usernames"):
                                    result["extracted_usernames"] = parsed["usernames"][:5]
                                if parsed.get("bio") and not result.get("snippet"):
                                    result["bio"] = parsed["bio"][:200]
                                if parsed.get("photos"):
                                    result["avatar_url"] = parsed["photos"][0]
                                if parsed.get("activity_dates"):
                                    result["activity_dates"] = parsed["activity_dates"][:3]
                                if parsed.get("full_name"):
                                    result["full_name"] = parsed["full_name"]
                                if parsed.get("location"):
                                    result["location"] = parsed["location"]
                                break
                    if parsed_data:
                        api_logger.info(f"ВЕБ-ПОИСК | ✓ Глубокий парсинг: обогащено {len(parsed_data)} результатов")
                except asyncio.TimeoutError:
                    api_logger.warning(f"ВЕБ-ПОИСК | Глубокий парсинг: таймаут, пропускаем обогащение")
        except ImportError:
            api_logger.debug(f"ВЕБ-ПОИСК | deep_parser недоступен, пропускаем глубокий парсинг")
        except Exception as e:
            api_logger.warning(f"ВЕБ-ПОИСК | Ошибка глубокого парсинга: {str(e)[:100]}")
    
    return results

async def duckduckgo_search_legacy(query: str, max_results: int = 20, target_type: str = "other", region: str = "wt-wt") -> List[Dict]:
    import time
    start_time = time.time()
    api_logger.info(f"ВЕБ-ПОИСК | DuckDuckGo: Начало поиска '{query}' (регион: {region})")
    results = []

    search_query = query
    search_region = region
    if target_type == "nickname":
        search_query = f'"{query}"'
        if region == "wt-wt":
            search_region = "ru-ru"
        api_logger.info(f"ВЕБ-ПОИСК | Используется точный поиск никнейма: {search_query} (регион: {search_region})")

    try:
        def run_ddg():
            ddg_res = []
            backend_used = None
            with DDGS() as ddgs:
                try:
                    ddg_res = list(ddgs.text(search_query, region=search_region, safesearch="off", backend="api", max_results=max_results * 2))
                    if ddg_res:
                        backend_used = "api"
                        api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo API: найдено {len(ddg_res)} сырых результатов")
                except Exception as e:
                    api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo API ошибка: {str(e)[:100]}")
                
                if not ddg_res:
                    try:
                        time.sleep(1)
                        ddg_res = list(ddgs.text(search_query, region=search_region, safesearch="off", backend="html", max_results=max_results * 2))
                        if ddg_res:
                            backend_used = "html"
                            api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo HTML: найдено {len(ddg_res)} сырых результатов")
                    except Exception as e:
                        api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo HTML ошибка: {str(e)[:100]}")
                
                if not ddg_res:
                    try:
                        time.sleep(1)
                        ddg_res = list(ddgs.text(search_query, region=search_region, safesearch="off", backend="lite", max_results=max_results * 2))
                        if ddg_res:
                            backend_used = "lite"
                            api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo Lite: найдено {len(ddg_res)} сырых результатов")
                    except Exception as e:
                        api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo Lite ошибка: {str(e)[:100]}")
            
            if not ddg_res:
                api_logger.warning(f"ВЕБ-ПОИСК | DuckDuckGo: все бэкенды вернули пустой результат для запроса '{search_query}' (регион: {search_region})")
            else:
                api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo: использован бэкенд {backend_used}, найдено {len(ddg_res)} результатов")
                if len(ddg_res) > 0:
                    api_logger.debug(f"ВЕБ-ПОИСК | DuckDuckGo: первый результат - {ddg_res[0].get('title', 'N/A')[:100]}")
                        
            return ddg_res

        loop = asyncio.get_running_loop()
        ddg_results = await loop.run_in_executor(executor, run_ddg)
        
        for r in ddg_results:
            title = r.get('title', '')
            link = r.get('href', '')
            snippet = r.get('body', '')
            
            if not link:
                continue

            domain = urlparse(link).netloc
            item = {
                "title": title,
                "url": link,
                "snippet": snippet,
                "domain": domain
            }
            item = add_confidence_to_entity(item, "web_search", "web_result", {"multiple_sources": True})
            results.append(item)

        clean_results = filter_results(results, query, target_type)
        
        if results and not clean_results:
            api_logger.warning(f"ВЕБ-ПОИСК | DuckDuckGo: Все {len(results)} отфильтрованы. Возвращаем топ-3 сырых.")
            clean_results = results[:3]
        
        results = clean_results

        if results:
            elapsed = time.time() - start_time
            api_logger.info(f"ВЕБ-ПОИСК | ✓ DuckDuckGo: найдено {len(results)} результатов за {elapsed:.2f}s")
            
            if target_type in ["nickname", "name"] and len(results) > 0:
                try:
                    from deep_parser import parse_multiple_pages
                    
                    top_urls = [r.get("url") for r in results[:5] if r.get("url")]
                    if top_urls:
                        api_logger.info(f"ВЕБ-ПОИСК | Глубокий парсинг {len(top_urls)} URL...")
                        
                        proxy_configs = []
                        if PROXY_ENABLED:
                            for _ in range(min(len(top_urls), len(PROXY_LIST) or 1)):
                                proxy = get_next_proxy()
                                if proxy:
                                    proxy_config = get_proxy_config(proxy)
                                    if proxy_config:
                                        proxy_configs.append(proxy_config)
                        
                        try:
                            parsed_data = await asyncio.wait_for(
                                parse_multiple_pages(
                                    top_urls, 
                                    query, 
                                    proxy_configs=proxy_configs if proxy_configs else None,
                                    max_concurrent=3
                                ),
                                timeout=15.0
                            )
                            
                            for parsed in parsed_data:
                                url = parsed.get("url")
                                if not url:
                                    continue
                                
                                for result in results:
                                    if result.get("url") == url:
                                        if parsed.get("emails"):
                                            emails = parsed["emails"]
                                            result["extracted_emails"] = emails
                                            if not result.get("snippet"):
                                                result["snippet"] = f"Найдено email: {', '.join(emails[:2])}"
                                        
                                        if parsed.get("usernames"):
                                            result["extracted_usernames"] = parsed["usernames"][:5]
                                        
                                        if parsed.get("bio") and not result.get("snippet"):
                                            result["bio"] = parsed["bio"][:200]
                                        
                                        if parsed.get("photos"):
                                            result["avatar_url"] = parsed["photos"][0]
                                        
                                        if parsed.get("activity_dates"):
                                            result["activity_dates"] = parsed["activity_dates"][:3]
                                        
                                        if parsed.get("full_name"):
                                            result["full_name"] = parsed["full_name"]
                                        if parsed.get("location"):
                                            result["location"] = parsed["location"]
                                        
                                        break
                            
                            if parsed_data:
                                api_logger.info(f"ВЕБ-ПОИСК | ✓ Глубокий парсинг: обогащено {len(parsed_data)} результатов")
                        except asyncio.TimeoutError:
                            api_logger.warning(f"ВЕБ-ПОИСК | Глубокий парсинг: таймаут, пропускаем обогащение")
                except ImportError:
                    api_logger.debug(f"ВЕБ-ПОИСК | deep_parser недоступен, пропускаем глубокий парсинг")
                except Exception as e:
                    api_logger.warning(f"ВЕБ-ПОИСК | Ошибка глубокого парсинга: {str(e)[:100]}")
            
            return results

    except Exception as e:
        api_logger.warning(f"ВЕБ-ПОИСК | ✗ DuckDuckGo ошибка: {str(e)[:100]}")
    
    api_logger.warning(f"ВЕБ-ПОИСК | DuckDuckGo пуст, переходим к следующему методу...")
    return []

async def google_search_lib(query: str, max_results: int = 20) -> List[Dict]:
    import time
    global _google_last_request, _google_blocked
    
    if _google_blocked:
        api_logger.info(f"ВЕБ-ПОИСК | Google пропущен (заблокирован в текущей сессии)")
        return []
    
    start_time = time.time()
    current_time = time.time()
    
    time_since_last = current_time - _google_last_request
    if time_since_last < _google_request_delay:
        wait_time = _google_request_delay - time_since_last
        api_logger.info(f"ВЕБ-ПОИСК | Google rate limit: ждём {wait_time:.1f}с")
        await asyncio.sleep(wait_time)
    
    api_logger.info(f"ВЕБ-ПОИСК | Google (Lib): Начало поиска '{query}'")
    results = []

    try:
        def run_google():
            time.sleep(2.0)
            try:
                return list(google_search_sync(query, num_results=max_results * 2, advanced=True))
            except Exception as e:
                error_str = str(e)
                if "429" in error_str or "Too Many Requests" in error_str:
                    raise Exception("429_BLOCKED")
                raise

        loop = asyncio.get_running_loop()
        try:
            _google_last_request = time.time()
            google_results = await asyncio.wait_for(
                loop.run_in_executor(executor, run_google),
                timeout=25.0
            )
        except asyncio.TimeoutError:
            api_logger.warning(f"ВЕБ-ПОИСК | ✗ Google таймаут")
            return []
        except Exception as e:
            error_str = str(e)
            if "429_BLOCKED" in error_str or "429" in error_str or "Too Many Requests" in error_str:
                _google_blocked = True
                api_logger.warning(f"ВЕБ-ПОИСК | ✗ Google заблокирован (429), пропускаем до следующего запуска")
                return []
            raise

        for r in google_results:
            results.append({
                "title": r.title,
                "url": r.url,
                "snippet": r.description,
                "domain": urlparse(r.url).netloc
            })
        
        clean_results = filter_results(results, query)
        results = clean_results

        if results:
            elapsed = time.time() - start_time
            api_logger.info(f"ВЕБ-ПОИСК | ✓ Google: найдено {len(results)} результатов за {elapsed:.2f}s")
            return results

    except Exception as e:
        error_str = str(e)
        if "429" in error_str or "Too Many Requests" in error_str:
            _google_blocked = True
            api_logger.warning(f"ВЕБ-ПОИСК | ✗ Google заблокирован (429), пропускаем до следующего запуска")
        else:
            api_logger.warning(f"ВЕБ-ПОИСК | ✗ Google ошибка: {error_str[:100]}")

    return []

async def yandex_search(query: str, max_results: int = 20, target_type: str = "other") -> List[Dict]:
    import time
    start_time = time.time()
    api_logger.info(f"ВЕБ-ПОИСК | Yandex: Начало поиска '{query}'")
    results = []
    
    search_query = query
    if target_type == "nickname":
        search_query = f'"{query}" (site:vk.com OR site:habr.com OR site:pikabu.ru OR site:ya.ru)'
        api_logger.info(f"ВЕБ-ПОИСК | Yandex: Используется поиск никнейма: {search_query}")
    
    try:
        proxy_manager = get_proxy_manager_instance()
        proxy_config = proxy_manager.get_proxy_for_request() if proxy_manager else None
        
        yandex_url = f"https://yandex.ru/search/?text={quote(search_query)}&lr=213"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7"
        }
        
        try:
            response = await get_with_retry(
                yandex_url,
                max_retries=2,
                timeout=15.0,
                proxies=proxy_config,
                headers=headers
            )
            if response and response.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(response.text, 'html.parser')
                
                result_items = soup.find_all('li', class_='serp-item') or soup.find_all('div', class_='serp-item')
                
                for item in result_items[:max_results]:
                    try:
                        title_elem = item.find('h2') or item.find('a', class_='link') or item.find('a')
                        if not title_elem:
                            continue
                        
                        title = title_elem.get_text(strip=True)
                        link = title_elem.get('href', '')
                        if not link:
                            link_elem = item.find('a')
                            if link_elem:
                                link = link_elem.get('href', '')
                        
                        snippet_elem = item.find('div', class_='text-container') or item.find('div', class_='text') or item.find('span')
                        snippet = snippet_elem.get_text(strip=True) if snippet_elem else ""
                        
                        if link.startswith('/url?url='):
                            from urllib.parse import parse_qs
                            parsed = parse_qs(link)
                            link = parsed.get('url', [link])[0]
                        
                        if link and title:
                            domain = urlparse(link).netloc if link else ""
                            item_result = {
                                "title": title,
                                "url": link,
                                "snippet": snippet[:200] if snippet else "",
                                "domain": domain,
                                "source": "yandex"
                            }
                            item_result = add_confidence_to_entity(item_result, "web_search", "web_result", {"multiple_sources": True})
                            results.append(item_result)
                    except Exception as e:
                        api_logger.debug(f"ВЕБ-ПОИСК | Yandex: Ошибка парсинга элемента: {str(e)[:50]}")
                        continue
                
                if results:
                    elapsed = time.time() - start_time
                    api_logger.info(f"ВЕБ-ПОИСК | ✓ Yandex: найдено {len(results)} результатов за {elapsed:.2f}s")
                    clean_results = filter_results(results, query, target_type)
                    return clean_results if clean_results else results
        except Exception as e:
            api_logger.warning(f"ВЕБ-ПОИСК | Yandex ошибка парсинга: {str(e)[:100]}")
                
    except Exception as e:
        api_logger.warning(f"ВЕБ-ПОИСК | ✗ Yandex ошибка: {str(e)[:100]}")
    
    return []

async def bing_search(query: str, max_results: int = 20, target_type: str = "other") -> List[Dict]:
    import time
    start_time = time.time()
    api_logger.info(f"ВЕБ-ПОИСК | Bing: Начало поиска '{query}'")
    results = []
    
    try:
        proxy_manager = get_proxy_manager_instance()
        proxy_config = proxy_manager.get_proxy_for_request() if proxy_manager else None
        
        bing_url = f"https://www.bing.com/search?q={quote(query)}&count={max_results}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9"
        }
        
        try:
            response = await get_with_retry(
                bing_url,
                max_retries=2,
                timeout=15.0,
                proxies=proxy_config,
                headers=headers
            )
            if response and response.status_code == 200:
                from bs4 import BeautifulSoup
                soup = BeautifulSoup(response.text, 'html.parser')
                
                result_items = soup.find_all('li', class_='b_algo') or soup.find_all('div', class_='b_algo')
                
                for item in result_items[:max_results]:
                    try:
                        title_elem = item.find('h2') or item.find('a')
                        if not title_elem:
                            continue
                        
                        title = title_elem.get_text(strip=True)
                        link = title_elem.get('href', '')
                        
                        snippet_elem = item.find('p') or item.find('div', class_='b_caption')
                        snippet = snippet_elem.get_text(strip=True) if snippet_elem else ""
                        
                        if link and title:
                            domain = urlparse(link).netloc if link else ""
                            item_result = {
                                "title": title,
                                "url": link,
                                "snippet": snippet[:200] if snippet else "",
                                "domain": domain,
                                "source": "bing"
                            }
                            item_result = add_confidence_to_entity(item_result, "web_search", "web_result", {"multiple_sources": True})
                            results.append(item_result)
                    except Exception as e:
                        api_logger.debug(f"ВЕБ-ПОИСК | Bing: Ошибка парсинга элемента: {str(e)[:50]}")
                        continue
                
                if results:
                    elapsed = time.time() - start_time
                    api_logger.info(f"ВЕБ-ПОИСК | ✓ Bing: найдено {len(results)} результатов за {elapsed:.2f}s")
                    clean_results = filter_results(results, query, target_type)
                    return clean_results if clean_results else results
        except Exception as e:
            api_logger.warning(f"ВЕБ-ПОИСК | Bing ошибка парсинга: {str(e)[:100]}")
                
    except Exception as e:
        api_logger.warning(f"ВЕБ-ПОИСК | ✗ Bing ошибка: {str(e)[:100]}")
    
    return []

async def github_user_direct_check(username: str) -> Optional[Dict]:
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            url = f"https://api.github.com/users/{username}"
            headers = {
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "OSINT-Toolkit/1.0"
            }
            
            response = await client.get(url, headers=headers)
            
            if response.status_code == 200:
                data = response.json()
                result = {
                    "title": f"{data.get('login', username)} on GitHub",
                    "url": data.get("html_url", f"https://github.com/{username}"),
                    "snippet": data.get("bio", "") or f"GitHub profile: {data.get('login', username)}",
                    "domain": "github.com",
                    "source": "github_api_direct",
                    "github_data": {
                        "login": data.get("login"),
                        "name": data.get("name"),
                        "bio": data.get("bio"),
                        "public_repos": data.get("public_repos", 0),
                        "followers": data.get("followers", 0),
                        "created_at": data.get("created_at")
                    }
                }
                result = add_confidence_to_entity(result, "github_api", "web_result", {"public_api": True, "direct_check": True})
                api_logger.info(f"GITHUB DIRECT | ✓ Пользователь {username} найден через API")
                return result
            elif response.status_code == 404:
                api_logger.debug(f"GITHUB DIRECT | Пользователь {username} не найден (404)")
                return None
            else:
                api_logger.debug(f"GITHUB DIRECT | Ошибка API для {username}: {response.status_code}")
                return None
    except Exception as e:
        api_logger.debug(f"GITHUB DIRECT | Ошибка проверки {username}: {str(e)[:50]}")
        return None

async def github_search(query: str, search_type: str = "repositories") -> List[Dict]:
    import asyncio
    import time
    start_time = time.time()
    api_logger.info(f"GITHUB | Начало поиска: '{query}' (тип: {search_type})")
    
    timeouts = [3.0, 5.0]
    for attempt, timeout in enumerate(timeouts, 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                url = f"https://api.github.com/search/{search_type}?q={quote(query)}&per_page=10"
                headers = {
                    "Accept": "application/vnd.github.v3+json",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
                }
                
                response = await client.get(url, headers=headers)
                
                if response.status_code == 200:
                    data = response.json()
                    results = []
                    
                    for item in data.get("items", [])[:10]:
                        if search_type == "repositories":
                            repo_data = {
                                "name": item.get("name"),
                                "full_name": item.get("full_name"),
                                "url": item.get("html_url"),
                                "description": item.get("description"),
                                "stars": item.get("stargazers_count"),
                                "language": item.get("language"),
                                "updated": item.get("updated_at")
                            }
                            repo_data = add_confidence_to_entity(repo_data, "github_api", "repository", {"public_api": True})
                            results.append(repo_data)
                        elif search_type == "users":
                            results.append({
                                "login": item.get("login"),
                                "url": item.get("html_url"),
                                "type": item.get("type"),
                                "repos": item.get("public_repos"),
                                "followers": item.get("followers")
                            })
                        elif search_type == "code":
                            results.append({
                                "name": item.get("name"),
                                "path": item.get("path"),
                                "url": item.get("html_url"),
                                "repository": item.get("repository", {}).get("full_name"),
                                "language": item.get("language")
                            })
                    
                    if results:
                        elapsed = time.time() - start_time
                        api_logger.info(f"GITHUB | ✓ Найдено {len(results)} результатов за {elapsed:.2f}s")
                        return results
                    else:
                        api_logger.info(f"GITHUB | 0 результатов")
                        return []
                        
        except Exception as e:
            api_logger.warning(f"GITHUB | Ошибка: {str(e)[:50]}")
            continue
            
    return []

async def pastebin_search(query: str) -> List[Dict]:
    import time
    start_time = time.time()
    api_logger.info(f"PASTEBIN | Начало поиска: '{query}'")
    
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            url = f"https://psbdmp.ws/api/v3/search/{quote(query)}"
            response = await client.get(url)
            
            if response.status_code == 200:
                data = response.json()
                results = []
                for item in data.get("data", [])[:10]:
                    results.append({
                        "id": item.get("id"),
                        "title": item.get("title"),
                        "url": f"https://pastebin.com/{item.get('id')}",
                        "date": item.get("date"),
                        "size": item.get("size")
                    })
                
                elapsed = time.time() - start_time
                api_logger.info(f"PASTEBIN | ✓ Найдено {len(results)} записей за {elapsed:.2f}s")
                return results
    except Exception as e:
        api_logger.warning(f"PASTEBIN | Ошибка: {str(e)[:50]}")
    
    return []

async def social_search(username: str) -> Dict:
    import time
    start_time = time.time()
    api_logger.info(f"СОЦСЕТИ | Начало поиска аккаунта: '{username}'")
    
    sites = {
        "GitHub": {
            "url": f"https://github.com/{username}",
            "check": lambda r: r.status_code == 200 and "Not Found" not in r.text
        },
        "VK": {
            "url": f"https://vk.com/{username}",
            "check": lambda r: r.status_code == 200 and "Ошибка" not in r.text and "error" not in r.text.lower()
        },
        "Twitter": {
            "url": f"https://nitter.net/{username}", 
            "check": lambda r: r.status_code == 200 and "User not found" not in r.text
        },
        "Instagram": {
            "url": f"https://www.instagram.com/{username}/",
            "check": lambda r: r.status_code == 200 and "Sorry, this page isn't available" not in r.text
        },
        "Telegram": {
            "url": f"https://t.me/{username}",
            "check": lambda r: r.status_code == 200 and "tgme_page_title" in r.text
        },
        "Reddit": {
            "url": f"https://www.reddit.com/user/{username}",
            "check": lambda r: r.status_code == 200 and "Sorry, nobody on Reddit goes by that name" not in r.text
        },
        "Pinterest": {
            "url": f"https://www.pinterest.com/{username}/",
            "check": lambda r: r.status_code == 200 and "We couldn't find that page" not in r.text
        },
        "Steam": {
            "url": f"https://steamcommunity.com/id/{username}",
            "check": lambda r: r.status_code == 200 and "The specified profile could not be found" not in r.text
        }
    }
    
    results = {}
    
    async def check_site(site_name, config):
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=True) as client:
                headers = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36"
                }
                response = await client.get(config["url"], headers=headers)
                exists = config["check"](response)
                
                site_data = {
                    "url": config["url"],
                    "exists": exists,
                    "status": response.status_code
                }
                site_data = add_confidence_to_entity(site_data, "social_check", "username", {"verified": exists})
                return site_name, site_data
        except Exception as e:
            return site_name, {"url": config["url"], "exists": False, "error": str(e)}

    tasks = [check_site(name, conf) for name, conf in sites.items()]
    site_results = await asyncio.gather(*tasks)
    
    found_count = 0
    for site, data in site_results:
        results[site] = data
        if data["exists"]:
            found_count += 1
            
    elapsed = time.time() - start_time
    api_logger.info(f"СОЦСЕТИ | ✓ Поиск завершён: найдено {found_count} аккаунтов за {elapsed:.2f}s")
    
    return {"username": username, "results": results}

async def shodan_search(query: str, api_key: str = "") -> Dict:
    return {"error": "Not implemented"}

def detect_target_type(target: str) -> str:
    """
    Определяет тип цели: nickname, domain, name, email, phone, other
    """
    target_clean = target.strip()
    
    # Email
    if "@" in target_clean and "." in target_clean:
        return "email"
    
    # Phone (цифры, +, пробелы, скобки)
    phone_chars = set(target_clean.replace("+", "").replace("-", "").replace(" ", "").replace("(", "").replace(")", ""))
    if phone_chars and phone_chars.issubset(set("0123456789")) and len(phone_chars) >= 7:
        return "phone"
    
    # Domain (есть точка, нет пробелов, не начинается с цифры)
    if "." in target_clean and " " not in target_clean and not target_clean[0].isdigit():
        # Проверяем, что это не путь или email
        if "/" not in target_clean and "@" not in target_clean:
            # Простые проверки на домен
            if any(tld in target_clean.lower() for tld in [".com", ".org", ".net", ".ru", ".io", ".dev", ".github"]):
                return "domain"
            # Если есть точка и нет спецсимволов - возможно домен
            if target_clean.count(".") == 1 and target_clean.replace(".", "").replace("-", "").isalnum():
                return "domain"
    
    # Имя (с пробелами, заглавные буквы, возможно фамилия)
    if " " in target_clean:
        words = target_clean.split()
        if len(words) >= 2:
            # Если слова начинаются с заглавных - похоже на имя
            if all(w and w[0].isupper() for w in words if w):
                return "name"
    
    # Никнейм (всё остальное - обычно это никнейм)
    # Никнейм обычно: без пробелов, может содержать цифры, буквы, подчеркивания
    if " " not in target_clean and len(target_clean) > 2:
        return "nickname"
    
    return "other"

def get_fallback_dorks(target: str, target_type: str) -> List[str]:
    """Возвращает базовую стратегию поиска (fallback)."""
    dorks = []
    
    if target_type == "domain":
        dorks.append(f'site:{target} filetype:pdf')
        dorks.append(f'site:{target} (intitle:"index of" | inurl:admin)')
        dorks.append(f'"{target}" inurl:(report | policy | terms)')
        dorks.append(f'site:pastebin.com "{target}"')
        dorks.append(f'site:github.com "{target}"')
    elif target_type == "nickname":
        dorks.append(f'"{target}" site:github.com')
        dorks.append(f'"{target}" (site:twitter.com OR site:x.com)')
        dorks.append(f'"{target}" (site:instagram.com OR site:facebook.com OR site:vk.com)')
        dorks.append(f'"{target}" (site:reddit.com OR site:linkedin.com OR site:telegram.org)')
        dorks.append(f'"{target}" site:pastebin.com')
        dorks.append(f'"{target}" (site:stackoverflow.com OR site:dev.to OR site:medium.com)')
        dorks.append(f'"{target}" -site:news.* -site:*.news -news -article -blog -wikipedia')
    elif target_type == "name":
        dorks.append(f'"{target}" site:linkedin.com')
        dorks.append(f'"{target}" (site:twitter.com OR site:x.com)')
        dorks.append(f'"{target}" site:github.com')
        dorks.append(f'"{target}" (site:facebook.com OR site:vk.com)')
    elif target_type == "email":
        dorks.append(f'"{target}" site:pastebin.com')
        dorks.append(f'"{target}" site:github.com')
        dorks.append(f'"{target}" filetype:txt OR filetype:csv')
    else:
        dorks.append(f'"{target}" site:github.com')
        dorks.append(f'"{target}" site:pastebin.com')
    
    return dorks

async def collect_osint_data(target: str, search_types: List[str], wayback_years: int = 2, wayback_enabled: bool = True) -> Dict:
    import time
    start_time = time.time()
    
    # Определяем тип цели
    target_type = detect_target_type(target)
    
    collected = {
        "target": target,
        "target_type": target_type,
        "web_results": [],
        "github": [],
        "pastebin": [],
        "social": {},
        "wayback": [],
        "connections": None,
        "summary": "",
        "stats": {
            "web_found": 0,
            "github_found": 0,
            "pastebin_found": 0,
            "social_found": 0,
            "wayback_found": 0,
            "connections_found": 0
        }
    }
    
    api_logger.info(f"OSINT COLLECT | Старт для: {target} (тип: {target_type})")
    print(f"\n{'='*80}")
    print(f"[OSINT COLLECT] Начало сбора данных для: {target} (тип: {target_type})")
    print(f"{'='*80}\n")
    
    api_logger.info(f"OSINT COLLECT | Начинаю параллельный сбор данных из {len(search_types)} источников...")
    print(f"[OSINT COLLECT] Начинаю параллельный сбор данных из {len(search_types)} источников...")
    
    async def web_wrapper():
        try:
            from advanced_search import FullCycleSearch
            api_logger.info(f"OSINT COLLECT | [Full Cycle] Использование многоступенчатого поиска для {target}")
            print(f"[OSINT COLLECT] Использование многоступенчатого поиска (Full Cycle)...")
            
            full_cycle = FullCycleSearch(target, target_type, time_limit=None)
            cycle_result = await full_cycle.execute()
            
            all_results = cycle_result.get("final_results", [])
            
            validated = cycle_result.get("validated", {})
            if validated:
                for data_type, data_info in validated.items():
                    if data_info.get("valid") and data_info.get("value"):
                        all_results.append({
                            "title": f"Валидированные данные: {data_type}",
                            "url": "",
                            "snippet": f"{data_type}: {data_info['value']} (уверенность: {data_info['confidence']:.0%}, источников: {data_info['sources']})",
                            "domain": "validated",
                            "source": "full_cycle",
                            "validated": True,
                            "data_type": data_type,
                            "value": data_info["value"],
                            "confidence": data_info["confidence"]
                        })
            
            if all_results:
                api_logger.info(f"OSINT COLLECT | [Full Cycle] Найдено {len(all_results)} результатов")
                print(f"[OSINT COLLECT] [Full Cycle] Найдено {len(all_results)} результатов за {cycle_result.get('elapsed_time', 0):.2f}s")
                seen_urls = set()
                unique_results = []
                for item in all_results:
                    url = item.get('url', '')
                    if url and url not in seen_urls:
                        seen_urls.add(url)
                        unique_results.append(item)
                    elif not url:
                        unique_results.append(item)
                
                return unique_results
        except ImportError:
            api_logger.warning(f"OSINT COLLECT | advanced_search недоступен, используем стандартный поиск")
        except Exception as e:
            api_logger.warning(f"OSINT COLLECT | Ошибка Full Cycle: {str(e)[:100]}, используем стандартный поиск")
        
        dorks = get_fallback_dorks(target, target_type)
        all_results = []
        seen_urls = set()
        
        search_engine = get_search_engine(use_cache=True, use_proxy=True)
        
        async def process_dork(i, dork):
            base_filters = " -site:coupon.* -site:*.coupon -coupon -casino -xxx"
            safe_dork = dork + base_filters
            
            api_logger.info(f"OSINT COLLECT | [Web {i+1}/{len(dorks)}] Dork: {safe_dork}")
            
            region = "ru-ru" if target_type == "nickname" else "wt-wt"
            engines = ["duckduckgo", "yandex", "google", "bing"]
            
            if i >= 3:
                engines = ["duckduckgo", "yandex"]
            elif i >= 2:
                engines = ["duckduckgo", "yandex", "google"]
            
            res = await search_engine.search(
                safe_dork,
                max_results=20,
                target_type=target_type,
                region=region,
                engines=engines
            )
            
            return res if res else []
        
        chunk_size = 5
        total_dorks = len(dorks)
        print(f"[WEB SEARCH] Обработка {total_dorks} dorks группами по {chunk_size}...")
        for chunk_start in range(0, len(dorks), chunk_size):
            chunk_dorks = dorks[chunk_start:chunk_start + chunk_size]
            current_chunk = (chunk_start // chunk_size) + 1
            total_chunks = (total_dorks + chunk_size - 1) // chunk_size
            print(f"[WEB SEARCH] Группа {current_chunk}/{total_chunks} ({len(chunk_dorks)} dorks)...")
            chunk_tasks = [process_dork(chunk_start + i, dork) for i, dork in enumerate(chunk_dorks)]
            chunk_results = await asyncio.gather(*chunk_tasks, return_exceptions=True)
            
            for result_list in chunk_results:
                if isinstance(result_list, Exception):
                    continue
                for item in result_list:
                    if item.get('url') and item['url'] not in seen_urls:
                        all_results.append(item)
                        seen_urls.add(item['url'])
                
        all_results = filter_results(all_results, target, target_type)
        
        if not all_results and target_type == "nickname":
            api_logger.info(f"OSINT COLLECT | Веб-поиск пуст, проверяю GitHub напрямую для {target}...")
            github_user = await github_user_direct_check(target)
            if github_user:
                all_results.append(github_user)
                api_logger.info(f"OSINT COLLECT | GitHub direct: найден профиль {target}")
        
        return all_results
        
    execution_list = []
    
    async def run_tagged(tag, coro):
        return tag, await coro

    if "web" in search_types:
        execution_list.append(run_tagged("web", web_wrapper()))
        
    if "github" in search_types:
        execution_list.append(run_tagged("github", github_search(target)))
        
    if "pastebin" in search_types:
        execution_list.append(run_tagged("pastebin", pastebin_search(target)))
        
    if "social" in search_types:
        execution_list.append(run_tagged("social", social_search(target)))
        
        if target_type in ["nickname", "name"]:
            api_logger.info(f"OSINT COLLECT | Запуск Maigret для {target} (тип: {target_type})")
            async def maigret_wrapper():
                try:
                    from people_osint import username_osint
                    api_logger.info(f"OSINT COLLECT | Maigret: начало поиска для {target}")
                    result = await username_osint(target, use_maigret=True, use_github_email=False)
                    total = result.get("total_profiles", 0)
                    api_logger.info(f"OSINT COLLECT | Maigret: завершен для {target}, найдено {total} профилей")
                    return result
                except Exception as e:
                    api_logger.warning(f"OSINT COLLECT | Ошибка Maigret: {str(e)[:100]}", exc_info=True)
                    return {"username": target, "maigret": {}, "total_profiles": 0}
            execution_list.append(run_tagged("maigret", maigret_wrapper()))
        else:
            api_logger.info(f"OSINT COLLECT | Maigret пропущен для {target} (тип: {target_type}, нужен nickname или name)")

    results = await asyncio.gather(*execution_list)
    
    web_data_temp = None
    social_data_temp = None
    maigret_data_temp = None
    
    for tag, data in results:
        if tag == "web":
            web_data_temp = data
            collected["web_results"] = data
            collected["stats"]["web_found"] = len(data)
        elif tag == "social":
            social_data_temp = data
        elif tag == "maigret":
            maigret_data_temp = data
    
    if maigret_data_temp and target_type in ["nickname", "name"]:
        maigret_results = maigret_data_temp.get("maigret", {}).get("results", {})
        total_maigret = maigret_data_temp.get("total_profiles", 0)
        
        if social_data_temp and isinstance(social_data_temp, dict):
            if "results" not in social_data_temp:
                social_data_temp["results"] = {}
            
            for site, site_data in maigret_results.items():
                if site_data.get("exists"):
                    if site not in social_data_temp["results"]:
                        social_data_temp["results"][site] = site_data
                    elif not social_data_temp["results"][site].get("exists"):
                        social_data_temp["results"][site] = site_data
            
            api_logger.info(f"OSINT COLLECT | Maigret: найдено {total_maigret} профилей, объединено с social")
        elif total_maigret > 0:
            social_data_temp = {
                "username": target,
                "results": maigret_results
            }
            api_logger.info(f"OSINT COLLECT | Maigret: найдено {total_maigret} профилей")
    
    if target_type in ["nickname", "name"] and web_data_temp:
        api_logger.info(f"OSINT COLLECT | Анализ связей для {target}...")
        try:
            connections_data = await analyze_connections(target, web_data_temp, limit_urls=8)
            collected["connections"] = connections_data
            collected["stats"]["connections_found"] = len(connections_data.get('potential_connections', []))
            api_logger.info(f"OSINT COLLECT | Найдено {collected['stats']['connections_found']} потенциальных связей")
        except Exception as e:
            api_logger.warning(f"OSINT COLLECT | Ошибка анализа связей: {str(e)[:100]}")
            collected["connections"] = None
    
    async def process_github_repos(repos):
        async def analyze_repo(repo):
            if repo.get("url"):
                try:
                    analysis = await analyze_github_repo(repo["url"])
                    if "error" not in analysis:
                        repo["analysis"] = analysis
                except Exception as e:
                    api_logger.warning(f"OSINT COLLECT | Ошибка анализа GitHub {repo.get('url', '')}: {str(e)[:50]}")
            return repo
        
        return await asyncio.gather(*[analyze_repo(repo) for repo in repos], return_exceptions=True)
    
    urls_to_check = []
    
    for tag, data in results:
        if tag == "github":
            enriched_repos_list = await process_github_repos(data)
            enriched_repos = []
            for repo_or_exc in enriched_repos_list:
                if isinstance(repo_or_exc, Exception):
                    continue
                enriched_repos.append(repo_or_exc)
            
            collected["github"] = enriched_repos
            collected["stats"]["github_found"] = len(data)
        elif tag == "pastebin":
            collected["pastebin"] = data
            collected["stats"]["pastebin_found"] = len(data)
        elif tag == "social":
            collected["social"] = social_data_temp if social_data_temp else data
            found = sum(1 for r in collected["social"].get("results", {}).values() if r.get("exists"))
            collected["stats"]["social_found"] = found
        elif tag == "web":
            for item in data[:5]:
                if item.get('url'):
                    urls_to_check.append(item['url'])
    
    async def process_enrich_social():
        social_data = collected.get("social", {})
        if social_data:
            try:
                from social_parser import enrich_social_results
                enriched = await enrich_social_results(social_data)
                collected["social"] = enriched
                return enriched
            except Exception as e:
                api_logger.warning(f"OSINT COLLECT | Ошибка обогащения соцсетей: {str(e)[:100]}")
        return None
    
    enriched_social = await process_enrich_social()
    
    if enriched_social:
        for site, site_data in enriched_social.get("results", {}).items():
            if site_data.get("exists") and site_data.get("url"):
                urls_to_check.append(site_data["url"])
    
    if urls_to_check and wayback_enabled:
        api_logger.info(f"OSINT COLLECT | Проверка {len(urls_to_check)} URL в Wayback Machine (период: {wayback_years} лет)...")
        print(f"[WAYBACK] Проверка {len(urls_to_check)} URL за {wayback_years} лет (таймаут 30s на URL)...")
        wayback_results = []
        wayback_tasks = [wayback_search(url, years=wayback_years, max_snapshots=3) for url in urls_to_check[:5]]
        try:
            wayback_data_list = await asyncio.gather(*wayback_tasks, return_exceptions=True)
        except Exception as e:
            api_logger.warning(f"OSINT COLLECT | Ошибка Wayback Machine: {str(e)}")
            print(f"[WAYBACK] ✗ Ошибка: {str(e)}")
            wayback_data_list = []
        
        for wayback_data in wayback_data_list:
            if isinstance(wayback_data, Exception):
                continue
            wayback_results.extend(wayback_data)
        
        collected["wayback"] = wayback_results
        collected["stats"]["wayback_found"] = len(wayback_results)
        print(f"[WAYBACK] ✓ Найдено {len(wayback_results)} исторических версий")
    else:
        if not wayback_enabled:
            print(f"[WAYBACK] Пропущено (отключено в настройках)")
        collected["wayback"] = []
        collected["stats"]["wayback_found"] = 0

    total_time = time.time() - start_time
    total_found = sum(collected["stats"].values())
    print(f"\n{'='*80}")
    print(f"[OSINT COLLECT] ✓ Завершено за {total_time:.2f}s")
    print(f"[OSINT COLLECT] Найдено: веб={collected['stats']['web_found']}, github={collected['stats']['github_found']}, social={collected['stats']['social_found']}, pastebin={collected['stats']['pastebin_found']}")
    print(f"{'='*80}\n")
    api_logger.info(f"OSINT COLLECT | Завершено. Найдено всего: {total_found}. Время: {total_time:.2f}s")
    
    return collected
