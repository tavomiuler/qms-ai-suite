"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
FÁBRICA DE DOCUMENTOS AUTOMATIZADA: PUNTO DE ENTRADA STREAMLIT (DISEÑO STITCH)
=============================================================================
Instrucciones de ejecución:
    streamlit run app_fabrica.py --server.port 8502
    o doble clic en 'start_factory.bat'

Arquitectura Modular en 3 Capas:
    - Interfaz (`interfaz/`): Diseño Stitch (`estilos_fabrica.py`, `visor_excel.py`,
      `tab_generador.py`, `tab_historial.py`, `tab_catalogo.py`, `vista_fabrica.py`)
    - Lógica (agentes + `orquestador_formatos.py` + `llm_resiliente.py`)
    - Datos (`consultor_inventarios.py` + puente `motor_rag.py` hacia `assistant_rag`)
=============================================================================
"""

import os
import sys
import streamlit as st

DIRECTORIO_ACTUAL = os.path.dirname(os.path.abspath(__file__))
if DIRECTORIO_ACTUAL not in sys.path:
    sys.path.insert(0, DIRECTORIO_ACTUAL)

from interfaz.estilos_fabrica import (
    localizar_logo_corporativo,
    obtener_emblema_base64,
    inyectar_estilos_fabrica,
    renderizar_cabecera_fabrica,
    NIVELES_INTELIGENCIA_SGC,
    NIVEL_INTELIGENCIA_DEFAULT,
)
from interfaz.vista_fabrica import renderizar_vista_fabrica
from interfaz.mascota import renderizar_mascota_sidebar
from interfaz.tab_catalogo import obtener_inventario_formatos_cacheado
from consultor_inventarios import cargar_catalogo_formatos
import motor_rag

LOGO_PATH = localizar_logo_corporativo()


@st.cache_resource(show_spinner=False)
def _cargar_vectorstore_cacheado():
    """Carga ChromaDB y embeddings locales en RAM una sola vez (lanza excepción si falla para no cachear False)."""
    return motor_rag.obtener_vectorstore()


def precalentar_motor_vectorial() -> bool:
    """Precalienta ChromaDB sin envenenar la caché si ocurre un fallo transitorio al arrancar."""
    try:
        return _cargar_vectorstore_cacheado() is not None
    except Exception:
        return False


OPCIONES_MENU_STITCH = {
    "📄  Generar Documento": "Generar Documento",
    "🕒  Historial y Bitácoras": "Historial y Bitácoras",
    "🗂️  Catálogo de Formatos": "Catálogo de Formatos",
    "🗄️  Vigencia Documental": "Vigencia Documental",
}
ETIQUETA_POR_VISTA = {v: k for k, v in OPCIONES_MENU_STITCH.items()}


def main() -> None:
    st.set_page_config(
        page_title="Fábrica de Documentos Automatizada SGC · Apex Industrial Manufacturing",
        page_icon=LOGO_PATH if LOGO_PATH else "🏭",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    rag_listo = precalentar_motor_vectorial()
    inyectar_estilos_fabrica()
    emblema_b64 = obtener_emblema_base64()

    # Si Catálogo disparó navegación hacia Generar Documento, sincronizar antes del widget
    if st.session_state.get("fabrica_vista_forzada"):
        vista_destino = st.session_state.pop("fabrica_vista_forzada")
        if vista_destino in ETIQUETA_POR_VISTA:
            st.session_state["fabrica_sidebar_nav"] = ETIQUETA_POR_VISTA[vista_destino]

    with st.sidebar:
        # 1. Placa blanca superior de marca (Stitch Brand Pill)
        if emblema_b64:
            st.markdown(
                f"""
                <div class="stitch-brand-pill">
                    <img src="data:image/png;base64,{emblema_b64}" alt="Apex Industrial Manufacturing"/>
                    <div>
                        <div class="stitch-brand-pill-title">Apex Industrial Manufacturing</div>
                        <div class="stitch-brand-pill-sub">Fábrica Documental SGC</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="stitch-brand-pill"><div class="stitch-brand-pill-title">Apex Industrial Manufacturing</div></div>',
                unsafe_allow_html=True,
            )

        # 2. Menú principal de navegación de 3 vistas
        etiqueta_nav = st.radio(
            "Módulos SGC",
            options=list(OPCIONES_MENU_STITCH.keys()),
            index=0,
            label_visibility="collapsed",
            key="fabrica_sidebar_nav",
        )
        vista_activa = OPCIONES_MENU_STITCH[etiqueta_nav]

        st.markdown("<div style='height:22px;'></div>", unsafe_allow_html=True)

        formatos_activos = cargar_catalogo_formatos()
        inv_disponibles = len(obtener_inventario_formatos_cacheado())
        n_fmt = len(formatos_activos)

        # 3. Tarjeta de identidad y estado contextual de QMS-Bot (#273444)
        renderizar_mascota_sidebar(
            rag_listo=rag_listo,
            inv_disponibles=inv_disponibles,
            formatos_activos=n_fmt,
            vista_activa=vista_activa,
        )

        # 4. Selector de Nivel de Inteligencia (#273444)
        st.markdown(
            '<div class="stitch-sidebar-label" style="margin-bottom:4px;padding-left:2px;">Nivel de Inteligencia</div>',
            unsafe_allow_html=True,
        )
        opciones_nivel = list(NIVELES_INTELIGENCIA_SGC.keys())
        idx_default = opciones_nivel.index(NIVEL_INTELIGENCIA_DEFAULT)
        nivel_seleccionado = st.selectbox(
            "Nivel de Inteligencia",
            options=opciones_nivel,
            index=idx_default,
            label_visibility="collapsed",
            key="fabrica_modelo_selector",
            help=(
                "Define la profundidad de razonamiento y rigor técnico del sistema. "
                "A mayor nivel, mayor capacidad de análisis normativo y evaluación de riesgos."
            ),
        )
        modelo_activo = NIVELES_INTELIGENCIA_SGC[nivel_seleccionado]

        # 5. Tarjeta de Estado del Sistema en vivo (#273444)
        estado_rag_txt = "Conectada" if rag_listo else "En espera"
        clase_dot_rag = "stitch-dot-green" if rag_listo else "stitch-dot"
        estado_inv_txt = f"Activos ({inv_disponibles})" if inv_disponibles > 0 else "Verificar"
        fmt_txt = f"{n_fmt} activo" if n_fmt == 1 else f"{n_fmt} activos"

        st.markdown(
            f"""
            <div class="stitch-sidebar-box">
                <div class="stitch-sidebar-label">Estado del Sistema</div>
                <div class="stitch-status-row">
                    <span>Base Normativa SGC</span>
                    <span class="stitch-status-val"><span class="{clase_dot_rag}"></span>{estado_rag_txt}</span>
                </div>
                <div class="stitch-status-row">
                    <span>Inventarios Maestros</span>
                    <span class="stitch-status-val"><span class="stitch-dot"></span>{estado_inv_txt}</span>
                </div>
                <div class="stitch-status-row">
                    <span>Formatos en Catálogo</span>
                    <span class="stitch-status-val"><span class="stitch-dot"></span>{fmt_txt}</span>
                </div>
                <div class="stitch-status-row">
                    <span>Motor Office</span>
                    <span class="stitch-status-val"><span class="stitch-dot"></span>Excel + Word</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

    renderizar_cabecera_fabrica(emblema_b64=emblema_b64)
    renderizar_vista_fabrica(
        modelo_seleccionado=modelo_activo,
        vista_activa=vista_activa,
    )


if __name__ == "__main__":
    main()
