"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: SISTEMA DE DISEÑO STITCH (CORPORATE INDUSTRIAL SGC)
=============================================================================
Implementa fielmente los tokens de DESIGN.md (Stitch Export):
  - Primary Sidebar: #001e40 | Primary Container: #003366 | Primary Fixed: #d5e3ff
  - Surface / Lienzo: #f8f9ff | Cards: #ffffff | Surface Low: #eff4ff
  - Secondary / Crítico: #ac3231 | Secondary Fixed: #ffdad7
  - Tertiary / Terminal: #111f2e | Tertiary Container: #273444
  - Tipografías: Montserrat (600, 700, 800) + Inter (400, 500, 600, 700)
  - Iconografía: Material Symbols Outlined
  - Blindaje Anti-XSS: todo texto dinámico pasa por html.escape()
=============================================================================
"""

import os
import re
import html
import base64
from typing import Optional, Dict, List
import streamlit as st

from config_sgc import (
    DIRECTORIO_PROYECTO,
    NIVELES_INTELIGENCIA_SGC as NIVELES_INTELIGENCIA_SGC,
    NIVEL_INTELIGENCIA_DEFAULT as NIVEL_INTELIGENCIA_DEFAULT,
    etiqueta_nivel_inteligencia as etiqueta_nivel_inteligencia,
    sanitizar_referencias_motor as sanitizar_referencias_motor,
)
from interfaz.mascota import html_mascota_pipeline

DIRECTORIO_INTERFAZ = os.path.dirname(os.path.abspath(__file__))

RUTA_LOGO_CANDIDATOS = [
    os.path.join(DIRECTORIO_PROYECTO, "logo_empresa.png"),
    os.path.join(os.path.dirname(DIRECTORIO_PROYECTO), "assistant_rag", "logo_empresa.png"),
    os.path.join(DIRECTORIO_INTERFAZ, "assets", "emblema_empresa.png"),
]

RUTA_EMBLEMA_STITCH = os.path.join(DIRECTORIO_INTERFAZ, "assets", "emblema_empresa.png")


def localizar_logo_corporativo() -> Optional[str]:
    for ruta in RUTA_LOGO_CANDIDATOS:
        if os.path.isfile(ruta):
            return ruta
    return None


@st.cache_data(show_spinner=False)
def _leer_imagen_base64_cacheada(ruta_efectiva: str, mtime_ns: int) -> Optional[str]:
    try:
        with open(ruta_efectiva, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None


def obtener_logo_base64(ruta: Optional[str] = None) -> Optional[str]:
    ruta_efectiva = ruta or localizar_logo_corporativo()
    if not ruta_efectiva or not os.path.isfile(ruta_efectiva):
        return None
    try:
        return _leer_imagen_base64_cacheada(ruta_efectiva, os.stat(ruta_efectiva).st_mtime_ns)
    except Exception:
        return None


def obtener_emblema_base64() -> Optional[str]:
    if os.path.isfile(RUTA_EMBLEMA_STITCH):
        return obtener_logo_base64(RUTA_EMBLEMA_STITCH)
    return obtener_logo_base64()


CSS_FABRICA_SGC = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Montserrat:wght@600;700;800&display=swap');
    @import url('https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..48,100..700,0..1,-50..200');

    :root {
        --sgc-surface: #f8f9ff;
        --sgc-card: #ffffff;
        --sgc-surface-low: #eff4ff;
        --sgc-surface-mid: #e5eeff;
        --sgc-surface-high: #dce9ff;
        --sgc-primary: #001e40;
        --sgc-primary-container: #003366;
        --sgc-primary-fixed: #d5e3ff;
        --sgc-on-surface: #001c37;
        --sgc-muted: #43474f;
        --sgc-outline: #c3c6d1;
        --sgc-secondary: #ac3231;
        --sgc-secondary-fixed: #ffdad7;
        --sgc-tertiary: #111f2e;
        --sgc-tertiary-container: #273444;
    }

    html, body, .stApp {
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif !important;
        background-color: var(--sgc-surface) !important;
        color: var(--sgc-on-surface) !important;
    }

    h1, h2, h3, h4, .sgc-font-display {
        font-family: 'Montserrat', sans-serif !important;
        color: var(--sgc-on-surface);
    }

    .ms-icon {
        font-family: 'Material Symbols Outlined';
        font-weight: normal;
        font-style: normal;
        font-size: 20px;
        line-height: 1;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        vertical-align: middle;
        user-select: none;
    }

    /* Limpieza cromática de barra nativa Streamlit */
    #MainMenu {visibility: hidden !important;}
    footer {visibility: hidden !important;}
    div[data-testid="stDecoration"] {display: none !important;}
    .stAppDeployButton, [data-testid="stAppDeployButton"] {display: none !important;}
    header[data-testid="stHeader"] {
        background: transparent !important;
        height: 2.2rem !important;
    }

    .block-container {
        padding-top: 2.5rem !important;
        padding-bottom: 3rem !important;
        padding-left: 2rem !important;
        padding-right: 2rem !important;
        max-width: 1460px !important;
    }

    /* ================= SIDEBAR STITCH (#001e40) ================= */
    section[data-testid="stSidebar"] {
        background-color: #001e40 !important;
        border-right: 1px solid rgba(255, 255, 255, 0.08) !important;
    }

    section[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] p,
    section[data-testid="stSidebar"] label {
        color: #eaf1ff !important;
    }

    .stitch-brand-pill {
        background-color: #ffffff;
        border-radius: 12px;
        padding: 10px 14px;
        display: flex;
        align-items: center;
        gap: 11px;
        box-shadow: 0 2px 10px rgba(0, 0, 0, 0.18);
        margin-bottom: 18px;
    }

    .stitch-brand-pill img {
        width: 34px;
        height: 34px;
        border-radius: 50%;
        object-fit: contain;
        flex-shrink: 0;
    }

    .stitch-brand-pill-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.96rem;
        font-weight: 700;
        color: #001c37 !important;
        line-height: 1.15;
    }

    .stitch-brand-pill-sub {
        font-size: 0.68rem;
        font-weight: 600;
        color: #3a5f94 !important;
        letter-spacing: 0.03em;
        text-transform: uppercase;
    }

    /* Radio de navegación en Sidebar estilo menú Stitch */
    section[data-testid="stSidebar"] div[role="radiogroup"] {
        gap: 6px !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label {
        background-color: transparent !important;
        border-radius: 9px !important;
        padding: 9px 12px !important;
        margin: 0 !important;
        transition: all 0.16s ease !important;
        border: 1px solid transparent !important;
        cursor: pointer !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
        background-color: rgba(0, 51, 102, 0.65) !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label[data-checked="true"],
    section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) {
        background-color: #003366 !important;
        border: 1px solid rgba(167, 200, 255, 0.25) !important;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label > div:first-child,
    section[data-testid="stSidebar"] div[data-baseweb="radio"] > div:first-child {
        display: none !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label p {
        font-size: 0.88rem !important;
        font-weight: 600 !important;
        color: #d5e3ff !important;
    }

    section[data-testid="stSidebar"] div[role="radiogroup"] > label:has(input:checked) p {
        color: #ffffff !important;
    }

    /* Bloques inferiores del Sidebar (#273444) */
    .stitch-sidebar-box {
        background-color: #273444;
        border-radius: 12px;
        padding: 12px 14px;
        margin-top: 12px;
        border: 1px solid rgba(255, 255, 255, 0.06);
    }

    .stitch-sidebar-label {
        font-size: 0.68rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #8f9cb0 !important;
        margin-bottom: 8px;
    }

    .stitch-status-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        font-size: 0.77rem;
        padding: 3.5px 0;
        color: #eaf1ff;
    }

    .stitch-status-val {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        color: #a7c8ff;
        font-weight: 600;
        font-size: 0.75rem;
    }

    .stitch-dot {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background-color: #a7c8ff;
        display: inline-block;
    }

    .stitch-dot-green {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background-color: #34d399;
        display: inline-block;
    }

    section[data-testid="stSidebar"] div[data-baseweb="select"] > div {
        background-color: #111f2e !important;
        border-color: rgba(167, 200, 255, 0.2) !important;
        color: #ffffff !important;
        border-radius: 8px !important;
    }

    section[data-testid="stSidebar"] div[data-baseweb="select"] * {
        color: #ffffff !important;
    }

    /* ================= MARCA DE AGUA CORPORATIVA ================= */
    .stitch-watermark {
        position: fixed;
        inset: 0;
        left: 240px;
        pointer-events: none;
        display: flex;
        align-items: center;
        justify-content: center;
        z-index: 0;
        opacity: 0.045;
        overflow: hidden;
    }

    .stitch-watermark img {
        width: 520px;
        height: 520px;
        object-fit: contain;
        filter: contrast(1.15);
    }

    /* ================= TOP HEADER BAR STITCH ================= */
    .stitch-topbar {
        background: #ffffff;
        border: 1px solid rgba(195, 198, 209, 0.45);
        border-radius: 14px;
        padding: 13px 22px;
        margin-bottom: 20px;
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        box-shadow: 0 2px 10px rgba(0, 30, 64, 0.04);
        position: relative;
        z-index: 2;
    }

    .stitch-topbar-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 1.05rem;
        font-weight: 700;
        color: #001c37;
        margin: 0;
    }

    .stitch-topbar-sub {
        font-size: 0.78rem;
        color: #43474f;
        margin-top: 2px;
    }

    .stitch-active-pill {
        background-color: #eff4ff;
        color: #001c37;
        border: 1px solid #d5e3ff;
        padding: 5px 12px;
        border-radius: 999px;
        font-size: 0.73rem;
        font-weight: 600;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        white-space: nowrap;
    }

    /* ================= TARJETAS Y CONTENEDORES ================= */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background-color: #ffffff !important;
        border: 1px solid rgba(195, 198, 209, 0.42) !important;
        border-radius: 14px !important;
        box-shadow: 0 2px 12px rgba(0, 30, 64, 0.045) !important;
        padding: 6px !important;
        position: relative;
        z-index: 2;
    }

    /* Botones Primarios y Secundarios */
    .stButton > button[kind="primary"],
    .stDownloadButton > button[kind="primary"],
    .stFormSubmitButton > button[kind="primary"] {
        background-color: #003366 !important;
        color: #ffffff !important;
        border: 1px solid #003366 !important;
        border-radius: 10px !important;
        font-family: 'Inter', sans-serif !important;
        font-weight: 600 !important;
        font-size: 0.86rem !important;
        padding: 0.52rem 1.1rem !important;
        box-shadow: 0 2px 6px rgba(0, 51, 102, 0.18) !important;
        transition: all 0.16s ease !important;
    }

    .stButton > button[kind="primary"]:hover,
    .stDownloadButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
        background-color: #001e40 !important;
        border-color: #001e40 !important;
        box-shadow: 0 4px 12px rgba(0, 30, 64, 0.26) !important;
    }

    .stButton > button[kind="secondary"],
    .stDownloadButton > button[kind="secondary"],
    .stFormSubmitButton > button[kind="secondary"] {
        background-color: #eff4ff !important;
        color: #001c37 !important;
        border: 1px solid #d5e3ff !important;
        border-radius: 10px !important;
        font-family: 'Inter', sans-serif !important;
        font-weight: 600 !important;
        font-size: 0.83rem !important;
        transition: all 0.15s ease !important;
    }

    .stButton > button[kind="secondary"]:hover,
    .stDownloadButton > button[kind="secondary"]:hover,
    .stFormSubmitButton > button[kind="secondary"]:hover {
        background-color: #d5e3ff !important;
        color: #001b3c !important;
        border-color: #a7c8ff !important;
    }

    /* Inputs, etiquetas, radios y modales en modo claro institucional */
    section[data-testid="stMain"] label p,
    section[data-testid="stMain"] div[role="radiogroup"] label p {
        color: #001c37 !important;
    }

    .stTextArea textarea,
    .stTextInput input {
        background-color: #eff4ff !important;
        color: #001c37 !important;
        caret-color: #003366 !important;
        border: 1px solid #d5e3ff !important;
        border-radius: 9px !important;
        font-family: 'Inter', sans-serif !important;
        font-size: 0.88rem !important;
    }

    .stTextArea textarea::placeholder,
    .stTextInput input::placeholder {
        color: #64748b !important;
        opacity: 1 !important;
    }

    div[role="dialog"],
    div[data-testid="stDialog"] div[role="dialog"] {
        background-color: #f8f9ff !important;
        color: #001c37 !important;
    }

    div[role="dialog"] h1,
    div[role="dialog"] h2,
    div[role="dialog"] h3,
    div[role="dialog"] p,
    div[role="dialog"] span {
        color: inherit;
    }

    .stTextArea textarea:focus,
    .stTextInput input:focus {
        background-color: #ffffff !important;
        border-color: #003366 !important;
        box-shadow: 0 0 0 2px rgba(0, 51, 102, 0.12) !important;
    }

    /* ================= TARJETAS KPI STITCH ================= */
    .stitch-kpi-card {
        background: #ffffff;
        border: 1px solid rgba(195, 198, 209, 0.42);
        border-radius: 14px;
        padding: 18px 20px;
        box-shadow: 0 2px 10px rgba(0, 30, 64, 0.04);
        display: flex;
        flex-direction: column;
        justify-content: space-between;
        min-height: 122px;
        position: relative;
        z-index: 2;
    }

    .stitch-kpi-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
    }

    .stitch-kpi-label {
        font-size: 0.75rem;
        font-weight: 600;
        color: #43474f;
        letter-spacing: 0.02em;
    }

    .stitch-kpi-icon {
        width: 30px;
        height: 30px;
        border-radius: 8px;
        background-color: #e5eeff;
        color: #003366;
        display: flex;
        align-items: center;
        justify-content: center;
    }

    .stitch-kpi-value {
        font-family: 'Montserrat', sans-serif;
        font-size: 1.85rem;
        font-weight: 700;
        color: #001e40;
        letter-spacing: -0.02em;
        line-height: 1.2;
        margin-top: 8px;
    }

    .stitch-kpi-value-compact {
        font-family: 'Montserrat', sans-serif;
        font-size: 1.28rem;
        font-weight: 700;
        color: #001e40;
        letter-spacing: -0.01em;
        line-height: 1.25;
        margin-top: 8px;
    }

    .stitch-kpi-sub {
        font-size: 0.74rem;
        color: #3a5f94;
        font-weight: 500;
        margin-top: 6px;
        display: flex;
        align-items: center;
        gap: 6px;
    }

    .stitch-kpi-pill {
        background-color: #dce9ff;
        color: #001e40;
        padding: 2px 8px;
        border-radius: 999px;
        font-size: 0.68rem;
        font-weight: 600;
    }

    /* ================= STEPPER PIPELINE 6 ETAPAS ================= */
    .stitch-pipeline-card {
        background: #ffffff;
        border: 1px solid rgba(195, 198, 209, 0.42);
        border-radius: 14px;
        padding: 18px 22px;
        box-shadow: 0 2px 12px rgba(0, 30, 64, 0.045);
        margin-bottom: 18px;
        position: relative;
        z-index: 2;
    }

    .stitch-pipeline-header {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
        margin-bottom: 14px;
    }

    .stitch-step-grid {
        display: grid;
        grid-template-columns: repeat(6, minmax(0, 1fr));
        gap: 10px;
    }

    @media (max-width: 1100px) {
        .stitch-step-grid {
            grid-template-columns: repeat(3, minmax(0, 1fr));
        }
    }

    @media (max-width: 640px) {
        .stitch-step-grid {
            grid-template-columns: repeat(2, minmax(0, 1fr));
        }
    }

    .stitch-step-item {
        background-color: #eff4ff;
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 10px 11px;
        display: flex;
        align-items: center;
        gap: 9px;
        min-width: 0;
        transition: all 0.2s ease;
    }

    .stitch-step-item.active {
        background-color: #d5e3ff;
        border-color: #003366;
        box-shadow: 0 2px 8px rgba(0, 51, 102, 0.14);
    }

    .stitch-step-item.done {
        background-color: #eff4ff;
        border-color: rgba(0, 51, 102, 0.18);
    }

    .stitch-step-item.pending {
        background-color: #f8f9ff;
        border-color: #e2e8f0;
        opacity: 0.68;
    }

    .stitch-step-num {
        width: 26px;
        height: 26px;
        border-radius: 50%;
        display: flex;
        align-items: center;
        justify-content: center;
        font-size: 0.74rem;
        font-weight: 700;
        flex-shrink: 0;
    }

    .stitch-step-item.done .stitch-step-num,
    .stitch-step-item.active .stitch-step-num {
        background-color: #003366;
        color: #ffffff;
    }

    .stitch-step-item.pending .stitch-step-num {
        background-color: #cbd5e1;
        color: #475569;
    }

    .stitch-step-name {
        font-size: 0.77rem;
        font-weight: 600;
        color: #001c37;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    .stitch-step-state {
        font-size: 0.69rem;
        color: #003366;
        font-weight: 500;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }

    /* ================= CAJAS DE DICTAMEN AUDITOR & ADVERTENCIAS ================= */
    .stitch-audit-panel {
        background-color: rgba(213, 227, 255, 0.52);
        border: 1px solid #bfd6ff;
        border-radius: 14px;
        padding: 20px 22px;
        height: 100%;
    }

    .stitch-warn-panel {
        background-color: rgba(255, 218, 215, 0.55);
        border: 1px solid #ffb3ae;
        border-radius: 14px;
        padding: 20px 22px;
        height: 100%;
    }

    .stitch-ok-panel {
        background-color: #ecfdf5;
        border: 1px solid #a7f3d0;
        border-radius: 14px;
        padding: 20px 22px;
        height: 100%;
    }

    /* ================= TERMINAL INSPECTOR (.MD) ================= */
    .stitch-terminal-wrap {
        background-color: #111f2e;
        border-radius: 14px;
        overflow: hidden;
        border: 1px solid #273444;
        box-shadow: 0 6px 20px rgba(0, 30, 64, 0.14);
    }

    .stitch-terminal-header {
        padding: 14px 18px;
        background-color: #111f2e;
        color: #ffffff;
        border-bottom: 1px solid #273444;
    }

    .stitch-terminal-body {
        background-color: #0b131e;
        color: #c9d1d9;
        padding: 14px 16px;
        font-family: 'Consolas', 'JetBrains Mono', monospace;
        font-size: 0.76rem;
        line-height: 1.55;
        max-height: 540px;
        overflow-y: auto;
    }

    .stitch-agent-log-block {
        background-color: #161b22;
        border: 1px solid #21262d;
        border-radius: 9px;
        padding: 10px 12px;
        margin-bottom: 10px;
    }

    /* ================= TABLAS TÉCNICAS STITCH ================= */
    .stitch-table-wrap {
        width: 100%;
        overflow-x: auto;
        border-radius: 12px;
        border: 1px solid rgba(195, 198, 209, 0.45);
        background: #ffffff;
    }

    .stitch-table {
        width: 100%;
        border-collapse: collapse;
        font-size: 0.80rem;
        text-align: left;
    }

    .stitch-table thead tr {
        background-color: #eff4ff;
        color: #001c37;
        font-size: 0.70rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        border-bottom: 1px solid #d5e3ff;
    }

    .stitch-table th, .stitch-table td {
        padding: 11px 14px;
        border-bottom: 1px solid #eff4ff;
        vertical-align: middle;
    }

    .stitch-table tbody tr:hover {
        background-color: rgba(239, 244, 255, 0.6);
    }

    /* Tarjetas de catálogo de formatos */
    .stitch-format-card {
        background: #ffffff;
        border: 1px solid rgba(195, 198, 209, 0.48);
        border-radius: 14px;
        padding: 18px 20px;
        box-shadow: 0 2px 10px rgba(0, 30, 64, 0.04);
        height: 100%;
        display: flex;
        flex-direction: column;
        justify-content: space-between;
    }

    .stitch-format-card.active-fmt {
        border-top: 4px solid #003366;
    }

    .stitch-format-card.pending-fmt {
        border-top: 4px solid #94a3b8;
    }

    .stitch-meta-box {
        background-color: #eff4ff;
        border-radius: 9px;
        padding: 10px 12px;
        margin-top: 10px;
        font-size: 0.76rem;
    }

    .stitch-meta-row {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 8px;
        padding: 3px 0;
    }

    /* Footer de Integridad Criptográfica */
    .stitch-integrity-banner {
        background: linear-gradient(135deg, #001e40 0%, #111f2e 100%);
        color: #ffffff;
        border-radius: 14px;
        padding: 16px 22px;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        justify-content: space-between;
        gap: 14px;
        margin-top: 14px;
        box-shadow: 0 4px 14px rgba(0, 30, 64, 0.14);
    }

    /* ================= ASISTENTE INDUSTRIAL QMS-BOT ================= */
    @keyframes qmsbotFloat {
        0%, 100% { transform: translateY(0px); }
        50% { transform: translateY(-4px); }
    }

    @keyframes qmsbotPulse {
        0%, 100% { box-shadow: 0 0 0 0 rgba(56, 189, 248, 0.35); }
        50% { box-shadow: 0 0 0 6px rgba(56, 189, 248, 0.0); }
    }

    /* 1. Tarjeta compacta de QMS-Bot en Sidebar (#273444) */
    .qmsbot-sidebar-card {
        background: linear-gradient(145deg, #273444 0%, #1e2a38 100%);
        border: 1px solid rgba(167, 200, 255, 0.14);
        border-radius: 12px;
        padding: 10px 12px;
        margin-bottom: 12px;
        display: flex;
        align-items: center;
        gap: 10px;
    }

    .qmsbot-sidebar-avatar {
        width: 46px;
        height: 46px;
        border-radius: 50%;
        background: radial-gradient(circle at 50% 35%, #1e3a5f 0%, #0f1c2e 100%);
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        padding: 3px;
    }

    .qmsbot-sidebar-avatar.qmsbot-ring-ok {
        border: 1.5px solid rgba(56, 189, 248, 0.55);
        box-shadow: 0 0 10px rgba(56, 189, 248, 0.18);
    }

    .qmsbot-sidebar-avatar.qmsbot-ring-warn {
        border: 1.5px solid rgba(251, 191, 36, 0.75);
        box-shadow: 0 0 10px rgba(251, 191, 36, 0.22);
    }

    .qmsbot-sidebar-avatar-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
    }

    .qmsbot-sidebar-copy {
        min-width: 0;
        flex: 1;
    }

    .qmsbot-sidebar-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 6px;
        margin-bottom: 2px;
    }

    .qmsbot-sidebar-name {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.70rem;
        font-weight: 700;
        letter-spacing: 0.05em;
        color: #eaf1ff;
    }

    .qmsbot-sidebar-pill {
        font-size: 0.63rem;
        font-weight: 700;
        padding: 1px 7px;
        border-radius: 999px;
    }

    .qmsbot-sidebar-pill.ok {
        background: rgba(52, 211, 153, 0.16);
        color: #6ee7b7;
    }

    .qmsbot-sidebar-pill.warn {
        background: rgba(251, 191, 36, 0.18);
        color: #fde68a;
    }

    .qmsbot-sidebar-msg {
        font-size: 0.72rem;
        line-height: 1.32;
        color: #b8cae4;
    }

    /* 2. Franja de acompañamiento en Pipeline (6 etapas) */
    .qmsbot-pipeline-strip {
        display: flex;
        align-items: center;
        gap: 13px;
        border-radius: 11px;
        padding: 9px 14px;
        margin-bottom: 12px;
        border: 1px solid #dbe7ff;
        background: #f5f8ff;
        transition: all 0.2s ease;
    }

    .qmsbot-pipeline-strip.active {
        background: linear-gradient(90deg, #eaf2ff 0%, #f5f9ff 100%);
        border-color: #93c5fd;
    }

    .qmsbot-pipeline-strip.done {
        background: linear-gradient(90deg, #ecfdf5 0%, #f6fef9 100%);
        border-color: #86efac;
    }

    .qmsbot-pipeline-strip.error {
        background: linear-gradient(90deg, #fff1f0 0%, #fff8f8 100%);
        border-color: #fca5a5;
    }

    .qmsbot-pipe-fig {
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
        border-radius: 10px;
        background: #ffffff;
        border: 1px solid rgba(0, 51, 102, 0.10);
    }

    .qmsbot-pipe-fig.avatar {
        width: 48px;
        height: 48px;
        padding: 4px;
    }

    .qmsbot-pipe-fig.full {
        width: 54px;
        height: 60px;
        padding: 3px;
    }

    .qmsbot-pipeline-strip.active .qmsbot-pipe-fig {
        animation: qmsbotPulse 2.1s ease-in-out infinite;
    }

    .qmsbot-pipe-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
    }

    .qmsbot-pipe-body {
        min-width: 0;
        flex: 1;
    }

    .qmsbot-pipe-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.82rem;
        font-weight: 700;
        color: #001e40;
        line-height: 1.25;
    }

    .qmsbot-pipeline-strip.done .qmsbot-pipe-title {
        color: #065f46;
    }

    .qmsbot-pipeline-strip.error .qmsbot-pipe-title {
        color: #991b1b;
    }

    .qmsbot-pipe-sub {
        font-size: 0.75rem;
        color: #43474f;
        margin-top: 2px;
        line-height: 1.38;
    }

    /* 3. Banner de QMS-Bot en Pre-vuelo y Gobernanza */
    .qmsbot-prevuelo-banner {
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 10px 14px;
        border-radius: 10px;
        margin: 6px 0 12px 0;
    }

    .qmsbot-prevuelo-banner.think {
        background: #f0f5ff;
        border: 1px solid #c7d9ff;
        border-left: 4px solid #2d358c;
    }

    .qmsbot-prevuelo-banner.warn {
        background: rgba(255, 255, 255, 0.72);
        border: 1px solid #f59e9b;
        border-left: 4px solid #ac3231;
    }

    .qmsbot-prevuelo-avatar {
        width: 46px;
        height: 46px;
        border-radius: 50%;
        background: #ffffff;
        border: 1px solid rgba(45, 53, 140, 0.18);
        padding: 4px;
        display: flex;
        align-items: center;
        justify-content: center;
        flex-shrink: 0;
    }

    .qmsbot-prevuelo-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
    }

    .qmsbot-prevuelo-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.80rem;
        font-weight: 700;
        color: #001e40;
    }

    .qmsbot-prevuelo-sub {
        font-size: 0.76rem;
        color: #334155;
        line-height: 1.4;
        margin-top: 2px;
    }

    /* 4. Tarjetas Empty State con QMS-Bot */
    .qmsbot-empty-card {
        background: linear-gradient(135deg, #ffffff 0%, #f4f8ff 100%);
        border: 1px dashed #b8ceff;
        border-radius: 14px;
        padding: 20px 24px;
        margin: 8px 0 16px 0;
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 20px;
        position: relative;
        z-index: 2;
    }

    .qmsbot-empty-visual {
        width: 108px;
        height: 108px;
        border-radius: 16px;
        background: radial-gradient(circle at 50% 45%, #e4eeff 0%, #f8faff 75%);
        border: 1px solid #d5e3ff;
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 6px;
        flex-shrink: 0;
    }

    .qmsbot-empty-img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        animation: qmsbotFloat 3.6s ease-in-out infinite;
    }

    .qmsbot-empty-content {
        min-width: 220px;
        flex: 1;
    }

    .qmsbot-empty-eyebrow {
        font-size: 0.68rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: #2d358c;
        margin-bottom: 3px;
    }

    .qmsbot-empty-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 1.02rem;
        font-weight: 700;
        color: #001c37;
        margin-bottom: 5px;
    }

    .qmsbot-empty-desc {
        font-size: 0.82rem;
        color: #43474f;
        line-height: 1.5;
    }

    .qmsbot-empty-tip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        margin-top: 9px;
        background: #eff4ff;
        border: 1px solid #d5e3ff;
        color: #003366;
        font-size: 0.74rem;
        font-weight: 600;
        padding: 4px 11px;
        border-radius: 999px;
    }

    @media (prefers-reduced-motion: reduce) {
        .qmsbot-empty-img,
        .qmsbot-pipeline-strip.active .qmsbot-pipe-fig {
            animation: none !important;
        }
    }
</style>
"""


def inyectar_estilos_fabrica() -> None:
    st.markdown(CSS_FABRICA_SGC, unsafe_allow_html=True)


def renderizar_marca_agua_corporativa(emblema_b64: Optional[str] = None) -> None:
    b64 = emblema_b64 or obtener_emblema_base64()
    if not b64:
        return
    st.markdown(
        f'<div class="stitch-watermark"><img src="data:image/png;base64,{b64}" alt="Marca de agua SGC"/></div>',
        unsafe_allow_html=True,
    )


def renderizar_cabecera_fabrica(
    subtitulo: str = "Pipeline Multi-Agente con Trazabilidad Normativa · API Q1 · ISO 9001 · ASME",
    insignia: str = "SGC Activo",
    emblema_b64: Optional[str] = None,
) -> None:
    sub_seguro = html.escape(subtitulo)
    ins_segura = html.escape(insignia)
    b64 = emblema_b64 or obtener_emblema_base64()
    avatar_html = (
        f'<img src="data:image/png;base64,{b64}" alt="Apex Industrial" '
        f'style="width:32px;height:32px;border-radius:50%;object-fit:contain;border:1px solid #d5e3ff;padding:2px;background:#fff;"/>'
        if b64
        else ""
    )
    st.markdown(
        f"""
        <div class="stitch-topbar">
            <div>
                <div class="stitch-topbar-title">Fábrica de Documentos Automatizada SGC</div>
                <div class="stitch-topbar-sub">{sub_seguro}</div>
            </div>
            <div style="display:flex;align-items:center;gap:10px;">
                <span class="stitch-active-pill">
                    <span style="width:8px;height:8px;border-radius:50%;background:#003366;display:inline-block;"></span>
                    {ins_segura}
                </span>
                {avatar_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def renderizar_tarjeta_kpi(
    etiqueta: str,
    valor: str,
    subtexto: str = "",
    icono: str = "",
    compacto: bool = False,
    badge: str = "",
) -> None:
    etq = html.escape(str(etiqueta))
    val = html.escape(str(valor))
    sub = html.escape(str(subtexto)) if subtexto else ""
    bdg = html.escape(str(badge)) if badge else ""
    ico = html.escape(str(icono)) if icono else ""

    icono_html = (
        f'<span class="stitch-kpi-icon"><span class="ms-icon" style="font-size:18px;">{ico}</span></span>'
        if ico
        else ""
    )
    clase_val = "stitch-kpi-value-compact" if compacto or len(val) > 9 else "stitch-kpi-value"
    pie_html = ""
    if bdg or sub:
        pill_part = f'<span class="stitch-kpi-pill">{bdg}</span>' if bdg else ""
        sub_part = f"<span>{sub}</span>" if sub else ""
        pie_html = f'<div class="stitch-kpi-sub">{pill_part}{sub_part}</div>'

    st.markdown(
        f"""
        <div class="stitch-kpi-card">
            <div class="stitch-kpi-top">
                <span class="stitch-kpi-label">{etq}</span>
                {icono_html}
            </div>
            <div>
                <div class="{clase_val}">{val}</div>
                {pie_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


ETAPAS_DEFINICION = [
    (1, "Coordinador", "1_coordinador"),
    (2, "Inventarios/RAG", "2_inventarios_rag"),
    (3, "Redactor", "3_redactor"),
    (4, "Auditor", "4_auditor"),
    (5, "Capturista", "5_capturista"),
    (6, "Office + Hash", "6_office_bitacora"),
]


def renderizar_stepper_pipeline(
    paso_actual: int = 0,
    completado: bool = False,
    tiempos_etapas: Optional[Dict[str, float]] = None,
    tiempo_total: float = 0.0,
    mensaje_estado: str = "",
    en_error: bool = False,
) -> str:
    """
    Devuelve el bloque HTML del Stepper de 6 etapas de Stitch para pintarse o actualizarse
    en vivo dentro de un `st.empty()`.
    """
    tiempos = tiempos_etapas or {}
    if en_error:
        badge_bg = "#ffdad6"
        badge_fg = "#93000a"
        texto_badge = mensaje_estado or "Ejecución interrumpida · Revisar detalle"
        icono_badge = "error"
    elif completado:
        badge_bg = "#d5e3ff"
        badge_fg = "#001b3c"
        sufijo_t = f" · {tiempo_total:.1f}s" if tiempo_total > 0 else ""
        texto_badge = f"Pipeline completado · 6/6 etapas verificadas{sufijo_t}"
        icono_badge = "verified"
    elif paso_actual > 0:
        badge_bg = "#dce9ff"
        badge_fg = "#003366"
        texto_badge = mensaje_estado or f"Procesando etapa {paso_actual}/6..."
        icono_badge = "autorenew"
    else:
        badge_bg = "#eff4ff"
        badge_fg = "#43474f"
        texto_badge = "En espera de solicitud técnica · 6 agentes listos"
        icono_badge = "schedule"

    tarjetas_html: List[str] = []
    for num, nombre, clave_t in ETAPAS_DEFINICION:
        seg = tiempos.get(clave_t)
        suf_seg = f" ({seg:.1f}s)" if seg is not None else ""
        if completado or (paso_actual > num):
            clase = "done"
            estado_txt = ("Listo" if num == 6 else "Completado") + suf_seg
        elif paso_actual == num and not en_error:
            clase = "active"
            estado_txt = "En ejecución..."
        elif paso_actual == num and en_error:
            clase = "pending"
            estado_txt = "Detenido"
        else:
            clase = "pending"
            estado_txt = "Pendiente"

        tarjetas_html.append(
            f'<div class="stitch-step-item {clase}">'
            f'<div class="stitch-step-num">{num}</div>'
            f'<div style="min-width:0;display:flex;flex-direction:column;">'
            f'<span class="stitch-step-name">{html.escape(nombre)}</span>'
            f'<span class="stitch-step-state">{html.escape(estado_txt)}</span>'
            f'</div>'
            f'</div>'
        )

    franja_qmsbot = html_mascota_pipeline(
        paso_actual=paso_actual,
        completado=completado,
        mensaje_estado=mensaje_estado,
        en_error=en_error,
        tiempo_total=tiempo_total,
    )

    return (
        f'<div class="stitch-pipeline-card">'
        f'<div class="stitch-pipeline-header">'
        f'<div style="display:flex;align-items:center;gap:8px;">'
        f'<span style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">'
        f'02 · PIPELINE MULTI-AGENTE</span>'
        f'<span style="font-size:0.78rem;color:#43474f;">· Orquestación en tiempo real</span>'
        f'</div>'
        f'<span style="background:{badge_bg};color:{badge_fg};padding:5px 13px;border-radius:999px;'
        f'font-size:0.75rem;font-weight:600;display:inline-flex;align-items:center;gap:6px;">'
        f'<span class="ms-icon" style="font-size:16px;">{icono_badge}</span>'
        f'{html.escape(texto_badge)}'
        f'</span>'
        f'</div>'
        f'{franja_qmsbot}'
        f'<div class="stitch-step-grid">{"".join(tarjetas_html)}</div>'
        f'</div>'
    )


def _formatear_lineas_texto(texto: str, icono_item: str, color_icono: str) -> str:
    texto_limpio = (texto or "").strip()
    if not texto_limpio:
        return ""
    fragmentos = [
        ln.strip(" -•*\t")
        for ln in re.split(r'\n+|(?<=\.)\s+(?=[A-ZÁÉÍÓÚ0-9])', texto_limpio)
        if ln and ln.strip(" -•*\t")
    ]
    if len(fragmentos) <= 1:
        return f'<p style="margin:6px 0 0 0;font-size:0.84rem;line-height:1.55;">{html.escape(texto_limpio)}</p>'

    intro = html.escape(fragmentos[0])
    items_html = "".join(
        f'<li style="display:flex;align-items:flex-start;gap:7px;margin-top:6px;font-size:0.80rem;line-height:1.45;">'
        f'<span class="ms-icon" style="font-size:16px;color:{color_icono};margin-top:2px;">{icono_item}</span>'
        f'<span>{html.escape(item)}</span></li>'
        for item in fragmentos[1:6]
    )
    return (
        f'<p style="margin:6px 0 6px 0;font-size:0.84rem;line-height:1.5;">{intro}</p>'
        f'<ul style="list-style:none;padding:0;margin:0;">{items_html}</ul>'
    )


def renderizar_cajas_dictamen_stitch(informe_auditor: str, advertencias: str) -> None:
    col_aud, col_adv = st.columns(2)

    with col_aud:
        cuerpo_aud = _formatear_lineas_texto(
            informe_auditor or "Cumplimiento verificado sin desviaciones críticas contra API Spec Q1, ISO 9001:2015 y ASME.",
            icono_item="check_circle",
            color_icono="#003366",
        )
        st.markdown(
            f"""
            <div class="stitch-audit-panel">
                <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
                    <span class="ms-icon" style="color:#003366;font-size:22px;">shield</span>
                    <span style="font-family:'Montserrat',sans-serif;font-size:1.02rem;font-weight:700;color:#001b3c;">
                        Informe del Agente Auditor Normativo
                    </span>
                </div>
                <div style="color:#1f477b;">{cuerpo_aud}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_adv:
        adv_txt = (advertencias or "").strip()
        sin_adv = not adv_txt or adv_txt.lower() in ("ninguna", "ninguna advertencia", "sin advertencias")
        if sin_adv:
            st.markdown(
                """
                <div class="stitch-ok-panel">
                    <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
                        <span class="ms-icon" style="color:#059669;font-size:22px;">task_alt</span>
                        <span style="font-family:'Montserrat',sans-serif;font-size:1.02rem;font-weight:700;color:#065f46;">
                            Advertencias y Acciones Posteriores
                        </span>
                    </div>
                    <p style="margin:6px 0 0 0;font-size:0.84rem;color:#065f46;line-height:1.55;">
                        Sin advertencias bloqueantes detectadas. Recuerda únicamente recabar las firmas autógrafas en los
                        espacios reservados del documento oficial impreso.
                    </p>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            cuerpo_adv = _formatear_lineas_texto(
                adv_txt,
                icono_item="arrow_right",
                color_icono="#ac3231",
            )
            st.markdown(
                f"""
                <div class="stitch-warn-panel">
                    <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
                        <span class="ms-icon" style="color:#ac3231;font-size:22px;">warning</span>
                        <span style="font-family:'Montserrat',sans-serif;font-size:1.02rem;font-weight:700;color:#410004;">
                            Advertencias y Acciones Posteriores
                        </span>
                    </div>
                    <div style="color:#6d000c;">{cuerpo_adv}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )


def renderizar_banner_integridad_sgc(
    titulo: str = "Control de Documentos e Integridad Inmutable",
    descripcion: str = "Toda generación o re-inyección en plantillas maestras queda sellada con hash criptográfico SHA-256 conforme a PAC-02 y API Spec Q1.",
    etiqueta_derecha: str = "HASH SHA-256 ACTIVO",
) -> None:
    st.markdown(
        f"""
        <div class="stitch-integrity-banner">
            <div style="display:flex;align-items:center;gap:14px;max-width:780px;">
                <div style="width:40px;height:40px;border-radius:10px;background:rgba(167,200,255,0.14);display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                    <span class="ms-icon" style="color:#a7c8ff;font-size:22px;">enhanced_encryption</span>
                </div>
                <div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:0.95rem;font-weight:700;color:#ffffff;">
                        {html.escape(titulo)}
                    </div>
                    <div style="font-size:0.77rem;color:#cbd5e1;margin-top:2px;">
                        {html.escape(descripcion)}
                    </div>
                </div>
            </div>
            <span style="background:rgba(15,28,44,0.85);border:1px solid rgba(167,200,255,0.28);padding:6px 12px;border-radius:8px;font-family:monospace;font-size:0.72rem;color:#a7c8ff;display:inline-flex;align-items:center;gap:6px;">
                <span class="stitch-dot-green"></span>
                {html.escape(etiqueta_derecha)}
            </span>
        </div>
        """,
        unsafe_allow_html=True,
    )
