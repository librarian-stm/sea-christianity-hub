import json
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "sources.yaml"
CURATED_PATH = ROOT / "config" / "curated_links.yaml"
FEATURED_BOOKS_PATH = ROOT / "config" / "featured_books.yaml"
DATA_PATH = ROOT / "data" / "papers.json"
TEMPLATES_DIR = ROOT / "templates"
ASSETS_DIR = ROOT / "assets"
DIST_DIR = ROOT / "dist"

UI_TEXT = {
    "en": {
        "html_lang": "en",
        "site_title": "Southeast Asian Christianity & Theology Portal",
        "site_subtitle": "Automated bibliographic index, monographs, theses, academic announcements, and archival directory for Southeast Asian Christianity.",
        "updated_label": "Last updated",
        "total_works": "indexed works",
        "tab_articles": "Journal Articles",
        "tab_books": "Books & Theses",
        "tab_conferences": "Conferences & CFPs",
        "tab_grants": "Grants & Admissions",
        "tab_directory": "Journals & Institutions",
        "tab_archives": "Primary Sources & Archives",
        "search_placeholder": "Search title, author, journal, or abstract...",
        "section_search_placeholder": "Filter items in this section...",
        "filter_book_subtype": "Publication Form",
        "filter_region": "Subregion",
        "filter_topic": "Research Topic",
        "all_label": "All",
        "reset_filters": "Reset All",
        "quick_portals": "Featured Portals",
        "showing_prefix": "Showing",
        "showing_suffix": "items",
        "no_results": "No records match the current filters. Try clearing one of the selections.",
        "open_access": "Open Access",
        "view_source": "View Record",
        "read_oa": "Open PDF / Full Text",
        "add_basket": "+ Cite Basket",
        "in_basket": "✓ In Basket",
        "basket_title": "Bibliography Basket",
        "basket_empty": "Your basket is empty. Click '+ Cite Basket' on any article, book, or thesis to collect BibTeX entries.",
        "copy_bibtex": "Copy BibTeX",
        "download_bibtex": "Download .bib",
        "clear_basket": "Clear",
        "copied_msg": "Copied to clipboard!",
        "summary_pending": "AI summary pending next scheduled update.",
        "conf_heading": "Academic Conferences & Calls for Papers",
        "conf_sub": "Upcoming symposia, consultations, and CFP deadlines relevant to Southeast Asian Christianity.",
        "status_cfp_open": "CFP Open",
        "status_upcoming": "Upcoming",
        "deadline_label": "Deadline",
        "date_label": "Date",
        "location_label": "Location",
        "grants_heading": "Research Fellowships & Seminary Admissions",
        "grants_sub": "Visiting scholar grants, theological degree programs, and postgraduate study opportunities.",
        "kind_grant": "Research Grant",
        "kind_admission": "Seminary Admission",
        "journals_heading": "Core Academic Journals",
        "institutions_heading": "Seminaries & Research Centers",
        "archives_heading": "Primary Sources, Digital Archives & Bibliographies",
        "archives_sub": "Curated historical collections, John Roxborogh's Malaysian & SEA church history guides, and missionary archives.",
        "visit_link": "Visit Official Page →",
        "featured_books_heading": "Featured Monographs",
        "featured_books_sub": "Essential reference works and historical monographs on Southeast Asian Christianity.",
        "footer_note": "Bibliographic metadata automatically indexed via OpenAlex & curated scholarly portals. Built for open academic research.",
    },
    "zh-hant": {
        "html_lang": "zh-Hant",
        "site_title": "東南亞基督教與神學研究資訊網",
        "site_subtitle": "整合東南亞基督教最新論文、專書與博碩士論文、會議徵稿、神學招生、核心期刊與一手教會史料之學術入口。",
        "updated_label": "最後更新",
        "total_works": "筆收錄文獻",
        "tab_articles": "最新論文",
        "tab_books": "專著與學位論文",
        "tab_conferences": "學術動態與徵稿",
        "tab_grants": "獎助與神學招生",
        "tab_directory": "期刊與機構名錄",
        "tab_archives": "一手史料與典藏",
        "search_placeholder": "搜尋中英文標題、作者、期刊或摘要關鍵字...",
        "section_search_placeholder": "篩選本欄目條目關鍵字...",
        "filter_book_subtype": "出版形式",
        "filter_region": "次區域",
        "filter_topic": "專題分類",
        "all_label": "全部",
        "reset_filters": "重設篩選",
        "quick_portals": "常用學術入口",
        "showing_prefix": "顯示",
        "showing_suffix": "筆結果",
        "no_results": "目前篩選條件下尚無符合資料，請嘗試放寬條件或重設篩選。",
        "open_access": "開放取用 OA",
        "view_source": "查看來源",
        "read_oa": "閱讀全文",
        "add_basket": "＋ 加入書目籃",
        "in_basket": "✓ 已在書目籃",
        "basket_title": "書目籃與 BibTeX 匯出",
        "basket_empty": "書目籃目前為空。點選任意論文、專書或學位論文的「＋ 加入書目籃」即可批量匯出 BibTeX。",
        "copy_bibtex": "複製 BibTeX",
        "download_bibtex": "下載 .bib 檔",
        "clear_basket": "清空",
        "copied_msg": "已複製到剪貼簿！",
        "summary_pending": "中文 AI 摘要將於下次自動排程補齊。",
        "conf_heading": "學術動態與會議徵稿（CFP）",
        "conf_sub": "東南亞基督教研究、宣教學與亞洲神學相關之研討會與論文徵稿訊息。",
        "status_cfp_open": "徵稿中",
        "status_upcoming": "即將舉行",
        "deadline_label": "截稿／報名期限",
        "date_label": "舉辦時間",
        "location_label": "地點",
        "grants_heading": "訪問學人獎助與神學院招生",
        "grants_sub": "東南亞及國際神學研究基金、訪問學人計畫與碩博士學程招生資訊。",
        "kind_grant": "研究獎助",
        "kind_admission": "神學招生",
        "journals_heading": "核心學術期刊名錄",
        "institutions_heading": "神學院與研究機構名錄",
        "archives_heading": "一手史料、數位典藏與專題書目",
        "archives_sub": "精選東南亞教會史文獻庫，涵蓋 John Roxborogh 馬新教會史專題站與海外差會檔案典藏。",
        "visit_link": "前往官方頁面 →",
        "featured_books_heading": "精選研究專著書架",
        "featured_books_sub": "東南亞基督教與教會史必讀經典專著與核心研究書目。",
        "footer_note": "書目資料自動採集自 OpenAlex 並結合人工策展名錄，供華語及國際東南亞神學研究社群免費使用。",
    },
    "zh-hans": {
        "html_lang": "zh-Hans",
        "site_title": "东南亚基督教与神学研究资讯网",
        "site_subtitle": "整合东南亚基督教最新论文、专书与博硕士论文、会议征稿、神学招生、核心期刊与一手教会史料之学术入口。",
        "updated_label": "最后更新",
        "total_works": "条收录文献",
        "tab_articles": "最新论文",
        "tab_books": "专著与学位论文",
        "tab_conferences": "学术动态与征稿",
        "tab_grants": "奖助与神学招生",
        "tab_directory": "期刊与机构名录",
        "tab_archives": "一手史料与典藏",
        "search_placeholder": "搜索中英文标题、作者、期刊或摘要关键词...",
        "section_search_placeholder": "筛选本栏目条目关键词...",
        "filter_book_subtype": "出版形式",
        "filter_region": "次区域",
        "filter_topic": "专题分类",
        "all_label": "全部",
        "reset_filters": "重置筛选",
        "quick_portals": "常用学术入口",
        "showing_prefix": "显示",
        "showing_suffix": "条结果",
        "no_results": "当前筛选条件下暂无符合资料，请尝试放宽条件或重置筛选。",
        "open_access": "开放获取 OA",
        "view_source": "查看来源",
        "read_oa": "阅读全文",
        "add_basket": "＋ 加入书目篮",
        "in_basket": "✓ 已在书目篮",
        "basket_title": "书目篮与 BibTeX 导出",
        "basket_empty": "书目篮目前为空。点击任意论文、专书或学位论文的“＋ 加入书目篮”即可批量导出 BibTeX。",
        "copy_bibtex": "复制 BibTeX",
        "download_bibtex": "下载 .bib 文件",
        "clear_basket": "清空",
        "copied_msg": "已复制到剪贴板！",
        "summary_pending": "中文 AI 摘要将于下次自动排程补齐。",
        "conf_heading": "学术动态与会议征稿（CFP）",
        "conf_sub": "东南亚基督教研究、宣教学与亚洲神学相关之研讨会与论文征稿讯息。",
        "status_cfp_open": "征稿中",
        "status_upcoming": "即将举行",
        "deadline_label": "截稿／报名期限",
        "date_label": "举办时间",
        "location_label": "地点",
        "grants_heading": "访问学者奖助与神学院招生",
        "grants_sub": "东南亚及国际神学研究基金、访问学者计划与硕博士学程招生资讯。",
        "kind_grant": "研究奖助",
        "kind_admission": "神学招生",
        "journals_heading": "核心学术期刊名录",
        "institutions_heading": "神学院与研究机构名录",
        "archives_heading": "一手史料、数字典藏与专题书目",
        "archives_sub": "精选东南亚教会史文献库，涵盖 John Roxborogh 马新教会史专题站与海外差会档案典藏。",
        "visit_link": "前往官方页面 →",
        "featured_books_heading": "精选研究专著书架",
        "featured_books_sub": "东南亚基督教与教会史必读经典专著与核心研究书目。",
        "footer_note": "书目数据自动采集自 OpenAlex 并结合人工策展名录，供华语及国际东南亚神学研究社群免费使用。",
    },
}


def _bilingual_field(item: dict, zh_key: str, en_key: str, fallback: str = "") -> dict[str, str]:
    zh_hant = (item.get(zh_key) or item.get(en_key) or fallback or "").strip()
    en_val = (item.get(en_key) or zh_hant or fallback or "").strip()
    zh_hans = (item.get(f"{zh_key}_hans") or zh_hant).strip()
    return {
        "en": en_val,
        "zh-hant": zh_hant,
        "zh-hans": zh_hans,
    }


def merge_curated_links(config: dict, curated_path: Path) -> dict:
    merged_cfg = {
        "conferences": list(config.get("conferences", [])),
        "grants_admissions": list(config.get("grants_admissions", [])),
        "journals": list(config.get("journals", [])),
        "institutions": list(config.get("institutions", [])),
        "primary_sources": list(config.get("primary_sources", [])),
    }

    if not curated_path.exists():
        return merged_cfg

    with curated_path.open("r", encoding="utf-8") as f:
        curated_data = yaml.safe_load(f) or {}

    for item in curated_data.get("items", []):
        if not isinstance(item, dict):
            continue

        action = (item.get("action") or "新增").strip()
        category = (item.get("category") or "一手史料與數位典藏").strip()

        if category == "神學院與機構":
            target_list = merged_cfg["institutions"]
            target_kind = "institution"
        else:
            target_list = merged_cfg["primary_sources"]
            target_kind = "primary_source"

        key_hant = (item.get("name_hant") or "").strip()
        key_en = (item.get("name") or "").strip()

        def is_match(existing: dict) -> bool:
            ex_title = existing.get("title") or {}
            ex_hant = (ex_title.get("zh-hant") or ex_title.get("en") or "").strip()
            ex_en = (ex_title.get("en") or ex_title.get("zh-hant") or "").strip()
            return (
                (key_hant and (ex_hant == key_hant or ex_en == key_hant))
                or (key_en and (ex_en == key_en or ex_hant == key_en))
            )

        if action == "停用舊資料":
            target_list[:] = [x for x in target_list if not is_match(x)]
            continue

        if target_kind == "institution":
            entry = {
                "region_tag": (item.get("country") or item.get("region_tag") or "SEA").strip(),
                "url": (item.get("url") or item.get("opac") or "#").strip(),
                "title": _bilingual_field(item, "name_hant", "name", "Unnamed Institution"),
                "location": _bilingual_field(item, "country", "country", "Southeast Asia"),
                "description": _bilingual_field(item, "description_hant", "description", ""),
            }
        else:
            entry = {
                "type_tag": (item.get("type_tag") or "Archive").strip(),
                "url": (item.get("url") or "#").strip(),
                "title": _bilingual_field(item, "name_hant", "name", "Unnamed Archive"),
                "curator": _bilingual_field(item, "curator_hant", "curator", "Curated Resource"),
                "description": _bilingual_field(item, "description_hant", "description", ""),
            }

        if action == "覆蓋舊資料":
            replaced = False
            for idx, existing in enumerate(target_list):
                if is_match(existing):
                    updated_entry = dict(existing)
                    for k, v in entry.items():
                        if isinstance(v, dict):
                            old_d = dict(updated_entry.get(k) or {})
                            for lang_k, lang_v in v.items():
                                if lang_v:
                                    old_d[lang_k] = lang_v
                            updated_entry[k] = old_d
                        elif v and v != "#":
                            updated_entry[k] = v
                    target_list[idx] = updated_entry
                    replaced = True
            if not replaced:
                target_list.append(entry)
        else:
            target_list.append(entry)

    return merged_cfg


def load_featured_books(path: Path, lang: str, regions_cfg: dict) -> list[dict]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}

    books_out = []
    for b in data.get("books", []) or []:
        if not isinstance(b, dict):
            continue
        if lang == "zh-hant":
            title = (b.get("title_hant") or b.get("title_en") or "").strip()
            summary = (b.get("summary_hant") or b.get("summary_en") or "").strip()
        elif lang == "zh-hans":
            title = (b.get("title_hans") or b.get("title_hant") or b.get("title_en") or "").strip()
            summary = (b.get("summary_hans") or b.get("summary_hant") or b.get("summary_en
