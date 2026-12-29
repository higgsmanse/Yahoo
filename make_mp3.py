import asyncio
import json
from pathlib import Path
import edge_tts

VOICE = "ja-JP-NanamiNeural"


def format_mmss(seconds: float) -> str:
  total = max(0, int(round(seconds)))
  hours, rem = divmod(total, 3600)
  mins, secs = divmod(rem, 60)
  if hours > 0:
    return f"{hours:02d}:{mins:02d}:{secs:02d}"
  return f"{mins:02d}:{secs:02d}"


async def synth_segment(text: str) -> tuple[bytes, float]:
  communicate = edge_tts.Communicate(text, VOICE)
  audio_chunks: list[bytes] = []
  last_end_100ns = 0

  async for chunk in communicate.stream():
    ctype = chunk.get("type")
    if ctype == "audio":
      audio_chunks.append(chunk["data"])
    elif ctype in ("WordBoundary", "SentenceBoundary"):
      end = int(chunk.get("offset", 0)) + int(chunk.get("duration", 0))
      if end > last_end_100ns:
        last_end_100ns = end

  audio_bytes = b"".join(audio_chunks)
  duration_sec = (
      last_end_100ns / 10_000_000
      if last_end_100ns > 0
      else len(audio_bytes) / 6000.0
  )
  return audio_bytes, duration_sec


async def main() -> None:
  articles = json.loads(Path("articles.json").read_text(encoding="utf-8"))
  merged = bytearray()
  meta: list[dict[str, str]] = []
  cursor_sec = 0.0

  for art in articles:
    spoken = f"{art['category']}{art['title']}\n\n{art['body']}"
    start_str = format_mmss(cursor_sec)
    seg_bytes, seg_sec = await synth_segment(spoken)
    merged.extend(seg_bytes)
    meta.append({
        "category": art["category"],
        "start_time": start_str,
    })
    cursor_sec += seg_sec

  Path("news_ja.mp3").write_bytes(bytes(merged))
  Path("mp3_meta.json").write_text(
      json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
      encoding="utf-8",
  )


if __name__ == "__main__":
  asyncio.run(main())
