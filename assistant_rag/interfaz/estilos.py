"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: ESTILOS Y HOJAS DE ESTILO CORPORATIVAS
=============================================================================
Propósito:
    Centralizar la paleta de colores industrial de Apex Industrial Manufacturing,
    tipografías (Montserrat y Roboto), estilos de sidebar azul oscuro (#0D1B2A),
    tarjetas de métricas (KPIs), insignias de fuentes y contenedor de carga.
=============================================================================
"""

import os
import base64
from typing import Optional
import streamlit as st

from datos.configuracion import LOGO_PATH


def obtener_logo_base64(ruta: str = LOGO_PATH) -> Optional[str]:
    """
    Convierte la imagen del logo local a Base64 para incrustarla en componentes HTML.

    Parámetros:
        ruta: Ruta local al archivo de imagen.

    Retorna:
        Cadena codificada en Base64 o None si el archivo no existe.
    """
    if not os.path.exists(ruta):
        return None
    try:
        with open(ruta, "rb") as f:
            return base64.b64encode(f.read()).decode("utf-8")
    except Exception:
        return None


CSS_CORPORATIVO_SGC = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@500;600;700;800&family=Roboto:wght@400;500;700&display=swap');

    /* Tipografía global y fondo principal */
    html, body, [class*="css"] {
        font-family: 'Roboto', 'Inter', sans-serif;
        color: #0A2540;
        background-color: #FFFFFF;
    }

    h1, h2, h3, h4, .qms_suite-header-title {
        font-family: 'Montserrat', sans-serif;
    }

    /* Limpieza de interfaz nativa de Streamlit */
    #MainMenu {visibility: hidden !important;}
    footer {visibility: hidden !important;}
    div[data-testid="stDecoration"] {display: none !important;}
    div[data-testid="stStatusWidget"] {display: none !important;}
    header[data-testid="stHeader"] {
        background: transparent !important;
    }

    /* Reducir padding superior para aprovechar pantalla */
    .block-container {
        padding-top: 1.5rem !important;
        padding-bottom: 2rem !important;
        max-width: 1350px;
    }

    /* =========================================================
       SIDEBAR CORPORATIVO AZUL OSCURO (#0D1B2A)
       ========================================================= */
    section[data-testid="stSidebar"] {
        background-color: #0D1B2A !important;
        border-right: 3px solid #D9534F;
    }

    section[data-testid="stSidebar"] * {
        color: #FFFFFF !important;
    }

    /* Placa blanca superior en el sidebar para el logo corporativo */
    .sidebar-logo-card {
        background-color: #FFFFFF;
        padding: 14px 16px;
        border-radius: 10px;
        text-align: center;
        margin-bottom: 14px;
        border-bottom: 4px solid #D9534F;
        box-shadow: 0 4px 12px rgba(0, 0, 0, 0.25);
    }

    .sidebar-logo-card img {
        max-width: 185px;
        height: auto;
    }

    .sidebar-section-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.78rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 1.1px;
        color: #94A3B8 !important;
        margin-top: 14px;
        margin-bottom: 6px;
        border-left: 3px solid #E65100;
        padding-left: 8px;
    }

    /* Estilizado de selectbox y radios dentro del sidebar */
    section[data-testid="stSidebar"] div[data-baseweb="select"] > div {
        background-color: #1B263B !important;
        border: 1px solid #33415C !important;
        border-radius: 6px !important;
        color: #FFFFFF !important;
    }

    /* Menú desplegable flotante de selectbox */
    ul[data-testid="stSelectboxVirtualDropdown"] li,
    div[data-baseweb="popover"] li,
    div[data-baseweb="menu"] li {
        color: #0A2540 !important;
    }

    /* Botones dentro del Sidebar */
    section[data-testid="stSidebar"] .stButton > button {
        background-color: #003366 !important;
        color: #FFFFFF !important;
        border: 1px solid #2A4D73 !important;
        border-radius: 6px !important;
        font-weight: 600 !important;
        width: 100%;
        transition: all 0.2s ease-in-out;
    }

    section[data-testid="stSidebar"] .stButton > button:hover {
        background-color: #D9534F !important;
        border-color: #D9534F !important;
        transform: translateY(-1px);
    }

    /* Tarjeta de estado del sistema en el footer del sidebar */
    .sidebar-status-card {
        background-color: #162436;
        border: 1px solid #293D56;
        border-left: 4px solid #10B981;
        border-radius: 8px;
        padding: 12px 14px;
        margin-top: 16px;
        font-size: 0.83rem;
        line-height: 1.65;
    }

    /* =========================================================
       CABECERA PRINCIPAL (HEADER INDUSTRIAL)
       ========================================================= */
    .qms_suite-header-banner {
        background: linear-gradient(135deg, #F4F6F9 0%, #E8EEF5 100%);
        border: 1px solid #D8E2EE;
        border-left: 6px solid #003366;
        border-bottom: 3px solid #D9534F;
        border-radius: 10px;
        padding: 18px 24px;
        margin-bottom: 22px;
        display: flex;
        align-items: center;
        gap: 22px;
        box-shadow: 0 3px 10px rgba(10, 37, 64, 0.06);
    }

    .qms_suite-header-logo {
        background: #FFFFFF;
        padding: 10px 14px;
        border-radius: 8px;
        border: 1px solid #E2E8F0;
        flex-shrink: 0;
    }

    .qms_suite-header-logo img {
        height: 56px;
        width: auto;
        display: block;
    }

    .qms_suite-header-title {
        font-size: 1.45rem;
        font-weight: 800;
        color: #003366;
        margin: 0 0 4px 0;
        letter-spacing: 0.3px;
    }

    .qms_suite-header-subtitle {
        font-size: 0.92rem;
        font-weight: 600;
        color: #D9534F;
        margin: 0;
        letter-spacing: 0.4px;
    }

    .qms_suite-scope-pill {
        display: inline-block;
        background-color: #003366;
        color: #FFFFFF;
        font-size: 0.75rem;
        font-weight: 600;
        padding: 3px 10px;
        border-radius: 14px;
        margin-top: 6px;
    }

    /* =========================================================
       TARJETAS Y CONSULTAS SUGERIDAS
       ========================================================= */
    .suggestion-section-title {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.95rem;
        font-weight: 700;
        color: #003366;
        margin-bottom: 10px;
    }

    div[data-testid="stHorizontalBlock"] .stButton > button {
        background-color: #F4F6F9;
        color: #0A2540;
        border: 1px solid #CBD5E1;
        border-left: 4px solid #003366;
        border-radius: 8px;
        padding: 12px 14px;
        font-size: 0.86rem;
        font-weight: 500;
        text-align: left;
        height: auto;
        min-height: 64px;
        transition: all 0.2s ease;
    }

    div[data-testid="stHorizontalBlock"] .stButton > button:hover {
        background-color: #003366;
        color: #FFFFFF;
        border-color: #003366;
        border-left: 4px solid #D9534F;
        box-shadow: 0 4px 10px rgba(0, 51, 102, 0.15);
    }

    /* =========================================================
       MENSAJES DEL CHAT Y AVATAR APEX INDUSTRIAL
       ========================================================= */
    div[data-testid="stChatMessage"] {
        background-color: #F4F6F9;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 14px 18px;
        margin-bottom: 12px;
    }

    div[data-testid="stChatMessage"] img {
        object-fit: contain !important;
        background-color: #FFFFFF !important;
        border: 1.5px solid #003366 !important;
        border-radius: 8px !important;
        padding: 2px !important;
        width: 42px !important;
        height: 42px !important;
    }

    .qms_suite-loading-box {
        background-color: #F4F6F9;
        border: 1px solid #CBD5E1;
        border-left: 5px solid #E65100;
        border-radius: 8px;
        padding: 14px 18px;
        display: flex;
        align-items: center;
        gap: 16px;
        margin: 10px 0;
        box-shadow: 0 2px 8px rgba(0, 0, 0, 0.05);
    }

    .qms_suite-loading-box img {
        height: 36px;
        width: auto;
        background: #FFFFFF;
        padding: 4px 8px;
        border-radius: 6px;
        border: 1px solid #E2E8F0;
    }

    .qms_suite-loading-text {
        font-family: 'Montserrat', sans-serif;
        font-size: 0.92rem;
        font-weight: 600;
        color: #003366;
    }

    .source-citation-item {
        background-color: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-left: 4px solid #003366;
        border-radius: 6px;
        padding: 8px 12px;
        margin-bottom: 6px;
        font-size: 0.86rem;
    }

    .source-system-badge {
        background-color: #D9534F;
        color: #FFFFFF;
        padding: 2px 8px;
        border-radius: 10px;
        font-size: 0.74rem;
        font-weight: 700;
        margin-left: 8px;
    }

    .source-snippet-box {
        background-color: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-left: 3px solid #E65100;
        border-radius: 5px;
        padding: 8px 12px;
        margin-top: 6px;
        font-size: 0.81rem;
        color: #1E293B;
        line-height: 1.5;
        white-space: pre-wrap;
        max-height: 210px;
        overflow-y: auto;
    }

    .source-snippet-header {
        font-size: 0.75rem;
        font-weight: 700;
        color: #003366;
        margin-bottom: 4px;
        text-transform: uppercase;
    }

    .kpi-card {
        background-color: #F4F6F9;
        border: 1px solid #DCE4EC;
        border-top: 4px solid #003366;
        border-radius: 8px;
        padding: 14px 18px;
        text-align: center;
    }
    .kpi-value {
        font-family: 'Montserrat', sans-serif;
        font-size: 1.65rem;
        font-weight: 800;
        color: #003366;
    }
    .kpi-label {
        font-size: 0.82rem;
        font-weight: 600;
        color: #475569;
        text-transform: uppercase;
    }
</style>
"""


def inyectar_estilos_corporativos():
    """Inyecta los estilos CSS en la aplicación de Streamlit."""
    st.markdown(CSS_CORPORATIVO_SGC, unsafe_allow_html=True)
