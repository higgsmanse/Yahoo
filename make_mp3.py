import asyncio
from pathlib import Path
import edge_tts

VOICE = "ja-JP-KeitaNeural"  # 여성 톤: "ja-JP-NanamiNeural"
RATE = "+0%"                 # 느리게 듣기: "-15%"

async def main():
    text = Path("text.txt").read_text(encoding="utf-8").strip()
    communicate = edge_tts.Communicate(text, voice=VOICE, rate=RATE)
    await communicate.save("news_ja.mp3")

asyncio.run(main())
