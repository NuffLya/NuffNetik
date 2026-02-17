import httpx
import asyncio
import subprocess
import json
import re
import os
from typing import Dict, List, Optional
from utils.logger import api_logger
from utils.confidence_scorer import add_confidence_to_entity
from concurrent.futures import ThreadPoolExecutor

executor = ThreadPoolExecutor(max_workers=3)

async def holehe_email_check(email: str) -> Dict:
    """
    Проверка email на утечках и регистрации на 100+ сайтах через Holehe.
    
    Args:
        email: Email адрес для проверки
    
    Returns:
        Словарь с результатами проверки:
        {
            "email": str,
            "breached": bool,
            "registered_sites": List[Dict],  # Сайты где найден email
            "total_found": int
        }
    """
    api_logger.info(f"BREACH TOOLS | Holehe проверка для: {email}")
    
    result = {
        "email": email,
        "breached": False,
        "registered_sites": [],
        "total_found": 0,
        "error": None
    }
    
    try:
        try:
            import holehe
            api_logger.info(f"BREACH TOOLS | Holehe успешно импортирован")
        except ImportError:
            api_logger.warning(f"BREACH TOOLS | Holehe не установлен. Установите: pip install holehe")
            result["error"] = "Holehe не установлен. Установите: pip install holehe"
            return result
        
        try:
            # Holehe работает синхронно, запускаем в executor
            def run_holehe():
                try:
                    from holehe import core
                    results = core.search(email)
                    
                    registered = []
                    for site_name, site_data in results.items():
                        if isinstance(site_data, dict):
                            exists = site_data.get("exists", False)
                            email_value = site_data.get("email", email)
                            http_status = site_data.get("httpStatus", 0)
                            
                            if exists:
                                registered.append({
                                    "site": site_name,
                                    "email": email_value,
                                    "status": http_status,
                                    "url": site_data.get("url", ""),
                                    "breach": site_data.get("breach", False)
                                })
                    
                    return registered
                except Exception as e:
                    api_logger.warning(f"BREACH TOOLS | Holehe ошибка выполнения: {str(e)[:100]}")
                    return []
            
            loop = asyncio.get_running_loop()
            registered_sites = await asyncio.wait_for(
                loop.run_in_executor(executor, run_holehe),
                timeout=60.0  # Holehe может работать долго
            )
            
            result["registered_sites"] = registered_sites
            result["total_found"] = len(registered_sites)
            result["breached"] = any(site.get("breach", False) for site in registered_sites)
            
            api_logger.info(f"BREACH TOOLS | Holehe: найдено {result['total_found']} регистраций для {email}")
            
        except asyncio.TimeoutError:
            result["error"] = "Timeout (Holehe работал слишком долго)"
            api_logger.warning(f"BREACH TOOLS | Holehe таймаут для {email}")
        except Exception as e:
            result["error"] = str(e)[:100]
            api_logger.warning(f"BREACH TOOLS | Holehe ошибка: {str(e)[:100]}")
    
    except Exception as e:
        result["error"] = str(e)[:100]
        api_logger.error(f"BREACH TOOLS | Ошибка Holehe: {str(e)[:100]}")
    
    return result

async def sherlock_search(username: str) -> Dict:
    """
    Поиск username на сотнях сайтов через Sherlock (open-source).
    Дополняет Maigret, так как использует другой набор сайтов.
    
    Args:
        username: Username для поиска
    
    Returns:
        Словарь с результатами проверки:
        {
            "username": str,
            "results": Dict,  # Сайт -> {exists: bool, url: str}
            "total_found": int
        }
    """
    api_logger.info(f"BREACH TOOLS | Sherlock поиск для: {username}")
    
    result = {
        "username": username,
        "results": {},
        "total_found": 0,
        "error": None
    }
    
    try:
        def run_sherlock():
            try:
                import shlex
                
                # Используем текстовый вывод, так как JSON может не работать
                cmd = shlex.split(f"sherlock {username} --timeout 10 --print-found --no-color")
                process = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=120
                )
                
                # Парсим текстовый вывод
                if process.stdout:
                    lines = process.stdout.split('\n')
                    results = {}
                    for line in lines:
                        # Формат: [+] SiteName: URL
                        if '[+]' in line and ':' in line:
                            # Извлекаем сайт и URL: [+] SiteName: URL
                            parts = line.split(':', 1)
                            if len(parts) == 2:
                                site_part = parts[0].strip()
                                url = parts[1].strip()
                                # Извлекаем название сайта из "[+] SiteName"
                                site_match = re.search(r'\[\+\]\s+(.+)', site_part)
                                if site_match:
                                    site = site_match.group(1).strip()
                                    if site and url and url.startswith('http'):
                                        # Валидация: проверяем, что URL содержит username
                                        username_lower = username.lower()
                                        url_lower = url.lower()
                                        
                                        # Discord: общий домен без username, пропускаем
                                        if site.lower() == "discord":
                                            if "discord.com" in url_lower and username_lower not in url_lower:
                                                continue
                                        
                                        # Minecraft API: это API endpoint, не профиль
                                        if site.lower() == "minecraft":
                                            if "api.mojang.com" in url_lower:
                                                continue
                                        
                                        # Xbox Gamertag: это поиск, не профиль
                                        if site.lower() == "xbox gamertag":
                                            if "xboxgamertag.com/search" in url_lower:
                                                continue
                                        
                                        # TikTok: проверяем, что URL содержит @username
                                        if site.lower() == "tiktok":
                                            if f"@{username_lower}" not in url_lower:
                                                continue
                                            # Дополнительная валидация: проверяем через HTTP
                                            try:
                                                import httpx
                                                tiktok_url = f"https://www.tiktok.com/@{username_lower}"
                                                with httpx.Client(timeout=5.0, follow_redirects=True) as client:
                                                    response = client.get(tiktok_url, headers={"User-Agent": "Mozilla/5.0"})
                                                    # TikTok возвращает 200 даже для несуществующих профилей, но в HTML есть маркеры
                                                    if response.status_code == 200:
                                                        # Проверяем наличие маркеров существующего профиля
                                                        if "User not found" in response.text or "Couldn't find this account" in response.text:
                                                            continue
                                                        # Если есть данные профиля - это валидный профиль
                                                        if f'@{username_lower}' in response.text or '"uniqueId":"' in response.text:
                                                            pass  # Профиль существует
                                                        else:
                                                            continue  # Неопределенный результат, пропускаем
                                            except:
                                                # Если проверка не удалась, пропускаем TikTok
                                                continue
                                        
                                        results[site] = {
                                            "exists": True,
                                            "url": url,
                                            "status": "found"
                                        }
                    if results:
                        return results
                
                return {}
            except (FileNotFoundError, subprocess.TimeoutExpired) as e:
                api_logger.warning(f"BREACH TOOLS | Sherlock CLI недоступен: {str(e)[:50]}")
                return {}
            except Exception as e:
                api_logger.warning(f"BREACH TOOLS | Sherlock ошибка выполнения: {str(e)[:100]}")
                return {}
        
        loop = asyncio.get_running_loop()
        sherlock_results = await asyncio.wait_for(
            loop.run_in_executor(executor, run_sherlock),
            timeout=180.0  # Sherlock может работать долго
        )
        
        result["results"] = sherlock_results
        result["total_found"] = len([s for s in sherlock_results.values() if s.get("exists")])
        
        # Добавляем confidence scores
        for site, site_data in result["results"].items():
            if site_data.get("exists"):
                result["results"][site] = add_confidence_to_entity(
                    site_data,
                    "sherlock",
                    "username",
                    {"verified": True}
                )
        
        api_logger.info(f"BREACH TOOLS | Sherlock: найдено {result['total_found']} профилей для {username}")
        
    except asyncio.TimeoutError:
        result["error"] = "Timeout"
        api_logger.warning(f"BREACH TOOLS | Sherlock таймаут для {username}")
    except Exception as e:
        result["error"] = str(e)[:100]
        api_logger.error(f"BREACH TOOLS | Ошибка Sherlock: {str(e)[:100]}")
    
    return result
