"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: VISTA DE MATRICES DE CUMPLIMIENTO (ISO 9001 / API Q1-5L)
=============================================================================
Propósito:
    Visualizar y filtrar interactivamente las matrices de cumplimiento normativo
    correlacionando requisitos externos con los procedimientos internos vigentes.
    Blindado contra errores de expresiones regulares en campos de búsqueda.
=============================================================================
"""

import streamlit as st

from datos.configuracion import ARCHIVOS_MATRICES
from datos.repositorio_excel import cargar_excel_corporativo


def renderizar_vista_matrices():
    """Renderiza el explorador y buscador de Matrices de Cumplimiento."""
    st.subheader("📊 Matrices de Cumplimiento Normativo (ISO 9001 / API Q1-5L)")
    st.caption(
        "Correlación directa entre cláusulas normativas internacionales y la documentación "
        "interna establecida de Apex Industrial Manufacturing."
    )

    col_mat, col_busq = st.columns([1.5, 2])
    with col_mat:
        nombre_matriz = st.selectbox(
            "Selecciona la Matriz de Cumplimiento:",
            options=list(ARCHIVOS_MATRICES.keys()),
        )

    with col_busq:
        termino_busqueda = st.text_input(
            "🔍 Filtrar por cláusula, código o nombre de documento:",
            placeholder="Ejemplo: 4.1, PAC-02, MSC-AC, calibración...",
        )

    ruta_excel = ARCHIVOS_MATRICES.get(nombre_matriz)
    if not ruta_excel:
        st.error("No se encontró la ruta del archivo seleccionado.")
        return

    try:
        df_matriz = cargar_excel_corporativo(ruta_excel)

        # Filtrado interactivo con regex=False para blindar contra caracteres especiales '(' o '['
        if termino_busqueda and termino_busqueda.strip():
            patron_literal = termino_busqueda.strip()
            mascara = df_matriz.astype(str).apply(
                lambda col: col.str.contains(patron_literal, case=False, regex=False, na=False)
            ).any(axis=1)
            df_filtrado = df_matriz[mascara]
        else:
            df_filtrado = df_matriz

        # Tarjetas KPI de resumen
        k1, k2, k3 = st.columns(3)
        with k1:
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{len(df_filtrado)}</div>'
                f'<div class="kpi-label">Registros Mostrados</div></div>',
                unsafe_allow_html=True,
            )
        with k2:
            codigos_unicos = (
                df_filtrado.iloc[:, 2].nunique() if df_filtrado.shape[1] >= 3 else 0
            )
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{codigos_unicos}</div>'
                f'<div class="kpi-label">Códigos Documentales Vinculados</div></div>',
                unsafe_allow_html=True,
            )
        with k3:
            clausulas_unicas = (
                df_filtrado.iloc[:, 0].nunique() if df_filtrado.shape[1] >= 1 else 0
            )
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{clausulas_unicas}</div>'
                f'<div class="kpi-label">Cláusulas Normativas Cubiertas</div></div>',
                unsafe_allow_html=True,
            )

        st.markdown("<br>", unsafe_allow_html=True)
        st.dataframe(df_filtrado, use_container_width=True, height=520, hide_index=True)

    except Exception as e:
        st.error(f"[vista_matrices] No fue posible cargar '{ruta_excel}': {e}")
