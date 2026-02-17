
import asyncio
import time
from typing import Dict, List, Optional
from urllib.parse import urlparse, quote
from utils.logger import api_logger
from utils.http_client import get_with_retry
from utils.proxy_manager import get_proxy_manager
from web_search.search_filter import filter_results
from web_search.search_cache import get_search_cache
from utils.confidence_scorer import add_confidence_to_entity
from ddgs import DDGS
from googlesearch import search as google_search_sync
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup

executor = ThreadPoolExecutor(max_workers=3)


class MultiSearchEngine:
    
    def __init__(self, use_cache: bool = True, use_proxy: bool = True):
        self.use_cache = use_cache
        self.use_proxy = use_proxy
        self.cache = get_search_cache() if use_cache else None
        self.proxy_manager = get_proxy_manager() if use_proxy else None
        self._google_last_request = 0
        self._google_blocked = False
        self._google_request_delay = 7.0
    
    async def search_duckduckgo(
        self,
        query: str,
        max_results: int = 50,
        target_type: str = "other",
        region: str = "wt-wt"
    ) -> List[Dict]:
        start_time = time.time()
        api_logger.info(f"SEARCH ENGINE | DuckDuckGo: '{query}' (регион: {region})")
        
        if self.use_cache and self.cache:
            cached = self.cache.get(query, target_type, region)
            if cached is not None:
                api_logger.info(f"SEARCH ENGINE | DuckDuckGo: найдено в кэше ({len(cached)} результатов)")
                return cached
        
        results = []
        search_query = query
        search_region = region
        
        if target_type == "nickname":
            search_query = f'"{query}"'
            if region == "wt-wt":
                search_region = "ru-ru"
        
        try:
            def run_ddg():
                ddg_res = []
                with DDGS() as ddgs:
                    backends = ["api", "html", "lite"]
                    for backend in backends:
                        try:
                            if backend != "api":
                                time.sleep(1)
                            ddg_res = list(
                                ddgs.text(
                                    search_query,
                                    region=search_region,
                                    safesearch="off",
                                    backend=backend,
                                    max_results=max_results * 2
                                )
                            )
                            if ddg_res:
                                api_logger.debug(f"SEARCH ENGINE | DuckDuckGo {backend}: {len(ddg_res)} результатов")
                                break
                        except Exception as e:
                            api_logger.debug(f"SEARCH ENGINE | DuckDuckGo {backend} ошибка: {str(e)[:50]}")
                return ddg_res
            
            loop = asyncio.get_running_loop()
            ddg_results = await loop.run_in_executor(executor, run_ddg)
            
            for r in ddg_results:
                link = r.get('href', '')
                if not link:
                    continue
                
                item = {
                    "title": r.get('title', ''),
                    "url": link,
                    "snippet": r.get('body', ''),
                    "domain": urlparse(link).netloc
                }
                item = add_confidence_to_entity(item, "web_search", "web_result", {"multiple_sources": True})
                results.append(item)
            
            results = filter_results(results, query, target_type)
            
            if self.use_cache and self.cache and results:
                self.cache.set(query, results, target_type, region)
            
            elapsed = time.time() - start_time
            api_logger.info(f"SEARCH ENGINE | ✓ DuckDuckGo: {len(results)} результатов за {elapsed:.2f}s")
            return results
            
        except Exception as e:
            api_logger.warning(f"SEARCH ENGINE | ✗ DuckDuckGo ошибка: {str(e)[:100]}")
            return []
    
    async def search_yandex(
        self,
        query: str,
        max_results: int = 20,
        target_type: str = "other"
    ) -> List[Dict]:
        start_time = time.time()
        api_logger.info(f"SEARCH ENGINE | Yandex: '{query}'")
        
        results = []
        search_query = query
        if target_type == "nickname":
            search_query = f'"{query}" (site:vk.com OR site:habr.com OR site:pikabu.ru OR site:ya.ru)'
        
        try:
            proxy_config = None
            if self.use_proxy and self.proxy_manager:
                proxy_config = self.proxy_manager.get_proxy_for_request()
            
            yandex_url = f"https://yandex.ru/search/?text={quote(search_query)}&lr=213"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7"
            }
            
            response = await get_with_retry(
                yandex_url,
                max_retries=2,
                timeout=15.0,
                proxies=proxy_config,
                headers=headers
            )
            
            if response and response.status_code == 200:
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
                        
                        snippet_elem = item.find('div', class_='text-container') or item.find('div', class_='text')
                        snippet = snippet_elem.get_text(strip=True) if snippet_elem else ""
                        
                        if link.startswith('/url?url='):
                            from urllib.parse import parse_qs
                            parsed = parse_qs(link)
                            link = parsed.get('url', [link])[0]
                        
                        if link and title:
                            item_result = {
                                "title": title,
                                "url": link,
                                "snippet": snippet[:200] if snippet else "",
                                "domain": urlparse(link).netloc if link else "",
                                "source": "yandex"
                            }
                            item_result = add_confidence_to_entity(
                                item_result, "web_search", "web_result", {"multiple_sources": True}
                            )
                            results.append(item_result)
                    except Exception as e:
                        api_logger.debug(f"SEARCH ENGINE | Yandex: ошибка парсинга элемента: {str(e)[:50]}")
                        continue
                
                results = filter_results(results, query, target_type)
                
                elapsed = time.time() - start_time
                api_logger.info(f"SEARCH ENGINE | ✓ Yandex: {len(results)} результатов за {elapsed:.2f}s")
                return results
                
        except Exception as e:
            api_logger.warning(f"SEARCH ENGINE | ✗ Yandex ошибка: {str(e)[:100]}")
        
        return []
    
    async def search_google(
        self,
        query: str,
        max_results: int = 20
    ) -> List[Dict]:
        if self._google_blocked:
            api_logger.info(f"SEARCH ENGINE | Google пропущен (заблокирован)")
            return []
        
        start_time = time.time()
        current_time = time.time()
        
        time_since_last = current_time - self._google_last_request
        if time_since_last < self._google_request_delay:
            wait_time = self._google_request_delay - time_since_last
            api_logger.info(f"SEARCH ENGINE | Google rate limit: ждём {wait_time:.1f}с")
            await asyncio.sleep(wait_time)
        
        api_logger.info(f"SEARCH ENGINE | Google: '{query}'")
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
                self._google_last_request = time.time()
                google_results = await asyncio.wait_for(
                    loop.run_in_executor(executor, run_google),
                    timeout=25.0
                )
            except asyncio.TimeoutError:
                api_logger.warning(f"SEARCH ENGINE | ✗ Google таймаут")
                return []
            except Exception as e:
                error_str = str(e)
                if "429_BLOCKED" in error_str or "429" in error_str:
                    self._google_blocked = True
                    api_logger.warning(f"SEARCH ENGINE | ✗ Google заблокирован (429)")
                    return []
                raise
            
            for r in google_results:
                results.append({
                    "title": r.title,
                    "url": r.url,
                    "snippet": r.description,
                    "domain": urlparse(r.url).netloc
                })
            
            results = filter_results(results, query)
            
            elapsed = time.time() - start_time
            api_logger.info(f"SEARCH ENGINE | ✓ Google: {len(results)} результатов за {elapsed:.2f}s")
            return results
            
        except Exception as e:
            error_str = str(e)
            if "429" in error_str or "Too Many Requests" in error_str:
                self._google_blocked = True
                api_logger.warning(f"SEARCH ENGINE | ✗ Google заблокирован (429)")
            else:
                api_logger.warning(f"SEARCH ENGINE | ✗ Google ошибка: {error_str[:100]}")
        
        return []
    
    async def search_bing(
        self,
        query: str,
        max_results: int = 20,
        target_type: str = "other"
    ) -> List[Dict]:
        start_time = time.time()
        api_logger.info(f"SEARCH ENGINE | Bing: '{query}'")
        results = []
        
        try:
            proxy_config = None
            if self.use_proxy and self.proxy_manager:
                proxy_config = self.proxy_manager.get_proxy_for_request()
            
            bing_url = f"https://www.bing.com/search?q={quote(query)}&count={max_results}"
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9"
            }
            
            response = await get_with_retry(
                bing_url,
                max_retries=2,
                timeout=15.0,
                proxies=proxy_config,
                headers=headers
            )
            
            if response and response.status_code == 200:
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
                            item_result = {
                                "title": title,
                                "url": link,
                                "snippet": snippet[:200] if snippet else "",
                                "domain": urlparse(link).netloc if link else "",
                                "source": "bing"
                            }
                            item_result = add_confidence_to_entity(
                                item_result, "web_search", "web_result", {"multiple_sources": True}
                            )
                            results.append(item_result)
                    except Exception as e:
                        api_logger.debug(f"SEARCH ENGINE | Bing: ошибка парсинга элемента: {str(e)[:50]}")
                        continue
                
                results = filter_results(results, query, target_type)
                
                elapsed = time.time() - start_time
                api_logger.info(f"SEARCH ENGINE | ✓ Bing: {len(results)} результатов за {elapsed:.2f}s")
                return results
                
        except Exception as e:
            api_logger.warning(f"SEARCH ENGINE | ✗ Bing ошибка: {str(e)[:100]}")
        
        return []
    
    async def search(
        self,
        query: str,
        max_results: int = 20,
        target_type: str = "other",
        region: str = "wt-wt",
        engines: Optional[List[str]] = None
    ) -> List[Dict]:
        if engines is None:
            engines = ["duckduckgo", "yandex", "google", "bing"]
        
        all_results = []
        seen_urls = set()
        
        if "duckduckgo" in engines:
            ddg_results = await self.search_duckduckgo(query, max_results, target_type, region)
            for r in ddg_results:
                url = r.get('url', '')
                if url and url not in seen_urls:
                    all_results.append(r)
                    seen_urls.add(url)
        
        if len(all_results) >= max_results:
            return all_results[:max_results]
        
        if "yandex" in engines and target_type in ["nickname", "name"]:
            yandex_results = await self.search_yandex(query, max_results, target_type)
            for r in yandex_results:
                url = r.get('url', '')
                if url and url not in seen_urls:
                    all_results.append(r)
                    seen_urls.add(url)
        
        if len(all_results) >= max_results:
            return all_results[:max_results]
        
        if "google" in engines:
            google_results = await self.search_google(query, max_results)
            for r in google_results:
                url = r.get('url', '')
                if url and url not in seen_urls:
                    all_results.append(r)
                    seen_urls.add(url)
        
        if len(all_results) >= max_results:
            return all_results[:max_results]
        
        if "bing" in engines:
            bing_results = await self.search_bing(query, max_results, target_type)
            for r in bing_results:
                url = r.get('url', '')
                if url and url not in seen_urls:
                    all_results.append(r)
                    seen_urls.add(url)
        
        return all_results[:max_results]


_global_search_engine: Optional[MultiSearchEngine] = None


def get_search_engine(use_cache: bool = True, use_proxy: bool = True) -> MultiSearchEngine:
    global _global_search_engine
    if _global_search_engine is None:
        _global_search_engine = MultiSearchEngine(use_cache=use_cache, use_proxy=use_proxy)
    return _global_search_engine
