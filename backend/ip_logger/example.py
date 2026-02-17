import asyncio
from telegraph_logger import create_ip_logger_page, create_ip_logger_page_sync


async def example_async():
    result = await create_ip_logger_page(
        title="Важная новость о кибербезопасности",
        content="""
Недавно была обнаружена новая уязвимость в популярном ПО.

Эксперты рекомендуют обновить все системы до последней версии.

Подробности можно узнать на официальном сайте разработчика.
        """.strip(),
        tracking_image_url="https://your-server.com/api/iplogger/track/test-session-123",
        session_id="test-session-123"
    )
    
    if result:
        print(f"✓ Страница создана: {result['page_url']}")
        print(f"✓ Session ID: {result['session_id']}")
        print(f"✓ Трекинг URL: {result['tracking_url']}")
    else:
        print("✗ Ошибка создания страницы")


def example_sync():
    result = create_ip_logger_page_sync(
        title="Тестовая статья",
        content="Это простая тестовая статья для проверки IP-логгера.",
        tracking_image_url="https://your-server.com/api/iplogger/track/test-session-456",
        session_id="test-session-456"
    )
    
    if result:
        print(f"✓ Страница создана: {result['page_url']}")
        print(f"✓ Session ID: {result['session_id']}")
    else:
        print("✗ Ошибка создания страницы")


if __name__ == "__main__":
    print("=== Async пример ===")
    asyncio.run(example_async())
    
    print("\n=== Sync пример ===")
    example_sync()
