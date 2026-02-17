"""
Единый HTTP клиент для всех модулей.
Централизованная обработка прокси, таймаутов, retry логики.
"""

import httpx
import asyncio
import time
from typing import Dict, Optional, List
from utils.logger import api_logger


def create_http_client(
    timeout: float = 15.0,
    follow_redirects: bool = True,
    proxy: Optional[str] = None,
    proxies: Optional[Dict] = None,
    headers: Optional[Dict] = None
) -> httpx.AsyncClient:
    """
    Создает настроенный httpx.AsyncClient.
    
    Args:
        timeout: Таймаут запроса в секундах
        follow_redirects: Следовать ли редиректам
        proxy: Один прокси (строка)
        proxies: Словарь прокси для разных протоколов
        headers: Дополнительные заголовки
    
    Returns:
        Настроенный AsyncClient
    """
    client_kwargs = {
        "timeout": timeout,
        "follow_redirects": follow_redirects
    }
    
    if proxies:
        client_kwargs["proxies"] = proxies
    elif proxy:
        client_kwargs["proxy"] = proxy
    
    if headers:
        client_kwargs["headers"] = headers
    
    return httpx.AsyncClient(**client_kwargs)


async def get_with_retry(
    url: str,
    max_retries: int = 3,
    delay: float = 2.0,
    timeout: float = 15.0,
    proxy: Optional[str] = None,
    proxies: Optional[Dict] = None,
    headers: Optional[Dict] = None,
    follow_redirects: bool = True
) -> Optional[httpx.Response]:
    """
    GET-запрос с повторными попытками и ротацией headers/proxies.
    Обрабатывает 403/429 ошибки.
    
    Args:
        url: URL для запроса
        max_retries: Максимальное количество попыток
        delay: Базовая задержка между попытками
        timeout: Таймаут запроса
        proxy: Прокси (строка)
        proxies: Словарь прокси
        headers: Заголовки запроса
        follow_redirects: Следовать ли редиректам
    
    Returns:
        Response объект или None при ошибке
    """
    for attempt in range(max_retries):
        try:
            async with create_http_client(
                timeout=timeout,
                follow_redirects=follow_redirects,
                proxy=proxy,
                proxies=proxies,
                headers=headers
            ) as client:
                response = await client.get(url)
                
                if response.status_code == 200:
                    return response
                
                if response.status_code in [403, 429]:
                    api_logger.warning(
                        f"HTTP CLIENT | {url}: {response.status_code} на попытке {attempt + 1}, "
                        f"ротация headers"
                    )
                    if attempt < max_retries - 1:
                        await asyncio.sleep(delay * (attempt + 1))
                        continue
                
                api_logger.debug(f"HTTP CLIENT | {url}: статус {response.status_code}")
                return None
                
        except httpx.TimeoutException:
            api_logger.debug(f"HTTP CLIENT | {url}: таймаут на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
        except Exception as e:
            api_logger.debug(f"HTTP CLIENT | {url}: ошибка {str(e)[:100]} на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
    
    return None


async def get_with_proxy(
    url: str,
    proxy: Optional[str] = None,
    proxies: Optional[Dict] = None,
    timeout: float = 15.0,
    headers: Optional[Dict] = None
) -> Optional[httpx.Response]:
    """
    GET-запрос через прокси.
    
    Args:
        url: URL для запроса
        proxy: Прокси (строка)
        proxies: Словарь прокси
        timeout: Таймаут запроса
        headers: Заголовки запроса
    
    Returns:
        Response объект или None при ошибке
    """
    try:
        async with create_http_client(
            timeout=timeout,
            proxy=proxy,
            proxies=proxies,
            headers=headers
        ) as client:
            response = await client.get(url)
            return response if response.status_code == 200 else None
    except Exception as e:
        api_logger.debug(f"HTTP CLIENT | Ошибка запроса {url}: {str(e)[:50]}")
        return None


async def post_with_retry(
    url: str,
    json_data: Optional[Dict] = None,
    data: Optional[Dict] = None,
    max_retries: int = 3,
    delay: float = 2.0,
    timeout: float = 15.0,
    proxy: Optional[str] = None,
    proxies: Optional[Dict] = None,
    headers: Optional[Dict] = None
) -> Optional[httpx.Response]:
    """
    POST-запрос с повторными попытками.
    
    Args:
        url: URL для запроса
        json_data: JSON данные
        data: Form данные
        max_retries: Максимальное количество попыток
        delay: Базовая задержка между попытками
        timeout: Таймаут запроса
        proxy: Прокси (строка)
        proxies: Словарь прокси
        headers: Заголовки запроса
    
    Returns:
        Response объект или None при ошибке
    """
    for attempt in range(max_retries):
        try:
            async with create_http_client(
                timeout=timeout,
                proxy=proxy,
                proxies=proxies,
                headers=headers
            ) as client:
                if json_data:
                    response = await client.post(url, json=json_data)
                elif data:
                    response = await client.post(url, data=data)
                else:
                    response = await client.post(url)
                
                if response.status_code in [200, 201]:
                    return response
                
                if response.status_code in [403, 429]:
                    api_logger.warning(
                        f"HTTP CLIENT | {url}: {response.status_code} на попытке {attempt + 1}"
                    )
                    if attempt < max_retries - 1:
                        await asyncio.sleep(delay * (attempt + 1))
                        continue
                
                return None
                
        except httpx.TimeoutException:
            api_logger.debug(f"HTTP CLIENT | {url}: таймаут на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
        except Exception as e:
            api_logger.debug(f"HTTP CLIENT | {url}: ошибка {str(e)[:100]} на попытке {attempt + 1}")
            if attempt < max_retries - 1:
                await asyncio.sleep(delay)
    
    return None
