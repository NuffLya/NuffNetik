import httpx
import re
from typing import Dict, List, Optional
from urllib.parse import quote
from utils.confidence_scorer import add_confidence_to_entity, calculate_confidence

async def ip_geolocation(ip: str) -> Dict:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"http://ip-api.com/json/{ip}")
            if response.status_code == 200:
                data = response.json()
                return {
                    "ip": ip,
                    "country": data.get("country", "N/A"),
                    "region": data.get("regionName", "N/A"),
                    "city": data.get("city", "N/A"),
                    "isp": data.get("isp", "N/A"),
                    "org": data.get("org", "N/A"),
                    "lat": data.get("lat"),
                    "lon": data.get("lon"),
                    "status": "success"
                }
    except:
        pass
    return {"ip": ip, "status": "error", "message": "Geolocation lookup failed"}

async def username_search(username: str) -> Dict:
    sites = {
        "GitHub": f"https://github.com/{username}",
        "Twitter": f"https://twitter.com/{username}",
        "Instagram": f"https://instagram.com/{username}",
        "LinkedIn": f"https://linkedin.com/in/{username}",
        "Reddit": f"https://reddit.com/user/{username}",
        "Telegram": f"https://t.me/{username}",
    }
    
    results = {}
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        for site, url in sites.items():
            try:
                response = await client.get(url, allow_redirects=False)
                results[site] = {
                    "url": url,
                    "exists": response.status_code == 200,
                    "status_code": response.status_code
                }
            except:
                results[site] = {"url": url, "exists": False, "error": True}
    
    return {"username": username, "results": results}

async def email_breach_check(email: str) -> Dict:
    """
    Проверка email на утечках через Have I Been Pwned (HIBP) API.
    Улучшенная версия с rate limiting и детальной информацией о breaches.
    
    Args:
        email: Email адрес для проверки
    
    Returns:
        Словарь с результатами проверки:
        {
            "email": str,
            "breached": bool,
            "breaches": List[Dict],  # Детальная информация о каждой утечке
            "count": int,
            "total_affected": int  # Общее количество затронутых записей
        }
    """
    import time
    import asyncio
    
    api_logger.info(f"OSINT TOOLS | HIBP проверка для: {email}")
    
    # Rate limiting: 1.5 секунды между запросами для бесплатного API
    _hibp_last_request = getattr(email_breach_check, '_last_request', 0)
    current_time = time.time()
    time_since_last = current_time - _hibp_last_request
    
    if time_since_last < 1.5:
        wait_time = 1.5 - time_since_last
        api_logger.debug(f"OSINT TOOLS | HIBP rate limit: ждём {wait_time:.1f}с")
        await asyncio.sleep(wait_time)
    
    email_breach_check._last_request = time.time()
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            headers = {
                "hibp-api-key": "",  # Можно добавить API ключ для большего лимита
                "User-Agent": "OSINT-Toolkit/1.0"
            }
            
            # Проверка на утечки
            response = await client.get(
                f"https://api.haveibeenpwned.com/v3/breachedaccount/{quote(email)}",
                headers=headers
            )
            
            if response.status_code == 200:
                breaches = response.json()
                
                # Обогащаем информацию о breaches
                enriched_breaches = []
                total_affected = 0
                
                for breach in breaches:
                    breach_info = {
                        "name": breach.get("Name", ""),
                        "title": breach.get("Title", ""),
                        "domain": breach.get("Domain", ""),
                        "breach_date": breach.get("BreachDate", ""),
                        "added_date": breach.get("AddedDate", ""),
                        "modified_date": breach.get("ModifiedDate", ""),
                        "pwn_count": breach.get("PwnCount", 0),
                        "description": breach.get("Description", ""),
                        "data_classes": breach.get("DataClasses", []),  # Типы данных в утечке
                        "is_verified": breach.get("IsVerified", False),
                        "is_fabricated": breach.get("IsFabricated", False),
                        "is_sensitive": breach.get("IsSensitive", False),
                        "is_retired": breach.get("IsRetired", False),
                        "is_spam_list": breach.get("IsSpamList", False)
                    }
                    
                    enriched_breaches.append(breach_info)
                    total_affected += breach_info.get("pwn_count", 0)
                
                result = {
                    "email": email,
                    "breached": True,
                    "breaches": enriched_breaches,
                    "count": len(enriched_breaches),
                    "total_affected": total_affected
                }
                result = add_confidence_to_entity(result, "hibp_api", "email", {"public_api": True, "verified": True})
                
                api_logger.info(f"OSINT TOOLS | HIBP: {email} найден в {len(enriched_breaches)} утечках ({total_affected} записей)")
                return result
                
            elif response.status_code == 404:
                result = {"email": email, "breached": False, "breaches": [], "count": 0, "total_affected": 0}
                result = add_confidence_to_entity(result, "hibp_api", "email", {"public_api": True})
                api_logger.info(f"OSINT TOOLS | HIBP: {email} не найден в утечках")
                return result
            elif response.status_code == 429:
                api_logger.warning(f"OSINT TOOLS | HIBP: Rate limit exceeded, пропускаем проверку")
                return {"email": email, "status": "error", "message": "Rate limit exceeded", "breached": False}
            else:
                api_logger.warning(f"OSINT TOOLS | HIBP: Ошибка API {response.status_code}")
                return {"email": email, "status": "error", "message": f"API error: {response.status_code}", "breached": False}
                
    except httpx.TimeoutException:
        api_logger.warning(f"OSINT TOOLS | HIBP: Timeout для {email}")
        return {"email": email, "status": "error", "message": "Timeout", "breached": False}
    except Exception as e:
        api_logger.warning(f"OSINT TOOLS | HIBP: Ошибка для {email}: {str(e)[:100]}")
        return {"email": email, "status": "error", "message": f"Breach check failed: {str(e)[:100]}", "breached": False}

async def subdomain_enumeration(domain: str) -> Dict:
    common_subdomains = ["www", "mail", "ftp", "localhost", "webmail", "smtp", "pop", "ns1", "webdisk", "ns2", "cpanel", "whm", "autodiscover", "autoconfig", "m", "imap", "test", "ns", "blog", "pop3", "dev", "www2", "admin", "forum", "news", "vpn", "ns3", "mail2", "new", "mysql", "old", "lists", "support", "mobile", "mx", "static", "docs", "beta", "web2", "wiki", "api", "cdn", "stats", "dns2", "api1", "www1", "sip", "dns1", "api2", "site", "sites", "cp", "calendar", "wiki", "www3", "demo", "portal", "ns4", "smtp2", "blog2", "mx2", "chat", "wap", "svn", "my", "svn", "photos", "servers", "online", "jobs", "smtp1", "smtp3", "old2", "mail3", "srv", "ad", "adserver", "cs", "radius", "corp", "owa", "owa2", "shop", "sql", "dns", "dns3", "ns5", "secure", "services", "sql2", "panel", "mx3", "id", "logs", "ns6", "www4", "test2", "ns7", "dev2", "web3", "demo2", "beta2", "forum2", "news2", "vpn2", "api3", "cdn2", "mail4", "smtp4", "old3", "blog3", "mx4", "chat2", "wap2", "my2", "photos2", "jobs2", "shop2", "corp2", "secure2", "panel2", "id2", "logs2", "web4", "test3", "dev3", "demo3", "beta3", "forum3", "news3", "vpn3", "api4", "cdn3", "mail5", "smtp5", "old4", "blog4", "mx5", "chat3", "wap3", "my3", "photos3", "jobs3", "shop3", "corp3", "secure3", "panel3", "id3", "logs3"]
    
    found = []
    async with httpx.AsyncClient(timeout=30.0) as client:
        for sub in common_subdomains[:50]:
            try:
                url = f"http://{sub}.{domain}"
                response = await client.get(url, timeout=3.0, follow_redirects=False)
                if response.status_code < 500:
                    found.append({"subdomain": f"{sub}.{domain}", "status": response.status_code})
            except:
                pass
    
    return {"domain": domain, "subdomains": found, "count": len(found)}

def extract_emails(text: str) -> List[str]:
    pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
    return list(set(re.findall(pattern, text)))

def extract_emails_with_confidence(text: str) -> List[Dict]:
    """Извлекает email адреса с confidence scores."""
    emails = extract_emails(text)
    result = []
    for email in emails:
        entity = {"value": email, "type": "email"}
        result.append(add_confidence_to_entity(entity, "regex_extraction", "email"))
    return result

def extract_phones(text: str) -> List[str]:
    patterns = [
        r'\+?[1-9]\d{1,14}',
        r'\+?\d{1,3}[-.\s]?\(?\d{1,4}\)?[-.\s]?\d{1,4}[-.\s]?\d{1,9}',
        r'\d{3}[-.\s]?\d{3}[-.\s]?\d{4}'
    ]
    phones = []
    for pattern in patterns:
        phones.extend(re.findall(pattern, text))
    return list(set(phones))

def extract_ips(text: str) -> List[str]:
    pattern = r'\b(?:\d{1,3}\.){3}\d{1,3}\b'
    return list(set(re.findall(pattern, text)))

def extract_domains(text: str) -> List[str]:
    pattern = r'(?:https?://)?(?:www\.)?([a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*)'
    domains = re.findall(pattern, text)
    return list(set([d for d in domains if '.' in d and len(d) > 3]))
