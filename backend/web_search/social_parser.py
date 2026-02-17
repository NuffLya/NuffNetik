import re
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx

async def parse_social_profile(url: str, site_name: str, html_content: str) -> Dict:

    parsed = {
        "full_name": None,
        "birth_date": None,
        "location": None,
        "bio": None,
        "relatives": []
    }
    
    content_lower = html_content.lower()
    
    try:
        if site_name.lower() == "vk" or "vk.com" in url.lower():
            # ВК парсинг
            # ФИО обычно в title или meta
            name_match = re.search(r'<title[^>]*>([^<]+)</title>', html_content, re.IGNORECASE)
            if name_match:
                title = name_match.group(1)
                # Убираем "| ВКонтакте" и подобное
                name = re.sub(r'\s*\|\s*.*', '', title).strip()
                if name and name != "ВКонтакте":
                    parsed["full_name"] = name
            
            # Дата рождения - ищем в разных форматах
            birth_patterns = [
                r'(\d{1,2}\s+[а-яё]+\.?\s+\d{4})',  # 15 января 1990
                r'(\d{1,2}[./]\d{1,2}[./]\d{4})',  # 15.01.1990
                r'(\d{4}[./-]\d{1,2}[./-]\d{1,2})',  # 1990-01-15
            ]
            for pattern in birth_patterns:
                match = re.search(pattern, html_content, re.IGNORECASE)
                if match:
                    parsed["birth_date"] = match.group(1)
                    break
            
            # Место жительства
            location_patterns = [
                r'([А-ЯЁ][а-яё]+\s*(?:город|г\.|обл\.|область|край))',
                r'(?:город|г\.|гор\.|проживает|живёт|location|город проживания)[:\s]+([А-ЯЁ][а-яё\s]+)',
            ]
            for pattern in location_patterns:
                match = re.search(pattern, html_content, re.IGNORECASE)
                if match:
                    parsed["location"] = match.group(1).strip()
                    break
        
        elif site_name.lower() == "instagram" or "instagram.com" in url.lower():
            # Instagram парсинг
            # ФИО в JSON-LD или meta тегах
            name_match = re.search(r'"full_name"\s*:\s*"([^"]+)"', html_content)
            if name_match:
                parsed["full_name"] = name_match.group(1)
            
            # Bio
            bio_match = re.search(r'"biography"\s*:\s*"([^"]+)"', html_content)
            if bio_match:
                parsed["bio"] = bio_match.group(1)
            
            # Дата рождения (если публичная)
            birth_match = re.search(r'(\d{1,2}[./]\d{1,2}[./]\d{4})', html_content)
            if birth_match:
                parsed["birth_date"] = birth_match.group(1)
        
        # Общий парсинг для всех сайтов
        if not parsed["full_name"]:
            # Ищем имя в разных местах
            name_patterns = [
                r'<h1[^>]*>([^<]+)</h1>',
                r'<title[^>]*>([^<]+)</title>',
                r'"name"\s*:\s*"([^"]+)"',
                r'property="og:title"\s+content="([^"]+)"',
            ]
            for pattern in name_patterns:
                match = re.search(pattern, html_content, re.IGNORECASE)
                if match:
                    name = match.group(1).strip()
                    # Проверяем, что это похоже на имя (есть заглавные буквы, нет служебных слов)
                    if re.match(r'^[А-ЯЁA-Z][а-яёa-z]+(?:\s+[А-ЯЁA-Z][а-яёa-z]+)*$', name):
                        parsed["full_name"] = name
                        break
        
    except Exception as e:
        api_logger.warning(f"SOCIAL PARSER | Ошибка парсинга {site_name}: {str(e)[:100]}")
    
    return parsed

async def search_vk_relatives(full_name: str) -> List[Dict]:

    if not full_name or len(full_name.split()) < 2:
        return []
    
    api_logger.info(f"SOCIAL PARSER | Поиск родственников для {full_name} в ВК...")
    
    name_parts = full_name.split()
    if len(name_parts) < 2:
        return []
    
    surname = name_parts[0]
    first_name = name_parts[1] if len(name_parts) > 1 else None
    
    relatives = []
    
    dorks = [
        f'site:vk.com "{surname}" "{first_name}"',
        f'site:vk.com "{surname}" семья',
        f'site:vk.com "{surname}" родственники',
    ]
    
    try:
        from web_search import duckduckgo_search
        
        for dork in dorks[:2]:
            try:
                results = await duckduckgo_search(dork, max_results=5)
                for item in results:
                    url = item.get('url', '')
                    if 'vk.com' in url.lower() and url not in [r.get('url') for r in relatives]:
                        relatives.append({
                            "url": url,
                            "title": item.get('title', ''),
                            "snippet": item.get('snippet', '')
                        })
            except Exception as e:
                api_logger.warning(f"SOCIAL PARSER | Ошибка поиска родственников: {str(e)[:50]}")
                continue
        
        api_logger.info(f"SOCIAL PARSER | Найдено {len(relatives)} потенциальных родственников")
    except Exception as e:
        api_logger.warning(f"SOCIAL PARSER | Ошибка поиска родственников: {str(e)[:100]}")
    
    return relatives

async def enrich_social_results(social_data: Dict) -> Dict:

    enriched = social_data.copy()
    results = enriched.get("results", {})
    parsed_profiles = {}
    
    for site_name, site_data in results.items():
        if not site_data.get("exists"):
            continue
        
        url = site_data.get("url")
        if not url:
            continue
        
        if site_name.lower() in ["vk", "вконтакте"] or "vk.com" in url.lower():
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    response = await client.get(url, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    })
                    if response.status_code == 200:
                        parsed = await parse_social_profile(url, "VK", response.text)
                        parsed_profiles[site_name] = parsed
                        
                        if parsed.get("full_name"):
                            relatives = await search_vk_relatives(parsed["full_name"])
                            parsed_profiles[site_name]["relatives"] = relatives
            except Exception as e:
                api_logger.warning(f"SOCIAL PARSER | Ошибка обогащения {site_name}: {str(e)[:100]}")
        
        elif site_name.lower() == "instagram" or "instagram.com" in url.lower():
            try:
                async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
                    response = await client.get(url, headers={
                        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
                    })
                    if response.status_code == 200:
                        parsed = await parse_social_profile(url, "Instagram", response.text)
                        parsed_profiles[site_name] = parsed
            except Exception as e:
                api_logger.warning(f"SOCIAL PARSER | Ошибка обогащения {site_name}: {str(e)[:100]}")
    
    enriched["parsed_data"] = parsed_profiles
    return enriched
