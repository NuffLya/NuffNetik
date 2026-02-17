"""
Специфичные методы для поиска по email согласно мануалу.
EMAIL - ПОДРОБНЫЕ СПОСОБЫ БЕЗ БОТОВ/ФОТО
"""

import asyncio
import re
import json
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
from bs4 import BeautifulSoup
from web_search.advanced_search import get_with_retry, get_base_headers


async def check_haveibeenpwned(email: str) -> Dict:
    """
    Шаг 1: Утечки через haveibeenpwned.com.
    Согласно мануалу: GET haveibeenpwned.com/api/v3/breachedaccount/blackhat1337@mail.ru
    """
    result = {
        "breaches": [],
        "passwords": False,
        "valid": False
    }
    
    try:
        url = f"https://haveibeenpwned.com/api/v3/breachedaccount/{email}?truncateResponse=false"
        api_logger.info(f"EMAIL SEARCH | [HaveIBeenPwned] Проверка: {url}")
        
        headers = get_base_headers()
        headers['hibp-api-key'] = ''  # Если есть API key
        headers['Accept'] = 'application/json'
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if response:
            if response.status_code == 200:
                try:
                    data = response.json()
                    if isinstance(data, list):
                        result["breaches"] = data
                        # Проверяем, есть ли пароли в утечках
                        for breach in data:
                            if 'DataClasses' in breach:
                                if 'Passwords' in breach['DataClasses']:
                                    result["passwords"] = True
                        result["valid"] = True
                except json.JSONDecodeError:
                    api_logger.debug(f"EMAIL SEARCH | [HaveIBeenPwned] Невалидный JSON для {email}")
            elif response.status_code == 404:
                # Нет утечек
                result["valid"] = True
            else:
                api_logger.debug(f"EMAIL SEARCH | [HaveIBeenPwned] Статус {response.status_code} для {email}")
        
        api_logger.info(f"EMAIL SEARCH | [HaveIBeenPwned] {email}: найдено {len(result['breaches'])} утечек, пароли={result['passwords']}")
        
    except Exception as e:
        api_logger.warning(f"EMAIL SEARCH | [HaveIBeenPwned] Ошибка для {email}: {str(e)[:100]}")
    
    return result


async def check_emailrep(email: str) -> Dict:
    """
    Шаг 2: Репутация через emailrep.io.
    Согласно мануалу: GET emailrep.io/blackhat1337@mail.ru
    """
    result = {
        "reputation": None,
        "details": {},
        "references": [],
        "valid": False
    }
    
    try:
        url = f"https://emailrep.io/{email}"
        api_logger.info(f"EMAIL SEARCH | [EmailRep] Проверка: {url}")
        
        headers = get_base_headers()
        headers['Accept'] = 'application/json'
        
        response = await get_with_retry(url, max_retries=3, delay=2.0)
        
        if response and response.status_code == 200:
            try:
                data = response.json()
                if isinstance(data, dict):
                    result["reputation"] = data.get("reputation")
                    result["details"] = data.get("details", {})
                    result["references"] = data.get("references", [])
                    result["valid"] = True
            except json.JSONDecodeError:
                api_logger.debug(f"EMAIL SEARCH | [EmailRep] Невалидный JSON для {email}")
        
        api_logger.info(f"EMAIL SEARCH | [EmailRep] {email}: репутация={result['reputation']}, ссылок={len(result['references'])}")
        
    except Exception as e:
        api_logger.warning(f"EMAIL SEARCH | [EmailRep] Ошибка для {email}: {str(e)[:100]}")
    
    return result


async def check_registrations(email: str) -> Dict:
    """
    Шаг 3: Регистрации через проверку reset-страниц.
    Согласно мануалу: Holehe-style manual GET on sites
    """
    result = {
        "registered_on": [],
        "valid": False
    }
    
    sites_to_check = [
        "yandex.ru",
        "mail.ru",
        "vk.com",
        "gmail.com",
        "outlook.com"
    ]
    
    try:
        for site in sites_to_check:
            try:
                if site in ["yandex.ru", "mail.ru"]:
                    url = f"https://passport.{site}/forgot?email={email}"
                elif site == "vk.com":
                    url = f"https://vk.com/restore?email={email}"
                elif site == "gmail.com":
                    url = f"https://accounts.google.com/signin/v1/challenge/pwd?Email={email}"
                elif site == "outlook.com":
                    url = f"https://account.live.com/resetpassword?email={email}"
                else:
                    continue
                
                response = await get_with_retry(url, max_retries=1, delay=1.0, timeout=10.0)
                if response and response.status_code == 200:
                    # Парсим ответ - ищем индикаторы регистрации
                    text = response.text.lower()
                    # Если есть упоминания о пользователе/аккаунте - вероятно зарегистрирован
                    if any(keyword in text for keyword in ['user', 'account', 'пользователь', 'аккаунт', 'email']):
                        # Но нужно проверить, не ошибка ли это
                        if 'error' not in text and 'не найден' not in text:
                            result["registered_on"].append(site)
            except:
                continue
        
        result["valid"] = len(result["registered_on"]) > 0
        
        api_logger.info(f"EMAIL SEARCH | [Registrations] {email}: зарегистрирован на {len(result['registered_on'])} сайтах")
        
    except Exception as e:
        api_logger.warning(f"EMAIL SEARCH | [Registrations] Ошибка для {email}: {str(e)[:100]}")
    
    return result


async def search_leaks_by_email(email: str) -> List[Dict]:
    """
    Поиск утечек через dorks.
    Согласно мануалу: dork intext:"blackhat1337@mail.ru" site:github.com OR site:forum.*
    """
    results = []
    
    try:
        from web_search import duckduckgo_search
        
        dork = f'intext:"{email}" site:github.com OR site:forum.* OR site:leakpeek.com OR site:pastebin.com'
        api_logger.info(f"EMAIL SEARCH | [Leaks] Dork: {dork}")
        
        search_results = await duckduckgo_search(dork, max_results=20, target_type="email")
        
        for item in search_results:
            results.append({
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("snippet", ""),
                "domain": item.get("domain", ""),
                "source": "leak"
            })
        
        api_logger.info(f"EMAIL SEARCH | [Leaks] {email}: найдено {len(results)} утечек")
        
    except Exception as e:
        api_logger.warning(f"EMAIL SEARCH | [Leaks] Ошибка для {email}: {str(e)[:100]}")
    
    return results


async def email_search_full_cycle(email: str, use_leakosint: bool = True) -> Dict:
    """
    Полный цикл поиска по email согласно мануалу.
    
    Args:
        email: Email адрес для поиска
        use_leakosint: Использовать LeakOSINT API (по умолчанию True)
    """
    result = {
        "email": email,
        "haveibeenpwned": {},
        "emailrep": {},
        "registrations": {},
        "leaks": [],
        "leakosint": {},
        "validated": {},
        "password_leaked": False
    }
    
    api_logger.info(f"EMAIL SEARCH | [Full Cycle] Начало для {email}")
    
    try:
        # Шаг 1: Утечки через HaveIBeenPwned
        pwned_result = await check_haveibeenpwned(email)
        result["haveibeenpwned"] = pwned_result
        result["password_leaked"] = pwned_result.get("passwords", False)
        
        # Шаг 2: Репутация через EmailRep
        emailrep_result = await check_emailrep(email)
        result["emailrep"] = emailrep_result
        
        # Шаг 3: Регистрации
        registrations_result = await check_registrations(email)
        result["registrations"] = registrations_result
        
        # Шаг 4: LeakOSINT API (платный, но более полный)
        leakosint_result = {}
        if use_leakosint:
            try:
                from leakosint_api import leakosint_search
                leakosint_result = await leakosint_search(email, limit=100, lang="ru")
                result["leakosint"] = leakosint_result
                api_logger.info(f"EMAIL SEARCH | [LeakOSINT] {email}: найдено {leakosint_result.get('databases_count', 0)} баз, {leakosint_result.get('records_count', 0)} записей")
            except ImportError:
                api_logger.debug(f"EMAIL SEARCH | LeakOSINT модуль не найден")
            except Exception as e:
                api_logger.warning(f"EMAIL SEARCH | [LeakOSINT] Ошибка для {email}: {str(e)[:100]}")
        
        # Дополнительные утечки через dorks
        leaks_result = await search_leaks_by_email(email)
        result["leaks"] = leaks_result
        
        # Валидация
        breach_count = len(pwned_result.get("breaches", []))
        leak_count = len(leaks_result)
        leakosint_count = leakosint_result.get("records_count", 0) if leakosint_result.get("success") else 0
        
        result["validated"] = {
            "breaches": {
                "valid": breach_count > 0,
                "count": breach_count
            },
            "leaks": {
                "valid": leak_count > 0,
                "count": leak_count
            },
            "leakosint": {
                "valid": leakosint_count > 0,
                "count": leakosint_count,
                "databases": leakosint_result.get("databases_count", 0) if use_leakosint and leakosint_result.get("success") else 0
            },
            "reputation": {
                "value": emailrep_result.get("reputation"),
                "valid": emailrep_result.get("reputation") is not None
            }
        }
        
        total_leaks = breach_count + leak_count + leakosint_count
        api_logger.info(f"EMAIL SEARCH | [Full Cycle] {email}: завершено, утечек={breach_count}+{leak_count}+{leakosint_count}={total_leaks}, пароль утерян={result['password_leaked']}")
        
    except Exception as e:
        api_logger.error(f"EMAIL SEARCH | [Full Cycle] Ошибка для {email}: {str(e)[:200]}", exc_info=True)
        result["error"] = str(e)[:200]
    
    return result
