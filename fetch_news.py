from pathlib import Path
from urllib.parse import urljoin
from urllib.request import Request, urlopen
import re
import xml.etree.ElementTree as ET
from playwright.sync_api import sync_playwright
import trafilatura

RSS_BASE = "https://" + "news.yahoo.co.jp" + "/rss/topics/"
FEEDS = [
    ("国内", RSS_BASE + "domestic.xml"),
    ("エンタメ", RSS_BASE + "entertainment.xml"),
    ("国際", RSS_BASE + "world.xml"),
]
PER_CATEGORY = 1
MIN_BODY_LENGTH = 200
MAX_CANDIDATES_PER_CATEGORY = 8
HEADERS = {"User-Agent": "Mozilla/5.0"}

NOISE_PREFIXES = (
    "【動画】",
    "【写真】",
    "【図】",
    "【図解】",
    "【イラスト】",
    "【ひと目でわかる】",
    "【グラフ】",
    "【表】",
    "【マップ】",
    "【画像】",
)
CREDIT_SUFFIXES = ("新聞社", "通信社", "放送", "テレビ")

def is_noise_line(line: str) -> bool:
    if line.startswith(NOISE_PREFIXES):
        return True
    if "Copyright" in line or "無断転載" in line:
        return True
    if re.fullmatch(r"[^\s。、！？]{2,12}", line) and line.endswith(CREDIT_SUFFIXES):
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

        lines = [
            line.strip()
            for line in extracted.splitlines()
            if line.strip() and not is_noise_line(line.strip())
        ]
        body = "\n\n".join(lines).strip()
        if len(body) >= MIN_BODY_LENGTH and not body.endswith(("…", "...")):
            return body
    except Exception:
        pass
    return None

def main() -> None:
    seen_titles: set[str] = set()
    seen_links: set[str] = set()
    blocks: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(locale="ja-JP")

        for label, rss_url in FEEDS:
            req = Request(rss_url, headers=HEADERS)
            with urlopen(req, timeout=15) as resp:
                xml_data = resp.read()

            root = ET.fromstring(xml_data)
            picked_count = 0
            tried_count = 0

            for item in root.findall("./channel/item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not title or not link or title in seen_titles or link in seen_links:
                    continue

                tried_count += 1
                body = fetch_yahoo_body(page, link)
                if body:
                    seen_titles.add(title)
                    seen_links.add(link)
                    blocks.append(f"【{label}】{title}\n\n{body}")
                    picked_count += 1
                    if picked_count >= PER_CATEGORY:
                        break

                if tried_count >= MAX_CANDIDATES_PER_CATEGORY:
                    break

        browser.close()

    if not blocks:
        raise RuntimeError("완결된 Yahoo! 뉴스 본문 기사를 가져오지 못했습니다.")

    Path("text.txt").write_text("\n\n".join(blocks) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
