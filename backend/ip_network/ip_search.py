"""
Специфичные методы для поиска по IP согласно мануалу.
IP - ПОДРОБНЫЕ СПОСОБЫ БЕЗ БОТОВ/ФОТО
"""

import asyncio
import re
import json
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
from web_search.advanced_search import get_with_retry, get_base_headers


async def check_ip_api(ip: str) -> Dict:
    """
    Шаг 1: Базовый гео/ISP через ip-api.com.
    Согласно мануалу: GET ip-api.com/json/185.220.101.12
    """
    result = {
        "city": None,
        "isp": None,
        "org": None,
        "as": None,
        "lat": None,
        "lon": None,
        "country": None,
        "region": None,
        "is_tor_vpn": False,
        "valid": False
    }
    
    try:
        url = f"http://ip-api.com/json/{ip}"
        api_logger.info(f"IP SEARCH | [IP-API] Проверка: {url}")
        
        headers = get_base_headers()
        headers['Accept'] = 'application/json'
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if response and response.status_code == 200:
            try:
                data = response.json()
                if isinstance(data, dict) and data.get("status") == "success":
                    result["city"] = data.get("city")
                    result["isp"] = data.get("isp")
                    result["org"] = data.get("org")
                    result["as"] = data.get("as")
                    result["lat"] = data.get("lat")
                    result["lon"] = data.get("lon")
                    result["country"] = data.get("country")
                    result["region"] = data.get("regionName")
                    
                    # Проверяем на Tor/VPN
                    isp_lower = (result["isp"] or "").lower()
                    org_lower = (result["org"] or "").lower()
                    if 'tor' in isp_lower or 'vpn' in isp_lower or 'tor' in org_lower or 'vpn' in org_lower:
                        result["is_tor_vpn"] = True
                    
                    result["valid"] = True
            except json.JSONDecodeError:
                api_logger.debug(f"IP SEARCH | [IP-API] Невалидный JSON для {ip}")
        
        api_logger.info(f"IP SEARCH | [IP-API] {ip}: город={result['city']}, ISP={result['isp']}, Tor/VPN={result['is_tor_vpn']}")
        
    except Exception as e:
        api_logger.warning(f"IP SEARCH | [IP-API] Ошибка для {ip}: {str(e)[:100]}")
    
    return result


async def check_xseo_ip(ip: str) -> Dict:
    """
    Шаг 2: Детальный анализ через xseo.in/ip.
    Согласно мануалу: GET xseo.in/ip?ip=185.220.101.12
    """
    result = {
        "details": {},
        "host": None,
        "valid": False
    }
    
    try:
        url = f"https://xseo.in/ip?ip={ip}"
        api_logger.info(f"IP SEARCH | [XSEO] Проверка: {url}")
        
        headers = get_base_headers()
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if not response or response.status_code != 200:
            api_logger.debug(f"IP SEARCH | [XSEO] Ошибка для {ip}")
            return result
        
        soup = BeautifulSoup(response.text, 'html.parser')
        
        # Парсим таблицу
        table = soup.find('table')
        if table:
            rows = table.find_all('tr')
            for row in rows:
                cells = row.find_all(['td', 'th'])
                if len(cells) >= 2:
                    key = cells[0].get_text(strip=True)
                    value = cells[1].get_text(strip=True)
                    result["details"][key] = value
                    
                    if 'host' in key.lower() or 'hostname' in key.lower():
                        result["host"] = value
        
        result["valid"] = len(result["details"]) > 0
        
        api_logger.info(f"IP SEARCH | [XSEO] {ip}: найдено {len(result['details'])} деталей")
        
    except Exception as e:
        api_logger.warning(f"IP SEARCH | [XSEO] Ошибка для {ip}: {str(e)[:100]}")
    
    return result


async def search_leaks_by_ip(ip: str) -> List[Dict]:
    """
    Шаг 3: Утечки и упоминания.
    Согласно мануалу: dork intext:"185.220.101.12" site:pastebin.com OR site:leakedsource.ru
    """
    results = []
    
    try:
        from web_search import duckduckgo_search
        
        dork = f'intext:"{ip}" site:pastebin.com OR site:leakedsource.ru OR site:github.com'
        api_logger.info(f"IP SEARCH | [Leaks] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="other")
        
        for item in search_results:
            snippet = item.get("snippet", "")
            # Ищем email в snippets
            email_match = re.search(r'\b[\w\.-]+@[\w\.-]+\.\w+\b', snippet)
            
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": snippet,
                "domain": item.get("domain", ""),
                "source": "leak",
                "email": email_match.group() if email_match else None
            })
        
        api_logger.info(f"IP SEARCH | [Leaks] {ip}: найдено {len(results)} упоминаний")
        
    except Exception as e:
        api_logger.warning(f"IP SEARCH | [Leaks] Ошибка для {ip}: {str(e)[:100]}")
    
    return results


async def ip_search_full_cycle(ip: str) -> Dict:
    """
    Полный цикл поиска по IP согласно мануалу.
    """
    result = {
        "ip": ip,
        "ip_api": {},
        "xseo": {},
        "leaks": [],
        "validated": {},
        "city": None,
        "isp": None,
        "is_tor_vpn": False,
        "email": None
    }
    
    api_logger.info(f"IP SEARCH | [Full Cycle] Начало для {ip}")
    
    try:
        # Шаг 1: Базовый гео/ISP
        ip_api_result = await check_ip_api(ip)
        result["ip_api"] = ip_api_result
        result["city"] = ip_api_result.get("city")
        result["isp"] = ip_api_result.get("isp")
        result["is_tor_vpn"] = ip_api_result.get("is_tor_vpn", False)
        
        # Если Tor/VPN - пропускаем дальнейший поиск
        if result["is_tor_vpn"]:
            api_logger.info(f"IP SEARCH | [Full Cycle] {ip}: Tor/VPN обнаружен, пропускаем дальнейший поиск")
            result["validated"] = {
                "is_tor_vpn": True,
                "anonymity": 0.95
            }
            return result
        
        # Шаг 2: Детальный анализ
        xseo_result = await check_xseo_ip(ip)
        result["xseo"] = xseo_result
        
        # Шаг 3: Утечки и упоминания
        leaks_result = await search_leaks_by_ip(ip)
        result["leaks"] = leaks_result
        
        # Извлекаем email из утечек
        emails = []
        for item in leaks_result:
            if item.get("email"):
                emails.append(item["email"])
        
        if emails:
            result["email"] = emails[0]  # Берем первый найденный
        
        # Валидация геолокации (если есть несколько источников)
        geo_sources = []
        if ip_api_result.get("city"):
            geo_sources.append(ip_api_result["city"])
        
        result["validated"] = {
            "city": {
                "value": result["city"],
                "valid": result["city"] is not None
            },
            "isp": {
                "value": result["isp"],
                "valid": result["isp"] is not None
            },
            "residential": {
                "value": "residential" in (result["isp"] or "").lower(),
                "confidence": 0.7 if "residential" in (result["isp"] or "").lower() else 0.3
            }
        }
        
        api_logger.info(f"IP SEARCH | [Full Cycle] {ip}: завершено, город={result['city']}, ISP={result['isp']}, email={result['email']}")
        
    except Exception as e:
        api_logger.error(f"IP SEARCH | [Full Cycle] Ошибка для {ip}: {str(e)[:200]}", exc_info=True)
        result["error"] = str(e)[:200]
    
    return result
