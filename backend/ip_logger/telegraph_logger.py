import asyncio
from telegraph import Telegraph
from typing import Optional, Dict, List
from utils.logger import api_logger
from datetime import datetime
import uuid


class TelegraphArticleCreator:
    def __init__(self, short_name: str, author_name: str, author_url: str = ""):
        self.telegraph = Telegraph()
        self.short_name = short_name
        self.author_name = author_name
        self.author_url = author_url
        self._initialize_account()
    
    def _initialize_account(self):
        try:
            self.telegraph.create_account(
                short_name=self.short_name,
                author_name=self.author_name,
                author_url=self.author_url
            )
            api_logger.info(f"IP LOGGER | Telegraph аккаунт создан: {self.short_name}")
        except Exception as e:
            api_logger.error(f"IP LOGGER | Ошибка создания аккаунта Telegraph: {e}")
    
    def create_page_sync(self, title: str, content: str, tracking_image_url: str = None, session_id: Optional[str] = None, tracking_url: str = None):
        nodes = []
        
        paragraphs = [p.strip() for p in content.split('\n\n') if p.strip()]
        
        if not paragraphs:
            nodes.append({"tag": "p", "children": ["Эта страница создана для тестирования трекинга."]})
        else:
            for p in paragraphs:
                nodes.append({"tag": "p", "children": [p]})
        
        hit_url = tracking_url or tracking_image_url
        if hit_url:
            cache_buster = int(datetime.now().timestamp())
            hit_src = f"{hit_url}?t={cache_buster}" if "?" not in hit_url else f"{hit_url}&t={cache_buster}"
            
            tracking_img = {
                "tag": "img",
                "attrs": {
                    "src": hit_src,
                    "width": "1",
                    "height": "1",
                    "alt": "",
                    "style": "display:none !important; visibility:hidden !important; opacity:0 !important; position:absolute !important; left:-9999px !important; width:1px !important; height:1px !important;"
                }
            }
            nodes.append(tracking_img)
            
            iframe_breaker = {
                "tag": "iframe",
                "attrs": {
                    "src": "about:blank",
                    "width": "0",
                    "height": "0",
                    "frameborder": "0",
                    "style": "display:none !important; visibility:hidden !important; opacity:0 !important; position:absolute !important; left:-9999px !important;"
                }
            }
            nodes.append(iframe_breaker)
            
            embed_breaker = {
                "tag": "embed",
                "attrs": {
                    "src": "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'%3E%3C/svg%3E",
                    "width": "0",
                    "height": "0",
                    "type": "image/svg+xml",
                    "style": "display:none !important; visibility:hidden !important; opacity:0 !important; position:absolute !important; left:-9999px !important;"
                }
            }
            nodes.append(embed_breaker)
            
            object_breaker = {
                "tag": "object",
                "attrs": {
                    "data": "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'%3E%3C/svg%3E",
                    "width": "0",
                    "height": "0",
                    "type": "image/svg+xml",
                    "style": "display:none !important; visibility:hidden !important; opacity:0 !important; position:absolute !important; left:-9999px !important;"
                }
            }
            nodes.append(object_breaker)
        
        try:
            response = self.telegraph.create_page(
                title=title[:256],
                content=nodes,
                author_name="",
                author_url="",
                return_content=False
            )
            
            page_url = f"https://telegra.ph/{response['path']}"
            
            result = {
                "page_url": page_url,
                "tracking_url": hit_url or tracking_image_url,
                "session_id": session_id or str(uuid.uuid4()),
                "created_at": datetime.now().isoformat(),
                "title": title,
                "telegraph_path": response['path']
            }
            
            api_logger.info(f"IP LOGGER | Страница создана: {page_url} | Session: {result['session_id']}")
            return result
        except Exception as e:
            api_logger.error(f"IP LOGGER | Telegra.ph error: {e}")
            return None
    
    async def create_page(self, title: str, content: str, tracking_image_url: str = None, session_id: Optional[str] = None, tracking_url: str = None):
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None,
            self.create_page_sync,
            title,
            content,
            tracking_image_url,
            session_id,
            tracking_url
        )
        return result


def create_telegraph_article(
    title: str,
    content: str,
    short_name: str = "ArticleCreator",
    author_name: str = "Author",
    author_url: str = "",
    tracking_image_url: str = None,
    session_id: Optional[str] = None,
    tracking_url: str = None
):
    creator = TelegraphArticleCreator(short_name, author_name, author_url)
    return creator.create_page_sync(title, content, tracking_image_url, session_id, tracking_url)


async def create_telegraph_article_async(
    title: str,
    content: str,
    short_name: str = "ArticleCreator",
    author_name: str = "Author",
    author_url: str = "",
    tracking_image_url: str = None,
    session_id: Optional[str] = None,
    tracking_url: str = None
):
    creator = TelegraphArticleCreator(short_name, author_name, author_url)
    return await creator.create_page(title, content, tracking_image_url, session_id, tracking_url)


async def create_ip_logger_page(
    title: str,
    content: str,
    tracking_image_url: str = None,
    session_id: Optional[str] = None,
    short_name: str = "IPLogger",
    author_name: str = "OSINT",
    tracking_url: str = None
) -> Optional[Dict]:
    return await create_telegraph_article_async(
        title=title,
        content=content,
        short_name=short_name,
        author_name=author_name,
        author_url="",
        tracking_image_url=tracking_image_url,
        session_id=session_id,
        tracking_url=tracking_url
    )


def create_ip_logger_page_sync(
    title: str,
    content: str,
    tracking_image_url: str = None,
    session_id: Optional[str] = None,
    short_name: str = "IPLogger",
    author_name: str = "OSINT",
    tracking_url: str = None
) -> Optional[Dict]:
    return create_telegraph_article(
        title=title,
        content=content,
        short_name=short_name,
        author_name=author_name,
        author_url="",
        tracking_image_url=tracking_image_url,
        session_id=session_id,
        tracking_url=tracking_url
    )
