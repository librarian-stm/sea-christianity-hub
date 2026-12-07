import re
import time
from pathlib import Path
from urllib.parse import quote_plus

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
FEATURED_BOOKS_PATH = ROOT / "config" / "featured_books.yaml"
HEADERS = {"User-Agent": "sea-christianity-hub/2.1 (mailto:librarian-stm@users.noreply.github.com)"}


def clean_author_surname(authors: str) -> str:
    if not authors:
        return ""
    first_author = re.split(r"[,;&]| and ", authors, maxsplit=1)[0]
    first_author = re.sub(r"\(.*?\)", "", first_author).strip()
    parts = first_author.split()
    return parts[-1] if parts else ""


def is_valid_image_url(url: str) -> bool:
    if not url:
        return False
    try:
        resp = requests.get(url, headers=HEADERS, timeout=12, stream=True)
        if resp.status_code != 200:
            return False
        content_type = (resp.headers.get("Content-Type") or "").lower()
        content_len = int(resp.headers.get("Content-Length") or 0)
        # 排除 1x1 透明佔位圖
        if "image" in content_type and (content_len == 0 or content_len > 1500):
            return True
    except Exception:
        return False
    return False


def search_openlibrary(isbn: str, title: str, author_surname: str) -> str:
    if isbn:
        clean_isbn = re.sub(r"[^0-9Xx]", "", str(isbn))
        if clean_isbn:
            candidate = f"https://covers.openlibrary.org/b/isbn/{clean_isbn}-L.jpg?default=false"
            if is_valid_image_url(candidate):
                return f"https://covers.openlibrary.org/b/isbn/{clean_isbn}-L.jpg"

    if not title:
        return ""

    params = {"title": title, "limit": 5}
    if author_surname:
        params["author"] = author_surname

    try:
        resp = requests.get("https://openlibrary.org/search.json", params=params, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        docs = resp.json().get("docs") or []
        for doc in docs:
            cover_i = doc.get("cover_i")
            if cover_i:
                candidate = f"https://covers.openlibrary.org/b/id/{cover_i}-L.jpg?default=false"
                if is_valid_image_url(candidate):
                    return f"https://covers.openlibrary.org/b/id/{cover_i}-L.jpg"
    except Exception as exc:
        print(f"[WARN] Open Library lookup failed for '{title}': {exc}")

    return ""


def search_google_books(isbn: str, title: str, author_surname: str) -> str:
    queries = []
    if isbn:
        clean_isbn = re.sub(r"[^0-9Xx]", "", str(isbn))
        if clean_isbn:
            queries.append(f"isbn:{clean_isbn}")

    if title:
        q_title = f'intitle:"{title}"'
        if author_surname:
            queries.append(f"{q_title}+inauthor:{author_surname}")
        queries.append(q_title)

    for q in queries:
        url = f"https://www.googleapis.com/books/v1/volumes?q={quote_plus(q)}&maxResults=3"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            if resp.status_code == 429:
                print("[WARN] Google Books rate limited (429); skipping remaining Google queries.")
                return ""
            resp.raise_for_status()
            items = resp.json().get("items") or []
            for item in items:
                vol = item.get("volumeInfo") or {}
                links = vol.get("imageLinks") or {}
                raw_img = links.get("thumbnail") or links.get("smallThumbnail") or ""
                if raw_img:
                    img_url = raw_img.replace("http://", "https://").replace("&edge=curl", "")
                    # 嘗試提升解析度參數（若無效則退回原縮圖網址）
                    hi_res = re.sub(r"zoom=\d+", "zoom=1", img_url)
                    if is_valid_image_url(hi_res):
                        return hi_res
                    if is_valid_image_url(img_url):
                        return img_url
        except Exception as exc:
            print(f"[WARN] Google Books lookup failed for '{q}': {exc}")
        time.sleep(0.4)

    return ""


def main() -> None:
    if not FEATURED_BOOKS_PATH.exists():
        print(f"[INFO] {FEATURED_BOOKS_PATH} not found; skipping cover fetch.")
        return

    with FEATURED_BOOKS_PATH.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    books = data.get("books") or []
    if not isinstance(books, list) or not books:
        print("[INFO] No books found in featured_books.yaml.")
        return

    updated_count = 0
    for idx, book in enumerate(books, start=1):
        if not isinstance(book, dict):
            continue

        existing_cover = (book.get("cover_url") or "").strip()
        title = (book.get("title_en") or book.get("title_hant") or "").strip()
        if existing_cover:
            print(f"[{idx}/{len(books)}] Skip (already has cover): {title[:60]}")
            continue

        isbn = str(book.get("isbn") or "").strip()
        surname = clean_author_surname(str(book.get("authors") or ""))
        print(f"[{idx}/{len(books)}] Searching cover for: {title[:60]} (author={surname or 'N/A'})")

        cover = search_openlibrary(isbn, title, surname)
        if not cover:
            cover = search_google_books(isbn, title, surname)

        if cover:
            book["cover_url"] = cover
            updated_count += 1
            print(f"       -> Found: {cover}")
        else:
            print("       -> No cover found (fallback card will be used).")

        time.sleep(0.5)

    if updated_count > 0:
        with FEATURED_BOOKS_PATH.open("w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)
        print(f"[DONE] Updated {updated_count} book cover(s) in {FEATURED_BOOKS_PATH}.")
    else:
        print("[DONE] No new covers updated.")


if __name__ == "__main__":
    main()
