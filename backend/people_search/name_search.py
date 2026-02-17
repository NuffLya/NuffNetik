
import asyncio
import re
from typing import Dict, List, Optional, Tuple
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
from web_search.advanced_search import get_with_retry, get_base_headers


def parse_fio(fio_text: str) -> Dict[str, str]:

    result = {
        "surname": None,
        "name": None,
        "middle_name": None,
        "birth_date": None
    }
    
    # Ищем дату рождения
    date_match = re.search(r'\d{2}\.\d{2}\.\d{4}', fio_text)
    if date_match:
        result["birth_date"] = date_match.group()
        fio_text = fio_text.replace(date_match.group(), "").strip()
    
    # Разбиваем на слова
    words = [w for w in fio_text.split() if w and w[0].isupper()]
    
    if len(words) >= 1:
        result["surname"] = words[0]
    if len(words) >= 2:
        result["name"] = words[1]
    if len(words) >= 3:
        result["middle_name"] = words[2]
    
    return result


async def search_zytely(fio: str, birth_date: Optional[str] = None, city: Optional[str] = None) -> Dict:

    result = {
        "address": None,
        "passport": None,
        "valid": False
    }
    
    try:
        fio_parts = parse_fio(fio)
        
        # Формируем URL с параметрами
        params = {}
        if fio_parts.get("surname"):
            params["fname"] = fio_parts["surname"]
        if fio_parts.get("name"):
            params["name"] = fio_parts["name"]
        if fio_parts.get("middle_name"):
            params["oname"] = fio_parts["middle_name"]
        if birth_date:
            params["birth"] = birth_date.replace(".", "")
        if city:
            params["city"] = city
        
        url = "https://zytely.rosfirm.info/search"
        if params:
            query_string = "&".join([f"{k}={v}" for k, v in params.items()])
            url = f"{url}?{query_string}"
        
        api_logger.info(f"NAME SEARCH | [Zytely] Поиск: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"NAME SEARCH | [Zytely] Ошибка для {fio}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        table = soup.find('table')
        if table:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) >= 2:
                    text = row.get_text()
                    if 'адрес' in text.lower() or 'address' in text.lower():
                        address_match = re.search(r'[А-ЯЁ][а-яё]+(?:ская|ский)\s+[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+)*', text)
                        if address_match:
                            result["address"] = address_match.group()
                    if 'паспорт' in text.lower() or 'passport' in text.lower():
                        passport_match = re.search(r'\d{4}\s*\d{6}', text)
                        if passport_match:
                            result["passport"] = passport_match.group()
        
        result["valid"] = result["address"] is not None or result["passport"] is not None
        
        api_logger.info(f"NAME SEARCH | [Zytely] {fio}: адрес={result['address']}, паспорт={result['passport']}")
        
    except Exception as e:
        api_logger.warning(f"NAME SEARCH | [Zytely] Ошибка для {fio}: {str(e)[:100]}")
    
    return result


async def search_reestr_zalogov(fio: str) -> Dict:

    result = {
        "passport": None,
        "birth_date": None,
        "address": None,
        "birth_place": None,
        "valid": False
    }
    
    try:
        url = f"https://www.reestr-zalogov.ru/state/index?zalogodatel={fio}"
        api_logger.info(f"NAME SEARCH | [Reestr Zalogov] Поиск: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"NAME SEARCH | [Reestr Zalogov] Ошибка для {fio}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        

        table = soup.find('table')
        if table:
            rows = table.find_all('tr')
            for row in rows:
                text = row.get_text()
                passport_match = re.search(r'\d{4}\s*\d{6}', text)
                if passport_match and not result["passport"]:
                    result["passport"] = passport_match.group().replace(" ", "")
                
                date_match = re.search(r'\d{2}\.\d{2}\.\d{4}', text)
                if date_match and not result["birth_date"]:
                    result["birth_date"] = date_match.group()
                
                if 'адрес' in text.lower() or 'место' in text.lower():
                    address_match = re.search(r'[А-ЯЁ][а-яё]+(?:ская|ский)\s+[А-ЯЁ][а-яё]+', text)
                    if address_match:
                        result["address"] = address_match.group()
        
        result["valid"] = result["passport"] is not None or result["birth_date"] is not None
        
        api_logger.info(f"NAME SEARCH | [Reestr Zalogov] {fio}: паспорт={result['passport']}, ДР={result['birth_date']}")
        
    except Exception as e:
        api_logger.warning(f"NAME SEARCH | [Reestr Zalogov] Ошибка для {fio}: {str(e)[:100]}")
    
    return result


async def search_fssprus(fio: str, birth_date: Optional[str] = None) -> Dict:

    result = {
        "debts": [],
        "address": None,
        "valid": False
    }
    
    try:
        fio_parts = parse_fio(fio)
        
        params = {}
        if fio_parts.get("surname"):
            params["fname"] = fio_parts["surname"]
        if fio_parts.get("name"):
            params["name"] = fio_parts["name"]
        if fio_parts.get("middle_name"):
            params["oname"] = fio_parts["middle_name"]
        if birth_date:
            params["bdate"] = birth_date
        
        url = "https://fssprus.ru/iss/ip"
        if params:
            query_string = "&".join([f"{k}={v}" for k, v in params.items()])
            url = f"{url}?{query_string}"
        
        api_logger.info(f"NAME SEARCH | [FSSPRus] Поиск: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"NAME SEARCH | [FSSPRus] Ошибка для {fio}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        table = soup.find('table')
        if table:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) >= 3:
                    debt_text = row.get_text(strip=True)
                    if 'руб' in debt_text.lower() or 'долг' in debt_text.lower():
                        result["debts"].append(debt_text[:200])
                
                text = row.get_text()
                if 'адрес' in text.lower():
                    address_match = re.search(r'[А-ЯЁ][а-яё]+(?:ская|ский)\s+[А-ЯЁ][а-яё]+', text)
                    if address_match:
                        result["address"] = address_match.group()
        
        result["valid"] = len(result["debts"]) > 0 or result["address"] is not None
        
        api_logger.info(f"NAME SEARCH | [FSSPRus] {fio}: долгов={len(result['debts'])}, адрес={result['address']}")
        
    except Exception as e:
        api_logger.warning(f"NAME SEARCH | [FSSPRus] Ошибка для {fio}: {str(e)[:100]}")
    
    return result


async def search_nalog_ru(fio: str, birth_date: Optional[str] = None, passport: Optional[str] = None) -> Dict:

    result = {
        "inn": None,
        "business": [],
        "address": None,
        "valid": False
    }
    
    try:
        fio_parts = parse_fio(fio)
        
        params = {}
        if fio_parts.get("surname"):
            params["fname"] = fio_parts["surname"]
        if fio_parts.get("name"):
            params["name"] = fio_parts["name"]
        if fio_parts.get("middle_name"):
            params["oname"] = fio_parts["middle_name"]
        if birth_date:
            params["bdate"] = birth_date.replace(".", "")
        if passport:
            params["doc"] = passport
        
        url = "https://pb.nalog.ru/index.html"
        if params:
            query_string = "&".join([f"{k}={v}" for k, v in params.items()])
            url = f"{url}?{query_string}"
        
        api_logger.info(f"NAME SEARCH | [Nalog.ru] Поиск: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"NAME SEARCH | [Nalog.ru] Ошибка для {fio}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        table = soup.find('table')
        if table:
            rows = table.find_all('tr')
            for row in rows:
                text = row.get_text()
                inn_match = re.search(r'\b\d{10,12}\b', text)
                if inn_match and not result["inn"]:
                    result["inn"] = inn_match.group()
                
                if 'ип' in text.lower() or 'индивидуальный' in text.lower():
                    result["business"].append(text[:200])
        
        result["valid"] = result["inn"] is not None or len(result["business"]) > 0
        
        api_logger.info(f"NAME SEARCH | [Nalog.ru] {fio}: ИНН={result['inn']}, бизнесов={len(result['business'])}")
        
    except Exception as e:
        api_logger.warning(f"NAME SEARCH | [Nalog.ru] Ошибка для {fio}: {str(e)[:100]}")
    
    return result


async def search_leaks_by_name(fio: str) -> List[Dict]:

    results = []
    
    try:
        from web_search import duckduckgo_search
        
        dork = f'"{fio}" "leak" site:*.ru OR site:haveibeenpwned.com'
        api_logger.info(f"NAME SEARCH | [Leaks] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="name")
        
        for item in search_results:
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "domain": item.get("domain", ""),
                "source": "leak"
            })
        
        api_logger.info(f"NAME SEARCH | [Leaks] {fio}: найдено {len(results)} утечек")
        
    except Exception as e:
        api_logger.warning(f"NAME SEARCH | [Leaks] Ошибка для {fio}: {str(e)[:100]}")
    
    return results


async def name_search_full_cycle(fio: str, birth_date: Optional[str] = None, city: Optional[str] = None) -> Dict:

    result = {
        "fio": fio,
        "birth_date": birth_date,
        "city": city,
        "zytely": {},
        "reestr_zalogov": {},
        "fssprus": {},
        "nalog_ru": {},
        "leaks": [],
        "validated": {},
        "address": None,
        "passport": None,
        "inn": None
    }
    
    api_logger.info(f"NAME SEARCH | [Full Cycle] Начало для {fio}")
    
    try:
        # Шаг 1: Базы прописки
        zytely_result = await search_zytely(fio, birth_date, city)
        result["zytely"] = zytely_result
        if zytely_result.get("address"):
            result["address"] = zytely_result["address"]
        if zytely_result.get("passport"):
            result["passport"] = zytely_result["passport"]
        
        # Шаг 2: Залоги/паспорт
        reestr_result = await search_reestr_zalogov(fio)
        result["reestr_zalogov"] = reestr_result
        if reestr_result.get("passport") and not result["passport"]:
            result["passport"] = reestr_result["passport"]
        if reestr_result.get("address") and not result["address"]:
            result["address"] = reestr_result["address"]
        
        # Шаг 3: Долги и суды
        fssprus_result = await search_fssprus(fio, birth_date)
        result["fssprus"] = fssprus_result
        if fssprus_result.get("address") and not result["address"]:
            result["address"] = fssprus_result["address"]
        
        # Шаг 4: ИП/компании
        nalog_result = await search_nalog_ru(fio, birth_date, result.get("passport"))
        result["nalog_ru"] = nalog_result
        if nalog_result.get("inn"):
            result["inn"] = nalog_result["inn"]
        
        # Шаг 7: Базы утечек
        leaks_result = await search_leaks_by_name(fio)
        result["leaks"] = leaks_result
        
        # Валидация: собираем адреса из разных источников
        addresses = []
        if result["address"]:
            addresses.append(result["address"])
        if zytely_result.get("address"):
            addresses.append(zytely_result["address"])
        if reestr_result.get("address"):
            addresses.append(reestr_result["address"])
        if fssprus_result.get("address"):
            addresses.append(fssprus_result["address"])
        
        # Валидация адресов через 3+ источников
        if addresses:
            from advanced_search import validate_multisource
            is_valid, confidence = validate_multisource(addresses, min_sources=3)
            result["validated"]["address"] = {
                "valid": is_valid,
                "confidence": confidence,
                "value": max(set(addresses), key=addresses.count) if addresses else None
            }
            if is_valid and result["validated"]["address"]["value"]:
                result["address"] = result["validated"]["address"]["value"]
        
        api_logger.info(f"NAME SEARCH | [Full Cycle] {fio}: завершено, адрес={result['address']}, паспорт={result['passport']}, ИНН={result['inn']}")
        
    except Exception as e:
        api_logger.error(f"NAME SEARCH | [Full Cycle] Ошибка для {fio}: {str(e)[:200]}", exc_info=True)
        result["error"] = str(e)[:200]
    
    return result
