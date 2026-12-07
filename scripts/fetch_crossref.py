import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
CROSSREF_URL = "https://api.crossref.org/works"


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_existing_papers(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as f:
            items = json.load(f)
        return items if isinstance(items, list) else []
    except Exception as exc:
        print(f"[WARN] Failed to load existing papers.json: {exc}")
        return []


def clean_html_text(raw: str | None) -> str:
    if not raw:
        return ""
    text = re.sub(r"<[^>]+>", " ", str(raw))
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_doi(raw_doi: str | None) -> str:
    if not raw_doi:
        return ""
    doi = str(raw_doi).strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return doi.strip()


def normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (title or "").lower())


def normalize_crossref_type(raw_type: str | None) -> str:
    t = (raw_type or "").lower().strip()
    if t in {"monograph", "book", "edited-book", "reference-book"}:
        return "book"
    if t in {"book-chapter", "book-part", "book-entry"}:
        return "book-chapter"
    if t in {"dissertation", "thesis"}:
        return "dissertation"
    return "article"


def matches_any(text: str, keywords: list[str]) -> bool:
    for kw in keywords or []:
        kw_l = str(kw).lower().strip()
        if not kw_l:
            continue
        if len(kw_l) <= 4 and kw_l.isalpha():
            if re.search(rf"\b{re.escape(kw_l)}\b", text):
                return True
        elif kw_l in text:
            return True
    return False


def classify_tags(text: str, rule_map: dict[str, dict], fallback: list[str] | None = None) -> list[str]:
    matched = []
    for key, cfg in (rule_map or {}).items():
        if matches_any(text, (cfg or {}).get("keywords", [])):
            matched.append(key)
    if not matched and fallback:
        return list(fallback)
    return matched


def extract_year_and_date(item: dict) -> tuple[int, str]:
    for field in ("published-print", "published-online", "issued", "created"):
        parts = ((item.get(field) or {}).get("date-parts") or [])
        if parts and isinstance(parts[0], list) and parts[0]:
            y = int(parts[0][0]) if str(parts[0][0]).isdigit() else 0
            m = int(parts[0][1]) if len(parts[0]) > 1 and str(parts[0][1]).isdigit() else 1
            d = int(parts[0][2]) if len(parts[0]) > 2 and str(parts[0][2]).isdigit() else 1
            if y > 0:
                return y, f"{y:04d}-{m:02d}-{d:02d}"
    return 0, "2000-01-01"


def extract_oa_url(item: dict) -> str:
    for lic in item.get("license") or []:
        if isinstance(lic, dict):
            url = (lic.get("URL") or "").strip()
            if url:
                return url
    for link in item.get("link") or []:
        if isinstance(link, dict):
            intended = (link.get("intended-application") or "").lower()
            if intended == "text-mining" or (link.get("URL") or "").lower().endswith(".pdf"):
                url = (link.get("URL") or "").strip()
                if url:
                    return url
    return ""


def build_crossref_queries(config: dict) -> list[dict]:
    """若 sources.yaml 有 crossref_queries 就用，否則自動沿用 queries 產生高純度查詢"""
    explicit = config.get("crossref_queries") or []
    if isinstance(explicit, list) and explicit:
        out = []
        for q in explicit:
            if isinstance(q, dict) and q.get("search"):
                out.append({
                    "name": q.get("name") or q["search"],
                    "search": q["search"],
                    "types": q.get("types", "journal-article|monograph|book|book-chapter"),
                    "rows": min(int(q.get("rows", 50)), 100),
                    "max_pages": max(int(q.get("max_pages", 1)), 1),
                })
        return out

    default_queries = [
        {
            "name": "Crossref SEA Christianity Articles",
            "search": '"Southeast Asia" Christianity theology church mission',
            "types": "journal-article",
            "rows": 60,
            "max_pages": 1,
        },
        {
            "name": "Crossref Malaysia & Singapore Christianity",
            "search": "Christianity church theology Malaysia Singapore Malaya",
            "types": "journal-article|monograph|book|book-chapter",
            "rows": 60,
            "max_pages": 1,
        },
        {
            "name": "Crossref Indonesia & Philippines Christianity",
            "search": "Christianity church theology Indonesia Philippines",
            "types": "journal-article|monograph|book|book-chapter",
            "rows": 60,
            "max_pages": 1,
        },
        {
            "name": "Crossref Mainland SEA Christianity",
            "search": "Christianity church mission Thailand Myanmar Vietnam Cambodia",
            "types": "journal-article|monograph|book|book-chapter",
            "rows": 50,
            "max_pages": 1,
        },
        {
            "name": "Crossref Christian Monographs & Chapters",
            "search": "Christianity theology Southeast Asia Malaysia Singapore Indonesia",
            "types": "monograph|book|book-chapter",
            "rows": 60,
            "max_pages": 1,
        },
    ]
    return default_queries


def fetch_crossref_works(config: dict) -> list[dict]:
    settings = config.get("settings", {})
    mailto = settings.get("mailto", "librarian-stm@users.noreply.github.com")
    from_date = settings.get("from_publication_date", "2016-01-01")

    rel_cfg = config.get("relevance", {})
    chr_kws = rel_cfg.get("christianity_keywords", [])
    sea_kws = rel_cfg.get("sea_keywords", [])
    region_rules = config.get("regions", {})
    topic_rules = config.get("topics", {})

    headers = {"User-Agent": f"sea-christianity-hub/2.1 (mailto:{mailto})"}
    queries = build_crossref_queries(config)
    collected: dict[str, dict] = {}

    for q in queries:
        rows = q["rows"]
        max_pages = q["max_pages"]
        cursor = "*"
        total_returned = 0
        kept = 0

        filter_parts = [f"from-pub-date:{from_date}"]
        if q.get("types"):
            filter_parts.append(f"type:{q['types']}")

        print(f"[INFO] Fetching Crossref query: {q['name']} (up to {max_pages} page(s) x {rows})")

        for page_idx in range(max_pages):
            params = {
                "query.bibliographic": q["search"],
                "filter": ",".join(filter_parts),
                "rows": rows,
                "cursor": cursor,
                "sort": "published",
                "order": "desc",
                "mailto": mailto,
            }
            try:
                resp = requests.get(CROSSREF_URL, params=params, headers=headers, timeout=30)
                resp.raise_for_status()
                msg = (resp.json() or {}).get("message") or {}
                items = msg.get("items") or []
                next_cursor = msg.get("next-cursor")
            except Exception as exc:
                print(f"[WARN] Crossref query '{q['name']}' page {page_idx + 1} failed: {exc}")
                break

            if not items:
                break

            total_returned += len(items)

            for item in items:
                title_list = item.get("title") or []
                title = clean_html_text(title_list[0] if title_list else "")
                if not title:
                    continue

                doi_clean = normalize_doi(item.get("DOI"))
                doi_url = f"https://doi.org/{doi_clean}" if doi_clean else ""
                url = (item.get("URL") or doi_url).strip()
                if not url:
                    continue

                abstract = clean_html_text(item.get("abstract"))[:2200]
                container_list = item.get("container-title") or []
                venue = clean_html_text(container_list[0] if container_list else "") or clean_html_text(item.get("publisher"))

                # 高純度篩選：標題＋刊名／出版地必須同時命中基督教與東南亞關鍵字
                title_venue_text = f"{title} {venue}".lower()
                full_text = f"{title} {venue} {abstract}".lower()
                if chr_kws and sea_kws:
                    if not (matches_any(full_text, chr_kws) and matches_any(title_venue_text, sea_kws)):
                        continue

                authors = []
                for a in (item.get("author") or [])[:10]:
                    given = clean_html_text(a.get("given"))
                    family = clean_html_text(a.get("family"))
                    full_name = f"{given} {family}".strip() or clean_html_text(a.get("name"))
                    if full_name:
                        authors.append(full_name)

                year, pub_date = extract_year_and_date(item)
                oa_url = extract_oa_url(item)
                work_type = normalize_crossref_type(item.get("type"))
                regions = classify_tags(full_text, region_rules, fallback=["regional"])
                topics = classify_tags(full_text, topic_rules, fallback=[])

                record_id = f"https://doi.org/{doi_clean}" if doi_clean else url
                collected[record_id] = {
                    "id": record_id,
                    "doi": doi_url,
                    "url": url,
                    "oa_url": oa_url,
                    "is_oa": bool(oa_url),
                    "title": title,
                    "authors": authors,
                    "year": year,
                    "publication_date": pub_date,
                    "venue": venue,
                    "work_type": work_type,
                    "regions": regions,
                    "topics": topics,
                    "abstract": abstract,
                }
                kept += 1

            time.sleep(0.4)
            if not next_cursor or len(items) < rows:
                break
            cursor = next_cursor

        print(f"       -> {total_returned} returned, {kept} matched.")

    return list(collected.values())


def main() -> None:
    config = load_yaml(CONFIG_PATH)
    settings = config.get("settings", {})
    existing = load_existing_papers(DATA_PATH)
    crossref_items = fetch_crossref_works(config)

    by_doi: dict[str, int] = {}
    by_title: dict[str, int] = {}
    merged: list[dict] = []

    for idx, p in enumerate(existing):
        merged.append(dict(p))
        d = normalize_doi(p.get("doi") or p.get("id"))
        if d:
            by_doi[d] = idx
        tk = normalize_title_key(p.get("title", ""))
        if tk and len(tk) >= 12:
            by_title[tk] = idx

    added_count = 0
    enriched_count = 0

    for item in crossref_items:
        d = normalize_doi(item.get("doi") or item.get("id"))
        tk = normalize_title_key(item.get("title", ""))
        matched_idx = None

        if d and d in by_doi:
            matched_idx = by_doi[d]
        elif tk and tk in by_title:
            matched_idx = by_title[tk]

        if matched_idx is not None:
            old = merged[matched_idx]
            # 若既有條目缺摘要、OA 連結或 DOI，順手補齊但不覆蓋既有 AI 摘要與標籤
            if not old.get("abstract") and item.get("abstract"):
                old["abstract"] = item["abstract"]
                enriched_count += 1
            if not old.get("oa_url") and item.get("oa_url"):
                old["oa_url"] = item["oa_url"]
                old["is_oa"] = True
            if not old.get("doi") and item.get("doi"):
                old["doi"] = item["doi"]
        else:
            new_idx = len(merged)
            merged.append(item)
            if d:
                by_doi[d] = new_idx
            if tk and len(tk) >= 12:
                by_title[tk] = new_idx
            added_count += 1

    merged.sort(
        key=lambda p: (p.get("publication_date") or "", p.get("year") or 0),
        reverse=True,
    )
    max_store = int(settings.get("max_papers_store", 1500))
    if max_store > 0:
        merged = merged[:max_store]

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DATA_PATH.open("w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    print(
        f"[DONE] Crossref merge complete: +{added_count} new, "
        f"{enriched_count} enriched, {len(merged)} total in {DATA_PATH}."
    )


if __name__ == "__main__":
    main()
