"""
=============================================================================
SISTEMA DE CONSULTA TÉCNICA Y SGC - APEX INDUSTRIAL MANUFACTURING
PUNTO DE ENTRADA PRINCIPAL Y ENRUTADOR DE VISTAS (STREAMLIT)
=============================================================================
Instrucciones de ejecución:
    streamlit run app.py
    o doble clic en 'start_assistant.bat'

Arquitectura:
    Estructura modular en 3 capas simples:
      - Interfaz (interfaz/): Estilos corporativos, componentes y pantallas.
      - Lógica (logica/): Motor RAG, cliente Gemini y servicios de planta.
      - Datos (datos/): Conector ChromaDB y repositorio unificado de Excel.
=============================================================================
"""

import streamlit as st

# 1. Capa de Datos: configuración y precalentamiento del vectorstore
from datos.configuracion import LOGO_PATH
from datos.base_vectorial import obtener_vectorstore

# 2. Capa de Interfaz: estilos, componentes y vistas modulares
from interfaz.estilos import inyectar_estilos_corporativos, obtener_logo_base64
from interfaz.componentes import renderizar_cabecera, renderizar_sidebar
from interfaz.vista_chat import renderizar_vista_consultor
from interfaz.vista_matrices import renderizar_vista_matrices
from interfaz.vista_inventarios import renderizar_vista_inventarios


# =============================================================================
# === CONFIGURACIÓN DE PÁGINA STREAMLIT ===
# =============================================================================
st.set_page_config(
    page_title="SGC Apex Industrial Manufacturing | Consultor Técnico SGC",
    page_icon=LOGO_PATH if LOGO_PATH else "⚙️",
    layout="wide",
    initial_sidebar_state="expanded",
)


# Precalentamiento del motor vectorial en memoria RAM (0s de cold-start)
@st.cache_resource(show_spinner=False)
def precalentar_motor_vectorial():
    """Mantiene la conexión y embeddings de ChromaDB activos en memoria."""
    try:
        obtener_vectorstore()
    except Exception:
        pass


precalentar_motor_vectorial()


# =============================================================================
# === APLICACIÓN PRINCIPAL ===
# =============================================================================
def main():
    """Función principal de orquestación y enrutamiento."""
    # Inyectar estilos corporativos de Apex Industrial
    inyectar_estilos_corporativos()
    logo_b64 = obtener_logo_base64(LOGO_PATH)

    # Renderizar barra lateral y capturar estado de selección
    config_sidebar = renderizar_sidebar(logo_b64=logo_b64)
    modulo_activo = config_sidebar["modulo_activo"]
    sistema_seleccionado = config_sidebar["sistema_seleccionado"]
    etiqueta_filtro = config_sidebar["etiqueta_filtro"]
    top_k = config_sidebar["top_k"]

    # Renderizar cabecera institucional
    renderizar_cabecera(filtro_activo_etiqueta=etiqueta_filtro, logo_b64=logo_b64)

    # Enrutamiento modular de vistas
    if modulo_activo == "💬 Consultor SGC (Normas y Procedimientos)":
        renderizar_vista_consultor(
            sistema_seleccionado=sistema_seleccionado,
            etiqueta_filtro=etiqueta_filtro,
            top_k=top_k,
            logo_b64=logo_b64,
        )
    elif modulo_activo == "📊 Matrices de Cumplimiento (ISO 9001 / API Q1-5L)":
        renderizar_vista_matrices()
    elif modulo_activo == "📁 Inventario Documental":
        renderizar_vista_inventarios()


if __name__ == "__main__":
    main()
