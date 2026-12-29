import os
import time
from pathlib import Path
from docx import Document
from google import genai
from google.genai.errors import APIError

CATEGORIES = ("【国内】", "【エンタメ】", "【国際】")
MODELS = ("gemini-3.5-flash-lite", "gemini-3.8-flash")

PROMPT_TEMPLATE = """다음 일본어 원문을 아래 형식 그대로 마크다운 문서로 정리해 주세요.
다른 인사말이나 설명 문장은 넣지 마세요.

규칙:
1. 제목은 `### 문단별 원문 및 번역`으로 시작합니다.
2. 빈 줄로 구분된 원문 문단마다 원문을 그대로 적고, 한 줄 띄운 뒤 자연스러운 한국어 번역을 적습니다.
3. 가로 구분선(`---`)은 넣지 마세요.
4. 문서 맨 마지막에 `### 주요 시사 어휘` 제목을 달고, 바로 아래에 `#### 【国内】`, `#### 【エンタメ】`, `#### 【国際】` 순서로 카테고리별 소제목을 나눈 뒤, 각 카테고리마다 해당 기사에서 뽑은 중·고급 어휘 **20개씩(총 60개)**을 `일본어 표기 | 읽기(히라가나) | 한국어 뜻 / 뉴스 쓰임` 3열 마크다운 표로 정리합니다.
   - JLPT N3·N4·N5 수준의 기초·일상 어휘(예: 大統領, 攻撃, 発表, 記者会見, 食べる, 寒い, 行く, 見る, 話す, 思う, 多い, 高い, 時間, 問題, 理由, 準備, 確認, 予定, 影響, 注意)는 20개를 채우기 위한 용도로도 절대 넣지 마세요.
   - 반드시 JLPT N1~N2 수준의 고급 한자어, 사자성어, 분야별 전문 용어(예: 作戦遂行, 航行不能, 国連憲章, 懐柔, 強弁), 관용구(예: 非のうちどころがない, 歯に衣着せぬ), 문어적 부사·접속 표현(예: ひそかに, いずれ, さながら, すべからく), 복합동사(예: 踏み切る, 見合わせる, 引き下げる, 打ち切る)만 뽑습니다.
   - 동사·형용사는 원문에 쓰인 활용형 대신 사전형(기본형)으로 표기합니다.


일본어 원문:
{source_text}
"""

def detect_category(line: str) -> str | None:
    for cat in CATEGORIES:
        if line.startswith(cat):
            return cat
    return None

def save_docx(markdown_text: str, output_path: Path) -> None:
    doc = Document()
    table_rows: list[list[str]] = []
    current_category: str | None = None
    in_vocab_section = False

    def flush_table() -> None:
        if not table_rows:
            return
        cols = max(len(r) for r in table_rows)
        table = doc.add_table(rows=len(table_rows), cols=cols)
        table.style = "Table Grid"
        for r_idx, row in enumerate(table_rows):
            for c_idx in range(cols):
                cell_text = row[c_idx] if c_idx < len(row) else ""
                table.cell(r_idx, c_idx).text = cell_text
        table_rows.clear()

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= {"-", ":"} for c in cells if c):
                continue
            table_rows.append(cells)
            continue

        flush_table()
        if not line or line == "---":
            continue

        if line.startswith("### 주요 시사 어휘"):
            in_vocab_section = True
            doc.add_heading(line[4:].strip(), level=2)
            continue

        if not in_vocab_section:
            matched = detect_category(line)
            if matched is not None:
                if current_category is not None and matched != current_category:
                    doc.add_paragraph("────────────────────────")
                current_category = matched

        if line.startswith("#### "):
            doc.add_heading(line[5:].strip(), level=3)
        elif line.startswith("### "):
            doc.add_heading(line[4:].strip(), level=2)
        else:
            doc.add_paragraph(line)

    flush_table()
    doc.save(output_path)

def generate_with_retry(client: genai.Client, prompt: str) -> str:
    last_error: Exception | None = None
    for model_name in MODELS:
        for attempt in range(3):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                return (response.text or "").strip()
            except APIError as err:
                last_error = err
                if err.code in (429, 500, 502, 503, 504):
                    time.sleep(3 * (attempt + 1))
                    continue
                if err.code == 404:
                    break
                raise
    raise RuntimeError(f"Gemini API 호출 실패: {last_error}")

def main() -> None:
    source_text = Path("text.txt").read_text(encoding="utf-8").strip()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    prompt = PROMPT_TEMPLATE.format(source_text=source_text)
    result = generate_with_retry(client, prompt)

    Path("study_note.md").write_text(result + "\n", encoding="utf-8")
    save_docx(result, Path("study_note.docx"))

if __name__ == "__main__":
    main()
