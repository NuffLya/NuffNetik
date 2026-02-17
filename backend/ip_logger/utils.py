import os
import requests
import logging
from PIL import Image
from io import BytesIO
from typing import Dict

logger = logging.getLogger(__name__)

IPINFO_TOKEN = os.getenv("IPINFO_TOKEN", "")


def get_geolocation(ip: str) -> Dict:
    if ip == '127.0.0.1' or ip.startswith('192.168.') or ip == '::1':
        return {'error': 'Local IP - no geolocation available'}
    try:
        if not IPINFO_TOKEN:
            logger.warning("IPINFO_TOKEN не установлен. Геолокация недоступна.")
            return {'error': 'IPINFO_TOKEN not configured'}
        
        response = requests.get(f"https://ipinfo.io/{ip}/json?token={IPINFO_TOKEN}", timeout=5)
        data = response.json()
        if 'error' not in data:
            loc = data.get('loc', '').split(',') if 'loc' in data else ['Unknown', 'Unknown']
            return {
                'country': data.get('country', 'Unknown'),
                'region': data.get('region', 'Unknown'),
                'city': data.get('city', 'Unknown'),
                'isp': data.get('org', 'Unknown'),
                'latitude': loc[0] if loc else 'Unknown',
                'longitude': loc[1] if loc else 'Unknown'
            }
        return {'error': data.get('error', 'Geolocation failed')}
    except Exception as e:
        logger.error(f"Geolocation error: {e}")
        return {'error': 'Request failed'}


def get_real_ip(headers: Dict, client_address: tuple) -> str:
    headers_to_check = [
        'X-Forwarded-For', 'X-Real-IP', 'X-Cluster-Client-IP',
        'Forwarded-For', 'Forwarded', 'True-Client-IP', 'Client-IP'
    ]
    for header in headers_to_check:
        ip = headers.get(header)
        if ip:
            ip = ip.split(',')[0].strip()
            if ip and not ip.startswith(('127.', '192.168.', '10.', '172.', '::')):
                return ip
    return client_address[0] if client_address else "unknown"


def is_bot_tracker(user_agent: str) -> bool:
    if not user_agent or user_agent == "unknown":
        return False
    user_agent_lower = user_agent.lower()
    bot_signatures = ['telegrambot', 'twitterbot', 'googlebot', 'bingbot', 'yandexbot', 'crawler', 'spider', 'bot/']
    return any(sig in user_agent_lower for sig in bot_signatures)


def create_tracking_image(image_type: str = 'png') -> BytesIO:
    img = Image.new('RGBA', (1, 1), (0, 0, 0, 0))
    bio = BytesIO()
    if image_type == 'gif':
        img.save(bio, format='GIF', save_all=True, append_images=[img], duration=0, loop=0)
    else:
        img.save(bio, format='PNG')
    bio.seek(0)
    return bio
