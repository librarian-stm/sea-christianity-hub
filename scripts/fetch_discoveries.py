import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
OUT_PATH = ROOT / "data" / "discoveries.json"


def load_yaml(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def load_existing(path: Path) -> list[dict]:
    if not path.exists():
        return []
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except Exception:
        return []


def fetch_page_snippet(url: str, max_chars: int = 2500) -> str:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; ResearchHubBot/1.0)"}
    resp = requests.get(url, headers=headers, timeout=25)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
        tag.decompose()
    text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True)).strip()
    return text[:max_chars]


def parse_json_array(raw_text: str) -> list[dict]:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    match = re.search(r"\[[\s\S]*\]", cleaned)
    target = match.group(0) if match else cleaned
    try:
        parsed = json.loads(target)
        return [x for x in parsed if isinstance(x, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def extract_items_with_gemini(source_cfg: dict, snippet: str, api_key: str, models: list[str]) -> list[dict]:
    prompt = (
        "Extract relevant academic announcements, calls for papers (CFPs), grants/scholarships, "
        "or notable publications related to Southeast Asian Christianity / theology from the source snippet below.\n"
        "Return ONLY a valid JSON array of objects. Each object must have EXACTLY these keys:\n"
        '- "category": one of "conference_cfp", "grant_admission", "resource"\n'
        '- "title": original title\n'
        '- "title_zh_hant": Traditional Chinese translation\n'
        '- "title_zh_hans": Simplified Chinese translation\n'
        '- "date_info": event date or deadline if explicitly stated, else ""\n'
        '- "summary_en": 1-2 concise English sentences\n'
        '- "summary_zh_hant": 1-2 concise Traditional Chinese sentences\n'
        '- "summary_zh_hans": 1-2 concise Simplified Chinese sentences\n'
        '- "url": specific item URL if present in snippet, else fallback URL\n\n'
        "Do NOT invent dates, URLs, or facts not present in the snippet. If nothing relevant is found, return [].\n\n"
        f"Source Name: {source_cfg.get('name', '')}\n"
        f"Fallback URL: {source_cfg.get('url', '')}\n"
        f"Snippet:\n{snippet}\n"
    )
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.15,
            "responseMimeType": "application/json",
        },
    }

    for model in models:
        url = f"[https://generativelanguage.googleapis.com/v1beta/models/](https://generativelanguage.googleapis.com/v1beta/models/){model}:generateContent?key={api_key}"
        try:
            resp = requests.post(url, json=payload, timeout=45)
            if resp.status_code in (404, 429):
                continue
            resp.raise_for_status()
            body = resp.json()
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            items = parse_json_array(text)
            for item in items:
                item["source_name"] = source_cfg.get("name", "")
                if not item.get("url"):
                    item["url"] = source_cfg.get("url", "")
                item["fetched_at"] = datetime.now(timezone.utc).isoformat()
            return items
        except Exception as exc:
            print(f"[WARN] Gemini extraction failed on {model}: {exc}")
            continue
    return []


def main() -> None:
    config = load_yaml(CONFIG_PATH)
    settings = config.get("settings", {})
    sources = config.get("discovery_sources", []) or []
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    models = settings.get("gemini_models", ["gemini-2.5-flash", "gemini-2.5-flash-lite"])

    existing = load_existing(OUT_PATH)
    seen_titles = {re.sub(r"\W+", "", (x.get("title") or "").lower()) for x in existing}
    merged = list(existing)

    if not api_key or not sources:
        print("[INFO] Missing GEMINI_API_KEY or discovery_sources; saving existing items.")
    else:
        for src in sources:
            if not isinstance(src, dict) or not src.get("url"):
                continue
            try:
                snippet = fetch_page_snippet(src["url"])
                extracted = extract_items_with_gemini(src, snippet, api_key, models)
                added = 0
                for it in extracted:
                    key = re.sub(r"\W+", "", (it.get("title") or "").lower())
                    if key and key not in seen_titles:
                        seen_titles.add(key)
                        merged.append(it)
                        added += 1
                print(f"[INFO] {src.get('name', src['url'])}: +{added} new item(s)")
            except Exception as exc:
                print(f"[WARN] Failed source {src.get('url')}: {exc}")
            time.sleep(2.0)

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with OUT_PATH.open("w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    print(f"[DONE] Total discoveries: {len(merged)}")


if __name__ == "__main__":
    main()
