

import time
import hashlib
import json
from typing import Dict, List, Optional
from pathlib import Path
from utils.logger import api_logger


_BACKEND_DIR = Path(__file__).resolve().parent.parent


class SearchCache:

    def __init__(self, ttl: int = 3600):
        self.ttl = ttl
        self.cache: Dict[str, Dict] = {}
        self.cache_file = _BACKEND_DIR / "data" / "search_cache.json"
        self.load_cache()
    
    def _make_key(self, query: str, target_type: str = "other", region: str = "wt-wt") -> str:
        key_string = f"{query}|{target_type}|{region}"
        return hashlib.md5(key_string.encode()).hexdigest()
    
    def get(self, query: str, target_type: str = "other", region: str = "wt-wt") -> Optional[List[Dict]]:
        key = self._make_key(query, target_type, region)
        
        if key not in self.cache:
            return None
        
        cached_item = self.cache[key]
        current_time = time.time()
        
        if current_time - cached_item.get('timestamp', 0) > self.ttl:
            del self.cache[key]
            self.save_cache()
            return None
        
        api_logger.debug(f"SEARCH CACHE | Найдено в кэше: {query} ({len(cached_item.get('results', []))} результатов)")
        return cached_item.get('results')
    
    def set(self, query: str, results: List[Dict], target_type: str = "other", region: str = "wt-wt") -> None:
        key = self._make_key(query, target_type, region)
        
        self.cache[key] = {
            'query': query,
            'target_type': target_type,
            'region': region,
            'results': results,
            'timestamp': time.time()
        }
        
        if len(self.cache) > 1000:
            sorted_items = sorted(
                self.cache.items(),
                key=lambda x: x[1].get('timestamp', 0)
            )
            for old_key, _ in sorted_items[:len(self.cache) - 1000]:
                del self.cache[old_key]
        
        self.save_cache()
        api_logger.debug(f"SEARCH CACHE | Сохранено в кэш: {query} ({len(results)} результатов)")
    
    def clear(self) -> None:
        self.cache = {}
        self.save_cache()
        api_logger.info("SEARCH CACHE | Кэш очищен")
    
    def load_cache(self) -> None:
        try:
            if self.cache_file.exists():
                with open(self.cache_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    current_time = time.time()
                    
                    for key, item in data.items():
                        if current_time - item.get('timestamp', 0) <= self.ttl:
                            self.cache[key] = item
                    
                    if len(self.cache) < len(data):
                        self.save_cache()
                    
                    api_logger.info(f"SEARCH CACHE | Загружено {len(self.cache)} записей из кэша")
        except Exception as e:
            api_logger.warning(f"SEARCH CACHE | Ошибка загрузки кэша: {e}")
    
    def save_cache(self) -> None:
        try:
            self.cache_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self.cache_file, 'w', encoding='utf-8') as f:
                json.dump(self.cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            api_logger.warning(f"SEARCH CACHE | Ошибка сохранения кэша: {e}")


_global_cache: Optional[SearchCache] = None


def get_search_cache() -> SearchCache:
    global _global_cache
    if _global_cache is None:
        _global_cache = SearchCache()
    return _global_cache
