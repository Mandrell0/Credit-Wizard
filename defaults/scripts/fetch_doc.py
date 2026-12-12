"""Step C helper: download one EDGAR document into defaults/docs/<name>.txt, split into pages like get_10ks.py
(=== PAGE n === markers at the filing's own page breaks), and record it in defaults/docs/sources.json.

Run:  .venv/Scripts/python defaults/scripts/fetch_doc.py NAME URL ["what it is"]
"""
import json
import sys

from get_10ks import DOCS, get, to_pages


def main():
    name, url = sys.argv[1], sys.argv[2]
    what = sys.argv[3] if len(sys.argv) > 3 else ""
    raw = get(url)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")      # older filings are Windows-1252
    pages = to_pages(text)
    (DOCS / f"{name}.txt").write_text("\n".join(f"=== PAGE {i} ===\n{p}" for i, p in enumerate(pages, 1)),
                                       encoding="utf-8")
    src = DOCS / "sources.json"
    data = json.loads(src.read_text(encoding="utf-8")) if src.exists() else {}
    data[name] = {"url": url, "what": what, "pages": len(pages)}
    src.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"{name}: {len(pages)} pages, {sum(map(len, pages)):,} characters")


if __name__ == "__main__":
    main()
