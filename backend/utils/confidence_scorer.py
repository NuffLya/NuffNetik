from typing import Dict, Optional
from utils.logger import api_logger

def calculate_confidence(source_type: str, data_type: str, context: Optional[Dict] = None) -> int:
    """
    Вычисляет confidence score (0-100%) для найденных данных.
    
    Args:
        source_type: Тип источника данных (github_api, social_check, web_search, etc.)
        data_type: Тип данных (email, username, phone, domain, name, etc.)
        context: Дополнительный контекст для уточнения оценки
    
    Returns:
        Confidence score от 0 до 100
    """
    base_scores = {
        # Высокая достоверность (90-100%)
        "github_api": 95,
        "github_events": 85,
        "github_commits": 85,
        
        # Средняя достоверность (70-89%)
        "social_check": 80,
        "maigret": 80,
        "web_search": 70,
        "pastebin_api": 75,
        
        # Низкая достоверность (30-69%)
        "text_extraction": 60,
        "html_extraction": 50,
        "regex_extraction": 60,
        "connection_analysis": 55,
    }
    
    score = base_scores.get(source_type, 50)
    
    if context:
        # Корректировки на основе контекста
        if context.get("verified", False):
            score = min(score + 10, 100)
        
        if context.get("multiple_sources", False):
            score = min(score + 5, 100)
        
        if context.get("public_api", False):
            score = min(score + 5, 100)
        
        if context.get("user_provided", False):
            score = 90
        
        if context.get("suspicious", False):
            score = max(score - 20, 10)
    
    # Корректировки по типу данных
    if data_type == "email":
        if source_type in ["github_events", "github_commits"]:
            score = 85
        elif source_type == "text_extraction":
            score = 60
    elif data_type == "username":
        if source_type == "maigret":
            score = 80
        elif source_type == "social_check":
            score = 80
    elif data_type == "phone":
        if source_type == "text_extraction":
            score = 55
    elif data_type == "domain":
        pass
    
    return max(0, min(100, score))

def get_confidence_label(score: int) -> str:
    """Возвращает текстовую метку для confidence score."""
    if score >= 80:
        return "Высокая"
    elif score >= 50:
        return "Средняя"
    else:
        return "Низкая"

def get_confidence_color(score: int) -> str:
    """Возвращает цвет для отображения confidence score."""
    if score >= 80:
        return "#00ff88"
    elif score >= 50:
        return "#ffaa00"
    else:
        return "#ff4444"

def add_confidence_to_entity(entity: Dict, source_type: str, data_type: str, context: Optional[Dict] = None) -> Dict:
    """
    Добавляет confidence score к сущности.
    
    Args:
        entity: Словарь с данными сущности
        source_type: Тип источника
        data_type: Тип данных
        context: Дополнительный контекст
    
    Returns:
        Обновленная сущность с полями confidence, confidence_label, confidence_color
    """
    confidence = calculate_confidence(source_type, data_type, context)
    entity["confidence"] = confidence
    entity["confidence_label"] = get_confidence_label(confidence)
    entity["confidence_color"] = get_confidence_color(confidence)
    entity["source_type"] = source_type
    return entity

def calculate_confidence_summary(entities: list) -> Dict:
    """
    Вычисляет сводку по confidence scores для списка сущностей.
    
    Args:
        entities: Список сущностей с полем confidence
    
    Returns:
        Словарь со статистикой
    """
    if not entities:
        return {
            "high_confidence": 0,
            "medium_confidence": 0,
            "low_confidence": 0,
            "total": 0,
            "average": 0
        }
    
    high = sum(1 for e in entities if e.get("confidence", 0) >= 80)
    medium = sum(1 for e in entities if 50 <= e.get("confidence", 0) < 80)
    low = sum(1 for e in entities if e.get("confidence", 0) < 50)
    
    total = len(entities)
    average = sum(e.get("confidence", 0) for e in entities) / total if total > 0 else 0
    
    return {
        "high_confidence": high,
        "medium_confidence": medium,
        "low_confidence": low,
        "total": total,
        "average": round(average, 1)
    }
