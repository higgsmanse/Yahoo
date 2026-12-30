from datetime import datetime
import json
import os
from pathlib import Path
import time
from zoneinfo import ZoneInfo
from docx import Document
from docx.shared import Pt
from google import genai
from google.genai.errors import APIError

MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")
VOCAB_FONT_SIZE = Pt(8)
MIN_VOCAB_COUNT = 40
MAX_VOCAB_COUNT = 50

ARTICLE_PROMPT = """아래 일본어 뉴스 기사를 JSON 형식으로만 응답하세요. 코드블록(` ``` `)이나 다른 설명은 절대 넣지 마세요.

출력 JSON 키:
- "vocab": 아래 조건을 지키는 중·고급 어휘 최소 {min_vocab}개, 최대 {max_vocab}개({min_vocab}~{max_vocab}개) 배열. 각 원소는 ["일본어 표기", "읽기(히라가나)", "한국어 뜻 / 뉴스 쓰임"] 3개 문자열 배열입니다.
  - 선정 최우선 순위: 1순위 관용어(관용구), 2순위 JLPT 1급 이상(N1 초과 고급 시사·전문·문어 어휘), 3순위 JLPT 1급(N1), 4순위 JLPT 2급(N2) 순서대로 우선 채워 {min_vocab}~{max_vocab}개를 구성합니다.
  - JLPT 3급(N3)부터 N4·N5 수준의 매우 쉬운 기초·일상 어휘(大統領, 攻撃, 発表, 記者会見, 食べる, 寒い, 行く, 見る, 話す, 思う, 多い, 高い, 時間, 問題, 理由, 準備, 確認, 予定, 影響, 注意 등)는 절대 넣지 마세요.
  - 같은 기사 안은 물론 다른 기사와도 표기나 의미가 겹치는 중복 어휘가 절대 없게 하세요.
  - 동사·형용사는 사전형(기본형)으로 표기합니다.
{excluded_block}- "translation": 기사 제목과 본문 전체를 문단 구분(`\n\n`)을 유지해 자연스럽게 옮긴 한국어 번역 문자열.

카테고리: {category}
제목: {title}
본문:
{body}
"""


def set_cell_text(cell, text: str, font_size: Pt) -> None:
  cell.text = ""
  paragraph = cell.paragraphs[0]
  run = paragraph.add_run(text)
  run.font.size = font_size


def parse_json_response(raw: str) -> dict:
  text = raw.strip()
  if text.startswith("```"):
    lines = text.splitlines()
    if lines and lines[0].startswith("```"):
      lines = lines[1:]
    if lines and lines[-1].strip() == "```":
      lines = lines[:-1]
    text = "\n".join(lines).strip()
  start = text.find("{")
  end = text.rfind("}")
  if start != -1 and end != -1:
    text = text[start : end + 1]
  return json.loads(text)


def deduplicate_vocab(rows: list, seen_terms: set[str]) -> list:
  unique_rows = []
  for row in rows:
    if not isinstance(row, (list, tuple)) or not row:
      continue
    term = str(row[0]).strip()
    if not term or term in seen_terms:
      continue
    seen_terms.add(term)
    unique_rows.append(row)
  return unique_rows


def generate_article_data(
    client: genai.Client,
    article: dict[str, str],
    seen_terms: set[str],
) -> tuple[list, str]:
  collected_vocab: list = []
  translation = ""
  local_seen = set(seen_terms)

  for round_idx in range(3):
    excluded_block = ""
    if local_seen:
      excluded_list = ", ".join(sorted(local_seen))
      excluded_block = (
          f"  - 이미 선정된 다음 어휘는 중복이므로 제외하세요: {excluded_list}\n"
      )
    prompt = ARTICLE_PROMPT.format(
        min_vocab=MIN_VOCAB_COUNT,
        max_vocab=MAX_VOCAB_COUNT,
        excluded_block=excluded_block,
        category=article["category"],
        title=article["title"],
        body=article["body"],
    )
    last_error: Exception | None = None
    data: dict | None = None
    for model_name in MODELS:
      for attempt in range(3):
        try:
          response = client.models.generate_content(
              model=model_name,
              contents=prompt,
          )
          data = parse_json_response(response.text or "")
          break
        except (APIError, json.JSONDecodeError) as err:
          last_error = err
          if isinstance(err, APIError) and err.code == 404:
            break
          time.sleep(3 * (attempt + 1))
      if data is not None:
        break
    if data is None:
      raise RuntimeError(f"Gemini API 처리 실패: {last_error}")

    if not translation:
      translation = str(data.get("translation", "")).strip()

    new_rows = deduplicate_vocab(data.get("vocab", []), local_seen)
    collected_vocab.extend(new_rows)
    if len(collected_vocab) >= MIN_VOCAB_COUNT:
      break

  final_vocab = collected_vocab[:MAX_VOCAB_COUNT]
  for row in final_vocab:
    seen_terms.add(str(row[0]).strip())
  return final_vocab, translation


def main() -> None:
  date_label = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%y년%m월%d일")
  articles = json.loads(Path("articles.json").read_text(encoding="utf-8"))
  mp3_meta = json.loads(Path("mp3_meta.json").read_text(encoding="utf-8"))
  time_map = {m["category"]: m["start_time"] for m in mp3_meta}

  client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
  doc = Document()
  doc.add_paragraph(date_label)

  md_parts: list[str] = [date_label]
  seen_terms: set[str] = set()

  for idx, art in enumerate(articles):
    if idx > 0:
      doc.add_page_break()
      md_parts.append("\n---\n")

    start_time = time_map.get(art["category"], "00:00")
    header_line = f"{art['category']} {start_time} {art['title']}"
    vocab_rows, translation = generate_article_data(client, art, seen_terms)

    doc.add_paragraph(header_line)
    for para in art["body"].split("\n\n"):
      if para.strip():
        doc.add_paragraph(para.strip())

    vocab_heading = doc.add_heading("주요 시사 어휘", level=3)
    for run in vocab_heading.runs:
      run.font.size = VOCAB_FONT_SIZE

    table = doc.add_table(rows=1 + len(vocab_rows), cols=3)
    table.style = "Table Grid"
    headers = ("일본어 표기", "읽기(히라가나)", "한국어 뜻 / 뉴스 쓰임")
    for c_idx, h in enumerate(headers):
      set_cell_text(table.cell(0, c_idx), h, VOCAB_FONT_SIZE)
    for r_idx, row in enumerate(vocab_rows, start=1):
      for c_idx in range(3):
        cell_val = str(row[c_idx]).strip() if c_idx < len(row) else ""
        set_cell_text(table.cell(r_idx, c_idx), cell_val, VOCAB_FONT_SIZE)

    doc.add_page_break()
    for t_para in translation.split("\n\n"):
      if t_para.strip():
        doc.add_paragraph(t_para.strip())

    md_parts.append(f"{header_line}\n\n{art['body']}")
    md_table = [
        "### 주요 시사 어휘",
        "일본어 표기 | 읽기(히라가나) | 한국어 뜻 / 뉴스 쓰임",
        "---|---|---",
    ]
    for row in vocab_rows:
      cols = [str(row[c]).strip() if c < len(row) else "" for c in range(3)]
      md_table.append(" | ".join(cols))
    md_parts.append("\n".join(md_table))
    md_parts.append(f"\n<!-- pagebreak -->\n\n{translation}")

  Path("study_note.md").write_text("\n\n".join(md_parts) + "\n", encoding="utf-8")
  doc.save(Path("study_note.docx"))


if __name__ == "__main__":
  main()
