"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: COMPONENTES VISUALES REUTILIZABLES
=============================================================================
Propósito:
    Renderizar la cabecera corporativa, el sidebar interactivo con estado del
    sistema, el bloque desplegable de auditoría con citas de fuentes/páginas y
    las tarjetas de métricas (KPIs).
    Blindado con escape HTML estricto contra Cross-Site Scripting (XSS).
=============================================================================
"""

import html
from typing import Dict, Any, List, Optional
import streamlit as st

from datos.configuracion import (
    OPCIONES_ENTORNO_NORMATIVO,
    TOP_K_MIN,
    TOP_K_MAX,
    TOP_K_DEFAULT,
)
from logica.servicio_upsert import ejecutar_upsert_documentos_vivos


def renderizar_cabecera(filtro_activo_etiqueta: str, logo_b64: Optional[str] = None):
    """
    Renderiza la marquesina institucional superior de Apex Industrial con logo,
    título, subtítulo y badges de estado del sistema.
    """
    bloque_logo = (
        f'<div class="qms_suite-header-logo"><img src="data:image/png;base64,{logo_b64}" alt="Apex Industrial Manufacturing"></div>'
        if logo_b64
        else '<div class="qms_suite-header-logo"><span style="font-size:2.4rem;">⚙️</span></div>'
    )
    etiqueta_segura = html.escape(str(filtro_activo_etiqueta))

    st.markdown(
        f"""
        <div class="qms_suite-header-banner">
            {bloque_logo}
            <div style="flex-grow: 1;">
                <div class="qms_suite-header-title">SISTEMA DE GESTIÓN DE CALIDAD</div>
                <div class="qms_suite-header-subtitle">Consultor Técnico y Auditoría Normativa SGC • Apex Industrial Manufacturing</div>
                <div style="margin-top: 6px;">
                    <span class="qms_suite-scope-pill">ASME BPVC (Sec. II, V, VIII, IX)</span>
                    <span class="qms_suite-scope-pill">API Spec Q1 / API 5L</span>
                    <span class="qms_suite-scope-pill">ISO 9001:2015</span>
                    <span class="qms_suite-scope-pill" style="background-color:#E65100;">Procedimientos Internos</span>
                    <span class="qms_suite-scope-pill" style="background-color:#16A34A;">VectorStore RAM</span>
                    <span class="qms_suite-scope-pill" style="background-color:#0D1B2A; border: 1px solid #D9534F;">{etiqueta_segura}</span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def renderizar_sidebar(logo_b64: Optional[str] = None) -> Dict[str, Any]:
    """
    Renderiza la barra lateral corporativa: navegación de módulos, selector
    de entorno normativo, control de Top-K y mantenimiento en vivo.

    Retorna:
        Diccionario con las selecciones del usuario en la sesión.
    """
    with st.sidebar:
        # Placa superior con el logo institucional
        if logo_b64:
            st.markdown(
                f"""
                <div class="sidebar-logo-card">
                    <img src="data:image/png;base64,{logo_b64}" alt="Apex Industrial Manufacturing">
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown("### ⚙️ Apex Industrial Manufacturing")

        st.markdown('<div class="sidebar-section-title">Navegación del SGC</div>', unsafe_allow_html=True)
        modulo_activo = st.radio(
            "Selecciona la herramienta:",
            options=[
                "💬 Consultor SGC (Normas y Procedimientos)",
                "📊 Matrices de Cumplimiento (ISO 9001 / API Q1-5L)",
                "📁 Inventario Documental",
            ],
            index=0,
            label_visibility="collapsed",
        )

        st.markdown('<div class="sidebar-section-title">Entorno Normativo Activo</div>', unsafe_allow_html=True)
        etiqueta_sesion = st.session_state.get("entorno_normativo_etiqueta", None)

        if etiqueta_sesion in OPCIONES_ENTORNO_NORMATIVO:
            indice_entorno = list(OPCIONES_ENTORNO_NORMATIVO.keys()).index(etiqueta_sesion)
        else:
            indice_entorno = 1

        etiqueta_filtro = st.radio(
            "Selecciona el marco documental:",
            options=list(OPCIONES_ENTORNO_NORMATIVO.keys()),
            index=indice_entorno,
            label_visibility="collapsed",
        )

        # Sincronizar selección con el estado de sesión
        st.session_state.entorno_normativo_etiqueta = etiqueta_filtro
        sistema_seleccionado = OPCIONES_ENTORNO_NORMATIVO[etiqueta_filtro]

        st.markdown('<div class="sidebar-section-title">Parámetros de Búsqueda</div>', unsafe_allow_html=True)
        top_k = st.slider(
            "Fragmentos a recuperar (Top-K):",
            min_value=TOP_K_MIN,
            max_value=TOP_K_MAX,
            value=TOP_K_DEFAULT,
            help="Número de fragmentos normativos a consultar para sustentar la respuesta.",
        )

        if st.button("🧹 Limpiar Historial del Chat", use_container_width=True):
            st.session_state.messages = []
            st.rerun()

        st.markdown('<div class="sidebar-section-title">Mantenimiento de Planta</div>', unsafe_allow_html=True)
        if st.button("⚡ Actualizar Documentos Vivos", use_container_width=True):
            with st.spinner("Actualizando documentos vivos en ChromaDB..."):
                try:
                    res = ejecutar_upsert_documentos_vivos()
                    st.success(res["mensaje"])
                except Exception as e_upsert:
                    st.error(f"Error al actualizar: {e_upsert}")

        # Tarjeta informativa de estado del sistema
        st.markdown(
            """
            <div class="sidebar-status-card">
                <strong>Estado del Sistema SGC:</strong><br>
                🟢 Base Vectorial: Conectada (Local)<br>
                🟢 Motor IA: Consultor Activo<br>
                📁 Formato: Auditoría Estricta
            </div>
            """,
            unsafe_allow_html=True,
        )

    return {
        "modulo_activo": modulo_activo,
        "sistema_seleccionado": sistema_seleccionado,
        "etiqueta_filtro": etiqueta_filtro,
        "top_k": top_k,
    }


def renderizar_expander_fuentes(fuentes_lista: List[Dict[str, Any]]):
    """
    Renderiza el acordeón de auditoría con la lista de PDFs consultados,
    sus páginas exactas, ficha técnica de inventario y vista previa textual.
    """
    with st.expander("📚 Fuentes Oficiales Consultadas y Páginas de Respaldo", expanded=False):
        if fuentes_lista:
            for fuente in fuentes_lista:
                doc = fuente.get("documento", "Desconocido")
                pags = fuente.get("paginas", "N/A")
                sis = fuente.get("sistema", "General")
                ficha = fuente.get("ficha_inventario")
                fragmentos = fuente.get("fragmentos", [])

                doc_esc = html.escape(str(doc))
                pags_esc = html.escape(str(pags))
                sis_esc = html.escape(str(sis))

                bloque_ficha_html = ""
                if ficha:
                    cod_f = html.escape(str(ficha.get("codigo", "")))
                    tit_f = html.escape(str(ficha.get("titulo", "")))
                    rev_f = html.escape(str(ficha.get("revision", "")))
                    resp_f = html.escape(str(ficha.get("responsable", "")))
                    bloque_ficha_html = f"""
                    <div style="background:#EDF2F7; border-left:3px solid #003366; padding:6px 10px; margin:6px 0; border-radius:4px; font-size:0.80rem; color:#2D3748;">
                        📋 <strong>{cod_f}</strong> — {tit_f} | <strong>Rev:</strong> {rev_f} | <strong>Resp:</strong> {resp_f}
                    </div>
                    """

                bloques_frag_html = ""
                if fragmentos:
                    bloques_frag_html = "<div style='margin-top:6px;'>"
                    for frag in fragmentos[:3]:
                        frag_num = frag.get("numero", 1)
                        frag_pag = html.escape(str(frag.get("pagina", "N/A")))
                        frag_txt = html.escape(str(frag.get("texto", "")))
                        bloques_frag_html += f"""
                        <div class="source-snippet-box">
                            <div class="source-snippet-header">Fragmento #{frag_num} (Página {frag_pag})</div>
                            {frag_txt}
                        </div>
                        """
                    bloques_frag_html += "</div>"

                st.markdown(
                    f"""
                    <div class="source-citation-item">
                        <div>
                            📘 <strong>{doc_esc}</strong> &nbsp;—&nbsp; <em>Página(s): {pags_esc}</em>
                            <span class="source-system-badge">{sis_esc}</span>
                        </div>
                        {bloque_ficha_html}
                        {bloques_frag_html}
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.caption("No se registraron fuentes específicas para esta consulta.")
