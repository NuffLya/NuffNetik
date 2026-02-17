import asyncio
from pathlib import Path
import sys
import io

# Fix encoding for Windows console
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

_BACKEND_DIR = Path(__file__).resolve().parent.parent
MANUALS_DIR = _BACKEND_DIR.parent / "manuals"
OUTPUT_FILE = _BACKEND_DIR / "data" / "osint_knowledge.md"

async def ingest_local_manuals():
    print(f"Сканирование директории: {MANUALS_DIR.absolute()}")
    
    if not MANUALS_DIR.exists():
        print(f"Директория {MANUALS_DIR} не найдена!")
        return

    knowledge_base = ""
    # Читаем существующую базу, если есть
    if OUTPUT_FILE.exists():
        knowledge_base = OUTPUT_FILE.read_text(encoding="utf-8") + "\n\n"

    txt_files = list(MANUALS_DIR.glob("*.txt"))
    print(f"Найдено {len(txt_files)} TXT файлов.")

    for txt_file in txt_files:
        try:
            print(f"Обработка: {txt_file.name}")
            # Пробуем разные кодировки, т.к. мануалы могут быть в cp1251
            content = ""
            for encoding in ["utf-8", "cp1251", "latin-1"]:
                try:
                    content = txt_file.read_text(encoding=encoding)
                    break
                except UnicodeDecodeError:
                    continue
            
            if content:
                knowledge_base += f"\n# MANUAL: {txt_file.name}\n\n{content}\n---\n"
            else:
                print(f"Не удалось прочитать {txt_file.name}")
                
        except Exception as e:
            print(f"Ошибка при чтении {txt_file.name}: {e}")

    OUTPUT_FILE.parent.mkdir(exist_ok=True)
    OUTPUT_FILE.write_text(knowledge_base, encoding="utf-8")
    print(f"База знаний обновлена: {OUTPUT_FILE} (всего {len(knowledge_base)} символов)")

if __name__ == "__main__":
    asyncio.run(ingest_local_manuals())
