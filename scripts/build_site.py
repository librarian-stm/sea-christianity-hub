import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
TEMPLATES_DIR = ROOT / "templates"
DIST_DIR = ROOT / "dist"

UI_TEXT = {
    "en": {
        "html_lang": "en",
        "site_title": "Southeast Asian Christianity & Theology Hub",
        "site_subtitle": "Automated bibliographic index of recent scholarship, monographs, and primary archives on Christianity in Southeast Asia.",
        "updated_label": "Last updated",
        "total_works": "indexed works",
        "search_placeholder": "Search title, author, journal, or abstract...",
        "filter_type": "Document Type",
        "filter_region": "Subregion",
        "filter_topic": "Research Topic",
        "all_label": "All",
        "reset_filters": "Reset filters",
        "showing_prefix": "Showing",
        "showing_suffix": "works",
        "no_results": "No works match the current filters. Try clearing one of the selections.",
        "open_access": "Open Access",
        "view_source": "View Record",
        "read_oa": "Open PDF / Full Text",
        "add_basket": "+ Cite Basket",
        "in_basket": "✓ In Basket",
        "basket_title": "Bibliography Basket",
        "basket_empty": "Your basket is empty. Click '+ Cite Basket' on any work to collect BibTeX entries.",
        "copy_bibtex": "Copy BibTeX",
        "download_bibtex": "Download .bib",
        "clear_basket": "Clear",
        "copied_msg": "Copied to clipboard!",
        "resources_heading": "Primary Sources, Archives & Institutions",
        "resources_sub": "Selected digital archives and research portals for Southeast Asian church history and theology.",
        "visit_resource": "Visit Resource →",
        "summary_pending": "AI summary pending next scheduled update.",
        "footer_note": "Data sourced from OpenAlex & curated archives. Maintained automatically for open scholarly discovery.",
    },
    "zh-hant": {
        "html_lang": "zh-Hant",
        "site_title": "東南亞基督教與神學研究索引",
        "site_subtitle": "自動追蹤東南亞基督教研究、教會史與處境神學最新期刊論文、專書與一手史料。",
        "updated_label": "最後更新",
        "total_works": "筆收錄文獻",
        "search_placeholder": "搜尋中英文標題、作者、期刊或摘要關鍵字...",
        "filter_type": "文獻類型",
        "filter_region": "次區域",
        "filter_topic": "專題分類",
        "all_label": "全部",
        "reset_filters": "重設篩選",
        "showing_prefix": "顯示",
        "showing_suffix": "筆文獻",
        "no_results": "目前篩選條件下尚無符合文獻，請嘗試放寬條件或重設篩選。",
        "open_access": "開放取用 OA",
        "view_source": "查看來源",
        "read_oa": "閱讀全文",
        "add_basket": "＋ 加入書目籃",
        "in_basket": "✓ 已在書目籃",
        "basket_title": "書目籃與 BibTeX 匯出",
        "basket_empty": "書目籃目前為空。點選任意文獻的「＋ 加入書目籃」即可批量匯出 BibTeX。",
        "copy_bibtex": "複製 BibTeX",
        "download_bibtex": "下載 .bib 檔",
        "clear_basket": "清空",
        "copied_msg": "已複製到剪貼簿！",
        "resources_heading": "一手史料、數位典藏與研究機構",
        "resources_sub": "精選東南亞教會史與神學研究之重要文獻庫與機構入口。",
        "visit_resource": "前往資源 →",
        "summary_pending": "中文 AI 摘要將於下次自動排程補齊。",
        "footer_note": "書目資料自動採集自 OpenAlex 與精選史料庫，供華語及國際東南亞神學研究社群免費使用。",
    },
    "zh-hans": {
        "html_lang": "zh-Hans",
        "site_title": "东南亚基督教与神学研究索引",
        "site_subtitle": "自动追踪东南亚基督教研究、教会史与处境神学最新期刊论文、专书与一手史料。",
        "updated_label": "最后更新",
        "total_works": "条收录文献",
        "search_placeholder": "搜索中英文标题、作者、期刊或摘要关键词...",
        "filter_type": "文献类型",
        "filter_region": "次区域",
        "filter_topic": "专题分类",
        "all_label": "全部",
        "reset_filters": "重置筛选",
        "showing_prefix": "显示",
        "showing_suffix": "条文献",
        "no_results": "当前筛选条件下暂无符合文献，请尝试放宽条件或重置筛选。",
        "open_access": "开放获取 OA",
        "view_source": "查看来源",
        "read_oa": "阅读全文",
        "add_basket": "＋ 加入书目篮",
        "in_basket": "✓ 已在书目篮",
        "basket_title": "书目篮与 BibTeX 导出",
        "basket_empty": "书目篮目前为空。点击任意文献的“＋ 加入书目篮”即可批量导出 BibTeX。",
        "copy_bibtex": "复制 BibTeX",
        "download_bibtex": "下载 .bib 文件",
        "clear_basket": "清空",
        "copied_msg": "已复制到剪贴板！",
        "resources_heading": "一手史料、数字典藏与研究机构",
        "resources_sub": "精选东南亚教会史与神学研究之重要文献库与机构入口。",
        "visit_resource": "前往资源 →",
        "summary_pending": "中文 AI 摘要将于下次自动排程补齐。",
        "footer_note": "书目数据自动采集自 OpenAlex 与精选史料库，供华语及国际东南亚神学研究社群免费使用。",
    },
}


def make_bibtex(paper: dict) -> str:
    work_type = paper.get("work_type", "article")
    entry_type = {"book": "book", "book-chapter": "incollection"}.get(work_type, "article")

    authors = paper.get("authors") or ["Unknown"]
    first_surname = re.sub(r"[^a-zA-Z0-9]", "", authors[0].split()[-1]).lower() or "anon"
    year = str(paper.get("year") or "nd")
    title_word = re.sub(r"[^a-zA-Z0-9]", "", (paper.get("title") or "work").split()[0]).lower() or "work"
    cite_key = f"{first_surname}{year}{title_word}"

    def clean(val: str) -> str:
        return (val or "").replace("{", "\\{").replace("}", "\\}").replace("\n", " ").strip()

    fields = [
        f"  author = {{{clean(' and '.join(authors))}}}",
        f"  title = {{{{{clean(paper.get('title', ''))}}}}}",
        f"  year = {{{year}}}",
    ]
    venue = clean(paper.get("venue", ""))
    if venue:
        if entry_type == "article":
            fields.append(f"  journal = {{{venue}}}")
        elif entry_type == "incollection":
            fields.append(f"  booktitle = {{{venue}}}")
        else:
            fields.append(f"  publisher = {{{venue}}}")
    if paper.get("doi"):
        doi_clean = paper["doi"].replace("[https://doi.org/](https://doi.org/)", "").replace("[http://doi.org/](http://doi.org/)", "")
        fields.append(f"  doi = {{{clean(doi_clean)}}}")
    if paper.get("url"):
        fields.append(f"  url = {{{clean(paper['url'])}}}")

    return f"@{entry_type}{{{cite_key},\n" + ",\n".join(fields) + "\n}"


def build_root_redirect() -> str:
    return """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta http-equiv="refresh" content="0; url=/en/">
  <title>Southeast Asian Christianity &amp; Theology Hub</title>
</head>
<body>
  <p>Redirecting... Choose language:
    <a href="/en/">English</a> |
    <a href="/zh-hant/">繁體中文</a> |
    <a href="/zh-hans/">简体中文</a>
  </p>
</body>
</html>
"""


def main() -> None:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    papers = []
    if DATA_PATH.exists():
        with DATA_PATH.open("r", encoding="utf-8") as f:
            loaded = json.load(f)
            if isinstance(loaded, list):
                papers = loaded

    work_types_cfg = config.get("work_types", {})
    regions_cfg = config.get("regions", {})
    topics_cfg = config.get("topics", {})
    resources_cfg = config.get("curated_resources", [])

    # 計算各維度筆數
    type_counts = {k: 0 for k in work_types_cfg}
    region_counts = {k: 0 for k in regions_cfg}
    topic_counts = {k: 0 for k in topics_cfg}

    bibtex_map: dict[str, dict] = {}
    for p in papers:
        wt = p.get("work_type", "article")
        if wt in type_counts:
            type_counts[wt] += 1
        for r in p.get("regions", []):
            if r in region_counts:
                region_counts[r] += 1
        for t in p.get("topics", []):
            if t in topic_counts:
                topic_counts[t] += 1

        bibtex_map[p["id"]] = {
            "title": p.get("title", ""),
            "year": p.get("year", ""),
            "bibtex": make_bibtex(p),
        }

    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template("index.html")

    myt_now = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M UTC+8")
    bibtex_json = json.dumps(bibtex_map, ensure_ascii=False).replace("</", "<\\/")

    for lang in ("en", "zh-hant", "zh-hans"):
        ui = UI_TEXT[lang]
        prepared_papers = []
        for p in papers:
            if lang == "zh-hant":
                disp_title = p.get("title_zh_hant") or p.get("title", "")
                disp_summary = p.get("summary_zh_hant") or p.get("summary_en") or p.get("abstract") or ui["summary_pending"]
            elif lang == "zh-hans":
                disp_title = p.get("title_zh_hans") or p.get("title_zh_hant") or p.get("title", "")
                disp_summary = p.get("summary_zh_hans") or p.get("summary_zh_hant") or p.get("summary_en") or p.get("abstract") or ui["summary_pending"]
            else:
                disp_title = p.get("title", "")
                disp_summary = p.get("summary_en") or p.get("abstract") or ui["summary_pending"]

            search_blob = " ".join([
                p.get("title", ""),
                p.get("title_zh_hant", ""),
                p.get("title_zh_hans", ""),
                " ".join(p.get("authors") or []),
                p.get("venue", ""),
                disp_summary,
            ]).lower()

            wt = p.get("work_type", "article")
            wt_label = (work_types_cfg.get(wt) or {}).get(lang, wt)

            region_items = [
                {"key": r, "label": regions_cfg[r][lang]}
                for r in (p.get("regions") or [])
                if r in regions_cfg
            ]
            topic_items = [
                {"key": t, "label": topics_cfg[t][lang]}
                for t in (p.get("topics") or [])
                if t in topics_cfg
            ]

            prepared_papers.append({
                "id": p["id"],
                "display_title": disp_title,
                "original_title": p.get("title", ""),
                "show_original_title": disp_title.strip().lower() != p.get("title", "").strip().lower(),
                "summary": disp_summary,
                "authors_str": ", ".join(p.get("authors") or []) or "Unknown",
                "year": p.get("year") or "",
                "venue": p.get("venue") or "",
                "url": p.get("url") or "",
                "oa_url": p.get("oa_url") or "",
                "is_oa": bool(p.get("is_oa")),
                "work_type": wt,
                "work_type_label": wt_label,
                "regions": region_items,
                "topics": topic_items,
                "regions_attr": ",".join(r["key"] for r in region_items),
                "topics_attr": ",".join(t["key"] for t in topic_items),
                "search_blob": search_blob,
            })

        type_filters = [
            {"key": k, "label": cfg[lang], "count": type_counts[k]}
            for k, cfg in work_types_cfg.items()
        ]
        region_filters = [
            {"key": k, "label": cfg[lang], "count": region_counts[k]}
            for k, cfg in regions_cfg.items()
        ]
        topic_filters = [
            {"key": k, "label": cfg[lang], "count": topic_counts[k]}
            for k, cfg in topics_cfg.items()
        ]
        resources = [
            {
                "url": r["url"],
                "category": r["category"][lang],
                "title": r["title"][lang],
                "description": r["description"][lang],
            }
            for r in resources_cfg
        ]

        html = template.render(
            lang=lang,
            ui=ui,
            updated_at=myt_now,
            total_count=len(prepared_papers),
            papers=prepared_papers,
            type_filters=type_filters,
            region_filters=region_filters,
            topic_filters=topic_filters,
            resources=resources,
            bibtex_json=bibtex_json,
        )

        out_dir = DIST_DIR / lang
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "index.html").write_text(html, encoding="utf-8")

    (DIST_DIR / "index.html").write_text(build_root_redirect(), encoding="utf-8")
    print(f"[DONE] Built static site in {DIST_DIR} ({len(papers)} works × 3 languages)")


if __name__ == "__main__":
    main()
