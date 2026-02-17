import os
import threading
import time
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from typing import Dict, List, Optional
from datetime import datetime
from collections import defaultdict
from PIL import Image
from io import BytesIO
import uuid

app = FastAPI(title="IP Logger Server")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PUBLIC_URL = os.getenv("PUBLIC_URL", "")

sessions_data: Dict[str, Dict] = {}
sessions_hits: Dict[str, List[Dict]] = defaultdict(list)

def cleanup_old_sessions():
    """Удаляет сессии старше 1 часа"""
    while True:
        try:
            time.sleep(300)
            now = datetime.now()
            expired_sessions = []
            
            for session_id, session_info in sessions_data.items():
                created_at = datetime.fromisoformat(session_info["created_at"])
                age = (now - created_at).total_seconds()
                
                if age > 3600:
                    expired_sessions.append(session_id)
            
            for session_id in expired_sessions:
                del sessions_data[session_id]
                if session_id in sessions_hits:
                    del sessions_hits[session_id]
            
            if expired_sessions:
                print(f"IP Logger Server | Удалено {len(expired_sessions)} устаревших сессий")
        except Exception as e:
            print(f"IP Logger Server | Ошибка очистки сессий: {e}")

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

def get_geolocation(ip: str) -> Dict:
    if ip == '127.0.0.1' or ip.startswith('192.168.') or ip == '::1':
        return {'error': 'Local IP - no geolocation available'}
    try:
        token = os.getenv("IPINFO_TOKEN", "")
        if not token:
            return {'error': 'IPINFO_TOKEN not configured'}
        response = requests.get(f"https://ipinfo.io/{ip}/json?token={token}", timeout=5)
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
    except Exception:
        return {'error': 'Request failed'}

@app.get("/")
async def root():
    return {"status": "ok", "service": "IP Logger Server"}

@app.get("/hit/{session_id}")
async def track_image(session_id: str, request: Request):
    """Принимает запросы от изображения и логирует данные"""
    try:
        client_address = (request.client.host, request.client.port) if request.client else ("unknown", 0)
        client_ip = get_real_ip(dict(request.headers), client_address)
        user_agent = request.headers.get("user-agent", "unknown")
        referer = request.headers.get("referer")
        
        is_bot = is_bot_tracker(user_agent)
        
        if is_bot:
            bio = create_tracking_image('png')
            return Response(content=bio.getvalue(), media_type="image/png")
        
        geo = get_geolocation(client_ip)
        hit = {
            "ip": client_ip,
            "user_agent": user_agent,
            "referer": referer,
            "timestamp": datetime.now().isoformat(),
            "country": geo.get('country', 'Unknown'),
            "region": geo.get('region', 'Unknown'),
            "city": geo.get('city', 'Unknown'),
            "isp": geo.get('isp', 'Unknown'),
            "latitude": geo.get('latitude', 'Unknown'),
            "longitude": geo.get('longitude', 'Unknown'),
            "is_bot": False
        }
        if request.headers:
            hit["accept_language"] = request.headers.get('Accept-Language', 'N/A')
        
        sessions_hits[session_id].append(hit)
        
        bio = create_tracking_image('png')
        return Response(content=bio.getvalue(), media_type="image/png")
    except Exception:
        bio = create_tracking_image('png')
        return Response(content=bio.getvalue(), media_type="image/png")

@app.post("/api/register")
async def register_session(session_id: str, title: str):
    """Регистрирует новую сессию (вызывается с ПК)"""
    sessions_data[session_id] = {
        "session_id": session_id,
        "title": title,
        "created_at": datetime.now().isoformat()
    }
    return {"success": True, "session_id": session_id}

@app.get("/api/session/{session_id}")
async def get_session_data(session_id: str):
    """Возвращает данные о сессии (вызывается с ПК)"""
    if session_id not in sessions_data:
        raise HTTPException(status_code=404, detail="Сессия не найдена")
    
    hits = sessions_hits.get(session_id, [])
    unique_ips = set(hit["ip"] for hit in hits)
    
    return {
        "session_id": session_id,
        "title": sessions_data[session_id]["title"],
        "created_at": sessions_data[session_id]["created_at"],
        "total_hits": len(hits),
        "unique_ips": len(unique_ips),
        "hits": hits
    }

@app.get("/api/sessions")
async def list_sessions():
    """Возвращает список всех сессий"""
    return {
        "sessions": list(sessions_data.values()),
        "total": len(sessions_data)
    }

def ping_server():
    """Пингует сервер, чтобы он не засыпал на хостинге (Render и аналоги)."""
    while True:
        try:
            time.sleep(15)
            if PUBLIC_URL:
                requests.get(f"{PUBLIC_URL}/", timeout=5)
        except Exception:
            pass

if __name__ == "__main__":
    ping_thread = threading.Thread(target=ping_server, daemon=True)
    ping_thread.start()
    
    cleanup_thread = threading.Thread(target=cleanup_old_sessions, daemon=True)
    cleanup_thread.start()
    
    import uvicorn
    port = int(os.getenv("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
