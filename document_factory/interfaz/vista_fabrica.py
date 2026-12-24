"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: ENRUTADOR MODULAR DE LA FÁBRICA DE DOCUMENTOS SGC
=============================================================================
Estándar de Integración (3 Capas Apex Industrial Manufacturing):
  - No invoca `st.set_page_config()` dentro de este módulo.
  - Todas las claves de `st.session_state` usan el prefijo `fabrica_*`.
  - Compatible hoy con `document_factory/app_fabrica.py` (navegación lateral Stitch)
    y mañana con `assistant_rag/app.py` (si se invoca sin `vista_activa`,
    despliega una barra superior limpia de navegación Stitch).
=============================================================================
"""

from typing import Optional
import streamlit as st

from interfaz.estilos_fabrica import (
    inyectar_estilos_fabrica,
    renderizar_marca_agua_corporativa,
)
from interfaz.tab_generador import renderizar_tab_generador
from interfaz.tab_historial import renderizar_tab_historial, mostrar_modal_trazabilidad_rag
from interfaz.tab_catalogo import renderizar_tab_catalogo
from interfaz.tab_vigencia import renderizar_tab_vigencia

VISTAS_DISPONIBLES = [
    "Generar Documento",
    "Historial y Bitácoras",
    "Catálogo de Formatos",
    "Vigencia Documental",
]


def _ir_a_generador_con_prompt(prompt_inicial: str) -> None:
    """Redirige desde Catálogo hacia Generar Documento precargando el caso solicitado."""
    st.session_state.pop("fabrica_prevuelo_activo", None)
    st.session_state.pop("fabrica_bloqueo_gobernanza", None)
    st.session_state["fabrica_instruccion_pendiente"] = prompt_inicial
    st.session_state["fabrica_vista_forzada"] = "Generar Documento"
    st.rerun()


def renderizar_vista_fabrica(
    modelo_seleccionado: str = "gemini-3.5-flash-lite",
    vista_activa: Optional[str] = None,
    inyectar_css: bool = False,
) -> None:
    """
    Punto de entrada modular de la Fábrica de Documentos Automatizada SGC.
    - Cuando se invoca desde `app_fabrica.py`, recibe `vista_activa` desde el sidebar Stitch.
    - Cuando se invoca embebida dentro de `assistant_rag/app.py` (sin `vista_activa`),
      inyecta los estilos de las tarjetas/tablas y muestra un selector superior limpio.
    """
    if inyectar_css:
        inyectar_estilos_fabrica()

    renderizar_marca_agua_corporativa()

    if vista_activa is None:
        # Modo integrado en assistant_rag/app.py
        if st.session_state.get("fabrica_vista_forzada"):
            st.session_state["fabrica_nav_embebida"] = st.session_state.pop("fabrica_vista_forzada")
        vista_efectiva = st.segmented_control(
            "Módulo Fábrica SGC",
            options=VISTAS_DISPONIBLES,
            default=st.session_state.get("fabrica_nav_embebida", "Generar Documento"),
            label_visibility="collapsed",
            key="fabrica_nav_embebida",
        ) or "Generar Documento"
    else:
        vista_efectiva = vista_activa

    if vista_efectiva == "Historial y Bitácoras":
        renderizar_tab_historial()
    elif vista_efectiva == "Catálogo de Formatos":
        renderizar_tab_catalogo(ir_a_generador_callback=_ir_a_generador_con_prompt)
    elif vista_efectiva == "Vigencia Documental":
        renderizar_tab_vigencia(modelo_seleccionado=modelo_seleccionado)
    else:
        renderizar_tab_generador(
            modelo_seleccionado=modelo_seleccionado,
            abrir_modal_rag_callback=mostrar_modal_trazabilidad_rag,
        )
