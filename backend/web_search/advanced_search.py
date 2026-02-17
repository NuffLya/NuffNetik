

import asyncio
import time
import random
from typing import Dict, List, Optional, Set, Tuple
from collections import defaultdict
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
import re


USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/119.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:121.0) Gecko/20100101 Firefox/121.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15"
]


def get_random_ua() -> str:
    return random.choice(USER_AGENTS)


def get_base_headers() -> Dict[str, str]:
    return {
        'User-Agent': get_random_ua(),
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
        'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1',
        'Sec-Fetch-Dest': 'document',
        'Sec-Fetch-Mode': 'navigate',
        'Sec-Fetch-Site': 'none'
    }


async def get_with_retry(
    url: str,
    max_retries: int = 3,
    delay: float = 2.0,
    timeout: float = 15.0,
    proxy: Optional[str] = None
) -> Optional[httpx.Response]:
    headers = get_base_headers()
    
    for attempt in range(max_retries):
        try:
            client_kwargs = {
                "timeout": timeout,
                "follow_redirects": True,
                "headers": headers
            }
            
            if proxy:
                from proxy_manager import get_proxy_manager
                proxy_manager = get_proxy_manager()
                proxy_config = proxy_manager.get_proxy_config(proxy)
                if proxy_config:
                    client_kwargs["proxies"] = proxy_config
            
            async with httpx.AsyncClient(**client_kwargs) as client:
                response = await client.get(url)
                
                if response.status_code == 200:
                    return response
                
                if response.status_code in [403, 429]:
                    api_logger.warning(f"ADVANCED SEARCH | {url}: {response.status_code} на попытке {attempt + 1}, ротация headers")
                    headers['User-Agent'] = get_random_ua()
                    if attempt < max_retries - 1:
                        await asyncio.sleep(delay * (attempt + 1))
                        continue
                
                api_logger.debug(f"ADVANCED SEARCH | {url}: статус {response.status_code}")
                return None
                
        except httpx.TimeoutException:
            api_logger.debug(f"ADVANCED SEARCH | {url}: таймаут на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
        except Exception as e:
            api_logger.debug(f"ADVANCED SEARCH | {url}: ошибка {str(e)[:100]} на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
    
    return None


def validate_multisource(data_list: List[str], min_sources: int = 3) -> Tuple[bool, float]:

    if not data_list or len(data_list) < 2:
        return False, 0.0
    
    unique_values = set(data_list)
    if len(unique_values) <= 1:
        return len(data_list) >= min_sources, min(1.0, len(data_list) / min_sources)
    
    value_counts = defaultdict(int)
    for value in data_list:
        value_counts[value] += 1
    
    max_count = max(value_counts.values())
    max_value = max(value_counts, key=value_counts.get)
    
    if max_count >= min_sources:
        confidence = min(1.0, max_count / len(data_list))
        return True, confidence
    
    if len(data_list) >= min_sources * 2:
        confidence = max_count / len(data_list)
        return confidence >= 0.5, confidence
    
    return False, max_count / len(data_list) if data_list else 0.0


def generate_advanced_dorks(target: str, target_type: str, context: Optional[str] = None) -> List[str]:
    dorks = []
    
    if target_type == "phone":
        dorks.extend([
            f'intext:"{target}" site:vk.com OR site:ok.ru OR site:avito.ru',
            f'intext:"{target}" filetype:txt OR filetype:csv',
            f'intext:"{target}" site:pastebin.com OR site:github.com',
            f'"{target}" "адрес" site:infobel.com',
            f'"{target}" "фио" site:*.ru'
        ])
    elif target_type == "nickname":
        dorks.extend([
            f'intext:"{target}" site:vk.com OR site:ok.ru OR site:github.com',
            f'intext:"{target}" site:reddit.com OR site:linkedin.com',
            f'"{target}" filetype:txt "leak"',
            f'"{target}" site:pastebin.com OR site:ghostproject.fr',
            f'"{target}" site:tgstat.com OR site:lyzem.com'
        ])
    elif target_type == "name":
        dorks.extend([
            f'"{target}" site:linkedin.com OR site:vk.com',
            f'"{target}" filetype:pdf site:gov.ru',
            f'"{target}" site:sudact.ru OR site:fssprus.ru',
            f'"{target}" site:nalog.ru OR site:fedresurs.ru',
            f'"{target}" "долги" OR "наследство" site:notariat.ru'
        ])
    elif target_type == "email":
        dorks.extend([
            f'"{target}" site:pastebin.com OR site:github.com',
            f'"{target}" filetype:txt OR filetype:csv',
            f'"{target}" "leak" site:leakedsource.ru',
            f'"{target}" site:forum.* OR site:blog.*'
        ])
    
    if context:
        if "родственники" in context.lower() or "родители" in context.lower():
            dorks.extend([
                f'"{context}" "{target}" site:vk.com',
                f'"{context}" "{target}" site:ok.ru'
            ])
    
    return dorks


async def search_relatives(
    surname: str,
    city: Optional[str] = None,
    age_range: Optional[Tuple[int, int]] = None
) -> List[Dict]:
    relatives = []
    
    if not surname:
        return relatives
    
    dork_parts = [f'"{surname}"']
    if city:
        dork_parts.append(f'"{city}"')
    if age_range:
        age_from, age_to = age_range
        dork_parts.append(f'"возраст {age_from}-{age_to}"')
    
    dork = " ".join(dork_parts) + " site:vk.com OR site:ok.ru"
    
    api_logger.info(f"ADVANCED SEARCH | Поиск родственников: {dork}")
    
    try:
        from web_search import duckduckgo_search
        results = await duckduckgo_search(dork, max_results=20, target_type="name")
        
        for result in results:
            relatives.append({
                "name": result.get("title", ""),
                "url": result.get("url", ""),
                "snippet": result.get("snippet", ""),
                "source": result.get("domain", "")
            })
    except Exception as e:
        api_logger.warning(f"ADVANCED SEARCH | Ошибка поиска родственников: {str(e)[:100]}")
    
    return relatives


class FullCycleSearch:
    
    def __init__(self, target: str, target_type: str, time_limit: Optional[float] = None):
        self.target = target
        self.target_type = target_type
        self.time_limit = time_limit
        self.start_time = time.time()
        self.results = defaultdict(list)
        self.validated_data = defaultdict(list)
    
    def is_timeout(self) -> bool:
        if self.time_limit is None:
            return False
        elapsed = time.time() - self.start_time
        return elapsed >= self.time_limit
    
    def should_drop(self) -> bool:
        return False
    
    async def step_simple_search(self) -> Dict:
        api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Шаг 1: Простой поиск для {self.target}")
        
        try:
            from web_search import duckduckgo_search, yandex_search
            
            dorks = generate_advanced_dorks(self.target, self.target_type)
            
            all_results = []
            for dork in dorks:
                
                results = await duckduckgo_search(dork, max_results=10, target_type=self.target_type)
                all_results.extend(results)
                
                if not results and self.target_type in ["nickname", "name", "phone"]:
                    results = await yandex_search(dork, max_results=10, target_type=self.target_type)
                    all_results.extend(results)
                
                await asyncio.sleep(random.uniform(2, 5))
            
            self.results['simple_search'] = all_results
            return {"results": all_results, "count": len(all_results)}
        except Exception as e:
            api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка шага 1: {str(e)[:100]}")
            return {}
    
    async def step_validate_multisource(self) -> Dict:
        api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Шаг 2: Валидация через множественные источники")
        
        fios = []
        addresses = []
        phones = []
        emails = []
        
        for source, results in self.results.items():
            for result in results:
                if result.get("full_name"):
                    fios.append(result["full_name"])
                if result.get("location"):
                    addresses.append(result["location"])
                if result.get("extracted_phones"):
                    phones.extend(result["extracted_phones"])
                if result.get("extracted_emails"):
                    emails.extend(result["extracted_emails"])
        
        validated = {}
        
        if fios:
            is_valid, confidence = validate_multisource(fios, min_sources=3)
            validated["fio"] = {
                "valid": is_valid,
                "confidence": confidence,
                "sources": len(fios),
                "value": max(set(fios), key=fios.count) if fios else None
            }
        
        if addresses:
            is_valid, confidence = validate_multisource(addresses, min_sources=3)
            validated["address"] = {
                "valid": is_valid,
                "confidence": confidence,
                "sources": len(addresses),
                "value": max(set(addresses), key=addresses.count) if addresses else None
            }
        
        if phones:
            is_valid, confidence = validate_multisource(phones, min_sources=2)
            validated["phone"] = {
                "valid": is_valid,
                "confidence": confidence,
                "sources": len(phones),
                "value": max(set(phones), key=phones.count) if phones else None
            }
        
        if emails:
            is_valid, confidence = validate_multisource(emails, min_sources=2)
            validated["email"] = {
                "valid": is_valid,
                "confidence": confidence,
                "sources": len(emails),
                "value": max(set(emails), key=emails.count) if emails else None
            }
        
        self.validated_data = validated
        return validated
    
    async def step_extended_search(self) -> Dict:
        api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Шаг 3: Расширенный поиск")
        
        extended_results = []
        
        if self.validated_data.get("fio", {}).get("valid"):
            fio = self.validated_data["fio"]["value"]
            if fio:
                surname = fio.split()[0] if " " in fio else fio
                relatives = await search_relatives(surname)
                extended_results.extend(relatives)
        
        if self.validated_data.get("address", {}).get("valid"):
            address = self.validated_data["address"]["value"]
            if address:
                try:
                    from web_search import duckduckgo_search
                    dork = f'"{address}" "{self.target}"'
                    results = await duckduckgo_search(dork, max_results=10, target_type=self.target_type)
                    extended_results.extend(results)
                except Exception as e:
                    api_logger.debug(f"ADVANCED SEARCH | Ошибка поиска по адресу: {str(e)[:50]}")
        
        self.results['extended_search'] = extended_results
        return {"results": extended_results, "count": len(extended_results)}
    
    async def execute(self) -> Dict:
        api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Начало для {self.target} (тип: {self.target_type})")
        
        cycle_results = {
            "target": self.target,
            "target_type": self.target_type,
            "steps": {},
            "validated": {},
            "final_results": [],
            "elapsed_time": 0
        }
        
        try:
            if self.target_type == "nickname":
                try:
                    from username_search import username_search_full_cycle
                    username_result = await username_search_full_cycle(self.target)
                    
                    all_results = []
                    
                    if username_result.get("telelog", {}).get("tags"):
                        all_results.append({
                            "title": f"TeleLog: {username_result['telelog'].get('fio', 'теги')}",
                            "url": f"https://telelog.link/user/@{self.target.replace('@', '')}",
                            "snippet": f"Теги: {', '.join(username_result['telelog']['tags'][:5])}",
                            "domain": "telelog.link",
                            "source": "telelog",
                            "full_name": username_result.get("fio")
                        })
                    
                    for item in username_result.get("social", []):
                        all_results.append({
                            "title": item.get("title", ""),
                            "url": item.get("url", ""),
                            "snippet": item.get("snippet", ""),
                            "domain": item.get("domain", ""),
                            "source": "social",
                            "full_name": item.get("fio")
                        })
                    
                    for item in username_result.get("leaks", []):
                        all_results.append(item)
                    
                    cycle_results["final_results"] = all_results
                    cycle_results["validated"] = username_result.get("validated", {})
                    cycle_results["steps"]["username_search"] = {
                        "telelog": username_result.get("telelog", {}),
                        "phone_found": username_result.get("phone_found"),
                        "social_count": len(username_result.get("social", [])),
                        "leaks_count": len(username_result.get("leaks", []))
                    }
                    cycle_results["elapsed_time"] = time.time() - self.start_time
                    
                    api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено для username за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
                    return cycle_results
                    
                except ImportError as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Модуль username_search недоступен: {str(e)[:100]}, используем общий поиск")
                except Exception as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка username_search: {str(e)[:100]}, используем общий поиск")
            
            elif self.target_type == "email":
                try:
                    from email_search import email_search_full_cycle
                    email_result = await email_search_full_cycle(self.target)
                    
                    all_results = []
                    
                    for breach in email_result.get("haveibeenpwned", {}).get("breaches", []):
                        all_results.append({
                            "title": f"Утечка: {breach.get('Name', 'неизвестно')}",
                            "url": f"https://haveibeenpwned.com/Breaches",
                            "snippet": f"Дата: {breach.get('BreachDate', 'неизвестно')}, Данные: {', '.join(breach.get('DataClasses', [])[:3])}",
                            "domain": "haveibeenpwned.com",
                            "source": "haveibeenpwned"
                        })
                    
                    if email_result.get("emailrep", {}).get("reputation"):
                        all_results.append({
                            "title": f"EmailRep: репутация {email_result['emailrep']['reputation']}",
                            "url": f"https://emailrep.io/{self.target}",
                            "snippet": f"Репутация: {email_result['emailrep']['reputation']}, Детали: {str(email_result['emailrep'].get('details', {}))[:200]}",
                            "domain": "emailrep.io",
                            "source": "emailrep"
                        })
                    
                    for site in email_result.get("registrations", {}).get("registered_on", []):
                        all_results.append({
                            "title": f"Зарегистрирован на {site}",
                            "url": f"https://{site}",
                            "snippet": f"Email зарегистрирован на {site}",
                            "domain": site,
                            "source": "registration_check"
                        })
                    
                    for item in email_result.get("leaks", []):
                        all_results.append(item)
                    
                    leakosint_data = email_result.get("leakosint", {})
                    if leakosint_data.get("success") and leakosint_data.get("results"):
                        for record in leakosint_data["results"]:
                            db_name = record.get("database", "Unknown")
                            record_data = record.get("data", {})
                            all_results.append({
                                "title": f"LeakOSINT: {db_name}",
                                "url": f"https://leakosintapi.com/",
                                "snippet": f"База данных: {db_name}\nДанные: {str(record_data)[:300]}",
                                "domain": "leakosintapi.com",
                                "source": "leakosint",
                                "database": db_name,
                                "data": record_data
                            })
                    
                    cycle_results["final_results"] = all_results
                    cycle_results["validated"] = email_result.get("validated", {})
                    cycle_results["steps"]["email_search"] = {
                        "breaches_count": len(email_result.get("haveibeenpwned", {}).get("breaches", [])),
                        "password_leaked": email_result.get("password_leaked", False),
                        "registrations_count": len(email_result.get("registrations", {}).get("registered_on", [])),
                        "leakosint_databases": leakosint_data.get("databases_count", 0) if leakosint_data.get("success") else 0,
                        "leakosint_records": leakosint_data.get("records_count", 0) if leakosint_data.get("success") else 0
                    }
                    cycle_results["elapsed_time"] = time.time() - self.start_time
                    
                    api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено для email за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
                    return cycle_results
                    
                except ImportError as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Модуль email_search недоступен: {str(e)[:100]}, используем общий поиск")
                except Exception as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка email_search: {str(e)[:100]}, используем общий поиск")
            
            elif self.target_type == "name":
                try:
                    from name_search import name_search_full_cycle
                    name_result = await name_search_full_cycle(self.target)
                    
                    all_results = []
                    
                    if name_result.get("zytely", {}).get("address"):
                        all_results.append({
                            "title": f"Zytely: прописка",
                            "url": "https://zytely.rosfirm.info/search",
                            "snippet": f"Адрес: {name_result['zytely']['address']}, Паспорт: {name_result['zytely'].get('passport', 'не найден')}",
                            "domain": "zytely.rosfirm.info",
                            "source": "zytely",
                            "location": name_result["zytely"]["address"]
                        })
                    
                    if name_result.get("reestr_zalogov", {}).get("passport"):
                        all_results.append({
                            "title": f"Реестр залогов: паспорт",
                            "url": "https://www.reestr-zalogov.ru/state/index",
                            "snippet": f"Паспорт: {name_result['reestr_zalogov']['passport']}, ДР: {name_result['reestr_zalogov'].get('birth_date', 'не найден')}",
                            "domain": "reestr-zalogov.ru",
                            "source": "reestr_zalogov"
                        })
                    
                    if name_result.get("fssprus", {}).get("debts"):
                        all_results.append({
                            "title": f"ФССП: долги",
                            "url": "https://fssprus.ru/iss/ip",
                            "snippet": f"Долгов: {len(name_result['fssprus']['debts'])}, Адрес: {name_result['fssprus'].get('address', 'не найден')}",
                            "domain": "fssprus.ru",
                            "source": "fssprus",
                            "location": name_result["fssprus"].get("address")
                        })
                    
                    if name_result.get("nalog_ru", {}).get("inn"):
                        all_results.append({
                            "title": f"Налог.ру: ИНН",
                            "url": "https://pb.nalog.ru/index.html",
                            "snippet": f"ИНН: {name_result['nalog_ru']['inn']}, Бизнесов: {len(name_result['nalog_ru'].get('business', []))}",
                            "domain": "nalog.ru",
                            "source": "nalog_ru"
                        })
                    
                    for item in name_result.get("leaks", []):
                        all_results.append(item)
                    
                    cycle_results["final_results"] = all_results
                    cycle_results["validated"] = name_result.get("validated", {})
                    cycle_results["steps"]["name_search"] = {
                        "zytely": name_result.get("zytely", {}),
                        "reestr_zalogov": name_result.get("reestr_zalogov", {}),
                        "fssprus_count": len(name_result.get("fssprus", {}).get("debts", [])),
                        "nalog_ru": name_result.get("nalog_ru", {}),
                        "leaks_count": len(name_result.get("leaks", []))
                    }
                    cycle_results["elapsed_time"] = time.time() - self.start_time
                    
                    api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено для ФИО за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
                    return cycle_results
                    
                except ImportError as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Модуль name_search недоступен: {str(e)[:100]}, используем общий поиск")
                except Exception as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка name_search: {str(e)[:100]}, используем общий поиск")
            
            elif self.target_type == "ip":
                try:
                    from ip_search import ip_search_full_cycle
                    ip_result = await ip_search_full_cycle(self.target)
                    
                    if ip_result.get("is_tor_vpn"):
                        cycle_results["final_results"] = [{
                            "title": "IP: Tor/VPN обнаружен",
                            "url": f"http://ip-api.com/json/{self.target}",
                            "snippet": f"ISP: {ip_result.get('isp', 'неизвестно')}, Вероятность анонимности: 95%",
                            "domain": "ip-api.com",
                            "source": "ip_api"
                        }]
                        cycle_results["validated"] = ip_result.get("validated", {})
                        cycle_results["steps"]["ip_search"] = {
                            "is_tor_vpn": True,
                            "isp": ip_result.get("isp")
                        }
                        cycle_results["elapsed_time"] = time.time() - self.start_time
                        return cycle_results
                    
                    all_results = []
                    
                    if ip_result.get("ip_api", {}).get("city"):
                        all_results.append({
                            "title": f"IP-API: {ip_result['ip_api']['city']}",
                            "url": f"http://ip-api.com/json/{self.target}",
                            "snippet": f"Город: {ip_result['ip_api']['city']}, Страна: {ip_result['ip_api'].get('country', 'неизвестно')}, ISP: {ip_result['ip_api'].get('isp', 'неизвестно')}",
                            "domain": "ip-api.com",
                            "source": "ip_api",
                            "location": ip_result["ip_api"]["city"]
                        })
                    
                    if ip_result.get("xseo", {}).get("details"):
                        all_results.append({
                            "title": "XSEO: детальный анализ",
                            "url": f"https://xseo.in/ip?ip={self.target}",
                            "snippet": f"Детали: {str(ip_result['xseo']['details'])[:200]}",
                            "domain": "xseo.in",
                            "source": "xseo"
                        })
                    
                    for item in ip_result.get("leaks", []):
                        all_results.append(item)
                    
                    cycle_results["final_results"] = all_results
                    cycle_results["validated"] = ip_result.get("validated", {})
                    cycle_results["steps"]["ip_search"] = {
                        "city": ip_result.get("city"),
                        "isp": ip_result.get("isp"),
                        "leaks_count": len(ip_result.get("leaks", [])),
                        "email": ip_result.get("email")
                    }
                    cycle_results["elapsed_time"] = time.time() - self.start_time
                    
                    api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено для IP за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
                    return cycle_results
                    
                except ImportError as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Модуль ip_search недоступен: {str(e)[:100]}, используем общий поиск")
                except Exception as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка ip_search: {str(e)[:100]}, используем общий поиск")
            
            elif self.target_type == "phone":
                try:
                    from phone_search import phone_search_full_cycle
                    phone_result = await phone_search_full_cycle(self.target)
                    
                    all_results = []
                    
                    if phone_result.get("getcontact", {}).get("tags"):
                        all_results.append({
                            "title": f"GetContact: {phone_result['getcontact']['fio'] or 'теги'}",
                            "url": f"https://getcontact.com/search?phone={self.target}",
                            "snippet": f"Теги: {', '.join(phone_result['getcontact']['tags'][:5])}",
                            "domain": "getcontact.com",
                            "source": "getcontact",
                            "full_name": phone_result.get("fio"),
                            "tags": phone_result.get("getcontact", {}).get("tags", [])
                        })
                    
                    if phone_result.get("truecaller", {}).get("name"):
                        all_results.append({
                            "title": f"TrueCaller: {phone_result['truecaller']['name']}",
                            "url": f"https://www.truecaller.com/search/ru/{self.target}",
                            "snippet": f"Имя: {phone_result['truecaller']['name']}, Регион: {phone_result['truecaller'].get('region', 'неизвестно')}",
                            "domain": "truecaller.com",
                            "source": "truecaller",
                            "full_name": phone_result['truecaller']['name']
                        })
                    
                    if phone_result.get("messengers", {}).get("whatsapp"):
                        all_results.append({
                            "title": "WhatsApp",
                            "url": f"https://wa.me/{self.target.replace('+', '')}",
                            "snippet": phone_result["messengers"]["whatsapp"].get("bio", ""),
                            "domain": "wa.me",
                            "source": "whatsapp",
                            "full_name": phone_result["messengers"]["whatsapp"].get("name")
                        })
                    
                    for item in phone_result.get("social_ads", []):
                        all_results.append({
                            "title": item.get("title", ""),
                            "url": item.get("url", ""),
                            "snippet": item.get("snippet", ""),
                            "domain": item.get("source", ""),
                            "source": "social_ads",
                            "full_name": item.get("fio"),
                            "location": item.get("address")
                        })
                    
                    for item in phone_result.get("leaks", []):
                        all_results.append({
                            "title": f"Утечка: {item.get('source', 'неизвестно')}",
                            "url": item.get("url", ""),
                            "snippet": item.get("snippet", "") or item.get("data", ""),
                            "domain": item.get("source", ""),
                            "source": "leak"
                        })
                    
                    cycle_results["final_results"] = all_results
                    cycle_results["validated"] = phone_result.get("validated", {})
                    cycle_results["steps"]["phone_search"] = {
                        "hlr_check": phone_result.get("hlr_check", {}),
                        "getcontact": phone_result.get("getcontact", {}),
                        "truecaller": phone_result.get("truecaller", {}),
                        "messengers": phone_result.get("messengers", {}),
                        "social_ads_count": len(phone_result.get("social_ads", [])),
                        "leaks_count": len(phone_result.get("leaks", []))
                    }
                    cycle_results["elapsed_time"] = time.time() - self.start_time
                    
                    api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено для телефона за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
                    return cycle_results
                    
                except ImportError as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Модуль phone_search недоступен: {str(e)[:100]}, используем общий поиск")
                except Exception as e:
                    api_logger.warning(f"ADVANCED SEARCH | [Full Cycle] Ошибка phone_search: {str(e)[:100]}, используем общий поиск")
            
            step1 = await self.step_simple_search()
            cycle_results["steps"]["simple_search"] = step1
            
            step2 = await self.step_validate_multisource()
            cycle_results["validated"] = step2
            
            if any(v.get("valid") for v in step2.values()):
                step3 = await self.step_extended_search()
                cycle_results["steps"]["extended_search"] = step3
            
            all_results = []
            for source, results in self.results.items():
                all_results.extend(results)
            
            cycle_results["final_results"] = all_results
            cycle_results["elapsed_time"] = time.time() - self.start_time
            
            api_logger.info(f"ADVANCED SEARCH | [Full Cycle] Завершено за {cycle_results['elapsed_time']:.2f}s, результатов: {len(all_results)}")
            
        except Exception as e:
            api_logger.error(f"ADVANCED SEARCH | [Full Cycle] Ошибка: {str(e)[:200]}", exc_info=True)
            cycle_results["error"] = str(e)[:200]
        
        return cycle_results
