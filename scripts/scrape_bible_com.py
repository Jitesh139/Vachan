"""Scrape a bible.com version into one JSON file: python scripts/scrape_bible_com.py [--id 1683 --code HINOVBSI]

Output: data/<code>.json shaped {"GEN": {"1": {"1": "text", ...}, ...}, ...}. Re-runs skip chapters already saved.
For personal/offline use; check bible.com's terms and the Bible Society's copyright before sharing the file.
"""

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent


class ChapterParser(HTMLParser):
    """Collect verse text from spans: verse = data-usfm 'BOOK.C.V', text = '*_content' spans outside notes."""

    def __init__(self):
        super().__init__()
        self.stack = []  # (tag, kind) for span/div only
        self.verses = {}

    def handle_starttag(self, tag, attrs):
        if tag not in ("span", "div"):
            return
        a = dict(attrs)
        cls = (a.get("class") or "").split("_", 1)[-1]
        usfm = a.get("data-usfm", "")
        kind = "verse" if usfm.count(".") == 2 else cls
        self.stack.append((tag, kind, usfm))

    def handle_endtag(self, tag):
        if tag in ("span", "div") and self.stack:
            self.stack.pop()

    def handle_data(self, data):
        kinds = [k for _, k, _ in self.stack]
        if not kinds or kinds[-1] != "content" or any(k in ("note", "x", "f") for k in kinds):
            return
        verse = next((u for _, k, u in reversed(self.stack) if k == "verse"), None)
        if verse:
            n = verse.split(".")[2]
            self.verses[n] = self.verses.get(n, "") + data


def fetch(client, vid, code, book, ch):
    url = f"https://www.bible.com/bible/{vid}/{book}.{ch}.{code}"
    for attempt in range(5):
        try:
            r = client.get(url)
            if r.status_code == 200:
                p = ChapterParser()
                p.feed(r.text)
                return {n: " ".join(t.split()) for n, t in p.verses.items() if t.strip()}
        except httpx.HTTPError:
            pass
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"failed: {url}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", default="1683")
    ap.add_argument("--code", default="HINOVBSI")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    out = ROOT / "data" / f"{args.code.lower()}.json"
    data = json.loads(out.read_text("utf-8")) if out.exists() else {}
    books = json.loads((ROOT / "data" / "books.json").read_text("utf-8"))
    todo = [(b["id"], c) for b in books for c in range(1, b["chapter_count"] + 1)
            if str(c) not in data.get(b["id"], {})]
    print(f"{len(todo)} chapters to fetch")

    with httpx.Client(headers={"User-Agent": "Mozilla/5.0"}, timeout=30, follow_redirects=True) as client, \
            ThreadPoolExecutor(args.workers) as pool:
        futures = [(b, c, pool.submit(fetch, client, args.id, args.code, b, c)) for b, c in todo]
        for i, (b, c, f) in enumerate(futures, 1):
            try:
                data.setdefault(b, {})[str(c)] = f.result()
            except RuntimeError as e:
                print(e, file=sys.stderr)
            if i % 50 == 0:
                out.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
                print(f"{i}/{len(todo)}")
    out.write_text(json.dumps(data, ensure_ascii=False, indent=0), "utf-8")
    n = sum(len(v) for ch in data.values() for v in ch.values())
    print(f"saved {n} verses to {out}")


if __name__ == "__main__":
    main()
