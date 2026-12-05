import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
OPENALEX_API = "https://api.openalex.org/works"


def reconstruct_abstract(inverted_index: dict | None) -> str:
    if not inverted_index:
        return ""
    words = []
    for word, positions in inverted_index.items():
        for pos in positions:
            words.append((pos, word))
    words.sort(key=lambda x: x[0])
    return " ".join(w for _, w in words)


def detect_regions(text: str, region_rules: dict) -> list[str]:
    text_lower = text.lower()
    matched = []
    for region, keywords in region_rules.items():
        if any(kw.lower() in text_lower for kw in keywords):
            matched.append(region)
    return matched or ["東南亞與跨區域"]


def make_bibtex_key(authors: list[str], year: int | str, openalex_id: str) -> str:
    first_author = authors[0].split()[-1] if authors else "Anon"
    clean_author = re.sub(r"[^A-Za-z0-9]", "", first_author) or "Paper"
    short_id = openalex_id.rstrip("/").split("/")[-1][-4:]
    return f"{clean_author}{year}_{short_id}"


def parse_work(work: dict, region_rules: dict) -> dict | None:
    title = (work.get("title") or "").strip()
    if not title:
        return None

    oa_id = work.get("id", "")
    doi_url = work.get("doi") or ""
    doi = doi_url.replace("https://doi.org/", "") if doi_url else ""

    authors = [
        a["author"]["display_name"]
        for a in work.get("authorships", [])
        if a.get("author") and a["author"].get("display_name")
    ]

    primary_loc = work.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    journal = source.get("display_name") or "Unknown Journal"

    oa_info = work.get("open_access") or {}
    is_oa = bool(oa_info.get("is_oa"))
    oa_url = oa_info.get("oa_url") or primary_loc.get("landing_page_url") or doi_url

    abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
    pub_date = work.get("publication_date") or f"{work.get('publication_year', '')}-01-01"
    year = work.get("publication_year") or ""

    regions = detect_regions(f"{title} {abstract} {journal}", region_rules)

    return {
        "id": oa_id,
        "doi": doi,
        "doi_url": doi_url,
        "title": title,
        "authors": authors,
        "year": year,
        "publication_date": pub_date,
        "journal": journal,
        "abstract": abstract,
        "summary_zh": "",
        "is_oa": is_oa,
        "oa_url": oa_url,
        "regions": regions,
        "bibtex_key": make_bibtex_key(authors, year, oa_id),
    }


def fetch_works(params: dict, mailto: str, max_retries: int = 3) -> list[dict]:
    headers = {"User-Agent": f"SEAChristianityHub/1.0 (mailto:{mailto})"}
    params["mailto"] = mailto

    for attempt in range(max_retries):
        try:
            resp = requests.get(OPENALEX_API, params=params, headers=headers, timeout=30)
            if resp.status_code == 429:
                wait = 5 * (attempt + 1)
                print(f"Rate limited (429). Waiting {wait}s before retry...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json().get("results", [])
        except requests.RequestException as e:
            print(f"Request error on attempt {attempt + 1}: {e}")
            time.sleep(5)

    print("Skipped this query after max retries.")
    return []


def main():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    mailto = cfg["site"]["openalex_mailto"]
    lookback_days = cfg["fetch"]["lookback_days"]
    per_page = cfg["fetch"]["per_page"]
    region_rules = cfg["region_rules"]

    from_date = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DATA_PATH.exists():
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            existing = {p["id"]: p for p in json.load(f)}
    else:
        existing = {}

    raw_works = []

    issns = "|".join(j["issn"] for j in cfg.get("journals", []) if j.get("issn"))
    if issns:
        print(f"Fetching journals ({issns}) since {from_date}...")
        raw_works.extend(
            fetch_works(
                {
                    "filter": f"primary_location.source.issn:{issns},from_publication_date:{from_date}",
                    "sort": "publication_date:desc",
                    "per-page": per_page,
                },
                mailto,
            )
        )
        time.sleep(2)

    for q in cfg.get("keyword_queries", []):
        print(f"Fetching keyword query: {q[:50]}...")
        raw_works.extend(
            fetch_works(
                {
                    "filter": f"title_and_abstract.search:{q},from_publication_date:{from_date}",
                    "sort": "publication_date:desc",
                    "per-page": per_page,
                },
                mailto,
            )
        )
        time.sleep(2)

    new_count = 0
    for w in raw_works:
        parsed = parse_work(w, region_rules)
        if not parsed:
            continue
        if parsed["id"] not in existing:
            existing[parsed["id"]] = parsed
            new_count += 1
        else:
            parsed["summary_zh"] = existing[parsed["id"]].get("summary_zh", "")
            existing[parsed["id"]] = parsed

    all_papers = sorted(
        existing.values(),
        key=lambda x: x.get("publication_date", ""),
        reverse=True,
    )

    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(all_papers, f, ensure_ascii=False, indent=2)

    print(f"Done! Added {new_count} new papers. Total papers: {len(all_papers)}")


if __name__ == "__main__":
    main()
