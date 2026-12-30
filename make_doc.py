from datetime import datetime
import json
import os
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo
from docx import Document
from docx.shared import Pt
from google import genai
from google.genai.errors import APIError

MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")
VOCAB_FONT_SIZE = Pt(8)
EXCLUDE_UNDERLINE_TAGS = ("JLPT 2급", "JLPT2급", "N2")

ARTICLE_PROMPT = """아래 일본어 뉴스 기사를 JSON 형식으로만 응답하세요. 코드블록(` ``` `)이나 다른 설명은 절대 넣지 마세요.

출력 JSON 키:
- "vocab": 아래 우선순위와 제외 조건을 실제로 충족하는 어휘만 모두 담은 배열. 개수 제한(최소·최대)은 없으며, 조건에 맞는 어휘가 적으면 적은 대로, 많으면 많은 대로 추출합니다. 개수를 채우려고 쉬운 어휘나 본문에 없는 어휘를 절대 억지로 넣지 마세요. 각 원소는 ["일본어 표기", "읽기(히라가나)", "[약자태그] 한국어 뜻 / 예문: 일본어 예문"] 3개 문자열 배열입니다.
  - 선정 최우선 순위: 1순위 관용어(관용구), 2순위 JLPT 1급 이상(사자성어·N1 초과 고급 시사·전문 어휘), 3순위 JLPT 1급(N1), 4순위 JLPT 2급(N2), 5순위 문어 표현, 6순위 고유명사(지명·기관명·제호·사건명 등 읽기나 배경지식이 필요한 고유 표현), 7순위 의태어·의성어(부사적 용법 포함), 8순위 연어·구 표현(동사·명사가 굳어져 쓰이는 기사 표현), 9순위 부사(JLPT 2급 이상 순수 부사 및 `〜に`·`〜と`가 붙어 부사로 쓰이는 표현 모두 포함) 순서대로 정렬해 담습니다.
  - 세 번째 문자열의 맨 앞에는 반드시 아래 약자 태그 중 하나만 대괄호로 붙이고, 한국어 뜻과 실제 뉴스 문맥에 맞는 일본어 예문(`예문: ...`)을 빠짐없이 적으세요. 파이프(`|`) 문자는 쓰지 마세요.
    - 관용어: [관용], JLPT 1급 이상: [N1+], 사자성어: [사자], JLPT 1급: [N1], JLPT 2급: [N2], 문어 표현: [문어], 고유명사: [고유], 의태어·의성어: [의태], 연어·구 표현: [연어], 부사: [부사]
  - 기사 제목·본문에 실제로 등장하는 표현만 고릅니다(활용된 동사·형용사는 사전형/기본형으로 표기 가능).
  - JLPT 3급(N3)부터 N4·N5 수준의 매우 쉬운 기초·일상 어휘(大統領, 攻撃, 発表, 記者会見, 食べる, 寒い, 行く, 見る, 話す, 思う, 多い, 高い, 時間, 問題, 理由, 準備, 確認, 予定, 影響, 注意, 弱い, 止む, 調べる, 変わる, その後 등)는 절대 넣지 마세요.
  - 같은 기사 안은 물론 다른 기사와도 표기나 읽기·의미가 겹치는 중복 어휘가 절대 없게 하세요.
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


def appears_in_source(term: str, source_text: str) -> bool:
  cleaned = term.lstrip("〜~").strip()
  if not cleaned:
    return False
  if cleaned in source_text:
    return True
  if cleaned.endswith("する") and len(cleaned) >= 4:
    return cleaned[:-2] in source_text
  # 활용 어미(히라가나)만 떼어 어간을 비교해 명사 오매칭(예: 気象庁 -> 気象) 방지
  hiragana_end = len(cleaned)
  while hiragana_end > 0 and "\u3040" <= cleaned[hiragana_end - 1] <= "\u309f":
    hiragana_end -= 1
  if 0 < hiragana_end < len(cleaned):
    stem = cleaned[:hiragana_end]
    if len(stem) >= 2 or (len(stem) == 1 and hiragana_end >= 1):
      return stem in source_text
  return False


def should_underline(detail: str) -> bool:
  tag_match = re.match(r"^\s*\[([^\]]+)\]", detail)
  if tag_match:
    tag = tag_match.group(1)
    if any(excluded in tag for excluded in EXCLUDE_UNDERLINE_TAGS):
      return False
  return True


def get_underline_targets(vocab_rows: list) -> list[str]:
  targets: list[str] = []
  for row in vocab_rows:
    term, _, detail = row
    if not should_underline(detail):
      continue
    cleaned = term.lstrip("〜~").strip()
    if not cleaned:
      continue
    targets.append(cleaned)
    if cleaned.endswith("する") and len(cleaned) >= 4:
      targets.append(cleaned[:-2])
    else:
      hiragana_end = len(cleaned)
      while (
          hiragana_end > 0
          and "\u3040" <= cleaned[hiragana_end - 1] <= "\u309f"
      ):
        hiragana_end -= 1
      if 0 < hiragana_end < len(cleaned):
        stem = cleaned[:hiragana_end]
        if len(stem) >= 2 or (len(stem) == 1 and hiragana_end >= 1):
          targets.append(stem)
  # 긴 표현부터 먼저 매칭해 짧은 어간이 앞부분만 자르지 않도록 정렬
  return sorted(set(targets), key=len, reverse=True)


def build_underline_pattern(targets: list[str]) -> re.Pattern[str] | None:
  if not targets:
    return None
  escaped = [re.escape(t) for t in targets]
  return re.compile("|".join(escaped))


def add_paragraph_with_underline(
    doc: Document,
    text: str,
    pattern: re.Pattern[str] | None,
) -> None:
  para = doc.add_paragraph()
  if pattern is None:
    para.add_run(text)
    return
  pos = 0
  for match in pattern.finditer(text):
    start, end = match.span()
    if start > pos:
      para.add_run(text[pos:start])
    run = para.add_run(text[start:end])
    run.underline = True
    pos = end
  if pos < len(text):
    para.add_run(text[pos:])


def apply_md_underline(
    text: str,
    pattern: re.Pattern[str] | None,
) -> str:
  if pattern is None:
    return text
  return pattern.sub(lambda m: f"<u>{m.group(0)}</u>", text)


def escape_md_cell(text: str) -> str:
  return " ".join(text.splitlines()).replace("|", r"\|").strip()


def filter_vocab(
    rows: list,
    seen_terms: set[str],
    seen_readings: set[str],
    source_text: str,
) -> list:
  unique_rows = []
  for row in rows:
    if not isinstance(row, (list, tuple)) or len(row) < 3:
      continue
    term = str(row[0]).strip()
    reading = str(row[1]).strip()
    detail = str(row[2]).strip()
    if not term or not reading or not detail:
      continue
    if "예문:" not in detail:
      continue
    if term in seen_terms or reading in seen_readings:
      continue
    if not appears_in_source(term, source_text):
      continue
    seen_terms.add(term)
    seen_readings.add(reading)
    unique_rows.append([term, reading, detail])
  return unique_rows


def generate_article_data(
    client: genai.Client,
    article: dict[str, str],
    seen_terms: set[str],
    seen_readings: set[str],
) -> tuple[list, str]:
  excluded_block = ""
  if seen_terms:
    excluded_list = ", ".join(sorted(seen_terms))
    excluded_block = (
        f"  - 이미 선정된 다음 어휘는 중복이므로 제외하세요: {excluded_list}\n"
    )
  prompt = ARTICLE_PROMPT.format(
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

  translation = str(data.get("translation", "")).strip()
  source_text = f"{article['title']}\n{article['body']}"
  final_vocab = filter_vocab(
      data.get("vocab", []),
      seen_terms,
      seen_readings,
      source_text,
  )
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
  seen_readings: set[str] = set()

  for idx, art in enumerate(articles):
    if idx > 0:
      doc.add_page_break()
      md_parts.append("\n---\n")

    start_time = time_map.get(art["category"], "00:00")
    header_line = f"{art['category']} {start_time} {art['title']}"
    vocab_rows, translation = generate_article_data(
        client, art, seen_terms, seen_readings
    )
    underline_pattern = build_underline_pattern(
        get_underline_targets(vocab_rows)
    )

    doc.add_paragraph(header_line)
    for para in art["body"].split("\n\n"):
      if para.strip():
        add_paragraph_with_underline(doc, para.strip(), underline_pattern)

    vocab_heading = doc.add_heading("주요 시사 어휘", level=3)
    for run in vocab_heading.runs:
      run.font.size = VOCAB_FONT_SIZE

    table = doc.add_table(rows=1 + len(vocab_rows), cols=3)
    table.style = "Table Grid"
    headers = ("일본어 표기", "읽기(히라가나)", "한국어 뜻 / 뉴스 쓰임 / 예문")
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

    underlined_body = apply_md_underline(art["body"], underline_pattern)
    md_parts.append(f"{header_line}\n\n{underlined_body}")
    md_table = [
        "### 주요 시사 어휘",
        "일본어 표기 | 읽기(히라가나) | 한국어 뜻 / 뉴스 쓰임 / 예문",
        "---|---|---",
    ]
    for row in vocab_rows:
      cols = [
          escape_md_cell(str(row[c])) if c < len(row) else ""
          for c in range(3)
      ]
      md_table.append(" | ".join(cols))
    md_parts.append("\n".join(md_table))
    md_parts.append(f"\n<!-- pagebreak -->\n\n{translation}")

  Path("study_note.md").write_text("\n\n".join(md_parts) + "\n", encoding="utf-8")
  doc.save(Path("study_note.docx"))


if __name__ == "__main__":
  main()
