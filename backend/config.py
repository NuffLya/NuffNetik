"""
Централизованный менеджер конфигурации NuffNetik.

Приоритет значений:
1. Переменные окружения (ENV) — наивысший приоритет
2. config.json — пользовательские настройки через UI
3. DEFAULT_CONFIG — дефолтные значения
"""

import json
import os
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Optional


# Путь относительно корня backend (не зависит от cwd при запуске)
_BACKEND_DIR = Path(__file__).resolve().parent
CONFIG_PATH = _BACKEND_DIR / "data" / "config.json"

DEFAULT_CONFIG: Dict[str, Any] = {
    "public_url": "",
    "backend_port": 8000,
    "cors_origins": ["*"],
    "tokens": {
        "ipinfo_token": "",
        "leakosint_token": "",
        "pipl_api_key": "",
        "osint_industries_api_key": ""
    },
    "ai": {
        "provider": "groq",
        "max_iterations": 5,
        "groq": {
            "api_keys": [],
            "model": "llama-3.3-70b-versatile",
            "model_fast": "llama-3.1-8b-instant"
        },
        "huggingface": {
            "api_keys": [],
            "models": [
                "Qwen/Qwen2.5-72B-Instruct",
                "Qwen/Qwen2.5-7B-Instruct"
            ]
        },
        "openrouter": {
            "api_keys": [],
            "models": [
                "mistralai/mistral-7b-instruct:free"
            ]
        },
        "ollama": {
            "url": "http://localhost:11434",
            "model": "qwen2.5:14b",
            "model_fast": "qwen2.5:7b"
        }
    }
}

# Маппинг ключей config.json -> переменные окружения
ENV_MAPPING: Dict[str, str] = {
    "public_url": "PUBLIC_URL",
    "backend_port": "PORT",
    "tokens.ipinfo_token": "IPINFO_TOKEN",
    "tokens.leakosint_token": "LEAKOSINT_TOKEN",
    "tokens.pipl_api_key": "PIPL_API_KEY",
    "tokens.osint_industries_api_key": "OSINT_INDUSTRIES_API_KEY",
    "ai.ollama.url": "OLLAMA_URL",
}


class ConfigManager:
    """
    Потокобезопасный менеджер конфигурации.

    Загружает config.json при инициализации, позволяет читать/писать значения.
    Env vars всегда имеют приоритет над значениями из файла.
    """

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self._lock = Lock()
        self._config_path = config_path or CONFIG_PATH
        self._data: Dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        """Загружает конфигурацию из файла, мержит с дефолтами."""
        with self._lock:
            self._data = json.loads(json.dumps(DEFAULT_CONFIG))
            if self._config_path.exists():
                try:
                    raw = self._config_path.read_text(encoding="utf-8")
                    file_data = json.loads(raw)
                    self._deep_merge(self._data, file_data)
                except (json.JSONDecodeError, OSError) as e:
                    print(f"[ConfigManager] Ошибка чтения {self._config_path}: {e}")

    def _deep_merge(self, base: Dict, override: Dict) -> None:
        """Рекурсивно мержит override в base (in-place)."""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_merge(base[key], value)
            else:
                base[key] = value

    def get(self, key: str, default: Any = None) -> Any:
        """
        Получить значение конфига.

        Поддерживает dot-notation: config.get("tokens.ipinfo_token")
        Env vars имеют приоритет.
        """
        env_key = ENV_MAPPING.get(key)
        if env_key:
            env_val = os.environ.get(env_key)
            if env_val is not None and env_val != "":
                if key == "backend_port":
                    try:
                        return int(env_val)
                    except ValueError:
                        pass  # невалидный PORT — берём значение из файла/дефолт
                else:
                    return env_val

        with self._lock:
            return self._resolve_dotted(key, default)

    def _resolve_dotted(self, key: str, default: Any = None) -> Any:
        """Разрешает dot-notation ключ в nested dict."""
        parts = key.split(".")
        current: Any = self._data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return default
        return current

    def set(self, key: str, value: Any) -> None:
        """
        Установить значение конфига.

        Поддерживает dot-notation: config.set("tokens.ipinfo_token", "xxx")
        """
        with self._lock:
            parts = key.split(".")
            current = self._data
            for part in parts[:-1]:
                if part not in current or not isinstance(current[part], dict):
                    current[part] = {}
                current = current[part]
            current[parts[-1]] = value

    def update(self, data: Dict[str, Any]) -> None:
        """Обновить несколько значений одновременно (рекурсивный merge)."""
        with self._lock:
            self._deep_merge(self._data, data)

    def save(self) -> None:
        """Сохранить текущую конфигурацию в config.json."""
        with self._lock:
            self._config_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._config_path.write_text(
                    json.dumps(self._data, indent=2, ensure_ascii=False),
                    encoding="utf-8"
                )
            except OSError as e:
                print(f"[ConfigManager] Ошибка записи {self._config_path}: {e}")

    def to_dict(self) -> Dict[str, Any]:
        """Полная копия конфигурации (включая реальные токены)."""
        with self._lock:
            return json.loads(json.dumps(self._data))

    @staticmethod
    def _mask_key(val: str) -> str:
        """Маскирует секретный ключ: показывает первые 4 и последние 4 символа."""
        if not val:
            return ""
        return val[:4] + "****" + val[-4:] if len(val) > 8 else "****"

    def to_safe_dict(self) -> Dict[str, Any]:
        """
        Копия конфигурации с замаскированными токенами и API-ключами.

        Используется для GET /api/config — не отдаёт секреты.
        """
        data = self.to_dict()

        # Маскируем OSINT-токены
        tokens = data.get("tokens", {})
        for token_key in tokens:
            val = self.get(f"tokens.{token_key}", "")
            tokens[token_key] = self._mask_key(val) if val else ""
        data["tokens"] = tokens

        # Маскируем AI API-ключи (массивы)
        ai = data.get("ai", {})
        for provider_key in ("groq", "huggingface", "openrouter"):
            provider_cfg = ai.get(provider_key, {})
            if "api_keys" in provider_cfg and isinstance(provider_cfg["api_keys"], list):
                provider_cfg["api_keys"] = [
                    self._mask_key(k) for k in provider_cfg["api_keys"]
                ]
                # Отдаём количество реальных ключей
                real_keys = self.get(f"ai.{provider_key}.api_keys", [])
                provider_cfg["_keys_count"] = len(real_keys) if isinstance(real_keys, list) else 0
        data["ai"] = ai

        public_url = self.get("public_url", "")
        if public_url:
            data["public_url"] = public_url
        data["backend_port"] = self.get("backend_port", 8000)

        return data

    def reload(self) -> None:
        """Перезагрузить конфигурацию из файла."""
        self._load()


# Singleton-экземпляр
_config_instance: Optional[ConfigManager] = None
_config_lock = Lock()


def get_config() -> ConfigManager:
    """Получить singleton ConfigManager."""
    global _config_instance
    if _config_instance is None:
        with _config_lock:
            if _config_instance is None:
                _config_instance = ConfigManager()
    return _config_instance
