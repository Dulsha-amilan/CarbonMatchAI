"""Visual theme, global CSS, and reusable UI primitives for CarbonMatchAI."""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any

import streamlit as st

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "logo.jpg"


def esc(value: Any) -> str:
    """HTML-escape any value for safe inline rendering."""
    return html.escape(str(value), quote=True)


def badge_html(text: str, tone: str = "neutral") -> str:
    """Render a pill-shaped status badge with a subtle indicator dot."""
    palettes = {
        "success": ("#ECFDF5", "#065F46", "#A7F3D0", "#10B981"),
        "warning": ("#FFFBEB", "#92400E", "#FDE68A", "#F59E0B"),
        "error": ("#FEF2F2", "#991B1B", "#FECACA", "#EF4444"),
        "info": ("#F0F9FF", "#075985", "#BAE6FD", "#0EA5E9"),
        "neutral": ("#F8FAFC", "#334155", "#E2E8F0", "#94A3B8"),
    }
    bg, fg, border, dot = palettes.get(tone, palettes["neutral"])
    return (
        f'<span style="display:inline-flex;align-items:center;gap:6px;padding:3px 10px;'
        f'border-radius:999px;font-size:12px;font-weight:600;line-height:1.2;'
        f'background:{bg};color:{fg};border:1px solid {border};">'
        f'<span style="width:6px;height:6px;border-radius:999px;background:{dot};flex-shrink:0;"></span>'
        f"{esc(text)}</span>"
    )


def render_page_kicker(kicker: str) -> None:
    """Render a subtle uppercase section kicker above the page title."""
    st.markdown(
        f'<div style="font-size:11px;font-weight:700;text-transform:uppercase;'
        f'letter-spacing:0.08em;color:#059669;margin-bottom:-8px;">'
        f"{esc(kicker)}</div>",
        unsafe_allow_html=True,
    )


_EMPTY_STATE_SVGS: dict[str, str] = {
    "model": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#059669" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/></svg>',
    "review": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#059669" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 11l3 3L22 4"/><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"/></svg>',
    "results": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#059669" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/></svg>',
    "history": '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#059669" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>',
}


def render_empty_state(icon_key: str, title: str, message: str) -> None:
    """Render a clean, light-themed empty-state card with a crisp vector icon."""
    svg = _EMPTY_STATE_SVGS.get(icon_key, _EMPTY_STATE_SVGS["model"])
    st.markdown(
        f"""
        <div style="padding:18px 20px;border-radius:12px;background:linear-gradient(135deg,#F8FAFC 0%,#F0FDF4 100%);border:1px dashed #CBD5E1;display:flex;align-items:flex-start;gap:14px;margin:6px 0;">
            <div style="width:40px;height:40px;border-radius:10px;background:#ECFDF5;border:1px solid #A7F3D0;display:flex;align-items:center;justify-content:center;flex-shrink:0;">{svg}</div>
            <div>
                <div style="font-size:14px;font-weight:700;color:#0F172A;line-height:1.3;">{esc(title)}</div>
                <div style="font-size:13px;color:#475569;margin-top:3px;line-height:1.45;">{esc(message)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_sidebar_brand() -> None:
    """Render the branded CarbonMatchAI header card in the sidebar."""
    if LOGO_PATH.exists():
        b64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
        logo_html = (
            f'<img src="data:image/jpeg;base64,{b64}" alt="CarbonMatchAI" '
            'style="width:38px;height:38px;border-radius:10px;object-fit:cover;'
            'border:1px solid rgba(255,255,255,0.28);box-shadow:0 2px 8px rgba(0,0,0,0.18);flex-shrink:0;" />'
        )
    else:
        logo_svg = (
            '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" '
            'stroke="#FFFFFF" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M12 2L2 7l10 5 10-5-10-5z"/>'
            '<path d="M2 17l10 5 10-5"/>'
            '<path d="M2 12l10 5 10-5"/>'
            '</svg>'
        )
        logo_html = (
            '<div style="width:38px;height:38px;border-radius:10px;'
            'background:rgba(255,255,255,0.14);border:1px solid rgba(255,255,255,0.25);'
            f'display:flex;align-items:center;justify-content:center;flex-shrink:0;">{logo_svg}</div>'
        )
    st.sidebar.markdown(
        f"""
        <div style="padding:14px 14px;border-radius:12px;background:linear-gradient(135deg,#064E3B 0%,#059669 100%);color:#FFFFFF;margin-bottom:10px;box-shadow:0 6px 16px rgba(5,150,105,0.22);">
            <div style="display:flex;align-items:center;gap:11px;">
                {logo_html}
                <div style="min-width:0;">
                    <div style="font-size:15.5px;font-weight:800;color:#FFFFFF;letter-spacing:-0.02em;line-height:1.15;">CarbonMatchAI</div>
                    <div style="font-size:11px;color:#D1FAE5;margin-top:2px;font-weight:500;">Embodied Carbon Platform</div>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def inject_global_styles() -> None:
    """Inject the global Emerald & Slate design system CSS."""
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@600;700;800&display=swap');

        :root {
            color-scheme: light;
            --cm-primary: #059669;
            --cm-primary-dark: #065F46;
            --cm-primary-light: #ECFDF5;
            --cm-bg: #F1F5F9;
            --cm-surface: #FFFFFF;
            --cm-surface-subtle: #F8FAFC;
            --cm-border: #E2E8F0;
            --cm-ink: #0F172A;
            --cm-muted: #475569;
        }

        html, body, [class*="css"] {
            font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        }

        h1, h2, h3, [data-testid="stMetricValue"] {
            font-family: "Plus Jakarta Sans", "Inter", -apple-system, BlinkMacSystemFont, sans-serif;
        }

        code, pre, [data-testid="stCode"] {
            font-family: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
        }

        [data-testid="stAppViewContainer"] {
            background: radial-gradient(circle at top right, #ECFDF5 0%, #F1F5F9 42%, #EEF2F6 100%);
            color: var(--cm-ink);
        }

        [data-testid="stMain"] {
            background: transparent;
            color: var(--cm-ink);
            overflow-y: auto !important;
            scrollbar-gutter: stable;
            scrollbar-width: auto;
            scrollbar-color: #94A3B8 #E2E8F0;
        }

        [data-testid="stMain"]::-webkit-scrollbar {
            width: 10px;
            height: 10px;
        }
        [data-testid="stMain"]::-webkit-scrollbar-track {
            background: #E2E8F0;
        }
        [data-testid="stMain"]::-webkit-scrollbar-thumb {
            background: #94A3B8;
            border-radius: 5px;
        }
        [data-testid="stMain"]::-webkit-scrollbar-thumb:hover {
            background: #64748B;
        }

        [data-testid="stExpandSidebarButton"],
        [data-testid="collapsedControl"],
        [data-testid="stSidebarCollapseButton"] button {
            visibility: visible !important;
            color: #0F172A !important;
            background: #FFFFFF !important;
            border: 1px solid #E2E8F0 !important;
            border-radius: 10px !important;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.06) !important;
            transition: all 0.18s ease !important;
        }
        [data-testid="stExpandSidebarButton"]:hover,
        [data-testid="collapsedControl"]:hover,
        [data-testid="stSidebarCollapseButton"] button:hover {
            background: #ECFDF5 !important;
            border-color: #A7F3D0 !important;
            color: #059669 !important;
            box-shadow: 0 4px 12px rgba(5, 150, 105, 0.14) !important;
        }

        /* Sidebar */
        [data-testid="stSidebar"] {
            background: #FFFFFF;
            border-right: 1px solid #E2E8F0;
            box-shadow: 4px 0 24px rgba(15, 23, 42, 0.03);
            transition: min-width 0.25s cubic-bezier(0.4, 0, 0.2, 1),
                        max-width 0.25s cubic-bezier(0.4, 0, 0.2, 1),
                        width 0.25s cubic-bezier(0.4, 0, 0.2, 1),
                        transform 0.25s cubic-bezier(0.4, 0, 0.2, 1) !important;
        }
        [data-testid="stSidebar"][aria-expanded="true"] {
            min-width: 290px !important;
            max-width: 290px !important;
            width: 290px !important;
        }
        [data-testid="stSidebar"][aria-expanded="false"] {
            min-width: 0 !important;
            max-width: 0 !important;
            width: 0 !important;
            border-right: none !important;
            box-shadow: none !important;
            overflow: hidden !important;
        }
        [data-testid="stSidebarHeader"] {
            height: 2.2rem !important;
            min-height: 2.2rem !important;
            padding: 0.35rem 0.75rem 0 0.75rem !important;
            margin-bottom: 0 !important;
        }
        [data-testid="stSidebar"] [data-testid="stSidebarUserContent"] {
            padding: 0.25rem 0.95rem 1.25rem 0.95rem !important;
        }
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
            gap: 0.45rem;
        }
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3,
        [data-testid="stSidebar"] .stCaption {
            color: #475569 !important;
        }
        [data-testid="stSidebar"] hr {
            border-color: #E2E8F0;
            margin: 0.35rem 0;
        }

        /* Main Sheet Container */
        [data-testid="stAppViewBlockContainer"] {
            box-sizing: border-box;
            width: auto;
            max-width: 1160px;
            background: #FFFFFF;
            padding: 1.5rem 1.85rem 2.25rem 1.85rem;
            margin: 0.5rem 1.25rem 1.75rem 1.25rem;
            border: 1px solid #E2E8F0;
            border-top: 4px solid #059669;
            border-radius: 16px;
            box-shadow: 0 12px 32px rgba(15, 23, 42, 0.05), 0 2px 6px rgba(15, 23, 42, 0.03);
        }

        [data-testid="stHeader"] {
            background: transparent;
            height: 2.5rem;
        }
        [data-testid="stToolbar"] { visibility: hidden; }
        #MainMenu, footer { visibility: hidden; }
        [data-testid="stStatusWidget"] { border-radius: 12px; }
        .block-container { padding-top: 0.5rem !important; }

        [data-testid="stAppViewBlockContainer"] h1,
        [data-testid="stAppViewBlockContainer"] h2,
        [data-testid="stAppViewBlockContainer"] h3,
        [data-testid="stAppViewBlockContainer"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stAppViewBlockContainer"] [data-testid="stMarkdownContainer"] li,
        [data-testid="stAppViewBlockContainer"] [data-testid="stWidgetLabel"] p,
        [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {
            color: #0F172A;
        }

        [data-testid="stAlert"] [data-testid="stMarkdownContainer"] p,
        [data-testid="stNotification"] [data-testid="stMarkdownContainer"] p {
            color: inherit !important;
        }

        [data-testid="stHeader"] button,
        [data-testid="stHeader"] svg {
            color: #0F172A !important;
            fill: currentColor;
        }

        /* Card Containers */
        [data-testid="stForm"],
        [data-testid="stVerticalBlockBorderWrapper"] {
            background: #FFFFFF;
            border-radius: 14px;
        }

        [data-testid="stSelectbox"] [data-baseweb="select"] *,
        [data-testid="stMultiSelect"] [data-baseweb="select"] *,
        [data-testid="stNumberInput"] button {
            color: #0F172A;
        }
        [data-testid="stNumberInput"] button {
            background: #F8FAFC !important;
        }

        h1 {
            letter-spacing: -0.025em;
            font-weight: 800;
            font-size: 2rem !important;
            color: #0F172A !important;
            margin-bottom: 0.15rem !important;
        }
        h2, h3 {
            letter-spacing: -0.015em;
            font-weight: 700;
        }
        .stCaption, [data-testid="stCaptionContainer"] {
            color: #64748B !important;
            font-size: 0.92rem !important;
        }

        /* KPI Metric Cards */
        [data-testid="stMetric"] {
            background: linear-gradient(180deg, #FFFFFF 0%, #F8FAFC 100%);
            border: 1px solid #E2E8F0;
            border-left: 4px solid #059669;
            border-radius: 12px;
            padding: 14px 18px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
            transition: transform 0.15s ease, box-shadow 0.15s ease;
        }
        [data-testid="stMetric"]:hover {
            transform: translateY(-1px);
            box-shadow: 0 6px 16px rgba(15, 23, 42, 0.06);
        }
        [data-testid="stMetricLabel"] {
            font-size: 12px;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #64748B !important;
        }
        [data-testid="stMetricValue"] {
            font-size: 1.55rem;
            font-weight: 800;
            color: #0F172A !important;
            font-variant-numeric: tabular-nums;
        }

        /* Buttons */
        div.stButton > button,
        [data-testid="stFormSubmitButton"] > button,
        [data-testid="stDownloadButton"] > button {
            border-radius: 10px;
            min-height: 42px;
            font-weight: 600;
            background: #FFFFFF;
            color: #0F172A;
            border: 1px solid #CBD5E1;
            transition: all 0.16s ease;
        }
        div.stButton > button *,
        [data-testid="stFormSubmitButton"] > button *,
        [data-testid="stDownloadButton"] > button * {
            color: inherit !important;
        }
        div.stButton > button:hover,
        [data-testid="stFormSubmitButton"] > button:hover,
        [data-testid="stDownloadButton"] > button:hover {
            background: #F8FAFC;
            border-color: #059669;
            color: #065F46;
            box-shadow: 0 2px 8px rgba(5, 150, 105, 0.08);
        }

        div.stButton > button[kind="primary"],
        div.stButton > button[data-testid="stBaseButton-primary"],
        [data-testid="stFormSubmitButton"] > button[kind="primary"],
        [data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"] {
            background: linear-gradient(135deg, #059669 0%, #047857 100%);
            border-color: #047857;
            color: #FFFFFF;
            box-shadow: 0 4px 12px rgba(5, 150, 105, 0.24);
        }
        div.stButton > button[kind="primary"] *,
        div.stButton > button[data-testid="stBaseButton-primary"] *,
        [data-testid="stFormSubmitButton"] > button[kind="primary"] *,
        [data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"] * {
            color: #FFFFFF !important;
        }
        div.stButton > button[kind="primary"]:hover,
        div.stButton > button[data-testid="stBaseButton-primary"]:hover,
        [data-testid="stFormSubmitButton"] > button[kind="primary"]:hover,
        [data-testid="stFormSubmitButton"] > button[data-testid="stBaseButton-primaryFormSubmit"]:hover {
            background: linear-gradient(135deg, #047857 0%, #065F46 100%);
            border-color: #065F46;
            color: #FFFFFF;
            box-shadow: 0 6px 16px rgba(5, 150, 105, 0.32);
        }

        div.stButton > button:disabled,
        [data-testid="stFormSubmitButton"] > button:disabled,
        [data-testid="stDownloadButton"] > button:disabled {
            background: #E2E8F0 !important;
            border-color: #CBD5E1 !important;
            color: #64748B !important;
            box-shadow: none !important;
            opacity: 0.78;
        }

        /* Expanders & Status */
        [data-testid="stExpander"],
        [data-testid="stStatusWidget"] {
            background: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-radius: 12px;
            color: #0F172A;
        }
        [data-testid="stExpander"] summary,
        [data-testid="stExpander"] summary *,
        [data-testid="stStatusWidget"] summary,
        [data-testid="stStatusWidget"] summary * {
            color: #0F172A !important;
        }

        /* Tabs */
        [data-baseweb="tab-list"] {
            gap: 6px;
            border-bottom: 1px solid #E2E8F0;
            padding-bottom: 2px;
        }
        [data-baseweb="tab-list"] button {
            color: #475569 !important;
            font-weight: 600;
            border-radius: 8px 8px 0 0;
            padding: 8px 14px;
        }
        [data-baseweb="tab-list"] button[aria-selected="true"] {
            color: #059669 !important;
            background: #ECFDF5;
        }
        [data-baseweb="tab-highlight"] {
            background-color: #059669 !important;
        }

        /* Popovers & Tags */
        [data-baseweb="popover"],
        [data-baseweb="menu"],
        [role="listbox"] {
            background: #FFFFFF !important;
            color: #0F172A !important;
        }
        [role="option"],
        [role="option"] * {
            color: #0F172A !important;
        }
        [data-baseweb="tag"] {
            background: #ECFDF5 !important;
            border: 1px solid #A7F3D0 !important;
            color: #065F46 !important;
        }
        [data-baseweb="tag"] * {
            color: #065F46 !important;
        }

        /* Sidebar Navigation */
        [data-testid="stSidebar"] div.stButton {
            margin-bottom: 0;
        }
        [data-testid="stSidebar"] div.stButton > button {
            display: flex !important;
            align-items: center !important;
            justify-content: flex-start !important;
            text-align: left !important;
            gap: 8px;
            width: 100%;
            white-space: nowrap !important;
            border: 1px solid #E2E8F0;
            background: #F8FAFC;
            color: #1E293B;
            height: auto;
            min-height: 40px;
            line-height: 1.25;
            padding: 0.5rem 0.85rem;
            font-size: 13.5px;
            font-weight: 600;
            border-radius: 10px;
            transition: all 0.15s ease;
        }
        [data-testid="stSidebar"] div.stButton > button > div {
            display: flex !important;
            align-items: center !important;
            justify-content: flex-start !important;
            gap: 8px;
            width: 100%;
            white-space: nowrap !important;
        }
        [data-testid="stSidebar"] div.stButton > button p {
            white-space: nowrap !important;
            overflow: hidden;
            text-overflow: ellipsis;
            margin: 0;
        }
        [data-testid="stSidebar"] div.stButton > button * { color: inherit !important; }
        [data-testid="stSidebar"] div.stButton > button:hover {
            background: #F1F5F9;
            color: #0F172A;
            border-color: #E2E8F0;
            box-shadow: none;
        }
        [data-testid="stSidebar"] div.stButton > button[kind="primary"] {
            background: linear-gradient(135deg, #059669 0%, #047857 100%);
            color: #FFFFFF;
            border-color: #047857;
            box-shadow: 0 4px 12px rgba(5, 150, 105, 0.22);
        }
        [data-testid="stSidebar"] div.stButton > button[kind="primary"] * { color: #FFFFFF !important; }
        [data-testid="stSidebar"] div.stButton > button[kind="primary"]:hover {
            background: linear-gradient(135deg, #047857 0%, #065F46 100%);
            color: #FFFFFF;
        }

        /* Form Inputs */
        [data-testid="stSelectbox"] [data-baseweb="select"] > div,
        [data-testid="stMultiSelect"] [data-baseweb="select"] > div,
        [data-testid="stTextInput"] input,
        [data-testid="stNumberInput"] input {
            background: #FFFFFF;
            color: #0F172A;
            border-color: #CBD5E1;
            border-radius: 9px;
        }

        /* File Uploader Dropzone */
        [data-testid="stFileUploader"] section {
            background: #F8FAFC;
            border: 2px dashed #CBD5E1;
            border-radius: 14px;
            color: #0F172A;
            padding: 1.25rem;
            transition: border-color 0.15s ease, background 0.15s ease;
        }
        [data-testid="stFileUploader"] section:hover {
            border-color: #059669;
            background: #F0FDF4;
        }
        [data-testid="stFileUploader"] section button {
            background: #FFFFFF;
            color: #059669;
            border: 1px solid #A7F3D0;
            border-radius: 8px;
            font-weight: 600;
        }
        [data-testid="stFileUploader"] section * {
            color: #0F172A;
        }

        [data-testid="stNotification"] {
            border-radius: 10px;
        }
        [data-baseweb="checkbox"] span {
            color: #0F172A;
        }
        [data-testid="stDataFrame"] {
            border-radius: 12px;
            overflow: hidden;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
