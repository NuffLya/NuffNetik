import httpx
import re
import asyncio
import os
from typing import Dict, List, Optional
from datetime import datetime
from utils.logger import api_logger
from utils.confidence_scorer import add_confidence_to_entity
from concurrent.futures import ThreadPoolExecutor

executor = ThreadPoolExecutor(max_workers=5)

async def maigret_search(username: str) -> Dict:

    api_logger.info(f"PEOPLE OSINT | Maigret поиск для: {username}")
    
    try:
        try:
            from maigret import search as maigret_search_func
            from maigret import MaigretDatabase
            api_logger.info(f"PEOPLE OSINT | Maigret успешно импортирован")
        except ImportError as e:
            api_logger.error(f"PEOPLE OSINT | Ошибка импорта Maigret: {str(e)}")
            return {
                "username": username,
                "results": {},
                "total_found": 0,
                "error": f"Maigret не установлен. Ошибка: {str(e)}. Установите: pip install maigret"
            }
        
        try:
            db = MaigretDatabase()
            site_dict = db.sites_dict if db.sites_dict else {site.name: site for site in db.sites}
            
            maigret_results = await asyncio.wait_for(
                maigret_search_func(
                    username,
                    site_dict,
                    api_logger,
                    timeout=10,
                    max_connections=50,
                    no_progressbar=True,
                    print_found_only=False,
                    save_results=False
                ),
                timeout=180.0
            )
        except Exception as e:
            api_logger.warning(f"PEOPLE OSINT | Ошибка Maigret: {str(e)[:100]}")
            return {
                "username": username,
                "results": {},
                "total_found": 0,
                "error": str(e)[:100]
            }
        
        formatted_results = {}
        total_found = 0
        
        if isinstance(maigret_results, list):
            for item in maigret_results:
                if isinstance(item, dict):
                    site_name = item.get("site", item.get("name", "unknown"))
                    status = item.get("status", "Unknown")
                    url = item.get("url", "")
                    
                    if status == "Claimed":
                        formatted_results[site_name] = {
                            "url": url,
                            "exists": True,
                            "status": "found"
                        }
                        formatted_results[site_name] = add_confidence_to_entity(
                            formatted_results[site_name], 
                            "maigret", 
                            "username",
                            {"verified": True}
                        )
                        total_found += 1
                    else:
                        formatted_results[site_name] = {
                            "url": "",
                            "exists": False,
                            "status": "not_found"
                        }
        elif isinstance(maigret_results, dict):
            for site, data in maigret_results.items():
                if data.get("status") == "Claimed":
                    url = data.get("url", "")
                    formatted_results[site] = {
                        "url": url,
                        "exists": True,
                        "status": "found"
                    }
                    formatted_results[site] = add_confidence_to_entity(
                        formatted_results[site], 
                        "maigret", 
                        "username",
                        {"verified": True}
                    )
                    total_found += 1
                else:
                    formatted_results[site] = {
                        "url": "",
                        "exists": False,
                        "status": "not_found"
                    }
        
        api_logger.info(f"PEOPLE OSINT | Maigret: найдено {total_found} профилей для {username}")
        
        return {
            "username": username,
            "results": formatted_results,
            "total_found": total_found
        }
        
    except asyncio.TimeoutError:
        api_logger.warning(f"PEOPLE OSINT | Maigret таймаут для {username}")
        return {
            "username": username,
            "results": {},
            "total_found": 0,
            "error": "Timeout"
        }
    except Exception as e:
        api_logger.error(f"PEOPLE OSINT | Ошибка Maigret: {str(e)[:100]}")
        return {
            "username": username,
            "results": {},
            "total_found": 0,
            "error": str(e)[:100]
        }

async def github_email_check(username: str) -> Dict:

    api_logger.info(f"PEOPLE OSINT | GitHub Email Check для: {username}")
    
    emails_found = set()
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            headers = {
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "OSINT-Toolkit/1.0"
            }
            
            url = f"https://api.github.com/users/{username}/events/public"
            response = await client.get(url, headers=headers)
            
            if response.status_code == 404:
                api_logger.info(f"PEOPLE OSINT | GitHub пользователь {username} не найден")
                return {
                    "username": username,
                    "emails": [],
                    "total": 0,
                    "error": "User not found"
                }
            
            if response.status_code != 200:
                api_logger.warning(f"PEOPLE OSINT | GitHub API ошибка: {response.status_code}")
                return {
                    "username": username,
                    "emails": [],
                    "total": 0,
                    "error": f"API error: {response.status_code}"
                }
            
            events = response.json()
            
            email_pattern = r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'
            
            for event in events[:30]:
                payload = event.get("payload", {})
                
                commits = payload.get("commits", [])
                for commit in commits:
                    author = commit.get("author", {})
                    email = author.get("email", "")
                    if email and "@" in email:
                        emails_found.add(email)
                
                commit_obj = payload.get("commit", {})
                if commit_obj:
                    author = commit_obj.get("author", {})
                    email = author.get("email", "")
                    if email and "@" in email:
                        emails_found.add(email)
                
                message = commit.get("message", "") if commit else ""
                if message:
                    found_emails = re.findall(email_pattern, message)
                    emails_found.update(found_emails)
            
            emails_list = []
            for email in emails_found:
                entity = {
                    "value": email,
                    "type": "email",
                    "source": "github_events"
                }
                entity = add_confidence_to_entity(entity, "github_events", "email", {"public_api": True})
                emails_list.append(entity)
            
            api_logger.info(f"PEOPLE OSINT | GitHub Email Check: найдено {len(emails_list)} email для {username}")
            
            return {
                "username": username,
                "emails": emails_list,
                "total": len(emails_list)
            }
            
    except Exception as e:
        api_logger.error(f"PEOPLE OSINT | Ошибка GitHub Email Check: {str(e)[:100]}")
        return {
            "username": username,
            "emails": [],
            "total": 0,
            "error": str(e)[:100]
        }

async def wayback_username_search(username: str, years: int = 5) -> Dict:

    api_logger.info(f"PEOPLE OSINT | Wayback поиск для {username} за {years} лет")
    
    popular_sites = [
        ("github.com", f"https://github.com/{username}"),
        ("twitter.com", f"https://twitter.com/{username}"),
        ("instagram.com", f"https://www.instagram.com/{username}"),
        ("reddit.com", f"https://www.reddit.com/user/{username}"),
        ("youtube.com", f"https://www.youtube.com/@{username}"),
        ("twitch.tv", f"https://www.twitch.tv/{username}"),
        ("steamcommunity.com", f"https://steamcommunity.com/id/{username}"),
        ("vk.com", f"https://vk.com/{username}"),
        ("habr.com", f"https://habr.com/ru/users/{username}"),
        ("pikabu.ru", f"https://pikabu.ru/@{username}"),
    ]
    
    results = []
    
    def search_url_in_wayback(url: str, site_name: str) -> List[Dict]:
        try:
            import waybackpy
            user_agent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) OSINT-Bot/1.0"
            cdx = waybackpy.WaybackMachineCDXServerAPI(url, user_agent=user_agent)
            
            current_year = datetime.now().year
            start_year = current_year - years
            snapshots = []
            
            for year in range(start_year, current_year + 1):
                try:
                    snapshot = cdx.near(year=year, month=6, day=15)
                    if snapshot:
                        snapshots.append({
                            "date": snapshot.timestamp.strftime("%Y-%m-%d"),
                            "url": snapshot.archive_url,
                            "original_url": url,
                            "site": site_name
                        })
                        if len(snapshots) >= 3:
                            break
                except:
                    continue
            
            return snapshots
        except Exception as e:
            return []
    
    try:
        loop = asyncio.get_running_loop()
        wayback_tasks = []
        
        for site_name, url in popular_sites:
            task = asyncio.wait_for(
                loop.run_in_executor(executor, search_url_in_wayback, url, site_name),
                timeout=2.0
            )
            wayback_tasks.append(task)
        
        all_results = await asyncio.gather(*wayback_tasks, return_exceptions=True)
        
        for snapshots in all_results:
            if isinstance(snapshots, list):
                results.extend(snapshots)
            elif isinstance(snapshots, (asyncio.TimeoutError, Exception)):
                continue
        
        total_found = len(results)
        api_logger.info(f"PEOPLE OSINT | Wayback: найдено {total_found} архивных версий для {username}")
        
        return {
            "username": username,
            "snapshots": results,
            "total_found": total_found,
            "years_searched": years
        }
        
    except Exception as e:
        api_logger.warning(f"PEOPLE OSINT | Ошибка Wayback поиска: {str(e)[:100]}")
        return {
            "username": username,
            "snapshots": [],
            "total_found": 0,
            "error": str(e)[:100]
        }

async def extract_github_names(username: str) -> List[Dict]:

    from name_correlation import extract_names_from_text
    
    api_logger.info(f"PEOPLE OSINT | GitHub Names: начало извлечения для {username}")
    
    names_found = []
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            headers = {
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "OSINT-Toolkit/1.0"
            }
            
            repos_url = f"https://api.github.com/users/{username}/repos?per_page=5&sort=updated"
            repos_resp = await client.get(repos_url, headers=headers)
            
            if repos_resp.status_code != 200:
                api_logger.debug(f"PEOPLE OSINT | GitHub Names: не удалось получить репозитории для {username}")
                return []
            
            repos = repos_resp.json()
            
            for repo in repos[:3]:
                repo_name = repo.get("name")
                repo_full_name = repo.get("full_name")
                
                if not repo_full_name:
                    continue
                
                owner, repo_name_only = repo_full_name.split("/", 1)
                
                issues_url = f"https://api.github.com/repos/{owner}/{repo_name_only}/issues?state=all&per_page=5"
                try:
                    issues_resp = await client.get(issues_url, headers=headers, timeout=10.0)
                    if issues_resp.status_code == 200:
                        issues = issues_resp.json()
                        
                        for issue in issues:
                            issue_number = issue.get("number")
                            if not issue_number:
                                continue
                            
                            comments_url = f"https://api.github.com/repos/{owner}/{repo_name_only}/issues/{issue_number}/comments"
                            try:
                                comments_resp = await client.get(comments_url, headers=headers, timeout=10.0)
                                if comments_resp.status_code == 200:
                                    comments = comments_resp.json()
                                    
                                    for comment in comments:
                                        body = comment.get("body", "")
                                        commenter = comment.get("user", {}).get("login", "")
                                        
                                        if body and commenter.lower() != username.lower():
                                            candidates = extract_names_from_text(body, username, "github_issue_comment")
                                            for candidate in candidates:
                                                names_found.append({
                                                    "name": candidate.name,
                                                    "context": "github_issue_comment",
                                                    "source": repo_full_name,
                                                    "issue": issue_number,
                                                    "commenter": commenter,
                                                    "evidence": candidate.evidence[0] if candidate.evidence else {}
                                                })
                            except Exception as e:
                                api_logger.debug(f"PEOPLE OSINT | GitHub Names: ошибка комментариев к issue {issue_number}: {str(e)[:50]}")
                                continue
                except Exception as e:
                    api_logger.debug(f"PEOPLE OSINT | GitHub Names: ошибка issues для {repo_full_name}: {str(e)[:50]}")
                    continue
                
                prs_url = f"https://api.github.com/repos/{owner}/{repo_name_only}/pulls?state=all&per_page=3"
                try:
                    prs_resp = await client.get(prs_url, headers=headers, timeout=10.0)
                    if prs_resp.status_code == 200:
                        prs = prs_resp.json()
                        
                        for pr in prs:
                            pr_number = pr.get("number")
                            if not pr_number:
                                continue
                            
                            pr_comments_url = f"https://api.github.com/repos/{owner}/{repo_name_only}/pulls/{pr_number}/comments"
                            try:
                                pr_comments_resp = await client.get(pr_comments_url, headers=headers, timeout=10.0)
                                if pr_comments_resp.status_code == 200:
                                    pr_comments = pr_comments_resp.json()
                                    
                                    for comment in pr_comments:
                                        body = comment.get("body", "")
                                        commenter = comment.get("user", {}).get("login", "")
                                        
                                        if body and commenter.lower() != username.lower():
                                            candidates = extract_names_from_text(body, username, "github_pr_comment")
                                            for candidate in candidates:
                                                names_found.append({
                                                    "name": candidate.name,
                                                    "context": "github_pr_comment",
                                                    "source": repo_full_name,
                                                    "pr": pr_number,
                                                    "commenter": commenter,
                                                    "evidence": candidate.evidence[0] if candidate.evidence else {}
                                                })
                            except Exception as e:
                                api_logger.debug(f"PEOPLE OSINT | GitHub Names: ошибка комментариев к PR {pr_number}: {str(e)[:50]}")
                                continue
                            
                            reviews_url = f"https://api.github.com/repos/{owner}/{repo_name_only}/pulls/{pr_number}/reviews"
                            try:
                                reviews_resp = await client.get(reviews_url, headers=headers, timeout=10.0)
                                if reviews_resp.status_code == 200:
                                    reviews = reviews_resp.json()
                                    
                                    for review in reviews:
                                        body = review.get("body", "")
                                        reviewer = review.get("user", {}).get("login", "")
                                        
                                        if body and reviewer.lower() != username.lower():
                                            candidates = extract_names_from_text(body, username, "github_pr_review")
                                            for candidate in candidates:
                                                names_found.append({
                                                    "name": candidate.name,
                                                    "context": "github_pr_review",
                                                    "source": repo_full_name,
                                                    "pr": pr_number,
                                                    "reviewer": reviewer,
                                                    "evidence": candidate.evidence[0] if candidate.evidence else {}
                                                })
                            except Exception as e:
                                api_logger.debug(f"PEOPLE OSINT | GitHub Names: ошибка reviews для PR {pr_number}: {str(e)[:50]}")
                                continue
                except Exception as e:
                    api_logger.debug(f"PEOPLE OSINT | GitHub Names: ошибка PRs для {repo_full_name}: {str(e)[:50]}")
                    continue
            
            if names_found:
                api_logger.info(f"PEOPLE OSINT | GitHub Names: найдено {len(names_found)} упоминаний для {username}")
            else:
                api_logger.debug(f"PEOPLE OSINT | GitHub Names: не найдено упоминаний для {username}")
            
    except Exception as e:
        api_logger.warning(f"PEOPLE OSINT | GitHub Names: ошибка для {username}: {str(e)[:100]}")
    
    return names_found

async def pipl_search(query: str, query_type: str = "username") -> Dict:

    api_logger.info(f"PEOPLE OSINT | Pipl поиск для: {query} (тип: {query_type})")
    
    api_key = os.getenv("PIPL_API_KEY", "")
    if not api_key:
        api_logger.debug("PEOPLE OSINT | Pipl API ключ не найден, пропускаем")
        return {
            "query": query,
            "query_type": query_type,
            "emails": [],
            "phones": [],
            "aliases": [],
            "profiles": [],
            "error": "API key not configured"
        }
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            base_url = "https://api.pipl.com/search/v5"
            params = {
                "key": api_key,
                "minimum_match": "0.6"
            }
            
            if query_type == "username":
                params["username"] = query
            elif query_type == "email":
                params["email"] = query
            elif query_type == "phone":
                params["phone"] = query
            else:
                params["username"] = query
            
            response = await client.get(base_url, params=params)
            
            if response.status_code == 200:
                data = response.json()
                result = {
                    "query": query,
                    "query_type": query_type,
                    "emails": [],
                    "phones": [],
                    "aliases": [],
                    "profiles": [],
                    "total_found": 0
                }
                
                persons = data.get("persons", [])
                for person in persons:
                    emails = person.get("emails", [])
                    for email_obj in emails:
                        email_addr = email_obj.get("address", "")
                        if email_addr:
                            entity = {
                                "value": email_addr,
                                "type": "email",
                                "source": "pipl"
                            }
                            entity = add_confidence_to_entity(entity, "pipl", "email", {"api": True})
                            result["emails"].append(entity)
                    
                    phones = person.get("phones", [])
                    for phone_obj in phones:
                        phone_num = phone_obj.get("number", "")
                        if phone_num:
                            result["phones"].append({
                                "value": phone_num,
                                "type": phone_obj.get("type", ""),
                                "source": "pipl"
                            })
                    
                    usernames = person.get("usernames", [])
                    for username_obj in usernames:
                        username_val = username_obj.get("content", "")
                        if username_val:
                            result["aliases"].append({
                                "value": username_val,
                                "source": "pipl"
                            })
                    
                    result["profiles"].append({
                        "names": person.get("names", []),
                        "addresses": person.get("addresses", []),
                        "jobs": person.get("jobs", [])
                    })
                
                result["total_found"] = len(persons)
                result["emails"] = list({e["value"]: e for e in result["emails"]}.values())
                result["phones"] = list({p["value"]: p for p in result["phones"]}.values())
                
                api_logger.info(f"PEOPLE OSINT | Pipl: найдено {len(persons)} профилей, {len(result['emails'])} emails, {len(result['phones'])} phones")
                return result
            elif response.status_code == 401:
                api_logger.warning("PEOPLE OSINT | Pipl: неверный API ключ")
                return {"query": query, "error": "Invalid API key", "emails": [], "phones": [], "aliases": []}
            else:
                api_logger.warning(f"PEOPLE OSINT | Pipl: ошибка API {response.status_code}")
                return {"query": query, "error": f"API error: {response.status_code}", "emails": [], "phones": [], "aliases": []}
    
    except Exception as e:
        api_logger.warning(f"PEOPLE OSINT | Pipl ошибка: {str(e)[:100]}")
        return {
            "query": query,
            "error": str(e)[:100],
            "emails": [],
            "phones": [],
            "aliases": []
        }

async def osint_industries_search(query: str, query_type: str = "username") -> Dict:

    api_logger.info(f"PEOPLE OSINT | OSINT Industries поиск для: {query} (тип: {query_type})")
    
    api_key = os.getenv("OSINT_INDUSTRIES_API_KEY", "")
    if not api_key:
        api_logger.debug("PEOPLE OSINT | OSINT Industries API ключ не найден, пропускаем")
        return {
            "query": query,
            "query_type": query_type,
            "results": [],
            "error": "API key not configured"
        }
    
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            base_url = "https://api.osintindustries.com/v1/search"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }
            
            payload = {}
            if query_type == "username":
                payload["username"] = query
            elif query_type == "email":
                payload["email"] = query
            elif query_type == "phone":
                payload["phone"] = query
            else:
                payload["username"] = query
            
            response = await client.post(base_url, json=payload, headers=headers)
            
            if response.status_code == 200:
                data = response.json()
                result = {
                    "query": query,
                    "query_type": query_type,
                    "phones": [],
                    "emails": [],
                    "profiles": data.get("profiles", []),
                    "total_found": data.get("total", 0)
                }
                
                for profile in data.get("profiles", []):
                    if profile.get("phone"):
                        result["phones"].append({
                            "value": profile["phone"],
                            "source": "osint_industries",
                            "profile": profile.get("platform", "")
                        })
                    if profile.get("email"):
                        result["emails"].append({
                            "value": profile["email"],
                            "source": "osint_industries",
                            "profile": profile.get("platform", "")
                        })
                
                api_logger.info(f"PEOPLE OSINT | OSINT Industries: найдено {result['total_found']} результатов")
                return result
            else:
                api_logger.warning(f"PEOPLE OSINT | OSINT Industries: ошибка API {response.status_code}")
                return {"query": query, "error": f"API error: {response.status_code}", "results": []}
    
    except Exception as e:
        api_logger.warning(f"PEOPLE OSINT | OSINT Industries ошибка: {str(e)[:100]}")
        return {
            "query": query,
            "error": str(e)[:100],
            "results": []
        }

async def username_osint(username: str, use_maigret: bool = True, use_github_email: bool = True, use_wayback: bool = False, wayback_years: int = 5, use_sherlock: bool = False, use_pipl: bool = True, use_osint_industries: bool = True) -> Dict:
    """
    Комплексный поиск по username: Maigret + Sherlock + GitHub Email Check + Wayback Machine.
    
    Args:
        username: Никнейм для поиска
        use_maigret: Использовать Maigret (проверка на 3000+ сайтах)
        use_github_email: Проверять email в GitHub событиях
        use_wayback: Использовать Wayback Machine для поиска архивных версий
        wayback_years: Количество лет для поиска в Wayback Machine
        use_sherlock: Использовать Sherlock (дополнительные сайты, отличные от Maigret)
    
    Returns:
        Объединенные результаты
    """
    api_logger.info(f"PEOPLE OSINT | Комплексный поиск для: {username}")
    
    results = {
        "username": username,
        "maigret": {},
        "sherlock": {},
        "github_emails": [],
        "wayback": {},
        "pipl": {},
        "osint_industries": {},
        "total_profiles": 0,
        "total_emails": 0,
        "total_wayback": 0,
        "correlated_emails": [],
        "correlated_phones": []
    }
    
    tasks = []
    
    if use_maigret:
        tasks.append(("maigret", maigret_search(username)))
    
    if use_sherlock:
        try:
            from breach_tools import sherlock_search
            tasks.append(("sherlock", sherlock_search(username)))
        except ImportError:
            api_logger.warning(f"PEOPLE OSINT | Sherlock недоступен (не установлен)")
    
    if use_github_email:
        tasks.append(("github_email", github_email_check(username)))
    
    if use_wayback:
        tasks.append(("wayback", asyncio.wait_for(
            wayback_username_search(username, years=wayback_years),
            timeout=30.0
        )))
    
    if use_pipl:
        tasks.append(("pipl", pipl_search(username, "username")))
    
    if use_osint_industries:
        tasks.append(("osint_industries", osint_industries_search(username, "username")))
    
    if tasks:
        task_results = await asyncio.gather(*[task[1] for task in tasks], return_exceptions=True)
        
        for (task_name, _), result in zip(tasks, task_results):
            if isinstance(result, Exception):
                error_msg = str(result)[:100]
                if isinstance(result, asyncio.TimeoutError):
                    error_msg = f"Таймаут для {task_name}"
                api_logger.warning(f"PEOPLE OSINT | Ошибка в {task_name}: {error_msg}")
                continue
            
            if task_name == "maigret":
                results["maigret"] = result
                results["total_profiles"] = result.get("total_found", 0)
            elif task_name == "sherlock":
                sherlock_results = result.get("results", {})
                if results.get("maigret"):
                    maigret_results = results["maigret"].get("results", {})
                    for site, site_data in sherlock_results.items():
                        if site_data.get("exists") and site not in maigret_results:
                            maigret_results[site] = site_data
                            results["total_profiles"] += 1
                else:
                    results["maigret"] = {"results": sherlock_results, "total_found": result.get("total_found", 0)}
                    results["total_profiles"] = result.get("total_found", 0)
                results["sherlock"] = result
            elif task_name == "github_email":
                results["github_emails"] = result.get("emails", [])
                results["total_emails"] = result.get("total", 0)
            elif task_name == "wayback":
                results["wayback"] = result
                results["total_wayback"] = result.get("total_found", 0)
            elif task_name == "pipl":
                results["pipl"] = result
                if result.get("emails"):
                    results["correlated_emails"].extend(result["emails"])
                if result.get("phones"):
                    results["correlated_phones"].extend(result["phones"])
            elif task_name == "osint_industries":
                results["osint_industries"] = result
                if result.get("emails"):
                    results["correlated_emails"].extend(result["emails"])
                if result.get("phones"):
                    results["correlated_phones"].extend(result["phones"])
        
        results["correlated_emails"] = list({e.get("value", ""): e for e in results["correlated_emails"] if e.get("value")}.values())
        results["correlated_phones"] = list({p.get("value", ""): p for p in results["correlated_phones"] if p.get("value")}.values())
    
    return results
