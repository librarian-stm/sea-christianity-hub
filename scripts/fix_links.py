import json
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def normalize_url(raw: str) -> str:
    u = (raw or "").strip()
    if not u:
        return ""
    if u.startswith("//"):
        u = "https:" + u
    elif not re.match(r"^https?://", u, re.I):
        u = "https://" + u

    u = u.replace("http://dx.doi.org/", "https://doi.org/").replace("https://dx.doi.org/", "https://doi.org/")
    parsed = urlparse(u)
    netloc = parsed.netloc.lower()

    # 若為 www.sub.domain.tld（剝除 www. 後仍至少有 2 個點），自動移除多餘的 www.
    if netloc.startswith("www."):
        stripped = netloc[4:]
        if stripped.count(".") >= 2:
            netloc = stripped

    return urlunparse((parsed.scheme.lower(), netloc, parsed.path, parsed.params, parsed.query, ""))


def probe_url(url: str) -> tuple[bool, int, str]:
    """回傳 (是否可用, HTTP狀態碼, 最終跳轉網址)"""
    if not url:
        return False, 0, url
    for method in ("head", "get"):
        try:
            if method == "head":
                resp = requests.head(url, allow_redirects=True, timeout=10, headers=HEADERS)
            else:
                resp = requests.get(url, stream=True, allow_redirects=True, timeout=12, headers=HEADERS)
                resp.close()

            code = resp.status_code
            # 2xx/3xx 正常；部分學術網站會對雲端 IP 回傳 403/405 防爬蟲，但瀏覽器可正常開啟
            if code < 400 or code in (403, 405, 429):
                return True, code, resp.url or url
            if method == "head":
                continue
            return False, code, url
        except requests.exceptions.SSLError:
            # 憑證過期或主機名稱不符時視為失敗，交由候選網址切換協定或去除 www.
            return False, -1, url
        except Exception:
            if method == "head":
                continue
            return False, 0, url
    return False, 0, url


def generate_candidates(raw_url: str) -> list[str]:
    norm = normalize_url(raw_url)
    if not norm:
        return []

    parsed = urlparse(norm)
    host = parsed.netloc
    bare_host = host[4:] if host.startswith("www.") else host
    www_host = f"www.{bare_host}"
    path = parsed.path or "/"

    raw_candidates = [
        norm,
        raw_url.strip(),
        urlunparse(("https", bare_host, path, "", parsed.query, "")),
        urlunparse(("https", www_host, path, "", parsed.query, "")),
        urlunparse(("http", bare_host, path, "", parsed.query, "")),
        urlunparse(("http", www_host, path, "", parsed.query, "")),
    ]
    # 若子頁面路徑失效（404），自動退回網站首頁
    if path not in ("", "/"):
        raw_candidates.extend([
            f"https://{bare_host}/",
            f"https://{www_host}/",
            f"http://{bare_host}/",
        ])

    seen = set()
    unique = []
    for c in raw_candidates:
        if c and c not in seen:
            seen.add(c)
            unique.append(c)
    return unique


def heal_url(raw_url: str) -> str:
    candidates = generate_candidates(raw_url)
    if not candidates:
        return ""
    for cand in candidates:
        ok, code, _ = probe_url(cand)
        if ok and code < 400:
            return cand
    # 若所有候選皆無 <400（例如遇到 403 防爬蟲），退回標準化後的網址（已修正 www. 子網域）
    for cand in candidates:
        ok, _, _ = probe_url(cand)
        if ok:
            return cand
    return candidates[0]


def fix_sources_yaml() -> None:
    if not CONFIG_PATH.exists():
        return
    content = CONFIG_PATH.read_text(encoding="utf-8")
    urls = sorted(set(re.findall(r'url:\s*"([^"]+)"', content)))
    if not urls:
        return

    print(f"[INFO] Checking {len(urls)} curated URLs in config/sources.yaml...")
    replacements: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        future_map = {pool.submit(heal_url, u): u for u in urls}
        for fut in as_completed(future_map):
            old_u = future_map[fut]
            new_u = fut.result()
            if new_u and new_u != old_u:
                replacements[old_u] = new_u
                print(f"  [FIXED] {old_u}  -->  {new_u}")
            else:
                print(f"  [OK]    {old_u}")

    if replacements:
        for old_u, new_u in replacements.items():
            content = content.replace(f'"{old_u}"', f'"{new_u}"')
        CONFIG_PATH.write_text(content, encoding="utf-8")
        print(f"[DONE] Updated {len(replacements)} URL(s) in config/sources.yaml")


def fix_papers_json() -> None:
    if not DATA_PATH.exists():
        return
    try:
        papers = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"[WARN] Could not read papers.json: {exc}")
        return
    if not isinstance(papers, list):
        return

    changed = 0
    oa_to_check: list[tuple[int, str]] = []
    url_to_check: list[tuple[int, str]] = []

    for idx, p in enumerate(papers):
        doi = (p.get("doi") or "").strip()
        if doi and not doi.startswith("http"):
            doi = f"https://doi.org/{doi}"
            p["doi"] = doi
            changed += 1

        orig_url = (p.get("url") or "").strip()
        norm_url = normalize_url(orig_url)
        if (not norm_url or "openalex.org/" in norm_url) and doi:
            norm_url = doi
        if norm_url != orig_url:
            p["url"] = norm_url
            changed += 1

        if norm_url and "doi.org/" not in norm_url:
            url_to_check.append((idx, norm_url))

        orig_oa = (p.get("oa_url") or "").strip()
        norm_oa = normalize_url(orig_oa)
        if norm_oa != orig_oa:
            p["oa_url"] = norm_oa
            changed += 1
        if norm_oa:
            oa_to_check.append((idx, norm_oa))

    print(f"[INFO] Verifying {len(url_to_check)} landing URLs and {len(oa_to_check)} OA links in papers.json...")
    with ThreadPoolExecutor(max_workers=12) as pool:
        url_futures = {pool.submit(probe_url, u): (idx, u) for idx, u in url_to_check}
        for fut in as_completed(url_futures):
            idx, u = url_futures[fut]
            ok, _, _ = fut.result()
            if not ok:
                doi = (papers[idx].get("doi") or "").strip()
                if doi and doi != u:
                    papers[idx]["url"] = doi
                    changed += 1

        oa_futures = {pool.submit(probe_url, u): (idx, u) for idx, u in oa_to_check}
        for fut in as_completed(oa_futures):
            idx, _ = oa_futures[fut]
            ok, _, _ = fut.result()
            if not ok:
                papers[idx]["oa_url"] = ""
                papers[idx]["is_oa"] = False
                changed += 1

    if changed:
        DATA_PATH.write_text(json.dumps(papers, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[DONE] Normalized/repaired {changed} field(s) in data/papers.json")


if __name__ == "__main__":
    fix_sources_yaml()
    fix_papers_json()
