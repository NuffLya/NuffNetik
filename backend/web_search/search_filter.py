
import re
from typing import Dict, List, Set
from Levenshtein import ratio
from utils.logger import api_logger


def is_relevant(text: str, query: str, threshold: float = 0.4) -> bool:

    if not text or not query:
        return False
        
    text_lower = text.lower()
    query_lower = query.lower()
    
    if f" {query_lower} " in f" {text_lower} " or query_lower in text_lower:
        return True
        
    words = text_lower.split()
    max_ratio = 0.0
    for word in words:
        clean_word = re.sub(r'[^\w\s]', '', word)
        r = ratio(clean_word, query_lower)
        if r > max_ratio:
            max_ratio = r
            
    if max_ratio >= 0.75:
        return True
        
    return False


def remove_duplicates(results: List[Dict]) -> List[Dict]:

    if not results:
        return []
    
    seen_urls: Set[str] = set()
    seen_content: Set[str] = set()
    unique_results = []
    
    for result in results:
        url = result.get('url', '').strip()
        title = result.get('title', '').strip()
        snippet = result.get('snippet', '').strip()
        
        if url:
            url_normalized = url.lower().rstrip('/')
            if url_normalized in seen_urls:
                continue
            seen_urls.add(url_normalized)
        
        content_key = f"{title}|{snippet}".lower()[:200]
        if content_key in seen_content:
            continue
        seen_content.add(content_key)
        
        unique_results.append(result)
    
    return unique_results


def filter_results(
    results: List[Dict],
    query: str,
    target_type: str = "other"
) -> List[Dict]:

    if not results:
        return []
    
    filtered = []
    query_lower = query.lower()
    query_clean = re.sub(r'[^\w]', '', query_lower)
    
    spam_markers = [
        "top 10", "best of", "coupon", "promo code", "discount", 
        "vouchers", "free download", "torrent", "crack", "serial",
        "warez", "mp3 download", "xxx", "porn", "casino", "betting"
    ]
    
    if target_type == "nickname":
        spam_markers.extend([
            'news', 'article', 'blog', 'press release', 'media', 'newspaper',
            'wikipedia', 'encyclopedia', 'dictionary', 'definition',
            'review', 'rating', 'opinion', 'editorial', 'wrote about', 'published',
            'stock exchange', 'exchange', 'trading', 'market', 'financial', 'business'
        ])
        priority_domains = [
            'github.com', 'twitter.com', 'x.com', 'instagram.com', 'facebook.com',
            'vk.com', 'reddit.com', 'linkedin.com', 'telegram.org', 'pastebin.com',
            'stackoverflow.com', 'dev.to', 'medium.com', 'youtube.com', 'tiktok.com',
            'pinterest.com', 'steamcommunity.com'
        ]
    else:
        priority_domains = []
    
    strict_mode = len(results) > 5

    for r in results:
        title = r.get('title', '').lower()
        snippet = r.get('snippet', '').lower()
        url = r.get('url', '').lower()
        content = f"{title} {snippet} {url}"
        
        if strict_mode and any(marker in content for marker in spam_markers):
            continue
        
        if target_type == "nickname":
            if any(word in title for word in ['article', 'news', 'blog post', 'published', 'wrote about']):
                continue
            if any(news_domain in url for news_domain in ['news.', '.news', 'newspaper', 'media.', '.media']):
                if not any(priority in url for priority in priority_domains):
                    continue
            
            words_in_content = re.findall(r'\b\w+\b', content)
            found_exact = False
            found_similar = False
            
            for word in words_in_content:
                word_clean = re.sub(r'[^\w]', '', word.lower())
                if word_clean == query_clean:
                    found_exact = True
                    break
                if len(word_clean) >= 3 and len(query_clean) >= 3:
                    similarity = ratio(word_clean, query_clean)
                    if similarity > 0.85 and abs(len(word_clean) - len(query_clean)) <= 2:
                        found_similar = True
                        break
            
            if not found_exact and not found_similar:
                continue
        
        if is_relevant(url, query, 0.9):
            filtered.append(r)
            continue

        if not is_relevant(content, query) and strict_mode:
            continue
            
        filtered.append(r)
    
    if target_type == "nickname" and priority_domains:
        def sort_key(item):
            url = item.get('url', '').lower()
            for i, domain in enumerate(priority_domains):
                if domain in url:
                    return (0, i)
            return (1, 0)
        
        filtered.sort(key=sort_key)
    
    filtered = remove_duplicates(filtered)
    
    return filtered
