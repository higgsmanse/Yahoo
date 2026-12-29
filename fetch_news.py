from pathlib import Path
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET
from playwright.sync_api import sync_playwright
import trafilatura

RSS_BASE = "https://" + "news.web.nhk" + "/n-data/conf/na/rss/"
FEEDS = [
    ("社会", RSS_BASE + "cat1.xml"),
    ("文化・エンタメ", RSS_BASE + "cat2.xml"),
    ("国際", RSS_BASE + "cat6.xml"),
]
PER_CATEGORY = 2
MIN_BODY_LENGTH = 200
MAX_CANDIDATES_PER_CATEGORY = 8
HEADERS = {"User-Agent": "Mozilla/5.0"}

def fetch_rendered_body(page, url: str) -> str | None:
    try:
        page.goto(url, wait_until="networkidle", timeout=25000)
        page.wait_for_timeout(1200)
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
            if line.strip() and "Copyright" not in line and "無断転載" not in line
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
                body = fetch_rendered_body(page, link)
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
        raise RuntimeError("완결된 NHK 본문 기사를 가져오지 못했습니다.")

    Path("text.txt").write_text("\n\n".join(blocks) + "\n", encoding="utf-8")

if __name__ == "__main__":
    main()
