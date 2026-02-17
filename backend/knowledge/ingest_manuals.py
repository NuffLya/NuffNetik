import httpx
from bs4 import BeautifulSoup
import asyncio
from pathlib import Path
import sys
import io

# Fix encoding for Windows console
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# Список мануалов для обучения
MANUALS = [
    "https://telegra.ph/Proverka-kontaktov-metody-OSINT-i-otkrytyh-istochnikov-09-08",
    "https://telegra.ph/OSINT-Osnovy-Razdely-13-09-03",
    "https://telegra.ph/Geolokaciya-Ispolzuem-metody-OSINT-08-31",
    "https://telegra.ph/Google-Dorks-v-OSINT-polevoj-manual-ot-synka-germiony-09-30"
]

_BACKEND_DIR = Path(__file__).resolve().parent.parent
OUTPUT_FILE = _BACKEND_DIR / "data" / "osint_knowledge.md"

async def fetch_manual(client, url):
    try:
        print(f"Скачивание: {url}...")
        resp = await client.get(url)
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, 'html.parser')
            article = soup.find('article')
            if article:
                # Извлекаем текст, сохраняя заголовки
                text = ""
                for tag in article.find_all(['h1', 'h3', 'h4', 'p', 'li']):
                    content = tag.get_text(strip=True)
                    if not content: continue
                    
                    if tag.name == 'h1':
                        text += f"\n# {content}\n"
                    elif tag.name in ['h3', 'h4']:
                        text += f"\n## {content}\n"
                    elif tag.name == 'li':
                        text += f"- {content}\n"
                    else:
                        text += f"{content}\n"
                return text
        return ""
    except Exception as e:
        print(f"Ошибка {url}: {e}")
        return ""

async def ingest():
    OUTPUT_FILE.parent.mkdir(exist_ok=True)
    
    knowledge_base = "# OSINT KNOWLEDGE BASE\n\n"
    
    async with httpx.AsyncClient() as client:
        for url in MANUALS:
            content = await fetch_manual(client, url)
            if content:
                knowledge_base += content + "\n---\n"
    
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write(knowledge_base)
        
    print(f"База знаний создана: {OUTPUT_FILE} ({len(knowledge_base)} символов)")

if __name__ == "__main__":
    asyncio.run(ingest())
