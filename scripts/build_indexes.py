import argparse
import json
import re
import urllib.request
import zipfile
from html.parser import HTMLParser
from pathlib import Path

LIB_BASE = "https://bsb123a.github.io/Mahdawi-library"


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        txt = data.strip()
        if txt:
            self.parts.append(txt)

    def get_text(self):
        return re.sub(r"\s+", " ", " ".join(self.parts)).strip()


def fetch_json(url: str):
    with urllib.request.urlopen(url, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def download_file(url: str, dest: Path):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=60) as resp:
        dest.write_bytes(resp.read())


def extract_epub_text(epub_path: Path) -> list[str]:
    paragraphs = []
    with zipfile.ZipFile(epub_path, "r") as zf:
        html_names = [
            n for n in zf.namelist()
            if n.lower().endswith((".xhtml", ".html", ".htm"))
            and "nav" not in n.lower()
            and "toc" not in n.lower()
        ]
        html_names.sort()
        for name in html_names:
            raw = zf.read(name).decode("utf-8", errors="ignore")
            parser = TextExtractor()
            parser.feed(raw)
            text = parser.get_text()
            if len(text) > 40:
                # تقسيم إلى مقاطع متوسطة لتخفيف حجم JSON
                for i in range(0, len(text), 1200):
                    paragraphs.append(text[i:i + 1200])
    return paragraphs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-lib", default="", help="مسار محلي لمستودع Mahdawi-library (اختياري)")
    parser.add_argument("--limit-books", type=int, default=5, help="عدد الكتب للفهرسة في الجولة الواحدة")
    args = parser.parse_args()

    out_dir = Path("data")
    chunks_dir = out_dir / "chunks"
    cache_dir = Path(".cache_epub")
    chunks_dir.mkdir(parents=True, exist_ok=True)

    seed_path = out_dir / "rijal_seed.json"
    rijal_seed = json.loads(seed_path.read_text(encoding="utf-8")) if seed_path.exists() else {}

    if args.local_lib:
        books_path = Path(args.local_lib) / "data" / "books.json"
        books = json.loads(books_path.read_text(encoding="utf-8"))
    else:
        books = fetch_json(f"{LIB_BASE}/data/books.json")

    narrators_index = {
        name: {**meta, "occurrences": []}
        for name, meta in rijal_seed.items()
    }
    verses_index = {}
    verse_pattern = re.compile(r"([\u0621-\u064A\s]{2,20})\s*[:：]\s*(\d{1,3})")

    processed = 0
    for book in books:
        if processed >= args.limit_books:
            break
        book_id = book.get("id") or f"book_{processed}"
        epub_rel = (book.get("epub") or "").lstrip("./")
        if not epub_rel:
            continue

        if args.local_lib:
            epub_file = Path(args.local_lib) / epub_rel
        else:
            epub_file = cache_dir / Path(epub_rel).name
            if not epub_file.exists():
                try:
                    download_file(f"{LIB_BASE}/{epub_rel}", epub_file)
                except Exception as e:
                    print(f"Skip {book_id}: {e}")
                    continue

        if not epub_file.exists():
            continue

        try:
            chunks = extract_epub_text(epub_file)
        except Exception as e:
            print(f"Parse error {book_id}: {e}")
            continue

        chunk_payload = {
            "book_id": book_id,
            "title": book.get("title", book_id),
            "chunks_count": len(chunks),
            "chunks": [{"idx": i, "text": c} for i, c in enumerate(chunks[:250])]
        }
        (chunks_dir / f"{book_id}.json").write_text(
            json.dumps(chunk_payload, ensure_ascii=False),
            encoding="utf-8"
        )

        for idx, text in enumerate(chunks[:250]):
            for name in narrators_index:
                if name in text:
                    if len(narrators_index[name]["occurrences"]) < 80:
                        narrators_index[name]["occurrences"].append({
                            "book_id": book_id,
                            "title": book.get("title", book_id),
                            "chunk": idx
                        })

            for m in verse_pattern.finditer(text):
                surah = m.group(1).strip()
                ayah = m.group(2).strip()
                key = f"{surah}:{ayah}"
                verses_index.setdefault(key, [])
                if len(verses_index[key]) < 30:
                    verses_index[key].append({
                        "book_id": book_id,
                        "title": book.get("title", book_id),
                        "chunk": idx
                    })

        processed += 1

    (out_dir / "narrators.json").write_text(
        json.dumps(narrators_index, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    (out_dir / "verses.json").write_text(
        json.dumps(verses_index, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    print(f"Done. Books indexed: {processed}, Verses keys: {len(verses_index)}")


if __name__ == "__main__":
    main()
