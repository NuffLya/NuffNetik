from typing import Dict, Optional, List
from datetime import datetime
from pathlib import Path
import json
import uuid
import threading
from utils.logger import api_logger
from ip_logger.utils import get_geolocation, get_real_ip, is_bot_tracker

_BACKEND_DIR = Path(__file__).resolve().parent.parent
TRACKER_DATA_FILE = _BACKEND_DIR / "data" / "ip_tracker_sessions.json"


class IPTrackerSession:
    def __init__(self, session_id: str, title: str, tracking_url: str, page_url: str):
        self.session_id = session_id
        self.title = title
        self.tracking_url = tracking_url
        self.page_url = page_url
        self.created_at = datetime.now().isoformat()
        self.hits: List[Dict] = []
        self.short_code: Optional[str] = None
        self.short_url: Optional[str] = None
    
    def add_hit(self, ip: str, user_agent: str, referer: Optional[str] = None, headers: Optional[Dict] = None):
        geo = get_geolocation(ip)
        hit = {
            "ip": ip,
            "user_agent": user_agent,
            "referer": referer,
            "timestamp": datetime.now().isoformat(),
            "country": geo.get('country', 'Unknown'),
            "region": geo.get('region', 'Unknown'),
            "city": geo.get('city', 'Unknown'),
            "isp": geo.get('isp', 'Unknown'),
            "latitude": geo.get('latitude', 'Unknown'),
            "longitude": geo.get('longitude', 'Unknown'),
            "is_bot": is_bot_tracker(user_agent) if user_agent else False
        }
        if headers:
            hit["accept_language"] = headers.get('Accept-Language', 'N/A')
        self.hits.append(hit)
        api_logger.info(f"IP TRACKER | Hit зарегистрирован | Session: {self.session_id} | IP: {ip} | Country: {geo.get('country', 'Unknown')}")
    
    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "tracking_url": self.tracking_url,
            "page_url": self.page_url,
            "created_at": self.created_at,
            "hits": self.hits,
            "total_hits": len(self.hits),
            "short_code": self.short_code,
            "short_url": self.short_url
        }
    
    @classmethod
    def from_dict(cls, data: Dict) -> "IPTrackerSession":
        session = cls(
            session_id=data["session_id"],
            title=data["title"],
            tracking_url=data["tracking_url"],
            page_url=data["page_url"]
        )
        session.created_at = data["created_at"]
        session.hits = data.get("hits", [])
        session.short_code = data.get("short_code")
        session.short_url = data.get("short_url")
        return session


class IPTrackerManager:
    def __init__(self):
        self.sessions: Dict[str, IPTrackerSession] = {}
        self._lock = threading.RLock()
        self.load_sessions()
        self._start_cleanup_thread()
    
    def load_sessions(self):
        if TRACKER_DATA_FILE.exists():
            try:
                data = json.loads(TRACKER_DATA_FILE.read_text(encoding="utf-8"))
                self.sessions.clear()
                for session_data in data:
                    session = IPTrackerSession.from_dict(session_data)
                    self.sessions[session.session_id] = session
            except Exception as e:
                api_logger.error(f"IP TRACKER | Ошибка загрузки сессий: {e}")
    
    def _start_cleanup_thread(self):
        def cleanup_loop():
            import time
            while True:
                try:
                    time.sleep(300)
                    self._cleanup_expired_sessions()
                except Exception as e:
                    api_logger.error(f"IP TRACKER | Ошибка очистки сессий: {e}")
        
        cleanup_thread = threading.Thread(target=cleanup_loop, daemon=True)
        cleanup_thread.start()
        api_logger.info("IP TRACKER | Запущен поток автоочистки сессий")
    
    def _cleanup_expired_sessions(self):
        with self._lock:
            self.load_sessions()
            now = datetime.now()
            expired = []
            
            for session_id, session in self.sessions.items():
                created_at = datetime.fromisoformat(session.created_at)
                age_seconds = (now - created_at).total_seconds()
                
                if age_seconds > 3600:
                    expired.append(session_id)
            
            if expired:
                for session_id in expired:
                    del self.sessions[session_id]
                self.save_sessions()
                api_logger.info(f"IP TRACKER | Удалено {len(expired)} устаревших сессий")
    
    def save_sessions(self):
        with self._lock:
            try:
                TRACKER_DATA_FILE.parent.mkdir(exist_ok=True)
                data = [session.to_dict() for session in self.sessions.values()]
                TRACKER_DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                api_logger.info(f"IP TRACKER | Сохранено {len(self.sessions)} сессий")
            except Exception as e:
                api_logger.error(f"IP TRACKER | Ошибка сохранения сессий: {e}")
    
    def create_session(self, title: str, tracking_url: str, page_url: str) -> IPTrackerSession:
        session_id = str(uuid.uuid4())
        session = IPTrackerSession(session_id, title, tracking_url, page_url)
        self.sessions[session_id] = session
        self.save_sessions()
        api_logger.info(f"IP TRACKER | Создана сессия: {session_id} | {title}")
        return session
    
    def get_session(self, session_id: str) -> Optional[IPTrackerSession]:
        return self.sessions.get(session_id)

    def get_session_by_short_code(self, short_code: str) -> Optional[IPTrackerSession]:
        with self._lock:
            self.load_sessions()
            for session in self.sessions.values():
                if session.short_code and session.short_code == short_code:
                    return session
            return None
    
    def add_hit(self, session_id: str, ip: str, user_agent: str, referer: Optional[str] = None, headers: Optional[Dict] = None):
        with self._lock:
            self.load_sessions()
            session = self.get_session(session_id)
            if session:
                session.add_hit(ip, user_agent, referer, headers)
                self.save_sessions()
                api_logger.info(f"IP TRACKER | Hit добавлен в сессию {session_id} | IP: {ip} | Всего hits: {len(session.hits)}")
            else:
                api_logger.warning(f"IP TRACKER | Сессия не найдена: {session_id} | Доступные сессии: {list(self.sessions.keys())}")
    
    def get_all_sessions(self) -> List[Dict]:
        with self._lock:
            self.load_sessions()
            return [session.to_dict() for session in self.sessions.values()]
    
    def delete_session(self, session_id: str) -> bool:
        with self._lock:
            self.load_sessions()
            if session_id in self.sessions:
                del self.sessions[session_id]
                self.save_sessions()
                api_logger.info(f"IP TRACKER | Сессия удалена: {session_id}")
                return True
            return False
    
    def get_session_stats(self, session_id: str) -> Optional[Dict]:
        with self._lock:
            self.load_sessions()
            session = self.get_session(session_id)
            if not session:
                return None
            
            unique_ips = set(hit["ip"] for hit in session.hits)
            
            return {
                "session_id": session_id,
                "title": session.title,
                "page_url": session.page_url,
                "created_at": session.created_at,
                "total_hits": len(session.hits),
                "unique_ips": len(unique_ips),
                "hits": session.hits,
                "short_code": session.short_code,
                "short_url": session.short_url
            }


_tracker_manager = None

def get_tracker_manager() -> IPTrackerManager:
    global _tracker_manager
    if _tracker_manager is None:
        _tracker_manager = IPTrackerManager()
    return _tracker_manager
