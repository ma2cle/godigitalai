# app_rss.py
# ------------------------------------------------------------
# RSS 수집 모듈 (Streamlit UI 컴포넌트 + RSS 파싱/정규화)
# 핵심: Streamlit rerun 구조 때문에 "RSS 불러오기" 결과를 session_state에 캐시해
#       다음 rerun(Workspace/Buffer 반영 버튼 클릭)에서도 값이 유지되게 함.
# ------------------------------------------------------------
# [v1.1 수정 이력]
#  1) DEFAULT_FEEDS 딕셔너리 닫는 괄호 '}' 누락 → SyntaxError 수정 (실행 불가 원인)
#  2) 요약문의 HTML 태그/엔티티 제거 (Google News 요약이 <a> 태그로 오는 문제)
#  3) 제공처 변경 시 카테고리 selectbox 값이 꼬이지 않도록 key를 제공처별로 분리
#  4) 위젯 key 명시 → 다른 패널과 DuplicateWidgetID 충돌 방지
#  5) rerun 후에도 미리보기가 유지되도록 미리보기 데이터도 캐시
#  6) 파싱 실패(bozo) + 항목 0건이면 원인을 명확히 표시
# ------------------------------------------------------------

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, List, Optional, Tuple
import datetime as dt
import html
import re

import streamlit as st

try:
    import requests
except Exception:
    requests = None

try:
    import feedparser
except Exception:
    feedparser = None


# ----------------------------
# 데이터 구조
# ----------------------------
@dataclass
class RssItem:
    title: str
    link: str
    published: str
    summary: str
    source: str
    fetched_at: str


def _now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _clean_text(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _strip_html(s: str) -> str:
    """HTML 태그 제거 + 엔티티(&amp; 등) 복원"""
    if not s:
        return ""
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    return _clean_text(s)


def _extract_entry_text(entry) -> str:
    """
    feedparser entry에서 summary/content를 최대한 뽑아냄.
    """
    summary = ""
    if getattr(entry, "summary", None):
        summary = entry.summary or ""
    if not summary and getattr(entry, "description", None):
        summary = entry.description or ""

    # content 우선
    content = getattr(entry, "content", None)
    if content:
        try:
            summary = content[0].get("value", "") or summary
        except Exception:
            pass
    return _strip_html(summary)


def _extract_published(entry) -> str:
    if getattr(entry, "published", None):
        return _clean_text(entry.published)
    if getattr(entry, "updated", None):
        return _clean_text(entry.updated)

    for k in ("published_parsed", "updated_parsed"):
        t = getattr(entry, k, None)
        if t:
            try:
                d = dt.datetime(*t[:6])
                return d.strftime("%Y-%m-%d %H:%M:%S")
            except Exception:
                pass

    return ""


def fetch_rss_items(feed_url: str, source_name: str,
                    limit: int = 20, timeout: int = 10) -> List[RssItem]:
    """
    RSS URL을 파싱해 RssItem 리스트로 반환
    """
    if feedparser is None:
        raise RuntimeError("feedparser가 설치되어 있지 않습니다. pip install feedparser")

    fetched_at = _now_iso()

    # requests로 먼저 가져오면 깨지는 RSS가 줄어듦
    if requests is not None:
        resp = requests.get(feed_url, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    else:
        parsed = feedparser.parse(feed_url)

    entries = getattr(parsed, "entries", []) or []

    # 파싱 오류이면서 항목도 없으면 원인 표시
    if not entries and getattr(parsed, "bozo", 0):
        exc = getattr(parsed, "bozo_exception", None)
        raise RuntimeError(f"RSS 형식이 아니거나 파싱에 실패했습니다: {exc}")

    items: List[RssItem] = []
    for e in entries[:limit]:
        title = _strip_html(getattr(e, "title", "") or "")
        link = _clean_text(getattr(e, "link", "") or "")
        published = _extract_published(e)
        summary = _extract_entry_text(e)

        items.append(
            RssItem(
                title=title,
                link=link,
                published=published,
                summary=summary,
                source=source_name,
                fetched_at=fetched_at,
            )
        )
    return items


def _items_to_workspace_text(items: List[RssItem], heading: str) -> str:
    """
    Workspace에 넣기 좋은 텍스트(마크다운 호환)
    """
    lines: List[str] = []
    lines.append(f"# {heading}")
    lines.append(f"- 생성시각: {items[0].fetched_at if items else _now_iso()}")
    lines.append("")

    for i, it in enumerate(items, start=1):
        lines.append(f"## {i}. {it.title}")
        if it.published:
            lines.append(f"- 일시: {it.published}")
        lines.append(f"- 출처: {it.source}")
        if it.link:
            lines.append(f"- 링크: {it.link}")
        if it.summary:
            lines.append("")
            lines.append(it.summary)
        lines.append("\n---\n")

    return "\n".join(lines).strip() + "\n"


def _items_to_buffer(items: List[RssItem]) -> List[Dict]:
    """
    app4.py의 buffer_items 형식으로 변환
    """
    out: List[Dict] = []
    for it in items:
        out.append(
            {
                "type": "rss_item",
                "title": it.title,
                "text": it.summary,  # LLM 입력용 본문(요약/설명/본문)
                "meta": {
                    "source": it.source,
                    "published": it.published,
                    "url": it.link,
                    "fetched_at": it.fetched_at,
                    "raw": asdict(it),
                },
            }
        )
    return out


# ------------------------------------------------------------
# Streamlit UI 컴포넌트
# ------------------------------------------------------------
DEFAULT_FEEDS: Dict[str, Dict[str, str]] = {

    # Google News 일반
    "Google RSS": {
        "한국 주요뉴스": "https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko",
        "정치": "https://news.google.com/rss/search?q=정치&hl=ko&gl=KR&ceid=KR:ko",
        "경제": "https://news.google.com/rss/search?q=경제&hl=ko&gl=KR&ceid=KR:ko",
        "국제": "https://news.google.com/rss/search?q=국제&hl=ko&gl=KR&ceid=KR:ko",
    },

    "연합뉴스": {
        "전체": "https://www.yna.co.kr/rss/news.xml",
        "정치": "https://www.yna.co.kr/rss/politics.xml",
        "경제": "https://www.yna.co.kr/rss/economy.xml",
        "사회": "https://www.yna.co.kr/rss/society.xml",
        "국제": "https://www.yna.co.kr/rss/international.xml",
        "문화": "https://www.yna.co.kr/rss/culture.xml",
    },

    "BBC": {
        "Top": "https://feeds.bbci.co.uk/news/rss.xml",
        "World": "https://feeds.bbci.co.uk/news/world/rss.xml",
        "Business": "https://feeds.bbci.co.uk/news/business/rss.xml",
        "Technology": "https://feeds.bbci.co.uk/news/technology/rss.xml",
        "Science": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
    },

    "New York Times": {
        "Home": "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml",
        "World": "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
        "US": "https://rss.nytimes.com/services/xml/rss/nyt/US.xml",
        "Business": "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml",
        "Technology": "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml",
    },

    "The Guardian": {
        "World": "https://www.theguardian.com/world/rss",
        "US": "https://www.theguardian.com/us-news/rss",
        "Politics": "https://www.theguardian.com/politics/rss",
        "Business": "https://www.theguardian.com/business/rss",
        "Technology": "https://www.theguardian.com/technology/rss",
    },

    "Le Monde": {
        "English": "https://www.lemonde.fr/en/rss/une.xml",
        "International": "https://www.lemonde.fr/en/international/rss_full.xml",
        "Politics": "https://www.lemonde.fr/en/politics/rss_full.xml",
        "Economy": "https://www.lemonde.fr/en/economy/rss_full.xml",
    },

    "NHK": {
        "주요뉴스": "https://www3.nhk.or.jp/rss/news/cat0.xml",
        "사회": "https://www3.nhk.or.jp/rss/news/cat1.xml",
        "정치": "https://www3.nhk.or.jp/rss/news/cat4.xml",
        "경제": "https://www3.nhk.or.jp/rss/news/cat5.xml",
        "국제": "https://www3.nhk.or.jp/rss/news/cat6.xml",
    },

    "KBS World": {
        "국내": "http://world.kbs.co.kr/rss/rss_news.htm?lang=e&id=Dm",
        "국제": "http://world.kbs.co.kr/rss/rss_news.htm?lang=e&id=In",
        "문화": "http://world.kbs.co.kr/rss/rss_news.htm?lang=e&id=Cu",
        "경제": "http://world.kbs.co.kr/rss/rss_news.htm?lang=e&id=Ec",
    },

    "Reuters via Google News": {
        "Top": "https://news.google.com/rss/search?q=site:reuters.com&hl=en-US&gl=US&ceid=US:en",
        "World": "https://news.google.com/rss/search?q=site:reuters.com+world&hl=en-US&gl=US&ceid=US:en",
        "Business": "https://news.google.com/rss/search?q=site:reuters.com+business&hl=en-US&gl=US&ceid=US:en",
        "Technology": "https://news.google.com/rss/search?q=site:reuters.com+technology&hl=en-US&gl=US&ceid=US:en",
        "Korea": "https://news.google.com/rss/search?q=site:reuters.com+korea&hl=en-US&gl=US&ceid=US:en",
    },

    "AP": {
        "Top": "https://apnews.com/index.rss",
    },

    "AP via Google News": {
        "Top": "https://news.google.com/rss/search?q=site:apnews.com&hl=en-US&gl=US&ceid=US:en",
        "World": "https://news.google.com/rss/search?q=site:apnews.com+world&hl=en-US&gl=US&ceid=US:en",
        "Politics": "https://news.google.com/rss/search?q=site:apnews.com+politics&hl=en-US&gl=US&ceid=US:en",
        "Business": "https://news.google.com/rss/search?q=site:apnews.com+business&hl=en-US&gl=US&ceid=US:en",
        "Technology": "https://news.google.com/rss/search?q=site:apnews.com+technology&hl=en-US&gl=US&ceid=US:en",
    },

    "CNN via Google News": {
        "Top": "https://news.google.com/rss/search?q=site:cnn.com&hl=en-US&gl=US&ceid=US:en",
        "World": "https://news.google.com/rss/search?q=site:cnn.com+world&hl=en-US&gl=US&ceid=US:en",
        "Politics": "https://news.google.com/rss/search?q=site:cnn.com+politics&hl=en-US&gl=US&ceid=US:en",
        "Business": "https://news.google.com/rss/search?q=site:cnn.com+business&hl=en-US&gl=US&ceid=US:en",
    },

    "뉴스1": {
        "전체": "https://www.news1.kr/rss/all.xml",
        "정치": "https://www.news1.kr/rss/politics.xml",
        "경제": "https://www.news1.kr/rss/economy.xml",
        "사회": "https://www.news1.kr/rss/society.xml",
        "국제": "https://www.news1.kr/rss/world.xml",
    },

    "뉴시스": {
        "전체": "https://www.newsis.com/RSS/all.xml",
    },

    "경향신문": {
        "전체": "https://www.khan.co.kr/rss/rssdata/total_news.xml",
        "정치": "https://www.khan.co.kr/rss/rssdata/politic_news.xml",
        "경제": "https://www.khan.co.kr/rss/rssdata/economy_news.xml",
        "사회": "https://www.khan.co.kr/rss/rssdata/society_news.xml",
        "국제": "https://www.khan.co.kr/rss/rssdata/kh_world.xml",
        "문화": "https://www.khan.co.kr/rss/rssdata/culture_news.xml",
    },

    "동아일보": {
        "전체": "https://rss.donga.com/total.xml",
        "정치": "https://rss.donga.com/politics.xml",
        "사회": "https://rss.donga.com/national.xml",
        "경제": "https://rss.donga.com/economy.xml",
        "국제": "https://rss.donga.com/international.xml",
        "사설칼럼": "https://rss.donga.com/editorials.xml",
        "문화연예": "https://rss.donga.com/culture.xml",
        "스포츠": "https://rss.donga.com/sports.xml",
    },

    "조선일보 via Google": {
        "정치": "https://news.google.com/rss/search?q=site:chosun.com+정치&hl=ko&gl=KR&ceid=KR:ko",
        "경제": "https://news.google.com/rss/search?q=site:chosun.com+경제&hl=ko&gl=KR&ceid=KR:ko",
        "국제": "https://news.google.com/rss/search?q=site:chosun.com+국제&hl=ko&gl=KR&ceid=KR:ko",
    },

    "중앙일보 via Google": {
        "정치": "https://news.google.com/rss/search?q=site:joongang.co.kr+정치&hl=ko&gl=KR&ceid=KR:ko",
        "경제": "https://news.google.com/rss/search?q=site:joongang.co.kr+경제&hl=ko&gl=KR&ceid=KR:ko",
        "국제": "https://news.google.com/rss/search?q=site:joongang.co.kr+국제&hl=ko&gl=KR&ceid=KR:ko",
    },

    "한겨레": {
        "전체": "https://www.hani.co.kr/rss/",
        "정치": "https://www.hani.co.kr/rss/politics/",
        "경제": "https://www.hani.co.kr/rss/economy/",
        "사회": "https://www.hani.co.kr/rss/society/",
        "국제": "https://www.hani.co.kr/rss/international/",
        "문화": "https://www.hani.co.kr/rss/culture/",
    },

    "한국일보 via Google": {
        "정치": "https://news.google.com/rss/search?q=site:hankookilbo.com+정치&hl=ko&gl=KR&ceid=KR:ko",
        "경제": "https://news.google.com/rss/search?q=site:hankookilbo.com+경제&hl=ko&gl=KR&ceid=KR:ko",
        "국제": "https://news.google.com/rss/search?q=site:hankookilbo.com+국제&hl=ko&gl=KR&ceid=KR:ko",
    },
}  # ← v1.1: 원본에서 누락되어 SyntaxError를 일으킨 닫는 괄호


def _init_rss_cache() -> None:
    """
    Streamlit rerun 대비: 마지막 RSS 결과를 캐시해둠
    """
    if "rss_last_ws_text" not in st.session_state:
        st.session_state.rss_last_ws_text = None
    if "rss_last_buffer" not in st.session_state:
        st.session_state.rss_last_buffer = []
    if "rss_last_info" not in st.session_state:
        st.session_state.rss_last_info = ""
    if "rss_last_preview" not in st.session_state:
        st.session_state.rss_last_preview = []


def clear_rss_cache() -> None:
    st.session_state.rss_last_ws_text = None
    st.session_state.rss_last_buffer = []
    st.session_state.rss_last_info = ""
    st.session_state.rss_last_preview = []


def _render_preview(preview: List[Dict]) -> None:
    """캐시된 미리보기(상위 5개) 표시"""
    if not preview:
        return
    with st.expander("미리보기(상위 5개)", expanded=True):
        for it in preview:
            st.markdown(f"**{it.get('title', '')}**")
            if it.get("published"):
                st.caption(f"일시: {it['published']}")
            if it.get("link"):
                st.write(it["link"])
            summary = it.get("summary", "")
            if summary:
                st.write(summary[:400] + ("..." if len(summary) > 400 else ""))
            st.divider()


def render_rss_panel() -> Tuple[Optional[str], List[Dict]]:
    """
    RSS 패널을 렌더링하고,
    - workspace에 추가할 텍스트(str) 1개 (없으면 None)
    - buffer_items(list[dict]) (없으면 [])를 반환

    중요:
    - 'RSS 불러오기' 클릭 후 rerun이 일어나도,
      st.session_state.rss_last_* 캐시를 통해 값이 유지됨.
    """
    st.subheader("📰 RSS 수집")

    _init_rss_cache()

    if feedparser is None:
        st.error("feedparser가 필요합니다. 로컬에서는 `pip install feedparser`를 실행하고 "
                 "Cloud에서는 requirements.txt에 feedparser를 추가하세요.")
        return st.session_state.rss_last_ws_text, st.session_state.rss_last_buffer

    top_row = st.columns([2, 2, 1, 1])
    with top_row[0]:
        provider = st.selectbox("제공처", list(DEFAULT_FEEDS.keys()), index=0,
                                key="rss_provider")
    with top_row[1]:
        # 제공처마다 key를 달리해 카테고리 목록이 바뀌어도 이전 선택값과 충돌하지 않게 함
        category = st.selectbox("카테고리", list(DEFAULT_FEEDS[provider].keys()), index=0,
                                key=f"rss_category_{provider}")
    with top_row[2]:
        limit = st.number_input("개수", min_value=5, max_value=50, value=10, step=5,
                                key="rss_limit")
    with top_row[3]:
        if st.button("RSS 캐시 비우기", use_container_width=True, key="rss_clear_btn"):
            clear_rss_cache()
            st.success("RSS 캐시를 비웠습니다.")
            st.rerun()

    feed_url = DEFAULT_FEEDS[provider][category]
    st.caption(f"RSS URL: {feed_url}")

    with st.expander("직접 RSS URL 입력(선택)"):
        custom_url = st.text_input("RSS URL", value="", key="rss_custom_url")
        custom_source = st.text_input("출처명", value="Custom RSS", key="rss_custom_source")
        use_custom = st.checkbox("직접 입력 URL 사용", value=False, key="rss_use_custom")
        if use_custom and custom_url.strip():
            feed_url = custom_url.strip()
            provider = (custom_source.strip() or "Custom RSS")
            category = "Custom"

    do_fetch = st.button("RSS 불러오기", use_container_width=True, key="rss_fetch_btn")

    # 새로 불러오지 않으면 "마지막 캐시"를 그대로 반환 (미리보기도 유지)
    if not do_fetch:
        if st.session_state.rss_last_info:
            st.success(st.session_state.rss_last_info)
            st.info("수집된 항목은 아래 미리보기로 확인한 뒤, Workspace/Buffer에 반영하세요.")
            _render_preview(st.session_state.rss_last_preview)
        return st.session_state.rss_last_ws_text, st.session_state.rss_last_buffer

    # RSS 불러오기 실행
    try:
        with st.spinner("RSS 파싱 중..."):
            items = fetch_rss_items(feed_url, source_name=provider, limit=int(limit))
    except Exception as e:
        st.error(f"RSS 수집 실패: {e}")
        return st.session_state.rss_last_ws_text, st.session_state.rss_last_buffer

    if not items:
        st.warning("가져온 항목이 없습니다.")
        return st.session_state.rss_last_ws_text, st.session_state.rss_last_buffer

    heading = f"{provider} RSS 수집({category})"
    ws_text = _items_to_workspace_text(items, heading=heading)
    buffer_items = _items_to_buffer(items)

    # 캐시 저장(핵심)
    st.session_state.rss_last_ws_text = ws_text
    st.session_state.rss_last_buffer = buffer_items
    st.session_state.rss_last_preview = [asdict(it) for it in items[:5]]
    st.session_state.rss_last_info = (
        f"{provider}/{category} - {len(items)}건 (수집: {items[0].fetched_at})"
    )

    st.success(st.session_state.rss_last_info)
    st.info("수집된 항목은 아래 미리보기로 확인한 뒤, Workspace/Buffer에 반영하세요.")
    _render_preview(st.session_state.rss_last_preview)

    return ws_text, buffer_items