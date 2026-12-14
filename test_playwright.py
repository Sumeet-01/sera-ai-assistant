import asyncio
from backend.automation.browser import get_browser

async def test_browser():
    b = await get_browser()
    res = await b.navigate("https://example.com")
    print(res)
    text = await b.get_text()
    print("TEXT:", text[:100])
    await b.close()

if __name__ == "__main__":
    asyncio.run(test_browser())
