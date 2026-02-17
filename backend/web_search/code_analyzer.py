import httpx
import base64
from typing import Dict, List, Optional
from collections import Counter
import re
from utils.confidence_scorer import add_confidence_to_entity

async def analyze_github_repo(repo_url: str) -> Dict:

    try:
        if "github.com/" not in repo_url:
            return {"error": "Not a GitHub URL"}
            
        parts = repo_url.rstrip("/").split("/")
        if len(parts) < 2:
            return {"error": "Invalid URL"}
            
        owner = parts[-2]
        repo = parts[-1]
        api_base = f"https://api.github.com/repos/{owner}/{repo}"
        
        async with httpx.AsyncClient(timeout=10.0) as client:
            headers = {"Accept": "application/vnd.github.v3+json"}
            
            repo_resp = await client.get(api_base, headers=headers)
            if repo_resp.status_code != 200:
                return {"error": "Repo not found or private"}
            repo_data = repo_resp.json()
            
            langs_resp = await client.get(f"{api_base}/languages", headers=headers)
            languages = langs_resp.json() if langs_resp.status_code == 200 else {}
            
            contents_resp = await client.get(f"{api_base}/contents", headers=headers)
            files = contents_resp.json() if contents_resp.status_code == 200 else []
            
            analysis = {
                "languages": list(languages.keys()),
                "size_kb": repo_data.get("size", 0),
                "stars": repo_data.get("stargazers_count", 0),
                "updated_at": repo_data.get("updated_at", ""),
                "has_tests": False,
                "has_ci": False,
                "has_docs": False,
                "complexity_score": 0, # 0-100
                "estimated_level": "Unknown"
            }
            
            code_files_count = 0
            has_docker = False
            has_linter_config = False
            
            for f in files:
                name = f.get("name", "").lower()
                if name in ["readme.md", "docs"]:
                    analysis["has_docs"] = True
                if "test" in name or name.endswith("spec.js"):
                    analysis["has_tests"] = True
                if name in [".travis.yml", ".github", "jenkinsfile", "gitlab-ci.yml"]:
                    analysis["has_ci"] = True
                if name in ["dockerfile", "docker-compose.yml"]:
                    has_docker = True
                if name in [".eslintrc", ".pylintrc", "pyproject.toml", ".prettierrc"]:
                    has_linter_config = True
                if name.endswith((".py", ".js", ".go", ".rs", ".java", ".cpp")):
                    code_files_count += 1

            score = 0
            if analysis["has_tests"]: score += 20
            if analysis["has_ci"]: score += 15
            if analysis["has_docs"]: score += 10
            if has_docker: score += 15
            if has_linter_config: score += 15
            if repo_data.get("size", 0) > 1000: score += 10
            if len(languages) > 1: score += 10
            
            analysis["complexity_score"] = min(score, 100)
            
            if score < 30:
                analysis["estimated_level"] = "Junior / Beginner"
            elif score < 70:
                analysis["estimated_level"] = "Middle"
            else:
                analysis["estimated_level"] = "Senior / Pro"
            
            analysis = add_confidence_to_entity(analysis, "github_api", "repo_analysis", {"public_api": True})
            return analysis
            
    except Exception as e:
        return {"error": str(e)}
