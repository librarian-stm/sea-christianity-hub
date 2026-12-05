import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader
from opencc import OpenCC

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
TEMPLATES_DIR = ROOT / "templates"
DIST_DIR = ROOT / "dist"

REGION_EN = {
    "馬來西亞": "Malaysia",
    "新加坡": "Singapore",
    "印尼": "Indonesia",
    "菲律賓": "Philippines",
    "泰國": "Thailand",
    "緬甸": "Myanmar",
    "中南半島": "Indochina",
    "東南亞與跨區域": "Southeast Asia & Regional",
}

UI_EN = {
    "tab_papers": "Research Index",
    "tab_resources": "Seminaries & Archives",
    "sec_seminaries": "Theological Seminaries in Southeast Asia",
    "sec_archives": "Primary Sources & Digital Archives",
    "visit_site": "Website",
    "visit_opac": "Library OPAC",
    "updated": "Updated",
    "total_prefix": "Showing",
    "total_suffix": "works",
    "search_placeholder": "Search title, author, journal, or abstract...",
    "oa_only": "Open Access only",
    "all_regions": "All Regions",
    "unknown_author": "Unknown Author",
    "summary_label": "Chinese Summary:",
    "show_abstract": "Show abstract",
    "copy_bib": "Copy BibTeX",
    "copied_msg": "BibTeX copied to clipboard!",
    "basket_prefix": "Selected",
    "basket_suffix": "works",
    "download_bib": "Download .bib",
    "clear": "Clear",
}

UI_HANT = {
    "tab_papers": "文獻索引",
    "tab_resources": "神學院名錄與一手史料",
    "sec_seminaries": "東南亞神學院名錄",
    "sec_archives": "一手史料與數位典藏",
    "visit_site": "官方網站",
    "visit_opac": "圖書館目錄 (OPAC)",
    "updated": "本頁生成於",
    "total_prefix": "共收錄",
    "total_suffix": "篇文獻",
    "search_placeholder": "搜尋篇名、作者、期刊或摘要關鍵字...",
    "oa_only": "僅顯示開放取用 (OA)",
    "all_regions": "全部地區",
    "unknown_author": "未知作者",
    "summary_label": "AI 中文概述：",
    "show_abstract": "展開原文摘要",
    "copy_bib": "複製 BibTeX",
    "copied_msg": "已複製 BibTeX 至剪貼簿！",
    "basket_prefix": "書目籃已勾選",
    "basket_suffix": "篇文獻",
    "download_bib": "下載 .bib 檔案",
    "clear": "清空",
}


def main():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if DATA_PATH.exists():
        with open(DATA_PATH, "r", encoding="utf-8") as f:
            papers = json.load(f)
    else:
        papers = []

    regions = list(cfg.get("region_rules", {}).keys())
    resources = cfg.get("resources", {"seminaries": [], "archives": []})
    tz_utc8 = timezone(timedelta(hours=8))
    updated_at = datetime.now(tz_utc8).strftime("%Y-%m-%d %H:%M (UTC+8)")

    env = Environment(loader=FileSystemLoader(TEMPLATES_DIR), autoescape=True)
    template = env.get_template("index.html")

    en_dir = DIST_DIR / "en"
    en_dir.mkdir(parents=True, exist_ok=True)
    html_en = template.render(
        lang="en",
        site_title=cfg["site"]["title_en"],
        site_subtitle=cfg["site"]["subtitle_en"],
        ui=UI_EN,
        region_labels=REGION_EN,
        papers=papers,
        regions=regions,
        resources=resources,
        updated_at=updated_at,
    )
    (en_dir / "index.html").write_text(html_en, encoding="utf-8")

    hant_dir = DIST_DIR / "zh-hant"
    hant_dir.mkdir(parents=True, exist_ok=True)
    region_hant = {r: r for r in regions}
    html_hant = template.render(
        lang="zh-Hant",
        site_title=cfg["site"]["title_hant"],
        site_subtitle=cfg["site"]["subtitle_hant"],
        ui=UI_HANT,
        region_labels=region_hant,
        papers=papers,
        regions=regions,
        resources=resources,
        updated_at=updated_at,
    )
    (hant_dir / "index.html").write_text(html_hant, encoding="utf-8")

    hans_dir = DIST_DIR / "zh-hans"
    hans_dir.mkdir(parents=True, exist_ok=True)
    cc = OpenCC("t2s")
    html_hans_raw = template.render(
        lang="zh-Hans",
        site_title=cfg["site"]["title_hant"],
        site_subtitle=cfg["site"]["subtitle_hant"],
        ui=UI_HANT,
        region_labels=region_hant,
        papers=papers,
        regions=regions,
        resources=resources,
        updated_at=updated_at,
    )
    html_hans = cc.convert(html_hans_raw).replace(">繁体中文<", ">繁體中文<")
    (hans_dir / "index.html").write_text(html_hans, encoding="utf-8")

    redirect_html = (
        '<!DOCTYPE html><html lang="en"><head>'
        '<meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0; url=/en/">'
        "<title>Redirecting...</title></head><body>"
        '<p>Redirecting to <a href="/en/">Southeast Asian Christianity &amp; Theology Research Index</a>...</p>'
        "</body></html>"
    )
    (DIST_DIR / "index.html").write_text(redirect_html, encoding="utf-8")

    print(f"Built EN / ZH-Hant / ZH-Hans static site into {DIST_DIR} with {len(papers)} papers.")


if __name__ == "__main__":
    main()
