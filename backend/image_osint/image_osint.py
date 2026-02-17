from pathlib import Path
from typing import Dict, Optional, List
from utils.logger import api_logger
import httpx
import base64
import io

_OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"

try:
    from PIL import Image
    from PIL.ExifTags import TAGS, GPSTAGS
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False
    api_logger.warning("IMAGE OSINT | Pillow не установлен, EXIF-анализ недоступен")


def extract_exif_data(image_path: str) -> Dict:
    """Извлекает EXIF данные из изображения."""
    api_logger.info(f"IMAGE OSINT | Извлечение EXIF из: {image_path}")
    
    result = {
        "coordinates": None,
        "camera_model": None,
        "date_taken": None,
        "software": None,
        "all_metadata": {}
    }
    
    if not PIL_AVAILABLE:
        api_logger.warning("IMAGE OSINT | Pillow не установлен, EXIF недоступен")
        return result
    
    try:
        image = Image.open(image_path)
        exif_data = image._getexif()
        
        if not exif_data:
            api_logger.info("IMAGE OSINT | EXIF данные не найдены")
            return result
        
        # Извлекаем метаданные
        for tag_id, value in exif_data.items():
            tag = TAGS.get(tag_id, tag_id)
            result["all_metadata"][tag] = str(value)
            
            if tag == "Model":
                result["camera_model"] = value
            elif tag == "DateTime":
                result["date_taken"] = value
            elif tag == "Software":
                result["software"] = value
            elif tag == "GPSInfo":
                # Извлекаем GPS координаты
                gps_data = {}
                for gps_tag_id, gps_value in value.items():
                    gps_tag = GPSTAGS.get(gps_tag_id, gps_tag_id)
                    gps_data[gps_tag] = gps_value
                
                if "GPSLatitude" in gps_data and "GPSLongitude" in gps_data:
                    lat = gps_data["GPSLatitude"]
                    lon = gps_data["GPSLongitude"]
                    lat_ref = gps_data.get("GPSLatitudeRef", "N")
                    lon_ref = gps_data.get("GPSLongitudeRef", "E")
                    
                    # Конвертируем в десятичный формат
                    lat_decimal = float(lat[0]) + float(lat[1])/60 + float(lat[2])/3600
                    lon_decimal = float(lon[0]) + float(lon[1])/60 + float(lon[2])/3600
                    
                    if lat_ref == "S":
                        lat_decimal = -lat_decimal
                    if lon_ref == "W":
                        lon_decimal = -lon_decimal
                    
                    result["coordinates"] = {
                        "latitude": lat_decimal,
                        "longitude": lon_decimal,
                        "formatted": f"{lat_decimal:.6f}, {lon_decimal:.6f}"
                    }
        
        api_logger.info(f"IMAGE OSINT | ✓ EXIF извлечен: камера={result['camera_model']}, координаты={result['coordinates'] is not None}")
        return result
        
    except Exception as e:
        api_logger.error(f"IMAGE OSINT | Ошибка извлечения EXIF: {str(e)}")
        return result

async def analyze_image_from_url(image_url: str) -> Dict:
    """Анализирует изображение по URL."""
    api_logger.info(f"IMAGE OSINT | Анализ изображения: {image_url}")
    
    result = {
        "url": image_url,
        "exif": None,
        "metadata": {},
        "error": None
    }
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(image_url)
            response.raise_for_status()
            
            # Сохраняем во временный файл
            temp_path = _OUTPUT_DIR / f"temp_image_{hash(image_url)}.jpg"
            temp_path.parent.mkdir(parents=True, exist_ok=True)
            with open(temp_path, "wb") as f:
                f.write(response.content)
            exif_data = extract_exif_data(str(temp_path))
            result["exif"] = exif_data
            try:
                temp_path.unlink()
            except OSError:
                pass
            
            api_logger.info(f"IMAGE OSINT | ✓ Анализ завершен")
            return result
            
    except Exception as e:
        api_logger.error(f"IMAGE OSINT | Ошибка анализа изображения: {str(e)}")
        result["error"] = str(e)
        return result

async def analyze_image_from_base64(image_base64: str) -> Dict:
    """Анализирует изображение из base64 строки."""
    api_logger.info(f"IMAGE OSINT | Анализ изображения из base64")
    
    result = {
        "exif": None,
        "metadata": {},
        "error": None
    }
    
    try:
        # Декодируем base64
        image_data = base64.b64decode(image_base64)
        image = Image.open(io.BytesIO(image_data))
        
        temp_path = _OUTPUT_DIR / "temp_image_base64.jpg"
        temp_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(temp_path)
        exif_data = extract_exif_data(str(temp_path))
        result["exif"] = exif_data
        try:
            temp_path.unlink()
        except OSError:
            pass
        
        api_logger.info(f"IMAGE OSINT | ✓ Анализ завершен")
        return result
        
    except Exception as e:
        api_logger.error(f"IMAGE OSINT | Ошибка анализа изображения: {str(e)}")
        result["error"] = str(e)
        return result

async def reverse_image_search(image_url: str, method: str = "tineye") -> Dict:
    """
    Обратный поиск изображения (reverse image search).
    Методы: tineye, google (если доступны API).
    """
    api_logger.info(f"IMAGE OSINT | Reverse image search: {image_url} (метод: {method})")
    
    result = {
        "url": image_url,
        "method": method,
        "results": [],
        "error": None
    }
    
    # Базовая реализация - можно расширить с API ключами
    api_logger.warning(f"IMAGE OSINT | Reverse image search через API не реализован (требуются API ключи)")
    result["error"] = "Reverse image search требует API ключи (Tineye, Google Vision и т.д.)"
    
    return result

