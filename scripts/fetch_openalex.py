import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
OPENALEX_URL = "https://api.openalex.org/works"


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_existing_papers(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as f:
            items = json.load(f)
        if isinstance(items, list):
            return {item["id"]: item for item in items if isinstance(item, dict) and item.get("id")}
    except Exception as exc:
        print(f"[WARN] Failed to load existing papers.json: {exc}")
    return {}


def normalize_doi(raw_doi: str | None) -> str:
    if not raw_doi:
        return ""
    doi = str(raw_doi).strip().lower()
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi)
    return doi.strip()


def reconstruct_abstract(inv_idx: dict | None) -> str:
    if not inv_idx or not isinstance(inv_idx, dict):
        return ""
    pos_map: dict[int, str] = {}
    for word, positions in inv_idx.items():
        if not isinstance(positions, list):
            continue
        for pos in positions:
            if isinstance(pos, int):
                pos_map[pos] = word
    if not pos_map:
        return ""
    return " ".join(pos_map[i] for i in sorted(pos_map))


def normalize_work_type(raw_type: str | None) -> str:
    t = (raw_type or "").lower().strip()
    if t in {"book", "monograph", "edited-book", "reference-book"}:
        return "book"
    if t in {"book-chapter", "book-section", "book-part"}:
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


def build_query_list(config: dict, default_per_page: int) -> list[dict]:
    """整合 queries、可選的 book_queries 與 journal_queries，提高期刊與專書收錄量"""
    query_items: list[dict] = []

    for q in config.get("queries", []) or []:
        if isinstance(q, dict) and q.get("search"):
            query_items.append({
                "name": q.get("name") or q["search"],
                "search": q["search"],
                "types": q.get("types", "article|book|book-chapter|dissertation"),
                "per_page": int(q.get("per_page", default_per_page)),
                "max_pages": int(q.get("max_pages", 3)),
                "require_relevance": bool(q.get("require_relevance", True)),
            })

    for bq in config.get("book_queries", []) or []:
        if isinstance(bq, dict) and bq.get("search"):
            query_items.append({
                "name": bq.get("name") or f"[Books/Theses] {bq['search']}",
                "search": bq["search"],
                "types": bq.get("types", "book|book-chapter|dissertation"),
                "per_page": int(bq.get("per_page", default_per_page)),
                "max_pages": int(bq.get("max_pages", 3)),
                "require_relevance": bool(bq.get("require_relevance", True)),
            })

    for jq in config.get("journal_queries", []) or []:
        if isinstance(jq, dict) and (jq.get("source_id") or jq.get("search")):
            query_items.append({
                "name": jq.get("name") or jq.get("source_id") or jq.get("search"),
                "search": jq.get("search", ""),
                "source_id": jq.get("source_id", ""),
                "types": jq.get("types", "article"),
                "per_page": int(jq.get("per_page", default_per_page)),
                "max_pages": int(jq.get("max_pages", 3)),
                "require_relevance": bool(jq.get("require_relevance", False)),
            })

    return query_items


def fetch_works(config: dict) -> list[dict]:
    settings = config.get("settings", {})
    mailto = settings.get("mailto", "librarian-stm@users.noreply.github.com")
    from_date = settings.get("from_publication_date", "2020-01-01")
    default_per_page = min(int(settings.get("default_per_page", 100)), 200)
    default_max_pages = int(settings.get("max_pages_per_query", 4))

    rel_cfg = config.get("relevance", {})
    chr_kws = rel_cfg.get("christianity_keywords", [])
    sea_kws = rel_cfg.get("sea_keywords", [])
    sea_in_title_venue_only = bool(rel_cfg.get("sea_in_title_venue_only", False))
    region_rules = config.get("regions", {})
    topic_rules = config.get("topics", {})

    collected: dict[str, dict] = {}
    headers = {"User-Agent": f"sea-christianity-hub/2.1 (mailto:{mailto})"}

    queries = build_query_list(config, default_per_page)

    for q in queries:
        types_filter = q["types"]
        per_page = min(max(q.get("per_page", default_per_page), 1), 200)
        max_pages = max(q.get("max_pages", default_max_pages), 1)
        require_rel = q.get("require_relevance", True)

        filter_parts = [f"from_publication_date:{from_date}"]
        if types_filter:
            filter_parts.append(f"type:{types_filter}")
        if q.get("source_id"):
            sid = str(q["source_id"]).strip()
            if not sid.startswith("https://openalex.org/"):
                sid = f"https://openalex.org/{sid}"
            filter_parts.append(f"primary_location.source.id:{sid}")

        cursor = "*"
        total_returned = 0
        kept = 0
        print(f"[INFO] Fetching OpenAlex query: {q['name']} (up to {max_pages} pages x {per_page})")

        for page_idx in range(max_pages):
            params = {
                "filter": ",".join(filter_parts),
                "per-page": per_page,
                "cursor": cursor,
                "sort": "publication_date:desc",
                "mailto": mailto,
            }
            if q.get("search"):
                params["search"] = q["search"]

            try:
                resp = requests.get(OPENALEX_URL, params=params, headers=headers, timeout=30)
                resp.raise_for_status()
                payload = resp.json()
                results = payload.get("results", [])
                next_cursor = (payload.get("meta") or {}).get("next_cursor")
            except Exception as exc:
                print(f"[WARN] Query '{q['name']}' page {page_idx + 1} failed: {exc}")
                break

            if not results:
                break

            total_returned += len(results)

            for w in results:
                wid = w.get("id")
                title = (w.get("display_name") or w.get("title") or "").strip()
                if not wid or not title:
                    continue

                abstract = reconstruct_abstract(w.get("abstract_inverted_index"))
                primary_loc = w.get("primary_location") or {}
                source = primary_loc.get("source") or {}
                venue = (source.get("display_name") or "").strip()

                title_venue_text = f"{title} {venue}".lower()
                combined_text = f"{title} {abstract} {venue}".lower()
                sea_target_text = title_venue_text if sea_in_title_venue_only else combined_text

                if require_rel and chr_kws and sea_kws:
                    if not (matches_any(combined_text, chr_kws) and matches_any(sea_target_text, sea_kws)):
                        continue

                authors = []
                for auth in (w.get("authorships") or [])[:10]:
                    name = ((auth.get("author") or {}).get("display_name") or "").strip()
                    if name:
                        authors.append(name)

                doi_raw = (w.get("doi") or "").strip()
                oa_info = w.get("open_access") or {}
                oa_url = (oa_info.get("oa_url") or "").strip()
                landing_url = (primary_loc.get("landing_page_url") or doi_raw or wid).strip()

                work_type = normalize_work_type(w.get("type"))
                regions = classify_tags(combined_text, region_rules, fallback=["regional"])
                topics = classify_tags(combined_text, topic_rules, fallback=[])

                collected[wid] = {
                    "id": wid,
                    "doi": doi_raw,
                    "url": landing_url,
                    "oa_url": oa_url,
                    "is_oa": bool(oa_info.get("is_oa")),
                    "title": title,
                    "authors": authors,
                    "year": w.get("publication_year") or 0,
                    "publication_date": w.get("publication_date") or f"{w.get('publication_year') or 2000}-01-01",
                    "venue": venue,
                    "work_type": work_type,
                    "regions": regions,
                    "topics": topics,
                    "abstract": abstract[:2200],
                }
                kept += 1

            time.sleep(0.35)
            if not next_cursor or len(results) < per_page:
                break
            cursor = next_cursor

        print(f"       -> {total_returned} returned across pages, {kept} matched.")

    return list(collected.values())


def parse_json_response(text: str) -> dict | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def list_available_models(api_key: str) -> list[str]:
    try:
        resp = requests.get(
            f"https://generativelanguage.googleapis.com/v1beta/models?key={api_key}",
            timeout=15,
        )
        if resp.status_code >= 400:
            print(f"[WARN] Models endpoint HTTP {resp.status_code}: {resp.text[:300]}")
            return []
        models = []
        for m in (resp.json().get("models") or []):
            name = (m.get("name") or "").replace("models/", "").strip()
            methods = m.get("supportedGenerationMethods") or []
            if name and "generateContent" in methods:
                models.append(name)
        return models
    except Exception as exc:
        print(f"[WARN] Could not query Gemini models list: {exc}")
        return []


def resolve_working_models(configured_models: list[str], available_models: list[str]) -> list[str]:
    if not available_models:
        return configured_models
    matched = [m for m in configured_models if m in available_models]
    if matched:
        return matched
    preferred = [
        m for m in available_models
        if "gemini" in m and ("flash" in m or "pro" in m) and "embedding" not in m and "vision" not in m
    ]
    return preferred[:3] if preferred else available_models[:3]


def generate_ai_summary(paper: dict, api_key: str, models: list[str]) -> tuple[dict | None, bool]:
    """回傳 (結果 dict 或 None, 是否遇到限流而應中止本輪)"""
    prompt = (
        "You are an academic theological librarian specializing in Southeast Asian Christianity.\n"
        "Given the metadata below, return a JSON object with EXACTLY these 5 keys:\n"
        '- "title_zh_hant": Traditional Chinese academic translation of the title\n'
        '- "title_zh_hans": Simplified Chinese academic translation of the title\n'
        '- "summary_en": 2 concise scholarly sentences summarizing the work in English\n'
        '- "summary_zh_hant": 2-3 concise scholarly sentences in Traditional Chinese\n'
        '- "summary_zh_hans": 2-3 concise scholarly sentences in Simplified Chinese\n'
        "If the abstract is empty, infer carefully and neutrally from the title, venue, and work type without inventing unsupported details.\n\n"
        f"Title: {paper['title']}\n"
        f"Type: {paper['work_type']}\n"
        f"Venue: {paper.get('venue', '')}\n"
        f"Year: {paper.get('year', '')}\n"
        f"Abstract: {paper.get('abstract', '(Not provided)')}\n"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }

    saw_429 = False
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=60)
        except Exception as exc:
            print(f"[WARN] Network error calling {model}: {exc}")
            time.sleep(2)
            continue

        if resp.status_code == 429:
            saw_429 = True
            print(f"[WARN] Rate limited (429) on {model}; trying next model.")
            time.sleep(2)
            continue
        if resp.status_code in (500, 502, 503, 504):
            print(f"[WARN] Temporary server error ({resp.status_code}) on {model}; trying next model.")
            time.sleep(2)
            continue
        if resp.status_code == 404:
            print(f"[WARN] Model {model} not found (404): {resp.text[:250]}")
            continue
        if resp.status_code >= 400:
            print(f"[WARN] Gemini HTTP {resp.status_code} on {model}: {resp.text[:200]}")
            return None, saw_429

        try:
            body = resp.json()
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            parsed = parse_json_response(text)
            if parsed and parsed.get("summary_zh_hant"):
                return parsed, False
        except Exception as exc:
            print(f"[WARN] Failed to parse Gemini response from {model}: {exc}")
            return None, saw_429

    return None, saw_429

def main() -> None:
    config = load_yaml(CONFIG_PATH)
    settings = config.get("settings", {})
    existing = load_existing_papers(DATA_PATH)
    fetched = fetch_works(config)

    merged_by_id: dict[str, dict] = dict(existing)
    doi_to_id: dict[str, str] = {}
    for k, v in merged_by_id.items():
        d = normalize_doi(v.get("doi") or v.get("id"))
        if d and d not in doi_to_id:
            doi_to_id[d] = k

    for item in fetched:
        wid = item["id"]
        d = normalize_doi(item.get("doi") or wid)
        target_id = wid if wid in merged_by_id else doi_to_id.get(d, wid)

        if target_id in merged_by_id:
            old = merged_by_id[target_id]
            for keep_key in ("title_zh_hant", "title_zh_hans", "summary_en", "summary_zh_hant", "summary_zh_hans"):
                if old.get(keep_key):
                    item[keep_key] = old[keep_key]
            if target_id != wid:
                del merged_by_id[target_id]
        merged_by_id[wid] = item
        if d:
            doi_to_id[d] = wid

    papers = sorted(
        merged_by_id.values(),
        key=lambda p: (p.get("publication_date") or "", p.get("year") or 0),
        reverse=True,
    )
    max_store = int(settings.get("max_papers_store", 1500))
    if max_store > 0:
        papers = papers[:max_store]

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    max_ai = int(settings.get("max_ai_summaries_per_run", 25))
    sleep_sec = float(settings.get("ai_sleep_seconds", 3.5))
    models = settings.get("gemini_models", ["gemini-2.5-flash", "gemini-2.0-flash"])

    if not api_key:
        print("[INFO] GEMINI_API_KEY not set; skipping AI summarization.")
    else:
        available_models = list_available_models(api_key)
        print(f"[INFO] Available Gemini models for this key: {available_models}")
        active_models = resolve_working_models(models, available_models)
        print(f"[INFO] Using Gemini models: {active_models}")

        ai_count = 0
        consecutive_failures = 0
        for p in papers:
            if ai_count >= max_ai:
                break
            if p.get("summary_zh_hant") and p.get("summary_zh_hans"):
                continue

            print(f"[AI {ai_count + 1}/{max_ai}] Summarizing: {p['title'][:75]}")
            result, hit_limit = generate_ai_summary(p, api_key, active_models)
            if result:
                p["title_zh_hant"] = result.get("title_zh_hant", "").strip()
                p["title_zh_hans"] = result.get("title_zh_hans", "").strip()
                p["summary_en"] = result.get("summary_en", "").strip()
                p["summary_zh_hant"] = result.get("summary_zh_hant", "").strip()
                p["summary_zh_hans"] = result.get("summary_zh_hans", "").strip()
                ai_count += 1
                consecutive_failures = 0
                time.sleep(sleep_sec)
            else:
                consecutive_failures += 1
                if hit_limit or consecutive_failures >= 3:
                    print("[WARN] Stopping AI summarization early after repeated failures/rate limit; progress preserved.")
                    break

    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with DATA_PATH.open("w", encoding="utf-8") as f:
        json.dump(papers, f, ensure_ascii=False, indent=2)

    print(f"[DONE] Saved {len(papers)} papers at {datetime.now(timezone.utc).isoformat()}")


if __name__ == "__main__":
    main()
