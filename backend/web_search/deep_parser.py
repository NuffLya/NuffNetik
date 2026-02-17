import re
import httpx
import asyncio
from typing import Dict, List, Optional
from urllib.parse import urlparse
from datetime import datetime
from utils.logger import api_logger
from bs4 import BeautifulSoup
from utils.confidence_scorer import add_confidence_to_entity
from utils.http_client import create_http_client

EMAIL_PATTERN = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'

USERNAME_PATTERNS = [
    r'@([a-z0-9_]{3,30})',
    r'github\.com/([a-z0-9_-]{1,39})',
    r'twitter\.com/([a-z0-9_]{1,15})',
    r'x\.com/([a-z0-9_]{1,15})',
    r'instagram\.com/([a-z0-9_.]{1,30})',
    r'reddit\.com/u(ser)?/([a-z0-9_-]{3,20})',
    r't\.me/([a-z0-9_]{5,32})',
    r'vk\.com/([a-z0-9_]{3,30})',
    r'habr\.com/ru/users/([a-z0-9_-]{1,30})',
]

DATE_PATTERNS = [
    r'(\d{1,2}[./]\d{1,2}[./]\d{4})',  # 15.01.1990
    r'(\d{4}[./-]\d{1,2}[./-]\d{1,2})',  # 1990-01-15
    r'(\d{1,2}\s+[а-яё]+\.?\s+\d{4})',  # 15 января 1990
    r'(янв|фев|мар|апр|май|июн|июл|авг|сен|окт|ноя|дек)[а-яё]*\s+\d{1,2},?\s+\d{4}',  # January 15, 1990
]

async def parse_page_content(url: str, target: str, proxy_config: Optional[Dict] = None) -> Dict:

    api_logger.info(f"DEEP PARSER | Парсинг страницы: {url}")
    
    result = {
        "url": url,
        "bio": "",
        "emails": [],
        "usernames": [],
        "photos": [],
        "activity_dates": [],
        "full_name": None,
        "location": None,
        "error": None
    }
    
    try:
        proxies_dict = None
        proxy_str = None
        if proxy_config:
            if isinstance(proxy_config, dict):
                proxies_dict = proxy_config
            elif isinstance(proxy_config, str):
                proxy_str = proxy_config
        
        async with create_http_client(
            timeout=10.0,
            follow_redirects=True,
            proxy=proxy_str,
            proxies=proxies_dict
        ) as client:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7"
            }
            
            response = await client.get(url, headers=headers)
            
            if response.status_code != 200:
                result["error"] = f"Status {response.status_code}"
                return result
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            text_content = soup.get_text(separator=' ', strip=True)
            

            bio_sources = [
                soup.find('meta', property='og:description'),
                soup.find('meta', attrs={'name': 'description'}),
                soup.find('div', class_=re.compile(r'bio|description|about', re.I)),
                soup.find('div', class_=re.compile(r'profile.*info|user.*info', re.I)),
                soup.find('p', class_=re.compile(r'bio|about|description', re.I)),
            ]
            
            for source in bio_sources:
                if source:
                    bio_text = source.get('content', '') if source.name == 'meta' else source.get_text(strip=True)
                    if bio_text and len(bio_text) > 20:  # Минимум 20 символов для bio
                        result["bio"] = bio_text[:500]  # Ограничиваем длину
                        break
            
            if not result["bio"]:
                first_p = soup.find('p')
                if first_p:
                    bio_text = first_p.get_text(strip=True)
                    if len(bio_text) > 50:
                        result["bio"] = bio_text[:500]
            
            emails_found = set(re.findall(EMAIL_PATTERN, response.text, re.IGNORECASE))
            fake_domains = {'example.com', 'test.com', 'sample.com', 'domain.com', 'email.com'}
            result["emails"] = [e for e in emails_found if not any(fake in e.lower() for fake in fake_domains)][:10]
            
            usernames_found = set()
            
            excluded_keywords = {
                # GitHub навигация и UI (частый источник false positives)
                'get-started', 'security', 'sponsors', 'marketplace', 'site-policy', 'pricing',
                'features', 'enterprise', 'team', 'blog', 'about', 'contact', 'help',
                'collections', 'topics', 'trending', 'github', 'trust-center', 'mcp',
                'premium-support', 'resources', 'articles', 'accelerator', 'solutions',
                'orgs', 'partners', 'customer-stories', 'why-github', 'fluidicon',
                'repositories', '_private', 'search-github', 'readme', 'actions',
                'packages', 'codespaces', 'copilot', 'code-review', 'issues', 'discussions',
                'pulls', 'projects', 'wiki', 'insights', 'stars', 'followers', 'following',
                'gists', 'achievements', 'watches', 'forks', 'commits', 'branches', 'tags',
                'releases', 'contributors', 'graphs', 'network', 'community',
                'dependabot', 'advisories', 'codeql', 'devcontainers', 'education',
                'opensource', 'maintainers', 'social-impact', 'sponsors-community',
                'github-models', 'skills', 'developer', 'mobile', 'cli', 'desktop',
                # GitLab навигация
                'gitlab', 'merge_requests', 'pipelines', 'snippets', 'milestones',
                # Общие служебные
                'api', 'assets', 'storage', 'cdn', 'static', 'media', 'images', 'img',
                'css', 'js', 'fonts', 'font', 'style', 'script', 'admin', 'login',
                'logout', 'register', 'signup', 'signin', 'account', 'profile', 'settings',
                'dashboard', 'home', 'index', 'main', 'default', 'error', '404', '500',
                # Технические
                'download', 'upload', 'file', 'files', 'doc', 'docs', 'documentation',
                'terms', 'privacy', 'policy', 'legal', 'copyright', 'license', 'licenses',
                # Соцсети служебные
                'search', 'explore', 'notifications', 'messages', 'inbox', 'outbox',
                'feed', 'timeline', 'activity', 'events', 'preferences',
                'share', 'embed', 'report', 'block', 'mute', 'follow', 'unfollow',
                # Русские служебные
                'о-проекте', 'контакты', 'помощь', 'правила', 'политика'
            }
            
            for pattern in USERNAME_PATTERNS:
                matches = re.findall(pattern, response.text, re.IGNORECASE)
                for match in matches:
                    if isinstance(match, tuple):
                        username = match[1] if len(match) > 1 and match[1] else (match[0] if match[0] else "")
                    else:
                        username = match if match else ""
                    
                    if not username:
                        continue
                    
                    username_lower = username.lower()
                    
                    if (len(username) < 3 or  # Слишком короткий
                        len(username) >= 40 or  # Слишком длинный
                        username_lower == target.lower()):  # Это сам target
                        continue
                    
                    if username_lower in excluded_keywords:
                        continue
                    
                    # Исключаем домены и служебные пути
                    if (username_lower.startswith('www.') or
                        username_lower.endswith(('.com', '.org', '.net', '.io', '.ru')) or
                        '/' in username or
                        username.count('.') > 1):
                        continue
                    
                    if ('github.com' in pattern.lower() and 
                        (username_lower.startswith('-') or username_lower.endswith('-') or
                         username_lower.count('-') > 2)):
                        continue
                    
                    if username.isdigit() or (len(username) <= 4 and not any(c.isalpha() for c in username)):
                        continue
                    
                    if not any(c.isalnum() for c in username):
                        continue
                    
                    usernames_found.add(username)
            
            result["usernames"] = list(usernames_found)[:20]
            
            img_tags = soup.find_all('img')
            photos = []
            
            for img in img_tags:
                src = img.get('src', '') or img.get('data-src', '') or img.get('data-lazy-src', '')
                if not src:
                    continue
                
                img_class = ' '.join(img.get('class', [])).lower()
                img_alt = (img.get('alt', '') or '').lower()
                
                is_profile_photo = any(keyword in img_class or keyword in img_alt for keyword in [
                    'avatar', 'profile', 'photo', 'picture', 'user', 'аватар', 'профиль', 'фото'
                ])
                
                if src.startswith('//'):
                    src = 'https:' + src
                elif src.startswith('/'):
                    parsed_url = urlparse(url)
                    src = f"{parsed_url.scheme}://{parsed_url.netloc}{src}"
                
                if src.startswith('http'):
                    photos.append(src)
            
            result["photos"] = photos[:10]
            
            dates_found = []
            for pattern in DATE_PATTERNS:
                matches = re.findall(pattern, response.text, re.IGNORECASE)
                dates_found.extend(matches)
            
            result["activity_dates"] = list(set(dates_found))[:10]
            
            try:
                from name_correlation import extract_names_from_text, correlate_names, validate_name
                
                parsed_url = urlparse(url)
                domain = parsed_url.netloc.replace("www.", "")
                source_name = domain.split(".")[0] if "." in domain else domain
                
                if target and len(target) > 2:
                    candidates = extract_names_from_text(text_content, target, source_name)
                    if candidates:
                        merged = correlate_names(candidates)
                        validated = [c for c in merged if validate_name(c)]
                        if validated:
                            best = validated[0]
                            result["full_name"] = best.name
                            api_logger.debug(f"DEEP PARSER | Name-correlation: найдено имя {best.name} (score: {best.score}, sources: {len(best.sources)})")
            except Exception as e:
                api_logger.debug(f"DEEP PARSER | Ошибка name-correlation: {str(e)[:50]}")
            
            if not result["full_name"]:
                name_sources = [
                    soup.find('meta', property='og:title'),
                    soup.find('h1'),
                    soup.find('div', class_=re.compile(r'name|full.*name|user.*name', re.I)),
                    soup.find('span', class_=re.compile(r'name|full.*name', re.I)),
                ]
                
                for source in name_sources:
                    if source:
                        name_text = source.get('content', '') if source.name == 'meta' else source.get_text(strip=True)
                        if name_text and ' ' in name_text and any(c.isupper() for c in name_text):
                            result["full_name"] = name_text[:100]
                            break
            
            location_patterns = [
                r'([А-ЯЁ][а-яё]+\s*(?:город|г\.|обл\.|область|край))',
                r'(?:город|г\.|гор\.|проживает|живёт|location|город проживания)[:\s]+([А-ЯЁ][а-яё\s]+)',
                r'location["\']?\s*:\s*["\']?([^"\']+)',
            ]
            
            for pattern in location_patterns:
                match = re.search(pattern, response.text, re.IGNORECASE)
                if match:
                    result["location"] = match.group(1).strip()[:100]
                    break
            
            api_logger.info(f"DEEP PARSER | ✓ Парсинг завершен: {len(result['emails'])} email, {len(result['usernames'])} username, {len(result['photos'])} фото")
            
    except httpx.TimeoutException:
        result["error"] = "Timeout"
        api_logger.warning(f"DEEP PARSER | Таймаут для {url}")
    except Exception as e:
        result["error"] = str(e)[:100]
        api_logger.warning(f"DEEP PARSER | Ошибка парсинга {url}: {str(e)[:100]}")
    
    return result

async def parse_multiple_pages(urls: List[str], target: str, proxy_configs: Optional[List[Dict]] = None, max_concurrent: int = 5) -> List[Dict]:

    api_logger.info(f"DEEP PARSER | Парсинг {len(urls)} страниц (max_concurrent={max_concurrent})")
    
    semaphore = asyncio.Semaphore(max_concurrent)
    
    async def parse_with_limit(url, proxy_config):
        async with semaphore:
            return await parse_page_content(url, target, proxy_config)
    
    tasks = []
    for i, url in enumerate(urls[:10]):
        proxy_config = proxy_configs[i % len(proxy_configs)] if proxy_configs and proxy_configs else None
        tasks.append(parse_with_limit(url, proxy_config))
    
    results = await asyncio.gather(*tasks, return_exceptions=True)
    
    parsed_results = []
    for result in results:
        if isinstance(result, Exception):
            api_logger.warning(f"DEEP PARSER | Ошибка: {str(result)[:50]}")
            continue
        if result and not result.get("error"):
            parsed_results.append(result)
    
    api_logger.info(f"DEEP PARSER | ✓ Успешно распарсено {len(parsed_results)}/{len(urls)} страниц")
    return parsed_results
