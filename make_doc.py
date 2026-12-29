name: Generate Japanese MP3 and Study Doc

on:
  workflow_dispatch:
  schedule:
    - cron: "15 23 * * *"
  push:
    paths:
      - "text.txt"
      - "fetch_news.py"
      - "make_mp3.py"
      - "make_doc.py"

permissions:
  contents: write

jobs:
  build-all:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install packages
        run: |
          pip install -U edge-tts google-genai python-docx playwright trafilatura
          playwright install chromium

      - name: Fetch Yahoo Japan news
        run: python fetch_news.py

      - name: Generate MP3 then study document
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
        run: |
          python make_mp3.py
          python make_doc.py

      - name: Prepare KST date tag and rename files
        id: date
        run: |
          tag="$(TZ=Asia/Seoul date +%Y-%m-%d)"
          fname="$(TZ=Asia/Seoul date +%y년%m월%d일)(yahoo)"
          mv news_ja.mp3 "${fname}.mp3"
          mv study_note.docx "${fname}.docx"
          mv study_note.md "${fname}.md"
          echo "tag=${tag}" >> "$GITHUB_OUTPUT"
          echo "fname=${fname}" >> "$GITHUB_OUTPUT"

      - name: Publish to GitHub Releases
        uses: softprops/action-gh-release@v3
        with:
          tag_name: ${{ steps.date.outputs.tag }}
          name: Yahoo News ${{ steps.date.outputs.tag }}
          fail_on_unmatched_files: true
          files: |
            ${{ steps.date.outputs.fname }}.mp3
            ${{ steps.date.outputs.fname }}.docx
            ${{ steps.date.outputs.fname }}.md
