import re
from typing import Dict, List, Optional, Set
from dataclasses import dataclass, field
from collections import defaultdict
from utils.logger import api_logger


@dataclass
class NameCandidate:
    name: str
    first_name: str
    last_name: Optional[str] = None
    score: int = 0
    hits: int = 0
    sources: Set[str] = field(default_factory=set)
    contexts: List[str] = field(default_factory=list)
    mentioned_by_others: int = 0
    evidence: List[Dict] = field(default_factory=list)


NAME_BLACKLIST = {
    "admin", "support", "user", "test", "hello", "world",
    "administrator", "service", "system", "bot", "null",
    "undefined", "default", "guest", "anonymous"
}


CONTEXT_WEIGHTS = {
    "addressing": 40,
    "reply": 35,
    "signature": 25,
    "profile": 10
}


ADDRESSING_PATTERNS = [
    r'(?i)(спасибо|привет|алло|ок|окей|thanks|thx|thank\s+you|hi|hello)[,!\s]+([А-ЯЁA-Z][а-яёa-z]{2,})',
    r'(?i)([А-ЯЁA-Z][а-яёa-z]{2,})[,!\s]+(@?{username})',
]

REPLY_PATTERNS = [
    r'(?i)@?{username}[,:\s]+([А-ЯЁA-Z][а-яёa-z]{2,})',
    r'(?i)(thanks|thank\s+you|thx)[,!\s]+([A-Z][a-z]{2,})',
]

SIGNATURE_PATTERNS = [
    r'(?m)^(—|-|--)\s*([А-ЯЁA-Z][а-яёa-z]{2,})',
    r'(?m)(?:^|\n)(—|-|--)\s*([А-ЯЁA-Z][а-яёa-z]{2,})',
]

FULL_NAME_PATTERNS = [
    r'\b([А-ЯЁA-Z][а-яёa-z]{2,})\s+([А-ЯЁA-Z][а-яёa-z]{2,})\b',
    r'\b([A-Z][a-z]{2,})\s+([A-Z][a-z]{2,})\b',
]


def is_valid_name(name: str) -> bool:

    if not name or len(name) < 2:
        return False
    
    name_lower = name.lower().strip()
    
    if name_lower in NAME_BLACKLIST:
        return False
    
    if any(word in name_lower for word in ["user", "admin", "support", "test"]):
        return False
    
    if not re.match(r'^[А-ЯЁA-Z][а-яёa-z]+$|^[A-Z][a-z]+$', name):
        return False
    
    if len(name) < 2 or len(name) > 30:
        return False
    
    return True


def extract_names_from_text(text: str, username: str, source: str) -> List[NameCandidate]:

    candidates: Dict[str, NameCandidate] = {}
    
    if not text or len(text) < 10:
        return []
    
    text_lower = text.lower()
    username_lower = username.lower()
    
    for pattern_template in ADDRESSING_PATTERNS:
        pattern = pattern_template.replace("{username}", re.escape(username_lower))
        matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
        for match in matches:
            name = match.group(2) if match.lastindex >= 2 else match.group(1)
            if is_valid_name(name):
                if name not in candidates:
                    candidates[name] = NameCandidate(
                        name=name,
                        first_name=name.split()[0] if " " in name else name,
                        last_name=name.split()[1] if " " in name and len(name.split()) > 1 else None
                    )
                candidates[name].hits += 1
                candidates[name].sources.add(source)
                candidates[name].contexts.append("addressing")
                candidates[name].evidence.append({
                    "context": "addressing",
                    "source": source,
                    "snippet": text[max(0, match.start()-20):match.end()+20]
                })
                candidates[name].mentioned_by_others += 1
    
    for pattern_template in REPLY_PATTERNS:
        pattern = pattern_template.replace("{username}", re.escape(username_lower))
        matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
        for match in matches:
            name = match.group(1) if match.lastindex >= 1 else match.group(0)
            if is_valid_name(name):
                if name not in candidates:
                    candidates[name] = NameCandidate(
                        name=name,
                        first_name=name.split()[0] if " " in name else name,
                        last_name=name.split()[1] if " " in name and len(name.split()) > 1 else None
                    )
                candidates[name].hits += 1
                candidates[name].sources.add(source)
                candidates[name].contexts.append("reply")
                candidates[name].evidence.append({
                    "context": "reply",
                    "source": source,
                    "snippet": text[max(0, match.start()-20):match.end()+20]
                })
                candidates[name].mentioned_by_others += 1
    
    for pattern in SIGNATURE_PATTERNS:
        matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
        for match in matches:
            name = match.group(2) if match.lastindex >= 2 else match.group(1)
            if is_valid_name(name):
                if name not in candidates:
                    candidates[name] = NameCandidate(
                        name=name,
                        first_name=name.split()[0] if " " in name else name,
                        last_name=name.split()[1] if " " in name and len(name.split()) > 1 else None
                    )
                candidates[name].hits += 1
                candidates[name].sources.add(source)
                candidates[name].contexts.append("signature")
                candidates[name].evidence.append({
                    "context": "signature",
                    "source": source,
                    "snippet": text[max(0, match.start()-20):match.end()+20]
                })
    
    for pattern in FULL_NAME_PATTERNS:
        matches = re.finditer(pattern, text, re.IGNORECASE | re.MULTILINE)
        found_names = defaultdict(int)
        for match in matches:
            first = match.group(1)
            last = match.group(2)
            full = f"{first} {last}"
            if is_valid_name(first) and is_valid_name(last):
                found_names[full] += 1
        
        for full_name, count in found_names.items():
            if count >= 2:
                if full_name not in candidates:
                    parts = full_name.split()
                    candidates[full_name] = NameCandidate(
                        name=full_name,
                        first_name=parts[0],
                        last_name=parts[1] if len(parts) > 1 else None
                    )
                candidates[full_name].hits += count
                candidates[full_name].sources.add(source)
                candidates[full_name].contexts.append("full_name")
                candidates[full_name].evidence.append({
                    "context": "full_name",
                    "source": source,
                    "count": count
                })
    
    return list(candidates.values())


def correlate_names(all_candidates: List[NameCandidate]) -> List[NameCandidate]:

    merged: Dict[str, NameCandidate] = {}
    
    for candidate in all_candidates:
        name_key = candidate.name.lower()
        
        if name_key not in merged:
            merged[name_key] = candidate
        else:
            existing = merged[name_key]
            existing.hits += candidate.hits
            existing.sources.update(candidate.sources)
            existing.contexts.extend(candidate.contexts)
            existing.mentioned_by_others += candidate.mentioned_by_others
            existing.evidence.extend(candidate.evidence)
    
    for candidate in merged.values():
        score = 0
        
        for context in candidate.contexts:
            weight = CONTEXT_WEIGHTS.get(context, 0)
            score += weight
        
        if candidate.mentioned_by_others > 0:
            score += 30
        
        if len(candidate.sources) > 1:
            score += 15 * (len(candidate.sources) - 1)
        
        if candidate.hits >= 2:
            score += 10
        
        if candidate.hits >= 3:
            score += 20
        
        candidate.score = min(score, 100)
    
    return list(merged.values())


def validate_name(candidate: NameCandidate) -> bool:

    if candidate.score < 70:
        return False
    
    if len(candidate.sources) < 2:
        return False
    
    if candidate.mentioned_by_others < 1:
        return False
    
    if all(ctx == "profile" for ctx in candidate.contexts):
        return False
    
    return True


async def extract_names_from_multiple_sources(texts: Dict[str, str], username: str) -> List[NameCandidate]:

    all_candidates = []
    
    for source, text in texts.items():
        candidates = extract_names_from_text(text, username, source)
        all_candidates.extend(candidates)
    
    if not all_candidates:
        return []
    
    merged = correlate_names(all_candidates)
    
    validated = [c for c in merged if validate_name(c)]
    
    validated.sort(key=lambda x: x.score, reverse=True)
    
    return validated[:3]
