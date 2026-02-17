from pathlib import Path
import re
from typing import List
from utils.logger import api_logger

# Поиск по базе знаний OSINT с использованием TF-IDF
_BACKEND_DIR = Path(__file__).resolve().parent.parent
KNOWLEDGE_FILE = _BACKEND_DIR / "data" / "osint_knowledge.md"
KNOWLEDGE_CHUNKS = []
KNOWLEDGE_LOADED = False

def load_knowledge_chunks():
    """Загружает базу знаний и разбивает на чанки по разделам."""
    global KNOWLEDGE_CHUNKS, KNOWLEDGE_LOADED
    
    if KNOWLEDGE_LOADED:
        return KNOWLEDGE_CHUNKS
    
    if not KNOWLEDGE_FILE.exists():
        api_logger.warning(f"KNOWLEDGE RAG | Файл {KNOWLEDGE_FILE} не найден")
        return []
    
    try:
        content = KNOWLEDGE_FILE.read_text(encoding="utf-8")
        
        # Разбиваем на чанки по заголовкам (# ## ###) и разделителям (---)
        chunks = []
        current_chunk = ""
        
        lines = content.split("\n")
        for line in lines:
            # Заголовки - начало нового чанка
            if line.startswith("#") or line.strip() == "---":
                if current_chunk.strip():
                    chunks.append(current_chunk.strip())
                    current_chunk = ""
            
            current_chunk += line + "\n"
        
        # Последний чанк
        if current_chunk.strip():
            chunks.append(current_chunk.strip())
        
        # Фильтруем слишком маленькие чанки
        KNOWLEDGE_CHUNKS = [chunk for chunk in chunks if len(chunk) > 100]
        
        api_logger.info(f"KNOWLEDGE RAG | Загружено {len(KNOWLEDGE_CHUNKS)} чанков базы знаний")
        KNOWLEDGE_LOADED = True
        
        return KNOWLEDGE_CHUNKS
        
    except Exception as e:
        api_logger.error(f"KNOWLEDGE RAG | Ошибка загрузки: {e}")
        return []

def extract_keywords(text: str) -> set:
    """Извлекает ключевые слова из текста для поиска."""
    text_lower = text.lower()
    
    # OSINT ключевые слова
    osint_keywords = {
        "dork", "google dork", "поиск", "поиск по", "site:", "filetype:",
        "email", "телефон", "номер", "контакт", "profile", "профиль",
        "github", "social", "соцсеть", "telegram", "instagram", "twitter",
        "геолокация", "location", "координаты", "ip", "домен", "domain",
        "деанон", "докс", "osint", "пробив", "утечка", "leak", "breach",
        "база данных", "database", "форум", "forum", "логи", "logs"
    }
    
    # Извлекаем слова из запроса
    words = set(re.findall(r'\b\w+\b', text_lower))
    
    # Добавляем OSINT ключевые слова, если найдены в тексте
    found_keywords = words.intersection(osint_keywords)
    
    return words.union(found_keywords)

def calculate_relevance_score(chunk: str, keywords: set) -> float:
    """Вычисляет релевантность чанка к запросу (простой TF-IDF без IDF)."""
    chunk_lower = chunk.lower()
    
    # Подсчитываем количество совпадений ключевых слов
    matches = 0
    for keyword in keywords:
        if len(keyword) > 3:  # Игнорируем слишком короткие слова
            matches += chunk_lower.count(keyword.lower())
    
    # Нормализуем по длине чанка (чтобы короткие чанки не получали преимущество)
    score = matches / (len(chunk.split()) / 100.0 + 1)
    
    # Бонус за точные совпадения фраз
    chunk_words = set(re.findall(r'\b\w+\b', chunk_lower))
    word_matches = len(chunk_words.intersection(keywords))
    score += word_matches * 2
    
    return score


def search_relevant_chunks(query: str, top_k: int = 5) -> List[str]:
    """Находит самые релевантные чанки базы знаний для запроса (TF-IDF fallback)."""
    chunks = load_knowledge_chunks()
    
    if not chunks:
        return []
    
    # Извлекаем ключевые слова из запроса
    keywords = extract_keywords(query)
    
    if not keywords:
        # Если нет ключевых слов - возвращаем первые чанки
        return chunks[:top_k]
    
    # Вычисляем релевантность каждого чанка
    scored_chunks = []
    for chunk in chunks:
        score = calculate_relevance_score(chunk, keywords)
        if score > 0:
            scored_chunks.append((score, chunk))
    
    # Сортируем по релевантности (по убыванию)
    scored_chunks.sort(key=lambda x: x[0], reverse=True)
    
    # Возвращаем топ-K чанков
    relevant = [chunk for score, chunk in scored_chunks[:top_k]]
    
    api_logger.info(f"KNOWLEDGE RAG | [TF-IDF] Найдено {len(relevant)} релевантных чанков для запроса: '{query[:50]}...'")
    
    return relevant

async def get_knowledge_context_async(query: str, max_chars: int = 10000) -> str:
    """
    Получает релевантный контекст из базы знаний для запроса (асинхронная версия).
    
    Args:
        query: Запрос пользователя
        max_chars: Максимальная длина контекста в символах
    
    Returns:
        Релевантные фрагменты базы знаний
    """
    # Используем TF-IDF поиск
    relevant_chunks = search_relevant_chunks(query, top_k=8)
    
    if not relevant_chunks:
        return "База знаний не загружена или не найдено релевантной информации."
    
    # Объединяем чанки до достижения лимита
    context = ""
    for chunk in relevant_chunks:
        if len(context) + len(chunk) > max_chars:
            # Если не влезает полностью, берем начало чанка
            remaining = max_chars - len(context)
            if remaining > 500:  # Минимум 500 символов на чанк
                context += chunk[:remaining] + "\n\n[...]\n\n"
            break
        context += chunk + "\n\n---\n\n"
    
    api_logger.info(f"KNOWLEDGE RAG | Возвращаю контекст длиной {len(context)} символов")
    
    return context.strip()

def get_knowledge_context(query: str, max_chars: int = 10000) -> str:
    """
    Получает релевантный контекст из базы знаний для запроса (синхронная версия для обратной совместимости).
    
    Args:
        query: Запрос пользователя
        max_chars: Максимальная длина контекста в символах
    
    Returns:
        Релевантные фрагменты базы знаний
    """
    # Используем TF-IDF для синхронной версии
    relevant_chunks = search_relevant_chunks(query, top_k=8)
    
    if not relevant_chunks:
        return "База знаний не загружена или не найдено релевантной информации."
    
    # Объединяем чанки до достижения лимита
    context = ""
    for chunk in relevant_chunks:
        if len(context) + len(chunk) > max_chars:
            # Если не влезает полностью, берем начало чанка
            remaining = max_chars - len(context)
            if remaining > 500:  # Минимум 500 символов на чанк
                context += chunk[:remaining] + "\n\n[...]\n\n"
            break
        context += chunk + "\n\n---\n\n"
    
    api_logger.info(f"KNOWLEDGE RAG | Возвращаю контекст длиной {len(context)} символов")
    
    return context.strip()
