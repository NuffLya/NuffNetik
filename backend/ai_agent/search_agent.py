"""
AI OSINT Агент v2 — многоуровневый поиск с LLM-анализом.

Архитектура (по мотивам Lessie Supervisor):
1. Фаза 1: Широкие NL-запросы ("NuffLya social media email contact")
2. Фаза 2: Скрейпинг найденных URL (GitHub профили, соцсети) → извлечение email, ников, bio
3. Фаза 3: LLM анализирует ВСЕ данные, генерирует следующие запросы
4. Фаза 4: Цепочка — найденные сущности автоматически становятся новыми целями
5. Повтор до лимита итераций или confidence >= 0.9
6. Финальный LLM-отчёт

Ключевые отличия от v1:
- NL-запросы вместо только дорков
- Скрейпинг URL (GitHub, соцсети, README)
- GitHub API для профилей и репозиториев
- Авто-генерация запросов по найденным сущностям
- LLM видит и текст страниц, и метаданные
"""

import asyncio
import json
import re
import time
import httpx
from typing import AsyncGenerator, Dict, List, Optional, Any, Set
from dataclasses import dataclass, field
from urllib.parse import urlparse
from utils.logger import api_logger
from ai_agent.llm_client import LLMClient


# ─── Фильтр мусорных сущностей ───────────────────────────────────────

# Навигационные элементы сайтов, которые парсер ошибочно принимает за ники
GARBAGE_USERNAMES = frozenset({
    # GitHub navigation
    'mcp', 'github', 'trust-center', 'collections', 'topics', 'trending',
    'search-github', 'fluidicon', 'repositories', 'premium-support',
    'resources', 'articles', 'accelerator', 'solutions', 'orgs', '_private',
    'why-github', 'partners', 'customer-stories', 'copilot', 'codespaces',
    'features', 'enterprise', 'pricing', 'sponsors', 'marketplace',
    'security', 'actions', 'packages', 'discussions', 'pulls', 'issues',
    'wiki', 'insights', 'stars', 'followers', 'following', 'gists',
    'achievements', 'readme', 'dependabot', 'advisories', 'education',
    'opensource', 'maintainers', 'mobile', 'cli', 'desktop', 'developer',
    'login', 'signup', 'settings', 'dashboard', 'admin', 'profile',
    'explore', 'notifications', 'search', 'about', 'help', 'contact',
    'terms', 'privacy', 'blog', 'api', 'docs', 'status',
    'gitlab', 'bitbucket', 'npm', 'yarn', 'docker', 'kubernetes',
    # Web UI / ad networks / analytics
    'ads', 'keyframes', 'supports', 'support', 'yandex', 'google',
    'facebook', 'twitter', 'instagram', 'tiktok', 'pinterest', 'reddit',
    'band', 'bandlink', 'bandlinkgatingbot', 'musichaseloz',
    # Generic web navigation
    'main', 'index', 'static', 'assets', 'media', 'images', 'css', 'js',
    'fonts', 'public', 'private', 'shared', 'common', 'app', 'src',
    'undefined', 'null', 'none', 'anonymous', 'guest', 'unknown',
    'download', 'downloads', 'upload', 'uploads', 'subscribe', 'share',
    'embed', 'widget', 'iframe', 'popup', 'modal', 'overlay', 'banner',
    'cookie', 'cookies', 'consent', 'accept', 'decline', 'dismiss',
    'channel', 'playlist', 'watch', 'video', 'live', 'stream',
    # Platform brand names (не ники пользователей!)
    'telegram', 'whatsapp', 'signal', 'discord', 'slack', 'viber',
    'youtube', 'twitch', 'spotify', 'soundcloud', 'bandcamp',
    'linkedin', 'vkontakte', 'odnoklassniki', 'snapchat', 'wechat',
    'github', 'gitlab', 'bitbucket', 'stackoverflow', 'hackernews',
    'curseforge', 'modrinth', 'minecraft', 'steam', 'epic',
})


def _is_valid_username(uname: str, target: str) -> bool:
    """Проверяет что юзернейм — реальный ник, а не мусор из навигации."""
    if not uname or len(uname) < 2 or len(uname) > 40:
        return False
    lower = uname.lower()
    if lower == target.lower():
        return False
    if lower in GARBAGE_USERNAMES:
        return False
    # Содержит только спецсимволы
    if not any(c.isalnum() for c in uname):
        return False
    # Слишком generic (одиночные слова из навигации)
    if lower in ('home', 'user', 'users', 'new', 'edit', 'delete', 'create',
                 'update', 'show', 'list', 'view', 'page', 'post', 'comment'):
        return False
    # Telegram-канальные ники: содержат "and", "subscribers", "official", "bot", "news", "chat"
    channel_markers = ('subscribers', 'official', 'bot', 'news', 'chat', 'channel',
                       'group', 'community', 'public', 'announce')
    for marker in channel_markers:
        if marker in lower and lower != marker:
            return False
    # Слишком длинное составное слово (>20 символов без разделителей) — скорее канал, не ник
    if len(uname) > 20 and '_' not in uname and '-' not in uname:
        return False
    return True


def _is_valid_name(name: str, target: str) -> bool:
    """Проверяет что имя — реальное, а не заголовок страницы или бренд."""
    if not name or len(name) < 2:
        return False
    lower = name.lower().strip()

    # Точные совпадения с брендами/платформами
    brand_names = {
        'telegram', 'github', 'youtube', 'twitter', 'facebook', 'instagram',
        'reddit', 'discord', 'linkedin', 'vk', 'whatsapp', 'signal',
        'tiktok', 'twitch', 'spotify', 'google', 'apple', 'microsoft',
        'curseforge', 'minecraft', 'steam', 'epic games', 'lichess',
    }
    if lower in brand_names:
        return False

    # Заголовки страниц
    garbage_prefixes = (
        'github -', 'releases ·', 'commits ·', 'issues ·', 'pull requests',
        'http://', 'https://', 'прежде чем', 'before you', 'sign in',
        'log in', 'just a moment', 'access denied', 'page not found',
        'error', 'redirecting', 'loading', 'please wait',
        'telegram:', 'if you have',
    )
    for prefix in garbage_prefixes:
        if lower.startswith(prefix):
            return False

    # Содержит типичные разделители заголовков
    if ' · ' in name or ' | ' in name or ' :: ' in name:
        return False
    # "Target - Overview", "Target - Repositories"
    if ' - ' in name and any(w in lower for w in ('overview', 'repositories', 'profile', 'member')):
        return False
    # Telegram-канальные описания: "Radik и его cyganos", "News и обновления"
    if ' и ' in name and any(w in lower for w in ('его', 'её', 'их', 'наш', 'канал')):
        return False
    # Содержит "Contact @" — шаблон Telegram-страниц
    if 'contact @' in lower or 'contact@' in lower:
        return False
    # Слишком длинное для имени (>50 символов — скорее всего заголовок)
    if len(name) > 50:
        return False
    # Содержит URL-подобные фрагменты
    if '/' in name or '.com' in name or '.org' in name or '.ru' in name:
        return False
    # Совпадает с target (с добавкой) — это не имя, а ник
    if lower == target.lower() or lower == f"{target.lower()} - overview":
        return False
    return True


def _is_valid_email(email: str) -> bool:
    """Фильтрует мусорные email (HTML-энкодинг, служебные)."""
    if not email or len(email) < 5:
        return False
    # HTML-encoded мусор (u003e, &gt;, etc.)
    if email.startswith(('u003e', '&gt;', '%3e', '<', '>')):
        return False
    # Служебные адреса
    lower = email.lower()
    garbage_domains = (
        'example.com', 'test.com', 'email.com', 'domain.com',
        'sentry.io', 'dependabot', 'noreply', 'no-reply',
        'notifications@github.com', 'bot@', 'mailer-daemon',
    )
    for g in garbage_domains:
        if g in lower:
            return False
    return True


def _is_third_party_context(scraped: Dict, target: str) -> bool:
    """
    Определяет, описывает ли страница ДРУГОГО человека в контексте target.
    Пример: "Haselos - Дисс на Nufflya" — Haselos ≠ Nufflya, это третье лицо.
    """
    title = (scraped.get("full_name") or scraped.get("title") or "").lower()
    url = (scraped.get("url") or "").lower()
    target_lower = target.lower()

    # Паттерны: "X - дисс на target", "X vs target", "X against target"
    diss_markers = ('дисс на', 'diss on', 'diss track', ' vs ', ' against ', ' против ')
    for marker in diss_markers:
        if marker in title and target_lower in title:
            return True
        if marker in url and target_lower in url:
            return True

    return False


# ─── LLM Промпт ──────────────────────────────────────────────────────

SYSTEM_PROMPT = """Ты — OSINT-аналитик экспертного уровня. Ты работаешь в цикле: получаешь результаты поиска и данные со страниц → анализируешь → решаешь что искать дальше.

## Формат ответа (СТРОГО JSON, без markdown)

{
  "analysis": "Что нашли на этой итерации (2-4 предложения)",
  "entities_found": {
    "names": ["реальные имена"],
    "emails": ["email адреса"],
    "phones": ["телефоны"],
    "usernames": ["юзернеймы/ники на других платформах"],
    "domains": ["домены/сайты"],
    "social_links": ["ссылки на профили"],
    "projects": ["проекты/репозитории"],
    "other": ["другие важные данные: био, локация, организации"]
  },
  "urls_to_scrape": [
    "https://github.com/username",
    "https://t.me/username"
  ],
  "next_actions": [
    {
      "action": "web_search",
      "query": "поисковый запрос",
      "reason": "зачем"
    }
  ],
  "confidence": 0.0,
  "is_complete": false,
  "summary": ""
}

## Стратегия поиска:

### Фаза 1 — Широкий охват (итерации 1-2):
- Используй ЕСТЕСТВЕННЫЕ запросы: "{target} social media contact", "{target} who is", "{target} email telegram"
- НЕ ограничивайся site: дорками — начни с ШИРОКИХ запросов
- Ищи на РАЗНЫХ языках если цель может быть многоязычной

### Фаза 2 — Углубление (итерации 3+):
- Используй site: дорки для конкретных платформ
- Ищи найденные ники/email на ДРУГИХ платформах
- Комбинируй найденные сущности: "ник1" OR "ник2" OR "email"

### Типы запросов (чередуй!):
1. NL-запросы: "{target} social media email contact", "{target} who is developer blogger"
2. Дорки: "{target}" site:github.com, "{target}" site:t.me
3. Кросс-поиск: "НовыйНик" site:vk.com OR site:twitter.com
4. Утечки: "email@example.com" site:pastebin.com OR "leak" OR "breach"

### urls_to_scrape:
- Указывай КОНКРЕТНЫЕ URL профилей для скрейпинга (GitHub, соцсети, личные сайты)
- Максимум 5 URL за итерацию
- Скрейпинг извлечёт email, ники, био, ссылки — то что не видно в сниппете

## Правила:
1. НЕ повторяй уже выполненные запросы
2. Каждый запрос должен исследовать НОВОЕ направление
3. Если нашёл новый ник — ОБЯЗАТЕЛЬНО ищи его отдельно
4. confidence: 0.0-1.0, is_complete: true только когда действительно всё нашли
5. summary заполняй ТОЛЬКО при is_complete=true
6. Генерируй 3-5 разных запросов в next_actions
"""


# ─── Модели данных ────────────────────────────────────────────────────

@dataclass
class AgentStep:
    """Один шаг агента."""
    iteration: int
    phase: str = ""  # "broad", "scrape", "deep", "chain"
    queries_executed: List[str] = field(default_factory=list)
    urls_scraped: List[str] = field(default_factory=list)
    results_count: int = 0
    scraped_data: List[Dict] = field(default_factory=list)
    analysis: str = ""
    entities_found: Dict[str, List[str]] = field(default_factory=dict)
    next_actions: List[Dict[str, str]] = field(default_factory=list)
    confidence: float = 0.0
    elapsed: float = 0.0


@dataclass
class AgentState:
    """Состояние агента между итерациями."""
    target: str
    target_type: str
    all_results: List[Dict] = field(default_factory=list)
    all_scraped: List[Dict] = field(default_factory=list)
    all_entities: Dict[str, set] = field(default_factory=lambda: {
        "names": set(), "emails": set(), "phones": set(),
        "usernames": set(), "domains": set(), "social_links": set(),
        "projects": set(), "other": set()
    })
    executed_queries: set = field(default_factory=set)
    scraped_urls: set = field(default_factory=set)
    steps: List[AgentStep] = field(default_factory=list)
    final_summary: str = ""
    github_profile: Optional[Dict] = None
    _alt_nicks_checked: set = field(default_factory=set)


# ─── Агент ────────────────────────────────────────────────────────────

class OsintSearchAgent:
    """
    AI OSINT агент v2 — многоуровневый поиск.

    Архитектура: широкие запросы → скрейпинг → LLM-анализ → цепочка → отчёт.
    """

    GITHUB_API = "https://api.github.com"
    MAX_SCRAPE_PER_ITER = 5
    MAX_SEARCH_RESULTS = 20

    def __init__(self, llm: LLMClient, max_iterations: int = 5) -> None:
        self.llm = llm
        self.max_iterations = max_iterations

    async def run(
        self,
        target: str,
        target_type: str = "auto"
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """
        Запуск агента. Yields SSE-события.

        Events: start, search, results, scraping, scraped, thinking, analysis, complete, error
        """
        from web_search.web_search import detect_target_type

        if target_type == "auto":
            target_type = detect_target_type(target)

        state = AgentState(target=target, target_type=target_type)

        yield {
            "type": "start",
            "target": target,
            "target_type": target_type,
            "max_iterations": self.max_iterations
        }

        api_logger.info(f"AI AGENT v2 | Старт: {target} (тип: {target_type}), макс итераций: {self.max_iterations}")

        # ── Фаза 0: прямые API-запросы (GitHub, etc.) ──
        if target_type in ("nickname", "other", "domain"):
            yield {"type": "search", "iteration": -1, "queries": [f"GitHub API: {target}"]}
            gh_data = await self._fetch_github_profile(target)
            if gh_data:
                state.github_profile = gh_data
                self._extract_github_entities(gh_data, state)
                yield {
                    "type": "scraped",
                    "iteration": -1,
                    "url": f"https://github.com/{target}",
                    "data": {
                        "bio": gh_data.get("bio", ""),
                        "name": gh_data.get("name", ""),
                        "email": gh_data.get("email", ""),
                        "repos": [r.get("name") for r in gh_data.get("repos", [])[:10]],
                        "location": gh_data.get("location", ""),
                        "blog": gh_data.get("blog", ""),
                        "twitter": gh_data.get("twitter_username", "")
                    }
                }

        # ── Генерируем начальные запросы ──
        initial_queries = self._get_initial_queries(target, target_type, state)

        for iteration in range(self.max_iterations):
            step_start = time.time()
            step = AgentStep(iteration=iteration)

            # ── Определяем запросы для этой итерации ──
            if iteration == 0:
                queries = initial_queries
                step.phase = "broad"
            else:
                prev = state.steps[-1]
                queries = [a["query"] for a in prev.next_actions if a.get("query")]
                # Авто-генерация запросов по новым сущностям
                auto_queries = self._generate_entity_chain_queries(state)
                queries.extend(auto_queries)
                step.phase = "deep" if iteration >= 2 else "broad"

            if not queries:
                api_logger.info(f"AI AGENT v2 | Итерация {iteration}: нет запросов, завершение")
                break

            # Фильтруем дупликаты
            new_queries = [q for q in queries if q not in state.executed_queries]
            if not new_queries:
                api_logger.info(f"AI AGENT v2 | Итерация {iteration}: все запросы уже выполнены")
                break

            # ── Веб-поиск ──
            yield {"type": "search", "iteration": iteration, "queries": new_queries[:8]}

            results = await self._execute_searches(new_queries[:8], target_type)
            step.queries_executed = new_queries[:8]
            state.executed_queries.update(new_queries[:8])

            # Дедупликация
            existing_urls = {r.get("url") for r in state.all_results if r.get("url")}
            new_results = [r for r in results if r.get("url") not in existing_urls]
            state.all_results.extend(new_results)
            step.results_count = len(new_results)

            yield {
                "type": "results",
                "iteration": iteration,
                "new_results": len(new_results),
                "total_results": len(state.all_results),
                "results": new_results[:20]
            }

            # ── Скрейпинг ключевых URL ──
            urls_to_scrape = self._select_urls_for_scraping(new_results, state, target)
            if urls_to_scrape:
                yield {"type": "scraping", "iteration": iteration, "urls": urls_to_scrape}
                scraped = await self._scrape_urls(urls_to_scrape, target)
                for s_data in scraped:
                    if s_data and not s_data.get("error"):
                        state.all_scraped.append(s_data)
                        step.scraped_data.append(s_data)
                        step.urls_scraped.append(s_data.get("url", ""))
                        self._extract_scraped_entities(s_data, state)
                        yield {
                            "type": "scraped",
                            "iteration": iteration,
                            "url": s_data.get("url", ""),
                            "data": {
                                "bio": s_data.get("bio", "")[:200],
                                "emails": s_data.get("emails", []),
                                "usernames": s_data.get("usernames", []),
                                "full_name": s_data.get("full_name", "")
                            }
                        }

            # ── LLM-анализ ──
            llm_response = None
            llm_failed = False

            yield {"type": "thinking", "iteration": iteration}

            try:
                llm_response = await self._analyze_with_llm(state, iteration)
            except Exception as e:
                llm_failed = True
                api_logger.warning(f"AI AGENT v2 | LLM недоступен (итерация {iteration}): {e}")
                yield {
                    "type": "warning",
                    "iteration": iteration,
                    "message": "LLM недоступен — продолжаю на автопилоте (поиск + скрейпинг)"
                }

            if llm_response:
                step.analysis = llm_response.get("analysis", "")
                step.entities_found = llm_response.get("entities_found", {})
                step.next_actions = llm_response.get("next_actions", [])
                step.confidence = llm_response.get("confidence", 0.0)

                # Обновляем сущности из LLM (с фильтрацией мусора)
                for key, values in step.entities_found.items():
                    if key in state.all_entities and isinstance(values, list):
                        for v in values:
                            if not v:
                                continue
                            if key == "usernames" and not _is_valid_username(v, state.target):
                                continue
                            if key == "names" and not _is_valid_name(v, state.target):
                                continue
                            if key == "emails" and not _is_valid_email(v):
                                continue
                            state.all_entities[key].add(v)

                # LLM может указать URL для скрейпинга
                llm_scrape_urls = llm_response.get("urls_to_scrape", [])
                if llm_scrape_urls:
                    extra_scraped = await self._scrape_urls(
                        [u for u in llm_scrape_urls[:3] if u not in state.scraped_urls],
                        target
                    )
                    for s_data in extra_scraped:
                        if s_data and not s_data.get("error"):
                            state.all_scraped.append(s_data)
                            self._extract_scraped_entities(s_data, state)
            else:
                # LLM недоступен — автопилот: entity chain + оставшиеся URL
                step.analysis = "LLM недоступен. Поиск продолжается на основе найденных сущностей."
                auto_queries = self._generate_entity_chain_queries(state)
                step.next_actions = [
                    {"query": q, "reason": "автогенерация из найденных сущностей"}
                    for q in auto_queries
                ]
                # Скрейпим оставшиеся ценные URL из свежих результатов
                remaining_urls = self._select_urls_for_scraping(new_results, state, target)
                if remaining_urls:
                    extra_scraped = await self._scrape_urls(remaining_urls[:3], target)
                    for s_data in extra_scraped:
                        if s_data and not s_data.get("error"):
                            state.all_scraped.append(s_data)
                            self._extract_scraped_entities(s_data, state)

            # ── GitHub API для новых alt-ников ──
            # Если нашли новый username, пробуем подтянуть его GitHub-профиль
            for uname in list(state.all_entities.get("usernames", set())):
                if uname.lower() == target.lower():
                    continue
                if uname in state._alt_nicks_checked:
                    continue
                if not _is_valid_username(uname, state.target):
                    continue
                state._alt_nicks_checked.add(uname)
                api_logger.info(f"AI AGENT v2 | Alt-ник '{uname}' — пробую GitHub API")
                alt_gh = await self._fetch_github_profile(uname)
                if alt_gh:
                    self._extract_github_entities(alt_gh, state)
                    yield {
                        "type": "scraped",
                        "iteration": iteration,
                        "url": f"https://github.com/{uname}",
                        "data": {
                            "bio": alt_gh.get("bio", ""),
                            "name": alt_gh.get("name", ""),
                            "email": alt_gh.get("email", ""),
                            "repos": [r.get("name") for r in alt_gh.get("repos", [])[:10]],
                        }
                    }

            step.elapsed = time.time() - step_start
            state.steps.append(step)

            yield {
                "type": "analysis",
                "iteration": iteration,
                "analysis": step.analysis,
                "entities": {k: list(v) for k, v in state.all_entities.items() if v},
                "confidence": step.confidence,
                "next_queries": [a.get("query", "") for a in step.next_actions],
                "next_reasons": [a.get("reason", "") for a in step.next_actions],
                "scraped_count": len(state.all_scraped)
            }

            # Проверяем завершение
            if llm_response and llm_response.get("is_complete", False):
                state.final_summary = llm_response.get("summary", step.analysis)
                api_logger.info(f"AI AGENT v2 | Завершено на итерации {iteration} (is_complete=true)")
                break

            if step.confidence >= 0.9:
                state.final_summary = llm_response.get("summary", step.analysis)
                api_logger.info(f"AI AGENT v2 | Завершено на итерации {iteration} (confidence={step.confidence})")
                break

        # ── Финальный отчёт ──
        if not state.final_summary:
            state.final_summary = await self._generate_final_report(state)

        yield {
            "type": "complete",
            "target": target,
            "target_type": target_type,
            "total_results": len(state.all_results),
            "iterations": len(state.steps),
            "entities": {k: list(v) for k, v in state.all_entities.items() if v},
            "summary": state.final_summary,
            "results": state.all_results,
            "scraped_profiles": [
                {
                    "url": s.get("url", ""),
                    "bio": s.get("bio", "")[:300],
                    "emails": s.get("emails", []),
                    "usernames": s.get("usernames", []),
                    "full_name": s.get("full_name", "")
                }
                for s in state.all_scraped
            ],
            "github_profile": state.github_profile
        }

        api_logger.info(
            f"AI AGENT v2 | Финиш: {target} | итераций: {len(state.steps)} | "
            f"результатов: {len(state.all_results)} | скрейпнуто: {len(state.all_scraped)} | "
            f"сущностей: {sum(len(v) for v in state.all_entities.values())}"
        )

    # ═══ Начальные запросы ══════════════════════════════════════════════

    def _get_initial_queries(self, target: str, target_type: str, state: AgentState) -> List[str]:
        """
        Генерирует начальные запросы: сначала широкие NL, потом site: дорки.
        Как Lessie Supervisor: "NuffLya social media email contact".
        """
        queries: List[str] = []

        # ── Фаза 1: широкие NL-запросы (как Lessie Supervisor) ──
        if target_type == "nickname":
            queries.extend([
                f'{target} social media email contact',
                f'{target} who is',
                f'"{target}" profile telegram github',
                f'"{target}"',
                # Email-специфичные дорки
                f'"{target}" email OR mail OR "@gmail" OR "@yandex" OR "@mail.ru"',
                # Профильные страницы
                f'"{target}" inurl:profile OR inurl:user OR inurl:member',
            ])
        elif target_type == "name":
            queries.extend([
                f'"{target}" контакты email телефон',
                f'"{target}" social media profile',
                f'"{target}" linkedin OR facebook OR vk',
                f'"{target}"',
                f'"{target}" email OR mail OR "@gmail" OR "@yandex"',
                f'"{target}" filetype:pdf resume OR CV OR резюме',
            ])
        elif target_type == "email":
            queries.extend([
                f'"{target}"',
                f'{target} who is owner',
                f'"{target}" site:github.com OR site:linkedin.com',
                f'"{target}" site:vk.com OR site:facebook.com',
                f'"{target}" site:pastebin.com OR "leak" OR "breach"',
            ])
        elif target_type == "phone":
            queries.extend([
                f'"{target}"',
                f'{target} кто звонил',
                f'"{target}" site:avito.ru OR site:vk.com',
                f'"{target}" site:truecaller.com OR site:getcontact.com',
            ])
        elif target_type == "domain":
            queries.extend([
                f'"{target}" owner contact',
                f'site:{target}',
                f'"{target}" whois',
                f'"{target}" email admin@{target} OR info@{target}',
            ])
        else:
            queries.extend([
                f'"{target}"',
                f'{target} who is contact',
                f'"{target}" email OR profile',
            ])

        # ── Фаза 2: целевые site: дорки ──
        from web_search.web_search import get_fallback_dorks
        site_dorks = get_fallback_dorks(target, target_type)
        queries.extend(site_dorks)

        # ── Дополнительные RU-ориентированные дорки ──
        if target_type == "nickname":
            queries.extend([
                f'"{target}" site:t.me',
                f'"{target}" site:habr.com OR site:pikabu.ru',
            ])
        elif target_type == "name":
            queries.extend([
                f'"{target}" site:sudact.ru OR site:kad.arbitr.ru',
                f'"{target}" site:rusprofile.ru',
            ])

        # ── Вариации ника ──
        if target_type == "nickname":
            variations = self._generate_nick_variations(target)
            for var in variations[:3]:
                queries.append(f'"{var}" email OR profile OR contact')

        # Учитываем уже известные email (например, из commit_emails)
        known_emails = state.all_entities.get("emails", set())
        for email in list(known_emails)[:2]:
            if _is_valid_email(email):
                queries.append(f'"{email}"')

        # Учитываем уже известные сущности (например, из GitHub API)
        known_usernames = state.all_entities.get("usernames", set())
        for uname in list(known_usernames)[:3]:
            if uname.lower() != target.lower():
                queries.append(f'"{uname}" OR "{target}"')

        # Дедупликация
        seen: Set[str] = set()
        unique = []
        for q in queries:
            if q not in seen:
                seen.add(q)
                unique.append(q)

        return unique[:18]

    @staticmethod
    def _generate_nick_variations(nick: str) -> List[str]:
        """
        Генерирует вариации написания ника.
        NuffLya → nufflya, Nuff_Lya, nuff-lya, nuff.lya, NuffLya123
        """
        variations = set()
        lower = nick.lower()

        # camelCase → parts: NuffLya → [nuff, lya]
        parts = re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z][a-z]|\d|\b)', nick)
        if len(parts) >= 2:
            joined = '_'.join(p.lower() for p in parts)
            variations.add(joined)  # nuff_lya
            variations.add('-'.join(p.lower() for p in parts))  # nuff-lya
            variations.add('.'.join(p.lower() for p in parts))  # nuff.lya
            variations.add(''.join(p.lower() for p in parts))  # nufflya

        # Без регистра
        variations.add(lower)

        # Убираем оригинал
        variations.discard(nick)
        variations.discard(nick.lower())

        return list(variations)[:5]

    # ═══ Цепочка сущностей ═══════════════════════════════════════════

    def _generate_entity_chain_queries(self, state: AgentState) -> List[str]:
        """
        Автогенерация запросов по найденным сущностям.
        Нашли ник @NuffLik → полноценный поиск по нему (широкие + site: дорки).
        """
        queries = []
        target_lower = state.target.lower()

        # Новые юзернеймы → ПОЛНОЦЕННЫЙ поиск как по отдельной цели
        for uname in state.all_entities.get("usernames", set()):
            if not _is_valid_username(uname, state.target):
                continue

            # Широкий NL-запрос
            q1 = f'"{uname}" social media email contact'
            if q1 not in state.executed_queries:
                queries.append(q1)

            # GitHub-специфик
            q2 = f'"{uname}" site:github.com'
            if q2 not in state.executed_queries:
                queries.append(q2)

            # Кросс-поиск: оба ника вместе
            q3 = f'"{uname}" OR "{state.target}"'
            if q3 not in state.executed_queries:
                queries.append(q3)

            # Telegram / соцсети
            q4 = f'"{uname}" site:t.me OR site:vk.com OR site:twitter.com'
            if q4 not in state.executed_queries:
                queries.append(q4)

        # Новые email → ищем утечки и привязки
        for email in state.all_entities.get("emails", set()):
            if not _is_valid_email(email):
                continue
            q = f'"{email}" site:pastebin.com OR site:github.com OR "leak"'
            if q not in state.executed_queries:
                queries.append(q)
            q2 = f'"{email}"'
            if q2 not in state.executed_queries:
                queries.append(q2)

        # Новые имена → ищем в соцсетях (только валидные)
        for name in state.all_entities.get("names", set()):
            if not _is_valid_name(name, state.target):
                continue
            if name.lower() == target_lower:
                continue
            q = f'"{name}" site:linkedin.com OR site:vk.com OR site:facebook.com'
            if q not in state.executed_queries:
                queries.append(q)

        return queries[:8]

    # ═══ GitHub API ═══════════════════════════════════════════════════

    async def _fetch_github_profile(self, username: str) -> Optional[Dict]:
        """
        Прямой запрос к GitHub API — профиль + список репозиториев.
        Не требует токена для публичных данных.
        """
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                headers = {
                    "Accept": "application/vnd.github.v3+json",
                    "User-Agent": "NuffNetik-OSINT/2.0"
                }

                # Профиль
                resp = await client.get(f"{self.GITHUB_API}/users/{username}", headers=headers)
                if resp.status_code != 200:
                    api_logger.info(f"AI AGENT v2 | GitHub: пользователь {username} не найден ({resp.status_code})")
                    return None

                profile = resp.json()

                # Репозитории
                repos_resp = await client.get(
                    f"{self.GITHUB_API}/users/{username}/repos",
                    headers=headers,
                    params={"sort": "updated", "per_page": 30}
                )
                repos = repos_resp.json() if repos_resp.status_code == 200 else []

                # Достаём README из основных репозиториев для извлечения контактов
                readme_texts = []
                for repo in repos[:5]:
                    repo_name = repo.get("name", "")
                    readme_resp = await client.get(
                        f"{self.GITHUB_API}/repos/{username}/{repo_name}/readme",
                        headers={**headers, "Accept": "application/vnd.github.v3.raw"}
                    )
                    if readme_resp.status_code == 200:
                        readme_texts.append(readme_resp.text[:3000])
                    await asyncio.sleep(0.3)

                # ── Email из git-коммитов (главный OSINT-метод) ──
                # GitHub API: GET /repos/{owner}/{repo}/commits → author.email
                commit_emails: Set[str] = set()
                commit_names: Set[str] = set()
                commit_timestamps: List[str] = []

                username_lower = username.lower()
                for repo in repos[:5]:
                    repo_name = repo.get("name", "")
                    try:
                        commits_resp = await client.get(
                            f"{self.GITHUB_API}/repos/{username}/{repo_name}/commits",
                            headers=headers,
                            params={"per_page": 15}
                        )
                        if commits_resp.status_code == 200:
                            for commit in commits_resp.json():
                                # commit["author"] (верхний уровень) = GitHub user object (или null)
                                gh_author = commit.get("author") or {}
                                gh_author_login = (gh_author.get("login") or "").lower()

                                # Пропускаем коммиты ЧУЖИХ контрибьюторов (login известен и != target)
                                # Но РАЗРЕШАЕМ коммиты с null author — email не привязан к GitHub,
                                # при этом repo принадлежит target → скорее всего его коммит
                                if gh_author_login and gh_author_login != username_lower:
                                    continue

                                commit_data = commit.get("commit", {})
                                author_git = commit_data.get("author", {})

                                email = author_git.get("email", "")
                                name = author_git.get("name", "")
                                date = author_git.get("date", "")

                                if email and "noreply" not in email.lower():
                                    commit_emails.add(email)
                                if name and name.lower() != username_lower:
                                    commit_names.add(name)
                                if date:
                                    commit_timestamps.append(date)
                    except Exception:
                        pass
                    await asyncio.sleep(0.3)

                # Анализ таймзоны из коммитов
                timezone_hint = self._analyze_commit_timezone(commit_timestamps)

                api_logger.info(
                    f"AI AGENT v2 | GitHub commits: {username} | "
                    f"emails: {commit_emails or 'none'} | "
                    f"names: {commit_names or 'none'} | "
                    f"timezone: {timezone_hint or 'N/A'}"
                )

                result = {
                    "login": profile.get("login"),
                    "name": profile.get("name"),
                    "bio": profile.get("bio"),
                    "email": profile.get("email"),
                    "location": profile.get("location"),
                    "blog": profile.get("blog"),
                    "twitter_username": profile.get("twitter_username"),
                    "company": profile.get("company"),
                    "public_repos": profile.get("public_repos"),
                    "followers": profile.get("followers"),
                    "following": profile.get("following"),
                    "created_at": profile.get("created_at"),
                    "updated_at": profile.get("updated_at"),
                    "repos": [
                        {
                            "name": r.get("name"),
                            "description": r.get("description"),
                            "language": r.get("language"),
                            "stars": r.get("stargazers_count"),
                            "url": r.get("html_url"),
                            "updated": r.get("updated_at"),
                            "topics": r.get("topics", [])
                        }
                        for r in repos
                    ],
                    "readme_texts": readme_texts,
                    "commit_emails": list(commit_emails),
                    "commit_names": list(commit_names),
                    "timezone_hint": timezone_hint,
                }

                api_logger.info(
                    f"AI AGENT v2 | GitHub: {username} | "
                    f"repos: {len(repos)} | "
                    f"profile_email: {profile.get('email') or 'N/A'} | "
                    f"commit_emails: {list(commit_emails)[:3]} | "
                    f"name: {profile.get('name') or 'N/A'}"
                )
                return result

        except Exception as e:
            api_logger.warning(f"AI AGENT v2 | GitHub API ошибка для {username}: {e}")
            return None

    def _extract_github_entities(self, gh_data: Dict, state: AgentState) -> None:
        """Извлекает сущности из GitHub профиля и README."""
        if gh_data.get("name"):
            state.all_entities["names"].add(gh_data["name"])
        if gh_data.get("email"):
            state.all_entities["emails"].add(gh_data["email"])
        if gh_data.get("twitter_username"):
            state.all_entities["usernames"].add(gh_data["twitter_username"])
            state.all_entities["social_links"].add(f"https://twitter.com/{gh_data['twitter_username']}")
        if gh_data.get("blog"):
            state.all_entities["domains"].add(gh_data["blog"])
        if gh_data.get("location"):
            state.all_entities["other"].add(f"Локация: {gh_data['location']}")
        if gh_data.get("company"):
            state.all_entities["other"].add(f"Компания: {gh_data['company']}")

        # Проекты
        for repo in gh_data.get("repos", []):
            if repo.get("name"):
                state.all_entities["projects"].add(repo["name"])

        # ── Email из git-коммитов (ключевой OSINT-метод) ──
        for email in gh_data.get("commit_emails", []):
            if _is_valid_email(email):
                state.all_entities["emails"].add(email)
                api_logger.info(f"AI AGENT v2 | Commit email найден: {email}")

        # Имена из коммитов (реальные имена разработчика)
        for name in gh_data.get("commit_names", []):
            if _is_valid_name(name, state.target) and len(name) > 3:
                state.all_entities["names"].add(name)

        # Таймзона
        tz_hint = gh_data.get("timezone_hint")
        if tz_hint:
            state.all_entities["other"].add(f"Часовой пояс (из коммитов): {tz_hint}")

        # README → email, ники
        email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
        username_pattern = r'@([a-zA-Z0-9_]{3,30})'
        for readme in gh_data.get("readme_texts", []):
            for email in re.findall(email_pattern, readme):
                if _is_valid_email(email):
                    state.all_entities["emails"].add(email)
            for uname in re.findall(username_pattern, readme):
                if _is_valid_username(uname, state.target):
                    state.all_entities["usernames"].add(uname)

    @staticmethod
    def _analyze_commit_timezone(timestamps: List[str]) -> str:
        """
        Анализирует время коммитов для определения часового пояса.

        GitHub API возвращает даты в UTC. Но если пользователь коммитит
        в 10:00-22:00 UTC, это может указывать на UTC+0/+3 (Европа/Москва).
        """
        if not timestamps or len(timestamps) < 3:
            return ""

        from datetime import datetime
        hours = []
        for ts in timestamps:
            try:
                # Формат: "2026-02-16T14:30:00Z"
                dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                hours.append(dt.hour)
            except (ValueError, AttributeError):
                continue

        if len(hours) < 3:
            return ""

        # Считаем распределение по часам
        from collections import Counter
        hour_dist = Counter(hours)

        # Находим медиану активности
        sorted_hours = sorted(hours)
        median_hour = sorted_hours[len(sorted_hours) // 2]

        # Если медиана активности 7-11 UTC → скорее UTC+3 (Москва, дневная работа)
        # Если медиана 14-18 UTC → скорее UTC-5/-7 (Америка)
        # Если медиана 0-4 UTC → скорее UTC+8/+9 (Азия)
        if 5 <= median_hour <= 11:
            tz_guess = "UTC+2..+4 (Европа/Москва)"
        elif 12 <= median_hour <= 18:
            tz_guess = "UTC-7..-4 (Америка)"
        elif median_hour >= 19 or median_hour <= 2:
            tz_guess = "UTC+7..+9 (Азия)"
        else:
            tz_guess = f"UTC? (медиана: {median_hour}:00)"

        active_range = f"{min(hours):02d}:00-{max(hours):02d}:00 UTC"
        return f"{tz_guess} (активность: {active_range})"

    # ═══ Веб-поиск ═══════════════════════════════════════════════════

    async def _execute_searches(
        self, queries: List[str], target_type: str
    ) -> List[Dict]:
        """Параллельный веб-поиск через DuckDuckGo + Yandex fallback."""
        from web_search.web_search import duckduckgo_search, yandex_search

        all_results: List[Dict] = []

        async def run_single(query: str) -> List[Dict]:
            try:
                results = await duckduckgo_search(
                    query, max_results=self.MAX_SEARCH_RESULTS, target_type=target_type
                )
                if not results:
                    results = await yandex_search(
                        query, max_results=15, target_type=target_type
                    )
                return results or []
            except Exception as e:
                api_logger.warning(f"AI AGENT v2 | Ошибка поиска '{query[:60]}': {e}")
                return []

        # Чанками по 3
        for i in range(0, len(queries), 3):
            chunk = queries[i:i + 3]
            tasks = [run_single(q) for q in chunk]
            results_lists = await asyncio.gather(*tasks, return_exceptions=True)
            for result_list in results_lists:
                if isinstance(result_list, list):
                    all_results.extend(result_list)
            if i + 3 < len(queries):
                await asyncio.sleep(1.0)

        return all_results

    # ═══ Скрейпинг URL ═══════════════════════════════════════════════

    def _select_urls_for_scraping(
        self, results: List[Dict], state: AgentState, target: str
    ) -> List[str]:
        """
        Выбирает наиболее ценные URL для скрейпинга.
        Приоритет: GitHub, соцсети, форумы, личные сайты.
        """
        # Приоритетные домены
        priority_domains = {
            'github.com': 10,
            'gitlab.com': 9,
            'linkedin.com': 8,
            'vk.com': 8,
            't.me': 7,
            'twitter.com': 7,
            'x.com': 7,
            'instagram.com': 6,
            'facebook.com': 6,
            'habr.com': 6,
            'pikabu.ru': 5,
            'reddit.com': 5,
            'stackoverflow.com': 5,
            'medium.com': 4,
            'dev.to': 4,
            'youtube.com': 3,
        }

        candidates = []
        target_lower = target.lower()

        for r in results:
            url = r.get("url", "")
            if not url or url in state.scraped_urls:
                continue
            try:
                parsed = urlparse(url)
                domain = parsed.netloc.replace("www.", "")
            except Exception:
                continue

            # Релевантность: URL или сниппет содержат target
            title = (r.get("title") or "").lower()
            snippet = (r.get("snippet") or "").lower()
            relevance = 0
            if target_lower in title or target_lower in snippet:
                relevance += 5
            if target_lower in url.lower():
                relevance += 10

            # Приоритет домена
            domain_score = 0
            for pdom, score in priority_domains.items():
                if pdom in domain:
                    domain_score = score
                    break

            total = relevance + domain_score
            if total > 5:
                candidates.append((url, total))

        # Сортируем по score, берём топ
        candidates.sort(key=lambda x: x[1], reverse=True)
        urls = [c[0] for c in candidates[:self.MAX_SCRAPE_PER_ITER]]
        return urls

    async def _scrape_urls(self, urls: List[str], target: str) -> List[Dict]:
        """Скрейпит список URL через deep_parser."""
        from web_search.deep_parser import parse_page_content

        results = []
        for url in urls:
            if not url:
                continue
            try:
                api_logger.info(f"AI AGENT v2 | Скрейпинг: {url}")
                data = await parse_page_content(url, target)
                results.append(data)
            except Exception as e:
                api_logger.warning(f"AI AGENT v2 | Ошибка скрейпинга {url}: {e}")
                results.append({"url": url, "error": str(e)})
            await asyncio.sleep(0.5)

        return results

    def _extract_scraped_entities(self, scraped: Dict, state: AgentState) -> None:
        """Извлечение сущностей из скрейпнутых данных с фильтрацией мусора."""
        url = scraped.get("url", "")
        state.scraped_urls.add(url)

        # Если страница описывает ДРУГОГО человека (дисс-трек и т.д.),
        # не добавляем его ники/имена как альты цели
        is_third_party = _is_third_party_context(scraped, state.target)

        # Проверяем — это страница Telegram канала/группы (НЕ профиль цели)?
        # Ники из каналов — это другие люди (админы, контакты рекламы), а не альты
        is_tg_channel = self._is_telegram_channel_page(url, scraped, state.target)

        for email in scraped.get("emails", []):
            if _is_valid_email(email):
                state.all_entities["emails"].add(email)

        for uname in scraped.get("usernames", []):
            if _is_valid_username(uname, state.target):
                if is_third_party:
                    api_logger.debug(
                        f"AI AGENT v2 | Пропуск ника '{uname}' — контекст третьего лица ({url})"
                    )
                    continue
                if is_tg_channel:
                    api_logger.debug(
                        f"AI AGENT v2 | Пропуск ника '{uname}' — из Telegram-канала ({url})"
                    )
                    continue
                state.all_entities["usernames"].add(uname)

        if scraped.get("full_name"):
            name = scraped["full_name"]
            if _is_valid_name(name, state.target) and not is_third_party:
                state.all_entities["names"].add(name)

        if url:
            state.all_entities["social_links"].add(url)

    @staticmethod
    def _is_telegram_channel_page(url: str, scraped: Dict, target: str) -> bool:
        """Определяет, является ли URL страницей Telegram-канала/группы (не профилем цели)."""
        url_lower = url.lower()
        target_lower = target.lower()

        if 't.me/' not in url_lower:
            return False

        # Извлекаем username из URL: t.me/USERNAME или t.me/USERNAME/123
        import re
        m = re.search(r't\.me/([A-Za-z0-9_]+)', url)
        if not m:
            return False
        tg_handle = m.group(1).lower()

        # Если это профиль цели или похож на цель — не фильтруем
        if tg_handle == target_lower or target_lower in tg_handle:
            return False

        # Признаки канала: описание содержит "подписывайся", "реклама", "канал", "гайды"
        title = (scraped.get("full_name") or scraped.get("title") or "").lower()
        channel_keywords = ('подписывайся', 'реклама', 'новости канала', 'гайд',
                            'subscribe', 'join', 'канал', 'channel', 'сотрудничество')
        for kw in channel_keywords:
            if kw in title:
                return True

        # URL с числом в конце (t.me/channel/123) — это пост в канале
        if re.search(r't\.me/[A-Za-z0-9_]+/\d+', url):
            return True

        return False

    # ═══ LLM-анализ ═══════════════════════════════════════════════════

    async def _analyze_with_llm(self, state: AgentState, iteration: int) -> Dict:
        """Отправить ВСЕ данные (поиск + скрейпинг + GitHub) в LLM."""
        results_summary = self._format_results_for_llm(state.all_results[-50:])
        scraped_summary = self._format_scraped_for_llm(state.all_scraped[-10:])
        github_summary = self._format_github_for_llm(state.github_profile)
        entities_so_far = {k: list(v) for k, v in state.all_entities.items() if v}
        executed = list(state.executed_queries)

        # Подсказки в зависимости от состояния
        hints = ""
        if not state.all_results and not state.all_scraped:
            hints = """
## ВАЖНО: 0 результатов!
Предыдущие запросы не дали результатов. Стратегия:
1. Широкие NL-запросы без site: ограничений
2. Вариации написания (транслитерация, пробелы)
3. Поиск на кириллице
4. Указывай urls_to_scrape если знаешь потенциальные URL профилей
"""
        elif len(state.all_entities.get("usernames", set())) > 0:
            new_nicks = [u for u in state.all_entities["usernames"] if u.lower() != state.target.lower()]
            if new_nicks:
                hints = f"\n## Найдены новые ники: {', '.join(new_nicks)}\nОБЯЗАТЕЛЬНО ищи по ним на других платформах!"

        user_message = f"""## Цель
Найти максимум информации о: **{state.target}** (тип: {state.target_type})

## Итерация {iteration + 1} из {self.max_iterations}

## Уже выполненные запросы (НЕ повторять)
{json.dumps(executed, ensure_ascii=False)}

## Уже скрейпнутые URL
{json.dumps(list(state.scraped_urls), ensure_ascii=False)}

## Найденные сущности
{json.dumps(entities_so_far, ensure_ascii=False, indent=2)}

## GitHub профиль
{github_summary}

## Данные со скрейпнутых страниц
{scraped_summary}

## Результаты веб-поиска (последние 50)
{results_summary}
{hints}
Проанализируй ВСЕ данные. Укажи найденные сущности, URL для скрейпинга и следующие запросы. Ответь JSON."""

        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message}
        ]

        raw_response = await self.llm.generate(messages, temperature=0.2, max_tokens=3000)
        return self._parse_llm_response(raw_response)

    async def _generate_final_report(self, state: AgentState) -> str:
        """Финальный структурированный отчёт от LLM."""
        entities = {k: list(v) for k, v in state.all_entities.items() if v}

        # Формируем краткое описание профилей
        profiles_desc = ""
        if state.github_profile:
            gh = state.github_profile
            profiles_desc += f"\n### GitHub: github.com/{gh.get('login', state.target)}"
            if gh.get("name"): profiles_desc += f"\n- Имя: {gh['name']}"
            if gh.get("bio"): profiles_desc += f"\n- Био: {gh['bio']}"
            if gh.get("email"): profiles_desc += f"\n- Email: {gh['email']}"
            if gh.get("location"): profiles_desc += f"\n- Локация: {gh['location']}"
            if gh.get("blog"): profiles_desc += f"\n- Сайт: {gh['blog']}"
            repos = gh.get("repos", [])
            if repos:
                profiles_desc += f"\n- Репозитории ({len(repos)}):"
                for r in repos[:10]:
                    profiles_desc += f"\n  - {r['name']}: {r.get('description', 'нет описания')}"

        for s in state.all_scraped[:5]:
            if s.get("bio") or s.get("emails") or s.get("usernames"):
                profiles_desc += f"\n### {s.get('url', '')}"
                if s.get("full_name"): profiles_desc += f"\n- Имя: {s['full_name']}"
                if s.get("bio"): profiles_desc += f"\n- Био: {s['bio'][:200]}"
                if s.get("emails"): profiles_desc += f"\n- Email: {', '.join(s['emails'])}"
                if s.get("usernames"): profiles_desc += f"\n- Ники: {', '.join(s['usernames'][:5])}"

        prompt = f"""Составь структурированный OSINT-отчёт по цели: {state.target} (тип: {state.target_type})

## Найденные сущности:
{json.dumps(entities, ensure_ascii=False, indent=2)}

## Профили:
{profiles_desc}

## Статистика:
- Результатов поиска: {len(state.all_results)}
- Скрейпнуто страниц: {len(state.all_scraped)}
- Итераций: {len(state.steps)}

Напиши ПОЛНЫЙ отчёт на русском (структура):
1. **Общая информация** — кто это, основные данные
2. **Найденные контакты** — таблица (платформа | контакт)
3. **Проекты и активность** — чем занимается
4. **Обнаруженные связи** — альтернативные ники, связанные аккаунты
5. **Рекомендации** — где ещё можно искать"""

        messages = [
            {"role": "system", "content": "Ты — OSINT-аналитик. Пиши детальные отчёты на русском. Структурированно."},
            {"role": "user", "content": prompt}
        ]

        try:
            return await self.llm.generate(messages, temperature=0.3, max_tokens=3000)
        except Exception as e:
            api_logger.error(f"AI AGENT v2 | Ошибка генерации отчёта: {e}")
            return self._build_fallback_report(state, entities)

    def _build_fallback_report(self, state: AgentState, entities: Dict[str, list]) -> str:
        """Структурированный fallback-отчёт без LLM."""
        lines = [f"# OSINT-отчёт: {state.target}\n"]

        # Общая информация
        lines.append("## Общая информация")
        lines.append(f"- **Цель**: {state.target} (тип: {state.target_type})")
        lines.append(f"- **Результатов поиска**: {len(state.all_results)}")
        lines.append(f"- **Скрейпнуто профилей**: {len(state.all_scraped)}")
        lines.append(f"- **Итераций агента**: {len(state.steps)}")
        lines.append("")

        # GitHub
        gh = state.github_profile
        if gh:
            lines.append("## GitHub профиль")
            lines.append(f"- **Профиль**: [github.com/{gh.get('login', state.target)}](https://github.com/{gh.get('login', state.target)})")
            if gh.get("name"): lines.append(f"- **Имя**: {gh['name']}")
            if gh.get("bio"): lines.append(f"- **Био**: {gh['bio']}")
            if gh.get("email"): lines.append(f"- **Email**: {gh['email']}")
            if gh.get("location"): lines.append(f"- **Локация**: {gh['location']}")
            if gh.get("blog"): lines.append(f"- **Сайт**: {gh['blog']}")
            if gh.get("twitter_username"): lines.append(f"- **Twitter**: @{gh['twitter_username']}")
            if gh.get("company"): lines.append(f"- **Компания**: {gh['company']}")
            # Commit emails (главный OSINT-источник)
            commit_emails = gh.get("commit_emails", [])
            if commit_emails:
                lines.append(f"- **Email из коммитов**: {', '.join(commit_emails)}")
            commit_names = gh.get("commit_names", [])
            if commit_names:
                lines.append(f"- **Имена из коммитов**: {', '.join(commit_names)}")
            tz_hint = gh.get("timezone_hint")
            if tz_hint:
                lines.append(f"- **Часовой пояс**: {tz_hint}")
            repos = gh.get("repos", [])
            if repos:
                lines.append(f"\n**Репозитории** ({len(repos)}):")
                for r in repos[:10]:
                    lang = f" [{r.get('language', '?')}]" if r.get("language") else ""
                    desc = f" — {r['description']}" if r.get("description") else ""
                    lines.append(f"- **{r['name']}**{lang}{desc}")
            lines.append("")

        # Контакты
        contact_entities = {
            "emails": "Email",
            "phones": "Телефоны",
            "usernames": "Альтернативные ники",
            "social_links": "Профили",
            "domains": "Домены",
        }
        has_contacts = any(entities.get(k) for k in contact_entities)
        if has_contacts:
            lines.append("## Найденные контакты")
            for key, label in contact_entities.items():
                vals = entities.get(key, [])
                if vals:
                    lines.append(f"- **{label}**: {', '.join(vals)}")
            lines.append("")

        # Имена
        if entities.get("names"):
            lines.append("## Обнаруженные имена")
            lines.append(f"- {', '.join(entities['names'])}")
            lines.append("")

        # Проекты
        if entities.get("projects"):
            lines.append("## Проекты")
            for p in entities["projects"]:
                lines.append(f"- {p}")
            lines.append("")

        # Другое
        if entities.get("other"):
            lines.append("## Дополнительная информация")
            for item in entities["other"]:
                lines.append(f"- {item}")
            lines.append("")

        lines.append("---")
        lines.append("*Отчёт сгенерирован автоматически (LLM недоступен). Для более глубокого анализа настройте API-ключи.*")

        return "\n".join(lines)

    # ═══ Форматирование ═══════════════════════════════════════════════

    def _format_results_for_llm(self, results: List[Dict]) -> str:
        """Результаты поиска → текст для LLM."""
        if not results:
            return "(нет результатов)"
        lines = []
        for i, r in enumerate(results, 1):
            title = (r.get("title") or "")[:120]
            url = r.get("url", "")
            snippet = (r.get("snippet") or "")[:250]
            lines.append(f"{i}. {title}\n   URL: {url}\n   {snippet}")
        return "\n\n".join(lines)

    def _format_scraped_for_llm(self, scraped: List[Dict]) -> str:
        """Скрейпнутые данные → текст для LLM."""
        if not scraped:
            return "(нет скрейпнутых данных)"
        lines = []
        for s in scraped:
            url = s.get("url", "")
            bio = (s.get("bio") or "")[:300]
            emails = s.get("emails", [])
            usernames = s.get("usernames", [])
            name = s.get("full_name") or ""
            parts = [f"### {url}"]
            if name: parts.append(f"Имя: {name}")
            if bio: parts.append(f"Био: {bio}")
            if emails: parts.append(f"Email: {', '.join(emails)}")
            if usernames: parts.append(f"Ники: {', '.join(usernames[:10])}")
            lines.append("\n".join(parts))
        return "\n\n".join(lines)

    def _format_github_for_llm(self, gh: Optional[Dict]) -> str:
        """GitHub профиль → текст для LLM."""
        if not gh:
            return "(GitHub не найден)"
        parts = [f"Login: {gh.get('login', '')}"]
        if gh.get("name"): parts.append(f"Name: {gh['name']}")
        if gh.get("bio"): parts.append(f"Bio: {gh['bio']}")
        if gh.get("email"): parts.append(f"Profile Email: {gh['email']}")
        if gh.get("location"): parts.append(f"Location: {gh['location']}")
        if gh.get("blog"): parts.append(f"Blog: {gh['blog']}")
        if gh.get("twitter_username"): parts.append(f"Twitter: @{gh['twitter_username']}")
        if gh.get("company"): parts.append(f"Company: {gh['company']}")

        # Email-ы из git-коммитов (КЛЮЧЕВЫЕ ДАННЫЕ!)
        commit_emails = gh.get("commit_emails", [])
        if commit_emails:
            parts.append(f"🔑 COMMIT EMAILS: {', '.join(commit_emails)}")
        commit_names = gh.get("commit_names", [])
        if commit_names:
            parts.append(f"COMMIT NAMES: {', '.join(commit_names)}")
        tz_hint = gh.get("timezone_hint")
        if tz_hint:
            parts.append(f"TIMEZONE (from commits): {tz_hint}")

        repos = gh.get("repos", [])
        if repos:
            parts.append(f"Repos ({len(repos)}):")
            for r in repos[:10]:
                desc = (r.get("description") or "")[:80]
                parts.append(f"  - {r['name']} [{r.get('language', '?')}] ({r.get('stars', 0)}★): {desc}")

        # README-ы
        readmes = gh.get("readme_texts", [])
        if readmes:
            parts.append("README содержимое (извлечения):")
            for i, txt in enumerate(readmes):
                parts.append(f"  --- README #{i+1} ---\n  {txt[:500]}")

        return "\n".join(parts)

    def _parse_llm_response(self, raw: str) -> Dict:
        """Извлечь JSON из ответа LLM (robust)."""
        cleaned = raw.strip()

        # Убираем markdown code blocks
        if cleaned.startswith("```"):
            first_nl = cleaned.find("\n")
            if first_nl > 0:
                cleaned = cleaned[first_nl:].strip()
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3].strip()
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()

        # Прямой парсинг
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            pass

        # Поиск JSON в тексте
        start = cleaned.find("{")
        end = cleaned.rfind("}") + 1
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start:end])
            except json.JSONDecodeError:
                pass

        # Fallback
        api_logger.warning("AI AGENT v2 | Не удалось распарсить LLM ответ, fallback")
        return {
            "analysis": raw[:500],
            "entities_found": {},
            "urls_to_scrape": [],
            "next_actions": [],
            "confidence": 0.3,
            "is_complete": False,
            "summary": ""
        }
