"""
Модуль для работы с LeakOSINT API (leakosintapi.com)
Документация: https://leakosintapi.com/
"""

import asyncio
import os
import math
import json
import re
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
from datetime import datetime, timedelta

# API конфигурация
LEAKOSINT_API_URL = "https://leakosintapi.com/"
LEAKOSINT_TOKEN = os.getenv("LEAKOSINT_TOKEN", "")
LEAKOSINT_ENABLED = bool(LEAKOSINT_TOKEN)

# Rate limiting: 1 запрос в секунду
_last_request_time = None
_min_request_interval = 1.0  # секунды


def calculate_complexity(query: str) -> int:
    """
    Вычисляет сложность запроса на основе количества слов.
    
    Правила:
    - Даты не считаются словами
    - Строки короче 4 символов не считаются словами
    - Числа короче 6 символов не считаются словами
    - Текст в двойных кавычках считается одним словом (точный поиск)
    
    Returns:
        Complexity значение: 1, 5, 16 или 40
    """
    # Если запрос в кавычках - точный поиск, Complexity = 1
    if query.strip().startswith('"') and query.strip().endswith('"'):
        return 1
    
    # Убираем кавычки для анализа
    text = query.strip('"').strip()
    
    # Разбиваем на слова
    words = text.split()
    
    # Фильтруем слова по правилам
    valid_words = []
    for word in words:
        # Проверяем, не дата ли это (примеры: 2024-01-01, 01.01.2024, 2024/01/01)
        if re.match(r'\d{1,4}[-./]\d{1,2}[-./]\d{1,4}', word):
            continue
        
        # Проверяем, не число ли это (меньше 6 цифр)
        if re.match(r'^\d{1,5}$', word):
            continue
        
        # Проверяем длину строки (меньше 4 символов)
        if len(word) < 4:
            continue
        
        valid_words.append(word)
    
    word_count = len(valid_words)
    
    if word_count == 0:
        return 1
    elif word_count == 1:
        return 1
    elif word_count == 2:
        return 5
    elif word_count == 3:
        return 16
    else:
        return 40


def calculate_cost(limit: int, complexity: int) -> float:
    """
    Вычисляет стоимость запроса в долларах.
    
    Формула: (5 + sqrt(Limit * Complexity)) / 5000
    
    Args:
        limit: Лимит поиска (100-10000)
        complexity: Сложность запроса (1, 5, 16 или 40)
    
    Returns:
        Стоимость в долларах
    """
    return (5 + math.sqrt(limit * complexity)) / 5000


async def leakosint_search(
    query: str,
    limit: int = 100,
    lang: str = "ru",
    token: Optional[str] = None,
    request_type: str = "json"
) -> Dict:
    """
    Поиск в базах данных через LeakOSINT API.
    
    Args:
        query: Строка поиска (email, имя, телефон и т.д.)
        limit: Лимит поиска (100-10000, по умолчанию 100)
        lang: Код языка (по умолчанию "ru")
        token: API токен (если не указан, используется из переменных окружения)
        request_type: Тип отчёта: "json", "short", "html" (по умолчанию "json")
    
    Returns:
        Словарь с результатами поиска
    """
    global _last_request_time
    
    if not LEAKOSINT_ENABLED and not token:
        api_logger.warning("LEAKOSINT | Токен не настроен. Установите переменную окружения LEAKOSINT_TOKEN")
        return {
            "error": "LEAKOSINT_TOKEN not configured",
            "query": query,
            "results": []
        }
    
    api_token = token or LEAKOSINT_TOKEN
    
    # Rate limiting: минимум 1 секунда между запросами
    if _last_request_time:
        elapsed = (datetime.now() - _last_request_time).total_seconds()
        if elapsed < _min_request_interval:
            wait_time = _min_request_interval - elapsed
            api_logger.debug(f"LEAKOSINT | Rate limit: ожидание {wait_time:.2f}с")
            await asyncio.sleep(wait_time)
    
    _last_request_time = datetime.now()
    
    # Ограничение limit (100-10000)
    limit = max(100, min(10000, limit))
    
    # Вычисляем сложность и стоимость
    complexity = calculate_complexity(query)
    cost = calculate_cost(limit, complexity)
    
    api_logger.info(f"LEAKOSINT | Запрос: '{query}' | Limit: {limit} | Complexity: {complexity} | Cost: ${cost:.6f}")
    
    try:
        # Формируем данные запроса
        request_data = {
            "token": api_token,
            "request": query,
            "limit": limit,
            "lang": lang,
            "type": request_type
        }
        
        async with httpx.AsyncClient(timeout=60.0) as client:
            response = await client.post(LEAKOSINT_API_URL, json=request_data)
            
            if response.status_code != 200:
                api_logger.error(f"LEAKOSINT | Ошибка HTTP {response.status_code}: {response.text[:200]}")
                return {
                    "error": f"HTTP {response.status_code}",
                    "query": query,
                    "results": [],
                    "details": response.text[:200]
                }
            
            try:
                data = response.json()
            except json.JSONDecodeError:
                api_logger.error(f"LEAKOSINT | Невалидный JSON ответ")
                return {
                    "error": "Invalid JSON response",
                    "query": query,
                    "results": []
                }
            
            # Проверяем наличие ошибок в ответе
            if "Error code" in data:
                error_msg = data.get("Error code", "Unknown error")
                api_logger.error(f"LEAKOSINT | Ошибка API: {error_msg}")
                return {
                    "error": error_msg,
                    "query": query,
                    "results": []
                }
            
            # Парсим результаты
            results = []
            databases_found = 0
            total_records = 0
            
            if "List" in data and isinstance(data["List"], dict):
                for db_name, db_data in data["List"].items():
                    if db_name == "No results found":
                        continue
                    
                    databases_found += 1
                    
                    db_info = db_data.get("InfoLeak", "")
                    db_records = db_data.get("Data", [])
                    
                    if isinstance(db_records, list):
                        total_records += len(db_records)
                        
                        # Преобразуем записи в унифицированный формат
                        for record in db_records:
                            if isinstance(record, dict):
                                results.append({
                                    "database": db_name,
                                    "info": db_info,
                                    "data": record,
                                    "fields": list(record.keys()) if record else []
                                })
            
            api_logger.info(f"LEAKOSINT | Найдено: {databases_found} баз, {total_records} записей")
            
            return {
                "query": query,
                "success": True,
                "databases_count": databases_found,
                "records_count": total_records,
                "results": results,
                "raw_response": data if request_type == "json" else None,
                "cost": cost,
                "complexity": complexity,
                "limit": limit
            }
    
    except httpx.TimeoutException:
        api_logger.error(f"LEAKOSINT | Timeout для запроса '{query}'")
        return {
            "error": "Request timeout",
            "query": query,
            "results": []
        }
    except Exception as e:
        api_logger.error(f"LEAKOSINT | Ошибка для '{query}': {str(e)[:200]}", exc_info=True)
        return {
            "error": str(e)[:200],
            "query": query,
            "results": []
        }


async def leakosint_search_multiple(
    queries: List[str],
    limit: int = 100,
    lang: str = "ru",
    token: Optional[str] = None
) -> Dict:
    """
    Поиск по нескольким запросам одновременно.
    API поддерживает массив запросов в одном запросе.
    
    Args:
        queries: Список строк для поиска
        limit: Лимит поиска для каждого запроса
        lang: Код языка
        token: API токен
    
    Returns:
        Словарь с результатами для каждого запроса
    """
    global _last_request_time
    
    if not LEAKOSINT_ENABLED and not token:
        return {
            "error": "LEAKOSINT_TOKEN not configured",
            "queries": queries,
            "results": {}
        }
    
    api_token = token or LEAKOSINT_TOKEN
    
    # Rate limiting
    if _last_request_time:
        elapsed = (datetime.now() - _last_request_time).total_seconds()
        if elapsed < _min_request_interval:
            wait_time = _min_request_interval - elapsed
            await asyncio.sleep(wait_time)
    
    _last_request_time = datetime.now()
    
    limit = max(100, min(10000, limit))
    
    try:
        request_data = {
            "token": api_token,
            "request": queries,  # Массив запросов
            "limit": limit,
            "lang": lang,
            "type": "json"
        }
        
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(LEAKOSINT_API_URL, json=request_data)
            
            if response.status_code != 200:
                return {
                    "error": f"HTTP {response.status_code}",
                    "queries": queries,
                    "results": {}
                }
            
            data = response.json()
            
            if "Error code" in data:
                return {
                    "error": data.get("Error code", "Unknown error"),
                    "queries": queries,
                    "results": {}
                }
            
            # Парсим результаты для каждого запроса
            # API возвращает объединенные результаты для всех запросов
            # или структурированные по запросам (зависит от API)
            
            return {
                "queries": queries,
                "success": True,
                "raw_response": data,
                "limit": limit
            }
    
    except Exception as e:
        api_logger.error(f"LEAKOSINT | Ошибка множественного поиска: {str(e)[:200]}", exc_info=True)
        return {
            "error": str(e)[:200],
            "queries": queries,
            "results": {}
        }
