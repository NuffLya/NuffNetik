"""
Централизованное управление прокси.
Ротация, проверка работоспособности, конфигурация.
"""

from pathlib import Path
from typing import Dict, List, Optional
from utils.logger import api_logger
import httpx
import asyncio

_BACKEND_DIR = Path(__file__).resolve().parent.parent


class ProxyManager:
    """Менеджер прокси для ротации и управления."""

    def __init__(self, config_file: Optional[str] = None):
        self.config_file = Path(config_file) if config_file else _BACKEND_DIR / "data" / "proxies.txt"
        self.proxies: List[str] = []
        self.current_index = 0
        self.enabled = False
        self.proxy_stats: Dict[str, Dict] = {}
        self.load_proxies()
    
    def load_proxies(self) -> None:
        """Загружает список прокси из конфигурации."""
        try:
            if self.config_file.exists():
                proxies_text = self.config_file.read_text(encoding="utf-8").strip()
                self.proxies = [
                    p.strip() for p in proxies_text.split("\n")
                    if p.strip() and not p.strip().startswith("#")
                ]
                self.enabled = len(self.proxies) > 0
                if self.enabled:
                    api_logger.info(f"PROXY MANAGER | Загружено {len(self.proxies)} прокси")
                else:
                    api_logger.info(f"PROXY MANAGER | Прокси не настроены")
            else:
                api_logger.info(f"PROXY MANAGER | Файл конфигурации не найден: {self.config_file}")
        except Exception as e:
            api_logger.warning(f"PROXY MANAGER | Ошибка загрузки прокси: {e}")
    
    def get_next_proxy(self) -> Optional[str]:
        """Возвращает следующий прокси из списка (ротация)."""
        if not self.enabled or not self.proxies:
            return None
        
        proxy = self.proxies[self.current_index % len(self.proxies)]
        self.current_index += 1
        return proxy
    
    def get_proxy_config(self, proxy_string: str) -> Optional[Dict]:
        """
        Преобразует строку прокси в конфигурацию для httpx.
        
        Args:
            proxy_string: Строка прокси (http://user:pass@host:port или socks5://host:port)
        
        Returns:
            Словарь конфигурации прокси или None
        """
        if not proxy_string:
            return None
        
        if proxy_string.startswith("http://") or proxy_string.startswith("https://"):
            return {"http://": proxy_string, "https://": proxy_string}
        elif proxy_string.startswith("socks5://"):
            api_logger.warning(
                f"PROXY MANAGER | SOCKS5 прокси требуют httpx-socks, "
                f"используем как HTTP"
            )
            return {
                "http://": proxy_string.replace("socks5://", "http://"),
                "https://": proxy_string.replace("socks5://", "http://")
            }
        
        return None
    
    async def check_proxy(self, proxy: str, timeout: float = 5.0) -> bool:
        """
        Проверяет работоспособность прокси.
        
        Args:
            proxy: Строка прокси
            timeout: Таймаут проверки
        
        Returns:
            True если прокси работает
        """
        try:
            proxy_config = self.get_proxy_config(proxy)
            if not proxy_config:
                return False
            
            test_url = "https://httpbin.org/ip"
            async with httpx.AsyncClient(
                proxies=proxy_config,
                timeout=timeout,
                follow_redirects=True
            ) as client:
                response = await client.get(test_url)
                if response.status_code == 200:
                    api_logger.debug(f"PROXY MANAGER | Прокси {proxy} работает")
                    return True
        except Exception as e:
            api_logger.debug(f"PROXY MANAGER | Прокси {proxy} не работает: {str(e)[:50]}")
        
        return False
    
    async def get_working_proxy(self) -> Optional[str]:
        """
        Возвращает первый рабочий прокси из списка.
        
        Returns:
            Рабочий прокси или None
        """
        if not self.enabled:
            return None
        
        for proxy in self.proxies:
            if await self.check_proxy(proxy):
                return proxy
        
        return None
    
    def get_proxy_for_request(self) -> Optional[Dict]:
        """
        Возвращает конфигурацию прокси для запроса.
        
        Returns:
            Словарь конфигурации прокси или None
        """
        if not self.enabled:
            return None
        
        proxy = self.get_next_proxy()
        if proxy:
            return self.get_proxy_config(proxy)
        
        return None


_global_proxy_manager: Optional[ProxyManager] = None


def get_proxy_manager() -> ProxyManager:
    """Возвращает глобальный экземпляр ProxyManager."""
    global _global_proxy_manager
    if _global_proxy_manager is None:
        _global_proxy_manager = ProxyManager()
    return _global_proxy_manager
