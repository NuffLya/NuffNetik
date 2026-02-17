"""
LLM-клиент с поддержкой множества провайдеров и ротацией ключей.

Провайдеры:
- Groq (облако, быстро, бесплатно) — console.groq.com
- HuggingFace Inference API — huggingface.co
- OpenRouter (free models) — openrouter.ai
- Ollama (локально, приватно) — ollama.com

Ротация ключей: round-robin + автоматический fallback на следующий ключ при 429/401.
Fallback провайдеров: если все ключи текущего провайдера отказали — пробуем следующий.
Ollama: health-check + retry при connection refused, авто-определение моделей.
"""

import asyncio
import httpx
import json
import os
import subprocess
import sys
from typing import AsyncGenerator, Dict, List, Any, Optional
from dataclasses import dataclass, field
from threading import Lock
from utils.logger import api_logger


# ── Исключения ──────────────────────────────────────────────────

class RateLimitError(Exception):
    """429 Too Many Requests."""
    pass


class AuthError(Exception):
    """401/403 Authentication error."""
    pass


class OrgBanError(Exception):
    """
    Organization-level ban (HTTP 400 'Organization has been restricted').

    Отличие от AuthError: бан на организацию = ВСЕ ключи этого провайдера мертвы,
    перебирать остальные бессмысленно.
    """
    pass


# ── Конфигурация провайдера ──────────────────────────────────────

@dataclass
class ProviderConfig:
    """Конфигурация одного LLM-провайдера."""
    name: str
    api_keys: List[str] = field(default_factory=list)
    model: str = ""
    model_fast: str = ""
    models: List[str] = field(default_factory=list)
    base_url: str = ""
    _key_index: int = 0

    def has_keys(self) -> bool:
        return len(self.api_keys) > 0

    def next_key(self) -> str:
        """Следующий ключ (round-robin)."""
        if not self.api_keys:
            raise ValueError(f"Нет API-ключей для провайдера {self.name}")
        key = self.api_keys[self._key_index % len(self.api_keys)]
        self._key_index += 1
        return key

    def get_model(self, fast: bool = False) -> str:
        """Основная или быстрая модель."""
        if fast and self.model_fast:
            return self.model_fast
        if self.model:
            return self.model
        if self.models:
            return self.models[0]
        return ""


# ── Приоритетный список моделей Ollama ──────────────────────────

# Если у пользователя нет сконфигурированной модели или она отсутствует,
# выбираем лучшую из доступных по приоритету (от мощной к слабой).
OLLAMA_MODEL_PRIORITY = [
    "qwen2.5:14b",
    "command-r7b",
    "qwen2.5:7b",
    "llama3",
    "llama3.1",
    "llama3.2",
    "mistral",
    "phi3",
    "gemma2",
    "gemma",
]


# ── LLM-клиент ──────────────────────────────────────────────────

class LLMClient:
    """
    Унифицированный LLM-клиент с ротацией ключей и fallback между провайдерами.

    Порядок fallback: primary -> groq -> huggingface -> openrouter -> ollama
    При OrgBanError — мгновенный переход к следующему провайдеру (без перебора ключей).
    При connection refused к Ollama — retry с backoff + попытка авто-старта.
    """

    PROVIDER_ORDER = ["groq", "huggingface", "openrouter", "ollama"]

    def __init__(self, providers: Dict[str, ProviderConfig], primary: str = "groq") -> None:
        self.providers = providers
        self.primary = primary
        self._lock = Lock()
        self._ollama_checked = False
        self._ollama_available_models: List[str] = []

    def _get_provider_chain(self) -> List[str]:
        """Порядок провайдеров: сначала primary, потом остальные."""
        chain = [self.primary]
        for p in self.PROVIDER_ORDER:
            if p != self.primary and p in self.providers:
                chain.append(p)
        return chain

    async def generate(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 2048,
        fast: bool = False
    ) -> str:
        """
        Генерация ответа с автоматическим fallback.

        Пробует все ключи текущего провайдера, затем следующие провайдеры.
        При OrgBanError — мгновенный переход к следующему провайдеру.
        При Ollama connection refused — retry с backoff.
        """
        errors = []
        chain = self._get_provider_chain()

        for idx, provider_name in enumerate(chain):
            provider = self.providers.get(provider_name)
            if not provider:
                continue

            is_fallback = idx > 0
            if is_fallback:
                api_logger.info(f"LLM | Fallback → {provider_name}")

            # Ollama не требует ключей
            if provider_name == "ollama":
                try:
                    api_logger.info(
                        f"LLM | Ollama: генерация ({provider.get_model(fast)})..."
                    )
                    result = await self._call_ollama_with_retry(
                        provider, messages, temperature, max_tokens, fast
                    )
                    if is_fallback:
                        api_logger.info(f"LLM | ✓ Ollama ответил успешно (fallback)")
                    return result
                except Exception as e:
                    errors.append(f"ollama: {e}")
                    api_logger.warning(f"LLM | Ollama недоступен: {e}")
                    continue

            if not provider.has_keys():
                api_logger.debug(f"LLM | {provider_name}: нет ключей, пропуск")
                continue

            # Пробуем каждый ключ
            tried_keys = set()
            provider_ok = False
            for _ in range(len(provider.api_keys)):
                key = provider.next_key()
                if key in tried_keys:
                    break
                tried_keys.add(key)

                try:
                    result = await self._call_api(
                        provider_name, provider, key, messages, temperature, max_tokens, fast
                    )
                    if is_fallback:
                        api_logger.info(f"LLM | ✓ {provider_name} ответил успешно (fallback)")
                    provider_ok = True
                    return result
                except OrgBanError as e:
                    api_logger.warning(
                        f"LLM | {provider_name}: бан организации, пропускаю все {len(provider.api_keys)} ключей → fallback"
                    )
                    errors.append(f"{provider_name}: org ban ({e})")
                    break
                except RateLimitError:
                    api_logger.warning(f"LLM | {provider_name}: rate limit, ротация ключа")
                    continue
                except AuthError:
                    api_logger.warning(f"LLM | {provider_name}: невалидный ключ, ротация")
                    continue
                except Exception as e:
                    errors.append(f"{provider_name}: {e}")
                    break

            if not provider_ok and not errors:
                errors.append(f"{provider_name}: все ключи исчерпаны")

        raise RuntimeError(
            f"Все LLM-провайдеры недоступны. Ошибки: {'; '.join(errors)}"
        )

    async def stream(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.3,
        max_tokens: int = 2048,
        fast: bool = False
    ) -> AsyncGenerator[str, None]:
        """Стриминг с fallback."""
        provider_name = self.primary
        provider = self.providers.get(provider_name)

        if provider_name == "ollama" and provider:
            await self._ensure_ollama_ready(provider)
            async for token in self._stream_ollama(provider, messages, temperature, max_tokens, fast):
                yield token
            return

        if provider and provider.has_keys():
            key = provider.next_key()
            try:
                async for token in self._stream_openai_compat(
                    provider_name, provider, key, messages, temperature, max_tokens, fast
                ):
                    yield token
                return
            except (OrgBanError, AuthError, RateLimitError) as e:
                api_logger.warning(f"LLM | Stream {provider_name} ошибка: {e}, fallback на generate")

        # Fallback: полная генерация с fallback-цепочкой
        result = await self.generate(messages, temperature, max_tokens, fast)
        yield result

    # ── Ollama: retry + health-check + авто-определение ──────────

    async def _ensure_ollama_ready(self, provider: ProviderConfig) -> None:
        """
        Проверяет доступность Ollama и наличие нужной модели.
        При connection refused — пробует подождать (Ollama может стартовать).
        Если модель не найдена — выбирает лучшую из доступных.
        """
        if self._ollama_checked:
            return

        base_url = provider.base_url

        # Health-check
        for attempt in range(3):
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(f"{base_url}/api/tags")
                    if resp.status_code == 200:
                        data = resp.json()
                        self._ollama_available_models = [
                            m.get("name", "") for m in data.get("models", [])
                        ]
                        api_logger.info(
                            f"LLM | Ollama доступен, модели: {self._ollama_available_models}"
                        )
                        break
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if attempt == 0:
                    api_logger.info("LLM | Ollama не отвечает, пробую запустить...")
                    self._try_start_ollama()
                wait = 3 * (attempt + 1)
                api_logger.info(f"LLM | Ollama: retry через {wait}с (attempt {attempt + 1}/3)")
                await asyncio.sleep(wait)
            except Exception as e:
                api_logger.warning(f"LLM | Ollama health-check ошибка: {e}")
                break

        # Проверяем, есть ли нужная модель
        if self._ollama_available_models:
            requested = provider.get_model()
            # Нормализуем имена для сравнения (ollama может возвращать "qwen2.5:14b" или "qwen2.5:14b-instruct")
            available_names = set(self._ollama_available_models)
            available_base = {m.split(":")[0] for m in self._ollama_available_models}

            if requested not in available_names and requested.split(":")[0] not in available_base:
                best = self._pick_best_model(self._ollama_available_models)
                if best:
                    api_logger.warning(
                        f"LLM | Ollama: модель '{requested}' не найдена, "
                        f"переключаюсь на '{best}'"
                    )
                    provider.model = best

        self._ollama_checked = True

    def _pick_best_model(self, available: List[str]) -> str:
        """Выбирает лучшую модель из доступных по приоритету."""
        available_base = {}
        for m in available:
            base = m.split(":")[0]
            if base not in available_base:
                available_base[base] = m

        for preferred in OLLAMA_MODEL_PRIORITY:
            base_pref = preferred.split(":")[0]
            # Точное совпадение
            if preferred in available:
                return preferred
            # Совпадение по базовому имени
            if base_pref in available_base:
                return available_base[base_pref]

        # Если ничего из приоритетного нет — вернуть первую доступную
        return available[0] if available else ""

    @staticmethod
    def _try_start_ollama() -> None:
        """Попытка запустить Ollama в фоне (Windows/Linux)."""
        try:
            if sys.platform == "win32":
                # На Windows Ollama обычно ставится как desktop app
                ollama_paths = [
                    os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
                    r"C:\Program Files\Ollama\ollama.exe",
                ]
                for path in ollama_paths:
                    if os.path.exists(path):
                        subprocess.Popen(
                            [path, "serve"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW
                        )
                        api_logger.info(f"LLM | Ollama: запущен из {path}")
                        return
            else:
                # Linux/macOS
                subprocess.Popen(
                    ["ollama", "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
                api_logger.info("LLM | Ollama: запущен serve в фоне")
                return
        except Exception as e:
            api_logger.warning(f"LLM | Не удалось запустить Ollama: {e}")

    async def _call_ollama_with_retry(
        self,
        provider: ProviderConfig,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        fast: bool,
        max_retries: int = 2
    ) -> str:
        """Вызов Ollama с retry при connection refused."""
        await self._ensure_ollama_ready(provider)

        last_error = None
        for attempt in range(max_retries + 1):
            try:
                return await self._call_ollama(provider, messages, temperature, max_tokens, fast)
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                last_error = e
                if attempt < max_retries:
                    wait = 2 * (attempt + 1)
                    api_logger.info(f"LLM | Ollama connection failed, retry {attempt + 1}/{max_retries} через {wait}с")
                    self._try_start_ollama()
                    await asyncio.sleep(wait)
            except Exception as e:
                raise e

        raise RuntimeError(f"Ollama недоступен после {max_retries + 1} попыток: {last_error}")

    # ── Вызовы API ──────────────────────────────────────────────────

    async def _call_api(
        self,
        provider_name: str,
        provider: ProviderConfig,
        api_key: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        fast: bool
    ) -> str:
        """Вызов OpenAI-совместимого API (Groq, HuggingFace, OpenRouter)."""
        url, headers, model = self._build_request(provider_name, provider, api_key, fast)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False
        }

        async with httpx.AsyncClient(timeout=120.0) as client:
            resp = await client.post(url, headers=headers, json=payload)

            if resp.status_code == 429:
                raise RateLimitError(f"{provider_name} rate limit")
            if resp.status_code in (401, 403):
                raise AuthError(f"{provider_name} auth error: {resp.status_code}")

            # HTTP 400 с "Organization has been restricted" — бан организации
            if resp.status_code == 400:
                body_text = resp.text[:500]
                if "restricted" in body_text.lower() or "organization" in body_text.lower():
                    raise OrgBanError(f"{provider_name} HTTP 400: {body_text[:200]}")
                raise RuntimeError(f"{provider_name} HTTP 400: {body_text[:300]}")

            if resp.status_code != 200:
                raise RuntimeError(f"{provider_name} HTTP {resp.status_code}: {resp.text[:300]}")

            data = resp.json()
            return data["choices"][0]["message"]["content"]

    async def _call_ollama(
        self,
        provider: ProviderConfig,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        fast: bool
    ) -> str:
        """Вызов Ollama API."""
        url = f"{provider.base_url}/api/chat"
        model = provider.get_model(fast)
        if not model:
            raise ValueError("Ollama: модель не задана")

        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens}
        }

        async with httpx.AsyncClient(timeout=300.0) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                raise RuntimeError(f"Ollama HTTP {resp.status_code}: {resp.text[:300]}")
            data = resp.json()
            return data.get("message", {}).get("content", "")

    async def _stream_openai_compat(
        self,
        provider_name: str,
        provider: ProviderConfig,
        api_key: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        fast: bool
    ) -> AsyncGenerator[str, None]:
        """Стриминг через OpenAI-совместимый API."""
        url, headers, model = self._build_request(provider_name, provider, api_key, fast)

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True
        }

        async with httpx.AsyncClient(timeout=120.0) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code == 400:
                    body = await resp.aread()
                    body_text = body.decode()[:500]
                    if "restricted" in body_text.lower() or "organization" in body_text.lower():
                        raise OrgBanError(f"{provider_name} stream: org ban")
                    raise RuntimeError(f"{provider_name} HTTP 400: {body_text[:300]}")
                if resp.status_code == 429:
                    raise RateLimitError(f"{provider_name} stream: rate limit")
                if resp.status_code in (401, 403):
                    raise AuthError(f"{provider_name} stream: auth error")
                if resp.status_code != 200:
                    body = await resp.aread()
                    raise RuntimeError(f"{provider_name} HTTP {resp.status_code}: {body.decode()[:300]}")

                async for line in resp.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    chunk = line[6:]
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                        content = data["choices"][0].get("delta", {}).get("content", "")
                        if content:
                            yield content
                    except (json.JSONDecodeError, KeyError, IndexError):
                        continue

    async def _stream_ollama(
        self,
        provider: ProviderConfig,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: int,
        fast: bool
    ) -> AsyncGenerator[str, None]:
        """Стриминг через Ollama API."""
        url = f"{provider.base_url}/api/chat"
        model = provider.get_model(fast)

        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "options": {"temperature": temperature, "num_predict": max_tokens}
        }

        async with httpx.AsyncClient(timeout=300.0) as client:
            async with client.stream("POST", url, json=payload) as resp:
                if resp.status_code != 200:
                    body = await resp.aread()
                    raise RuntimeError(f"Ollama HTTP {resp.status_code}: {body.decode()[:300]}")
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        content = data.get("message", {}).get("content", "")
                        if content:
                            yield content
                    except json.JSONDecodeError:
                        continue

    # ── Построение запросов ──────────────────────────────────────────

    @staticmethod
    def _build_request(
        provider_name: str,
        provider: ProviderConfig,
        api_key: str,
        fast: bool
    ) -> tuple:
        """Возвращает (url, headers, model) для OpenAI-совместимых API."""
        model = provider.get_model(fast)

        if provider_name == "groq":
            url = "https://api.groq.com/openai/v1/chat/completions"
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        elif provider_name == "huggingface":
            url = "https://router.huggingface.co/v1/chat/completions"
            headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        elif provider_name == "openrouter":
            url = "https://openrouter.ai/api/v1/chat/completions"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://nuffnetic.app",
                "X-Title": "NuffNetik OSINT"
            }
        else:
            raise ValueError(f"Неизвестный провайдер: {provider_name}")

        if not model:
            raise ValueError(f"{provider_name}: модель не задана")

        return url, headers, model


# ── Фабрика клиента ──────────────────────────────────────────────

def create_llm_client_from_config() -> LLMClient:
    """
    Создать LLMClient из текущей конфигурации (config.json / env vars).

    Поддерживает ENV-переменные:
    - GROQ_API_KEYS: через запятую
    - GROQ_API_KEY: один ключ (совместимость)
    - HF_API_KEYS: через запятую
    - OPENROUTER_API_KEY: один ключ
    - OLLAMA_URL: URL Ollama
    """
    from config import get_config
    config = get_config()

    providers: Dict[str, ProviderConfig] = {}

    # ── Groq ──
    groq_cfg = config.get("ai.groq", {}) or {}
    groq_keys = list(groq_cfg.get("api_keys", []))

    env_keys = _parse_env_keys("GROQ_API_KEYS")
    if env_keys:
        groq_keys = env_keys
    elif not groq_keys:
        single = _parse_env_keys("GROQ_API_KEY")
        if single:
            groq_keys = single

    providers["groq"] = ProviderConfig(
        name="groq",
        api_keys=[k for k in groq_keys if k],
        model=groq_cfg.get("model", "llama-3.3-70b-versatile"),
        model_fast=groq_cfg.get("model_fast", "llama-3.1-8b-instant")
    )

    # ── HuggingFace ──
    hf_cfg = config.get("ai.huggingface", {}) or {}
    hf_keys = list(hf_cfg.get("api_keys", []))
    env_hf = _parse_env_keys("HF_API_KEYS") or _parse_env_keys("HF_API_KEY")
    if env_hf:
        hf_keys = env_hf

    hf_models = hf_cfg.get("models", ["Qwen/Qwen2.5-72B-Instruct"])
    providers["huggingface"] = ProviderConfig(
        name="huggingface",
        api_keys=[k for k in hf_keys if k],
        models=hf_models,
        model=hf_models[0] if hf_models else ""
    )

    # ── OpenRouter ──
    or_cfg = config.get("ai.openrouter", {}) or {}
    or_keys = list(or_cfg.get("api_keys", []))
    env_or = _parse_env_keys("OPENROUTER_API_KEY") or _parse_env_keys("OPENROUTER_API_KEYS")
    if env_or:
        or_keys = env_or

    or_models = or_cfg.get("models", ["mistralai/mistral-7b-instruct:free"])
    providers["openrouter"] = ProviderConfig(
        name="openrouter",
        api_keys=[k for k in or_keys if k],
        models=or_models,
        model=or_models[0] if or_models else ""
    )

    # ── Ollama ──
    ollama_cfg = config.get("ai.ollama", {}) or {}
    ollama_url = ollama_cfg.get("url", "http://localhost:11434")
    env_ollama = _parse_env_keys("OLLAMA_URL")
    if env_ollama:
        ollama_url = env_ollama[0]

    providers["ollama"] = ProviderConfig(
        name="ollama",
        base_url=ollama_url.rstrip("/"),
        model=ollama_cfg.get("model", "qwen2.5:14b"),
        model_fast=ollama_cfg.get("model_fast", "qwen2.5:7b")
    )

    # Определяем primary провайдер
    primary = config.get("ai.provider", "groq")

    # Если у primary нет ключей (кроме ollama) — ищем первый доступный
    if primary != "ollama" and not providers.get(primary, ProviderConfig(name="")).has_keys():
        for fallback_name in LLMClient.PROVIDER_ORDER:
            p = providers.get(fallback_name)
            if p and (p.has_keys() or fallback_name == "ollama"):
                api_logger.info(f"LLM | Primary '{primary}' без ключей, fallback на '{fallback_name}'")
                primary = fallback_name
                break

    api_logger.info(
        f"LLM | Primary: {primary} | "
        f"Groq: {len(providers['groq'].api_keys)} keys | "
        f"HF: {len(providers['huggingface'].api_keys)} keys | "
        f"OR: {len(providers['openrouter'].api_keys)} keys | "
        f"Ollama: {providers['ollama'].base_url} (model: {providers['ollama'].model})"
    )

    return LLMClient(providers=providers, primary=primary)


def _parse_env_keys(env_name: str) -> List[str]:
    """Парсит ENV-переменную с ключами (через запятую или одним значением)."""
    val = os.environ.get(env_name, "").strip()
    if not val:
        return []
    if "," in val:
        return [k.strip() for k in val.split(",") if k.strip()]
    return [val]
