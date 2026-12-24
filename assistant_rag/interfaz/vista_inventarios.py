"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: VISTA DE INVENTARIOS DOCUMENTALES (PROCEDIMIENTOS Y FORMATOS)
=============================================================================
Propósito:
    Explorar, filtrar y auditar los inventarios maestros de procedimientos y
    formatos de Apex Industrial Manufacturing con métricas en tiempo real.
    Blindado contra errores de expresiones regulares en campos de búsqueda.
=============================================================================
"""

import streamlit as st

from datos.configuracion import ARCHIVOS_INVENTARIOS
from datos.repositorio_excel import cargar_excel_corporativo


def renderizar_vista_inventarios():
    """Renderiza el explorador y buscador de Inventarios Maestros."""
    st.subheader("📁 Inventario Maestro Documental SGC")
    st.caption(
        "Explorador oficial de Procedimientos Operativos, Manuales de Calidad y Formatos "
        "vigentes de Apex Industrial Manufacturing."
    )

    col_inv, col_sis, col_txt = st.columns([1.2, 1, 1.8])
    with col_inv:
        nombre_inventario = st.selectbox(
            "Selecciona el Inventario:",
            options=list(ARCHIVOS_INVENTARIOS.keys()),
        )

    ruta_inv = ARCHIVOS_INVENTARIOS.get(nombre_inventario)
    if not ruta_inv:
        st.error("No se encontró la ruta del inventario seleccionado.")
        return

    try:
        df_inv = cargar_excel_corporativo(ruta_inv)

        # Filtro rápido por sistema normativo
        col_sistema_nombre = df_inv.columns[0] if not df_inv.empty else None
        opciones_sistema_inv = ["Todos"]
        if col_sistema_nombre:
            valores_sis = sorted(
                {str(v).strip() for v in df_inv[col_sistema_nombre].unique() if str(v).strip()}
            )
            opciones_sistema_inv.extend(valores_sis)

        with col_sis:
            filtro_sis_inv = st.selectbox("Filtrar por Sistema:", options=opciones_sistema_inv)

        with col_txt:
            busqueda_inv = st.text_input(
                "🔍 Buscar por código, título o responsable:",
                placeholder="Ejemplo: PAC-10, ASME, PQC, soldadura, JI...",
            )

        df_mostrar = df_inv.copy()
        if filtro_sis_inv != "Todos" and col_sistema_nombre:
            df_mostrar = df_mostrar[
                df_mostrar[col_sistema_nombre].astype(str).str.strip() == filtro_sis_inv
            ]

        # Blindaje contra caracteres especiales de regex mediante regex=False
        if busqueda_inv and busqueda_inv.strip():
            patron_literal = busqueda_inv.strip()
            mascara_inv = df_mostrar.astype(str).apply(
                lambda col: col.str.contains(patron_literal, case=False, regex=False, na=False)
            ).any(axis=1)
            df_mostrar = df_mostrar[mascara_inv]

        # Tarjetas KPI de Inventario
        c1, c2, c3 = st.columns(3)
        with c1:
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{len(df_mostrar)}</div>'
                f'<div class="kpi-label">Documentos Listados</div></div>',
                unsafe_allow_html=True,
            )
        with c2:
            total_catalogo = len(df_inv)
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{total_catalogo}</div>'
                f'<div class="kpi-label">Total en Catálogo Maestro</div></div>',
                unsafe_allow_html=True,
            )
        with c3:
            responsables_unicos = (
                df_mostrar["RESPONSABLE"].nunique()
                if "RESPONSABLE" in df_mostrar.columns
                else (df_mostrar.iloc[:, -2].nunique() if df_mostrar.shape[1] >= 2 else 0)
            )
            st.markdown(
                f'<div class="kpi-card"><div class="kpi-value">{responsables_unicos}</div>'
                f'<div class="kpi-label">Áreas / Responsables</div></div>',
                unsafe_allow_html=True,
            )

        st.markdown("<br>", unsafe_allow_html=True)
        st.dataframe(df_mostrar, use_container_width=True, height=520, hide_index=True)

    except Exception as e:
        st.error(f"[vista_inventarios] No fue posible cargar '{ruta_inv}': {e}")
