# app_text.py
from __future__ import annotations

from typing import Dict, List, Optional, Tuple
import datetime as dt
import os
import streamlit as st

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

try:
    from openai import OpenAI
except Exception:
    OpenAI = None

def _now_iso() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

def _init_cache() -> None:
    if "text_title" not in st.session_state:
        st.session_state.text_title = ""
    if "text_body" not in st.session_state:
        st.session_state.text_body = ""
    if "text_last_buffer" not in st.session_state:
        st.session_state.text_last_buffer = []
    if "text_last_ai_draft" not in st.session_state:
        st.session_state.text_last_ai_draft = ""
    if "text_last_info" not in st.session_state:
        st.session_state.text_last_info = ""

def clear_text_cache() -> None:
    st.session_state.text_last_buffer = []
    st.session_state.text_last_ai_draft = ""
    st.session_state.text_last_info = ""

def make_buffer_item(title: str, body: str) -> Dict:
    ts = _now_iso()
    title = (title or "").strip() or "텍스트 입력"
    body = (body or "").strip()

    return {
        "type": "text_input",
        "title": title,
        "text": body,
        "meta": {
            "source": "text",
            "created_at": ts,
            "char_len": len(body),
        },
    }

def generate_ai_draft(title: str, body: str) -> str:
    api_key = os.getenv("OPENAI_API_KEY")

    if OpenAI is None:
        return "[AI 오류]\nopenai 패키지가 설치되어 있지 않습니다.\n\n터미널에서 다음 명령을 실행하세요.\npython -m pip install openai"

    if not api_key:
        return "[AI 오류]\nOPENAI_API_KEY가 설정되어 있지 않습니다.\n.env 파일을 확인하세요."

    client = OpenAI(api_key=api_key)

    title = (title or "").strip()
    body = (body or "").strip()

    system_prompt = """
너는 일반 독자를 위한 설명 기사를 쓰는 기자다.
독자가 자신에게 어떤 변화가 생기는지 이해할 수 있도록 쉽게 설명한다.
날짜, 대상, 금액, 조건은 제공된 자료에 근거해 정확히 쓴다.
자료에 답이 없는 질문은 '제공된 자료에서 확인되지 않음'이라고 밝힌다.
""".strip()

    user_prompt = f"""
다음 자료를 바탕으로 독자 문답 기사를 작성해줘.

[자료 제목]
{title if title else "제목 없음"}

[자료 본문]
{body}

[작성 요구]
1. 첫 줄에 기사 제목을 쓰고, 이어서 무엇이 달라지는지 한 문장으로 설명해줘.
2. 독자가 궁금해할 질문 3~5개를 골라 Q&A 형식으로 작성해줘.
3. 자료에 해당 내용이 있으면 적용 대상, 시행 시점, 신청 방법을 우선 다뤄줘.
4. 각 답변은 쉬운 말로 1~3문장 이내로 작성해줘.
""".strip()   

    try:
        response = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            temperature=0.3,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )

        return response.choices[0].message.content or ""

    except Exception as e:
        return f"[AI 오류]\n{e}"


def render_text_panel() -> Tuple[List[Dict], str]:
    _init_cache()

    st.subheader("📝 텍스트 입력")

    title = st.text_input("제목(선택)", key="text_title")

    body = st.text_area(
        "텍스트 본문(붙여넣기/직접 입력)",
        key="text_body",
        height=260,
    )

    col1, col2 = st.columns(2)

    with col1:
        do_generate = st.button(
            "AI Draft 생성",
            use_container_width=True,
            key="text_generate_ai",
        )

    with col2:
        if st.button(
            "텍스트 캐시 비우기",
            use_container_width=True,
            key="text_clear_cache",
        ):
            clear_text_cache()
            st.success("텍스트 캐시를 비웠습니다.")
            st.rerun()

    if do_generate:
        if not (body or "").strip():
            st.error("본문이 비어 있습니다.")
            return st.session_state.text_last_buffer, st.session_state.text_last_ai_draft

        buffer_item = make_buffer_item(title, body)
        ai_draft = generate_ai_draft(title, body)

        st.session_state.text_last_buffer = [buffer_item]
        st.session_state.text_last_ai_draft = ai_draft
        st.session_state.text_last_info = f"AI Draft 생성 완료: {_now_iso()}"

    if st.session_state.text_last_info:
        st.success(st.session_state.text_last_info)

    if st.session_state.text_last_ai_draft:
        st.markdown("### AI Draft 미리보기")
        st.text_area(
            "생성 결과",
            value=st.session_state.text_last_ai_draft,
            height=300,
            key="text_ai_preview",
        )

    return st.session_state.text_last_buffer, st.session_state.text_last_ai_draft