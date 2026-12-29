import json
from pathlib import Path
import re
from urllib.parse import urljoin
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from playwright.sync_api import sync_playwright
import trafilatura

RSS_BASE = "https://" + "news.yahoo.co.jp" + "/rss/topics/"
FEEDS = [
    ("国内", RSS_BASE + "domestic.xml"),
    ("国際", RSS_BASE + "world.xml"),
    ("地域", RSS_BASE + "local.xml"),
]
MIN_BODY_LENGTH = 300
HEADERS = {"User-Agent": "Mozilla/5.0"}

NOISE_BRACKET_KEYWORDS = (
    "動画",
    "写真",
    "図",
    "イラスト",
    "ひと目でわかる",
    "グラフ",
    "表",
    "マップ",
    "画像",
    "映像",
    "解説",
)
CREDIT_SUFFIXES = ("新聞社", "通信社", "放送", "テレビ")
SENTENCE_ENDINGS = ("。", "」", "』", "”", '"')
QUOTE_PAIRS = (("「", "」"), ("『", "』"), ("“", "”"), ('"', '"'))


def strip_leading_byline(line: str) -> str:
  return re.sub(r"^【[^】]{1,25}[＝=][^】]{1,25}】\s*", "", line)


def strip_trailing_reporter(line: str) -> str:
  return re.sub(r"[（(][^（）()]{2,20}[）)]$", "", line).strip()


def is_quoted_subhead(line: str) -> bool:
  if len(line) > 50:
    return False
  return any(
      line.startswith(open_q) and line.endswith(close_q)
      for open_q, close_q in QUOTE_PAIRS
  )


def is_noise_line(line: str) -> bool:
  bracket_match = re.match(r"^【([^】]+)】", line)
  if bracket_match:
    tag = bracket_match.group(1)
    if any(k in tag for k in NOISE_BRACKET_KEYWORDS):
      return True
  if "Copyright" in line or "無断転載" in line:
    return True
  if re.fullmatch(r"[^\s。、！？]{2,12}", line) and line.endswith(
      CREDIT_SUFFIXES
  ):
    return True
  if is_quoted_subhead(line):
    return True
  if len(line) <= 40 and not line.endswith(SENTENCE_ENDINGS):
    return True
  return False


def fetch_yahoo_body(page, topic_url: str) -> str | None:
  try:
    page.goto(topic_url, wait_until="domcontentloaded", timeout=25000)
    page.wait_for_timeout(800)

    full_link = page.locator("a", has_text="記事全文を読む").first
    if full_link.count() > 0:
      href = full_link.get_attribute("href")
      if href:
        article_url = urljoin(page.url, href)
        page.goto(article_url, wait_until="domcontentloaded", timeout=25000)
        page.wait_for_timeout(1000)

    html = page.content()
    extracted = trafilatura.extract(
        html,
        include_comments=False,
        include_tables=False,
        include_links=False,
        favor_precision=True,
    )
    if not extracted:
      return None

    lines: list[str] = []
    for raw in extracted.splitlines():
      line = raw.strip()
      if not line or is_noise_line(line):
        continue
      line = strip_leading_byline(line)
      line = strip_trailing_reporter(line)
      if line and not is_noise_line(line):
        lines.append(line)

    body = "\n\n".join(lines).strip()
    pure_len = len(body.replace("\n", ""))
    if pure_len >= MIN_BODY_LENGTH and not body.endswith(("…", "...")):
      return body
  except Exception:
    pass
  return None


def main() -> None:
  seen_titles: set[str] = set()
  seen_links: set[str] = set()
  articles: list[dict[str, str]] = []

  with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(locale="ja-JP")

    for label, rss_url in FEEDS:
      req = Request(rss_url, headers=HEADERS)
      with urlopen(req, timeout=15) as resp:
        xml_data = resp.read()

      root = ET.fromstring(xml_data)
      for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        if not title or not link or title in seen_titles or link in seen_links:
          continue

        body = fetch_yahoo_body(page, link)
        if body:
          seen_titles.add(title)
          seen_links.add(link)
          articles.append({
              "category": f"【{label}】",
              "title": title,
              "body": body,
          })
          break

    browser.close()

  if not articles:
    raise RuntimeError(
        "300자 이상의 Yahoo! 뉴스 본문 기사를 가져오지 못했습니다."
    )

  Path("articles.json").write_text(
      json.dumps(articles, ensure_ascii=False, indent=2) + "\n",
      encoding="utf-8",
  )
  blocks = [f"{a['category']}{a['title']}\n\n{a['body']}" for a in articles]
  Path("text.txt").write_text("\n\n".join(blocks) + "\n", encoding="utf-8")


if __name__ == "__main__":
  main()
