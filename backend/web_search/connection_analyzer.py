import re
import httpx
from typing import Dict, List, Set, Tuple
from utils.logger import api_logger
from urllib.parse import urlparse
import asyncio
from utils.confidence_scorer import add_confidence_to_entity

async def extract_entities_from_url(url: str, target: str) -> Dict:

    api_logger.info(f"CONNECTION ANALYZER | Извлечение сущностей из: {url}")
    
    entities = {
        "usernames": set(),
        "emails": set(),
        "names": set(),
        "phones": set(),
        "domains": set()
    }
    
    try:
        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
            response = await client.get(url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            })
            
            if response.status_code != 200:
                return {"entities": entities, "error": f"Status {response.status_code}"}
            
            content = response.text.lower()
            
            email_pattern = r'\b[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}\b'
            emails = re.findall(email_pattern, content)
            entities["emails"].update(emails)
            
            phone_patterns = [
                r'\b\+?[1-9]\d{10,14}\b',
                r'\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b',
                r'\b\+7\s?\(?\d{3}\)?\s?\d{3}[-.\s]?\d{2}[-.\s]?\d{2}\b',
            ]
            for pattern in phone_patterns:
                phones = re.findall(pattern, content)
                entities["phones"].update(phones)
            
            username_patterns = [
                r'@([a-z0-9_]{3,30})',  # Twitter/Telegram style
                r'github\.com/([a-z0-9_-]{1,39})',  # GitHub
                r'twitter\.com/([a-z0-9_]{1,15})',  # Twitter
                r'instagram\.com/([a-z0-9_.]{1,30})',  # Instagram
                r'reddit\.com/u(ser)?/([a-z0-9_-]{3,20})',  # Reddit
                r't\.me/([a-z0-9_]{5,32})',  # Telegram
                r'/u(ser)?/([a-z0-9_-]{3,30})',  # Generic user URLs
            ]
            for pattern in username_patterns:
                matches = re.findall(pattern, content, re.IGNORECASE)
                for match in matches:
                    username = match if isinstance(match, str) else match[0] if match else ""
                    if username and len(username) > 2 and username.lower() != target.lower():
                        entities["usernames"].add(username)
            
            domain_pattern = r'https?://([a-z0-9.-]+\.[a-z]{2,})'
            domains = re.findall(domain_pattern, content)
            entities["domains"].update(domains)
            
    except Exception as e:
        api_logger.warning(f"CONNECTION ANALYZER | Ошибка извлечения из {url}: {str(e)[:100]}")
        return {"entities": entities, "error": str(e)}
    
    entities_list = {
        "usernames": [],
        "emails": [],
        "names": [],
        "phones": [],
        "domains": []
    }
    
    for username in list(entities["usernames"])[:20]:
        entity = {"value": username, "type": "username"}
        entities_list["usernames"].append(add_confidence_to_entity(entity, "html_extraction", "username"))
    
    for email in list(entities["emails"])[:20]:
        entity = {"value": email, "type": "email"}
        entities_list["emails"].append(add_confidence_to_entity(entity, "html_extraction", "email"))
    
    for name in list(entities["names"])[:20]:
        entity = {"value": name, "type": "name"}
        entities_list["names"].append(add_confidence_to_entity(entity, "html_extraction", "name"))
    
    for phone in list(entities["phones"])[:10]:
        entity = {"value": phone, "type": "phone"}
        entities_list["phones"].append(add_confidence_to_entity(entity, "html_extraction", "phone"))
    
    for domain in list(entities["domains"])[:30]:
        entity = {"value": domain, "type": "domain"}
        entities_list["domains"].append(add_confidence_to_entity(entity, "html_extraction", "domain"))
    
    result = {
        "url": url,
        "entities": entities_list
    }
    
    total_entities = sum(len(v) for v in result["entities"].values())
    api_logger.info(f"CONNECTION ANALYZER | Найдено {total_entities} сущностей в {url}")
    
    return result

async def analyze_connections(target: str, web_results: List[Dict], limit_urls: int = 10) -> Dict:

    api_logger.info(f"CONNECTION ANALYZER | Анализ связей для: {target}")
    
    connections = {
        "target": target,
        "common_platforms": {},  # Платформы, где найден target
        "shared_usernames": {},  # Другие пользователи на тех же платформах
        "shared_domains": {},  # Общие домены/сайты
        "potential_connections": [],  # Потенциальные связи (люди на тех же сайтах)
        "connection_graph": {
            "nodes": [],
            "edges": []
        }
    }
    
    if not web_results:
        return connections
    
    urls_to_analyze = []
    priority_domains = ['github.com', 'twitter.com', 'x.com', 'instagram.com', 
                       'facebook.com', 'vk.com', 'reddit.com', 'linkedin.com', 
                       'telegram.org', 'stackoverflow.com', 'dev.to', 'medium.com']
    
    for item in web_results:
        url = item.get('url', '')
        if any(domain in url.lower() for domain in priority_domains):
            urls_to_analyze.append(url)
    
    for item in web_results:
        url = item.get('url', '')
        if url not in urls_to_analyze and len(urls_to_analyze) < limit_urls:
            urls_to_analyze.append(url)
    
    urls_to_analyze = urls_to_analyze[:limit_urls]
    api_logger.info(f"CONNECTION ANALYZER | Анализирую {len(urls_to_analyze)} URL")
    
    extracted_data = []
    for url in urls_to_analyze:
        try:
            data = await extract_entities_from_url(url, target)
            if "error" not in data:
                extracted_data.append(data)
            await asyncio.sleep(0.5)
        except Exception as e:
            api_logger.warning(f"CONNECTION ANALYZER | Ошибка анализа {url}: {str(e)[:50]}")
            continue
    
    all_usernames = set()
    all_domains = set()
    platform_users = {}
    
    for data in extracted_data:
        url = data.get("url", "")
        entities = data.get("entities", {})
        
        parsed = urlparse(url)
        platform = parsed.netloc.replace("www.", "")
        
        if platform not in platform_users:
            platform_users[platform] = []
        
        usernames = entities.get("usernames", [])
        all_usernames.update(usernames)
        platform_users[platform].extend(usernames)
        
        domains = entities.get("domains", [])
        all_domains.update(domains)
    
    target_platforms = []
    for item in web_results:
        url = item.get('url', '')
        parsed = urlparse(url)
        platform = parsed.netloc.replace("www.", "")
        if platform not in target_platforms:
            target_platforms.append(platform)
            connections["common_platforms"][platform] = url
    
    potential_connections = {}
    for platform, users in platform_users.items():
        if platform in target_platforms:
            for user in users:
                if user.lower() != target.lower() and len(user) > 2:
                    if user not in potential_connections:
                        potential_connections[user] = {
                            "username": user,
                            "shared_platforms": [],
                            "shared_count": 0
                        }
                    potential_connections[user]["shared_platforms"].append(platform)
                    potential_connections[user]["shared_count"] += 1
    
    connections["potential_connections"] = sorted(
        potential_connections.values(),
        key=lambda x: x["shared_count"],
        reverse=True
    )[:20]
    

    nodes = [{"id": target, "label": target, "type": "target"}]
    for conn in connections["potential_connections"][:10]:  # Топ-10 для графа
        nodes.append({
            "id": conn["username"],
            "label": conn["username"],
            "type": "connection"
        })
    
    edges = []
    for conn in connections["potential_connections"][:10]:
        edges.append({
            "source": target,
            "target": conn["username"],
            "from": target,
            "to": conn["username"],
            "label": f"{conn['shared_count']} платформ",
            "platforms": conn["shared_platforms"]
        })
    
    connections["connection_graph"] = {
        "nodes": nodes,
        "edges": edges,
        "links": edges
    }
    
    api_logger.info(f"CONNECTION ANALYZER | Найдено {len(connections['potential_connections'])} потенциальных связей")
    
    return connections
