
import asyncio
import re
import json
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
from web_search.advanced_search import get_with_retry, get_base_headers


async def search_telelog(username: str) -> Dict:

    result = {
        "tags": [],
        "age": None,
        "messages": [],
        "fio": None,
        "valid": False
    }
    
    try:
        clean_username = username.replace("@", "")
        url = f"https://telelog.link/user/@{clean_username}"
        api_logger.info(f"USERNAME SEARCH | [TeleLog] Поиск: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"USERNAME SEARCH | [TeleLog] Ошибка для {username}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        tag_divs = soup.find_all('div', class_=re.compile(r'tag'))
        if not tag_divs:
            tag_divs = soup.find_all('div', attrs={'class': lambda x: x and 'tag' in str(x).lower()})
        
        tags = []
        for tag_div in tag_divs:
            tag_text = tag_div.get_text(strip=True)
            if tag_text and len(tag_text) > 1:
                tags.append(tag_text)
        
        result["tags"] = list(set(tags))
        
        age_match = re.search(r'(\d{1,2})\s*(?:лет|years)', response.text, re.I)
        if age_match:
            result["age"] = int(age_match.group(1))
        
        fio_candidates = []
        for tag in tags:
            words = tag.split()
            if len(words) >= 2 and len(words) <= 3:
                if all(word[0].isupper() if word else False for word in words):
                    fio_candidates.append(tag)
        
        if fio_candidates:
            result["fio"] = fio_candidates[0]
        
        result["valid"] = len(tags) > 0 or result["fio"] is not None
        
        api_logger.info(f"USERNAME SEARCH | [TeleLog] {username}: найдено {len(tags)} тегов, ФИО={result['fio']}")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [TeleLog] Ошибка для {username}: {str(e)[:100]}")
    
    return result


async def search_phone_by_username(username: str) -> List[str]:
    phones = []
    
    try:
        from web_search import duckduckgo_search, yandex_search
        
        clean_username = username.replace("@", "")
        dork = f'intext:"@{clean_username}" "phone" OR "+7" site:*.ru OR site:pastebin.com'
        api_logger.info(f"USERNAME SEARCH | [Phone Search] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="nickname")
        if not search_results:
            search_results = await yandex_search(dork, max_results=20, target_type="nickname")
        
        phone_pattern = r'\+?7\d{10}|\+?380\d{9}|\+?\d{10,15}'
        for item in search_results:
            snippet = item.get("snippet", "")
            found_phones = re.findall(phone_pattern, snippet)
            phones.extend(found_phones)
        
        phones = list(set(phones))
        
        api_logger.info(f"USERNAME SEARCH | [Phone Search] {username}: найдено {len(phones)} номеров")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [Phone Search] Ошибка для {username}: {str(e)[:100]}")
    
    return phones


async def search_whatsmyname(username: str) -> Dict:
    result = {
        "sites": [],
        "phone": None,
        "valid": False
    }
    
    try:
        clean_username = username.replace("@", "")
        url = f"https://whatsmyname.app/api?username={clean_username}"
        api_logger.info(f"USERNAME SEARCH | [WhatsMyName] Поиск: {url}")
        
        headers = get_base_headers()
        headers['Accept'] = 'application/json'
        
        response = await get_with_retry(url, max_retries=2, delay=2.0)
        
        if response and response.status_code == 200:
            try:
                data = response.json()
                if isinstance(data, dict):
                    if 'sites' in data:
                        result["sites"] = data['sites']
                    if 'phone' in data:
                        result["phone"] = data['phone']
                elif isinstance(data, list):
                    result["sites"] = data
                result["valid"] = len(result["sites"]) > 0 or result["phone"] is not None
            except json.JSONDecodeError:
                soup = BeautifulSoup(response.text, 'html.parser')
                pass
        
        api_logger.info(f"USERNAME SEARCH | [WhatsMyName] {username}: найдено {len(result['sites'])} сайтов, телефон={result['phone']}")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [WhatsMyName] Ошибка для {username}: {str(e)[:100]}")
    
    return result


async def search_social_by_username(username: str) -> List[Dict]:
    results = []
    
    try:
        from web_search import duckduckgo_search, yandex_search
        
        clean_username = username.replace("@", "")
        dork = f'intext:"@{clean_username}" site:vk.com OR site:ok.ru OR site:fb.com OR site:github.com'
        api_logger.info(f"USERNAME SEARCH | [Social] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=30, target_type="nickname")
        if not search_results:
            search_results = await yandex_search(dork, max_results=30, target_type="nickname")
        
        for item in search_results:
            url = item.get("url", "")
            vk_id_match = re.search(r'vk\.com/(id\d+|[a-z0-9_]+)', url, re.I)
            if vk_id_match:
                vk_id = vk_id_match.group(1)
                try:
                    foaf_url = f"https://vk.com/foaf.php?id={vk_id}"
                    foaf_response = await get_with_retry(foaf_url, max_retries=1, delay=1.0)
                    if foaf_response and foaf_response.status_code == 200:
                        soup = BeautifulSoup(foaf_response.text, 'xml')
                        created_elem = soup.find('ya:created')
                        if created_elem:
                            item["created_date"] = created_elem.get_text(strip=True)
                except:
                    pass
            
            results.append({
                "title": item.get("title", ""),
                "url": url,
                "snippet": item.get("snippet", ""),
                "domain": item.get("domain", ""),
                "vk_id": vk_id_match.group(1) if vk_id_match else None
            })
        
        api_logger.info(f"USERNAME SEARCH | [Social] {username}: найдено {len(results)} результатов")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [Social] Ошибка для {username}: {str(e)[:100]}")
    
    return results


async def search_tgstat_history(username: str) -> List[Dict]:
    results = []
    
    try:
        from web_search import duckduckgo_search
        
        clean_username = username.replace("@", "")
        dork = f'"since @{clean_username}" site:tgstat.com/search OR site:lyzem.com'
        api_logger.info(f"USERNAME SEARCH | [History] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="nickname")
        
        for item in search_results:
            date_pattern = r'\d{4}-\d{2}-\d{2}|\d{2}\.\d{2}\.\d{4}'
            dates = re.findall(date_pattern, item.get("snippet", ""))
            
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "dates": dates,
                "domain": item.get("domain", "")
            })
        
        api_logger.info(f"USERNAME SEARCH | [History] {username}: найдено {len(results)} результатов")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [History] Ошибка для {username}: {str(e)[:100]}")
    
    return results


async def search_leaks_by_username(username: str) -> List[Dict]:
    results = []
    
    try:
        from web_search import duckduckgo_search
        
        clean_username = username.replace("@", "")
        dork = f'"{clean_username}" site:ghostproject.fr OR site:hacked-emails.com OR site:weleakinfo.com OR site:leakedsource.ru OR site:dehashed.com'
        api_logger.info(f"USERNAME SEARCH | [Leaks] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="nickname")
        
        for item in search_results:
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "domain": item.get("domain", ""),
                "source": "leak"
            })
        
        api_logger.info(f"USERNAME SEARCH | [Leaks] {username}: найдено {len(results)} утечек")
        
    except Exception as e:
        api_logger.warning(f"USERNAME SEARCH | [Leaks] Ошибка для {username}: {str(e)[:100]}")
    
    return results


async def username_search_full_cycle(username: str) -> Dict:
    result = {
        "username": username,
        "telelog": {},
        "phone": [],
        "whatsmyname": {},
        "social": [],
        "history": [],
        "leaks": [],
        "validated": {},
        "fio": None,
        "phone_found": None
    }
    
    api_logger.info(f"USERNAME SEARCH | [Full Cycle] Начало для {username}")
    
    try:
        telelog_result = await search_telelog(username)
        result["telelog"] = telelog_result
        if telelog_result.get("fio"):
            result["fio"] = telelog_result["fio"]
        
        phones_dork = await search_phone_by_username(username)
        result["phone"].extend(phones_dork)
        
        whatsmyname_result = await search_whatsmyname(username)
        result["whatsmyname"] = whatsmyname_result
        if whatsmyname_result.get("phone"):
            result["phone"].append(whatsmyname_result["phone"])
        
        result["phone"] = list(set(result["phone"]))
        if result["phone"]:
            result["phone_found"] = result["phone"][0]
        
        social_result = await search_social_by_username(username)
        result["social"] = social_result
        
        history_result = await search_tgstat_history(username)
        result["history"] = history_result
        
        leaks_result = await search_leaks_by_username(username)
        result["leaks"] = leaks_result
        
        fios = []
        if result["fio"]:
            fios.append(result["fio"])
        
        for item in social_result:
            snippet = item.get("snippet", "")
            fio_match = re.search(r'\b[А-ЯЁ][а-яё]+\s+[А-ЯЁ][а-яё]+\b', snippet)
            if fio_match:
                fios.append(fio_match.group())
        
        if fios:
            from advanced_search import validate_multisource
            is_valid, confidence = validate_multisource(fios, min_sources=2)
            result["validated"]["fio"] = {
                "valid": is_valid,
                "confidence": confidence,
                "value": max(set(fios), key=fios.count) if fios else None
            }
            if is_valid and result["validated"]["fio"]["value"]:
                result["fio"] = result["validated"]["fio"]["value"]
        
        api_logger.info(f"USERNAME SEARCH | [Full Cycle] {username}: завершено, ФИО={result['fio']}, телефон={result['phone_found']}")
        
    except Exception as e:
        api_logger.error(f"USERNAME SEARCH | [Full Cycle] Ошибка для {username}: {str(e)[:200]}", exc_info=True)
        result["error"] = str(e)[:200]
    
    return result
