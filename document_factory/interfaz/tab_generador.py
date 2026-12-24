"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 1: GENERACIÓN AUTOMATIZADA DE DOCUMENTOS CON VISTA PREVIA EXCEL
=============================================================================
Implementa la pantalla principal de Stitch:
  01 · Entrada de Solicitud Técnica con chips de ejemplos rápidos.
  02 · Pipeline Multi-Agente con stepper horizontal de 6 etapas en tiempo real.
  KPIs ejecutivos, barra de descarga con sello SHA-256, Visor Excel interactivo,
  tarjetas de dictamen Auditor / Advertencias, y
  03 · Validación Humana (edición rápida en 2 columnas + campos bloqueados de firma).
=============================================================================
"""

import os
import html
from typing import Dict, Any, Optional, Set, Tuple
import streamlit as st

import orquestador_formatos
from config_sgc import (
    CARPETA_DOCS_GENERADOS,
    CARPETA_BITACORAS,
    CARPETA_PLANTILLAS,
    CARPETA_REGLAS,
    es_ruta_segura,
    mime_por_extension,
)
from consultor_inventarios import (
    buscar_formato_en_catalogo,
    mapear_red_documentos_afectados,
    resolver_archivo_reglas_subtipo,
    obtener_subtipos_operativos,
)
from interfaz.estilos_fabrica import (
    renderizar_tarjeta_kpi,
    renderizar_stepper_pipeline,
    renderizar_cajas_dictamen_stitch,
    etiqueta_nivel_inteligencia,
    sanitizar_referencias_motor,
)
from interfaz.visor_excel import renderizar_visor_excel_interactivo
from interfaz.mascota import html_mascota_prevuelo, renderizar_empty_state_qmsbot


@st.cache_data(ttl=60, show_spinner=False)
def _mapear_red_documentos_cacheado(codigo_origen: str) -> Dict[str, Any]:
    """Cachea la red documental determinista (60s) para evitar releer Excels en cada clic."""
    return mapear_red_documentos_afectados(codigo_origen)

EJEMPLOS_RAPIDOS = {
    "MOC · Actualización PAC-31": (
        "Desarrollar el registro PAC-30-01 Riesgo Potencial Asociado con el Cambio "
        "para evaluar el impacto del cambio en el procedimiento PAC-31 Ver 01 "
        "Monitoreo y Revisión del Contexto de la Organización donde indique que "
        "el análisis de contexto se debe usar para definir el alcance."
    ),
    "MOC · PNC Post-Entrega PAC-12": (
        "Generar MOC para actualizar el procedimiento PAC-12 de la versión 5 a la versión 6 "
        "para señalar que cuando la empresa detecte un producto no conforme después de "
        "su entrega se debe notificar formalmente al cliente."
    ),
    "MOC · Proveedor Crítico": (
        "Elaborar el registro PAC-30-01 de Gestión del Cambio (MOC) para evaluar el cambio "
        "de un proveedor crítico de consumibles de soldadura SAW en recipientes a presión "
        "bajo ASME Sección VIII y API Q1."
    ),
    "🔗 MOC #2 · Impacto Cruzado PAC-12": (
        "Realizar el segundo MOC (Análisis de Impacto Cruzado para auditoría externa) derivado "
        "de la actualización del procedimiento PAC-12 (notificación formal al cliente ante "
        "producto no conforme post-entrega) para evaluar qué otros documentos relacionados sí "
        "requieren cambio y cuáles no requieren modificación."
    ),
}

ETIQUETAS_CAMPOS_AMIGABLES = {
    "cambio_propuesto": ("Clasificación del Cambio", "Hoja!A5"),
    "fecha_cambio": ("Fecha Programada / Solicitud", "Hoja!B5"),
    "proposito_del_cambio": ("Propósito del Cambio", "Hoja!C5"),
    "riesgo_potencial": ("Riesgo Potencial", "Hoja!D5"),
    "efecto_integridad_sgc": ("Efecto en el SGC", "Hoja!E5"),
    "actividad_a_realizar": ("Actividad a Realizar", "Hoja!F5"),
    "recursos_necesarios": ("Recursos Necesarios", "Hoja!G5"),
    "responsabilidades_autoridades": ("Responsables y Autoridades", "Hoja!H5"),
    "aprobacion_del_cambio": ("Aprobación Comité SGC / Calidad", "Hoja!I5"),
    "fecha_actividad": ("Fecha Real de Cierre de Actividad", "Hoja!J5"),
}


def _obtener_campos_manuales(tipo_formato: str) -> Set[str]:
    entrada = buscar_formato_en_catalogo(tipo_formato) or {}
    base = {c.strip().lower() for c in entrada.get("campos_manuales_vacios", []) if c}
    base.update({"aprobacion_del_cambio", "fecha_actividad"})
    return base


def _renderizar_ventana_escalamiento_gerencial(bloqueo_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Ventana/tarjeta dedicada de Bloqueo por Gobernanza SGC (ej. Cambios en Estructura Organizacional).
    Aislada en su propia función para facilitar futuras personalizaciones visuales solicitadas por planta.
    Retorna un dict de reclasificación si el usuario cambia a una causa operativa permitida.
    """
    plan = bloqueo_data.get("plan") or {}
    gob = plan.get("gobernanza") or {}
    titulo = gob.get("titulo", "Análisis Reservado a Gerencia y Dirección General")
    subtitulo = gob.get("subtitulo", "Escalamiento Obligatorio · Gobernanza del SGC")
    mensaje = gob.get(
        "mensaje",
        "Este cambio tiene alcance organizacional estratégico y requiere ser evaluado y redactado directamente por Gerencia o Dirección.",
    )
    responsables = gob.get("responsables_escalamiento") or [
        "DIR-GEN/GG — Gerencia General",
        "MGR-QMS/GSC — Gerencia del Sistema de Calidad",
    ]
    normas_ref = gob.get("normas_referencia", "API Spec Q1 (10ª Ed.) · ISO 9001:2015 · PAC-30")
    ruta_pl = plan.get("ruta_plantilla_vacia", "")
    subtipos_op = plan.get("subtipos_operativos") or {}

    items_resp_html = "".join(
        f'<span style="background:#ffffff;color:#001e40;border:1px solid #ffb3ae;padding:4px 10px;border-radius:999px;font-size:0.74rem;font-weight:700;">'
        f'👤 {html.escape(str(r))}</span>'
        for r in responsables
    )

    with st.container(border=True):
        st.markdown(html_mascota_prevuelo(modo="bloqueo"), unsafe_allow_html=True)
        st.markdown(
            f"""
            <div style="background:linear-gradient(135deg,#fff5f5 0%,#ffdad7 100%);border:1px solid #f59e9b;border-left:6px solid #ac3231;border-radius:12px;padding:18px 20px;margin-bottom:12px;">
                <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;">
                    <div style="display:flex;align-items:center;gap:10px;">
                        <div style="width:42px;height:42px;border-radius:10px;background:#ac3231;color:#ffffff;display:flex;align-items:center;justify-content:center;flex-shrink:0;">
                            <span class="ms-icon" style="font-size:24px;">gpp_maybe</span>
                        </div>
                        <div>
                            <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#8b191d;">
                                {html.escape(subtitulo)}
                            </div>
                            <div style="font-family:'Montserrat',sans-serif;font-size:1.18rem;font-weight:800;color:#410004;margin-top:2px;">
                                {html.escape(titulo)}
                            </div>
                        </div>
                    </div>
                    <span style="background:#410004;color:#ffdad7;padding:4px 11px;border-radius:999px;font-size:0.70rem;font-weight:700;font-family:monospace;">
                        🔒 GENERACIÓN OPERATIVA BLOQUEADA
                    </span>
                </div>
                <p style="margin:12px 0 10px 0;font-size:0.86rem;color:#410004;line-height:1.55;">
                    {html.escape(mensaje)}
                </p>
                <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px;">
                    <span style="font-size:0.74rem;font-weight:700;color:#6d000c;">Escalar directamente con:</span>
                    {items_resp_html}
                </div>
                <div style="margin-top:10px;font-size:0.72rem;color:#6d000c;font-family:monospace;">
                    Marco aplicable: {html.escape(normas_ref)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # Acciones prácticas: descargar plantilla vacía para Gerencia o reclasificar causa raíz
        c_dl, c_reclas, c_close = st.columns([1.45, 1.55, 0.7])
        with c_dl:
            if ruta_pl and es_ruta_segura(ruta_pl, CARPETA_PLANTILLAS):
                try:
                    with open(ruta_pl, "rb") as fp:
                        bytes_pl = fp.read()
                    st.download_button(
                        label=f"📥 Descargar Plantilla Vacía ({os.path.basename(ruta_pl)})",
                        data=bytes_pl,
                        file_name=os.path.basename(ruta_pl),
                        mime=mime_por_extension(ruta_pl),
                        type="primary",
                        use_container_width=True,
                        key="fabrica_gob_dl_plantilla_vacia",
                    )
                except OSError:
                    st.caption("Plantilla vacía temporalmente no disponible.")
        with c_reclas:
            if subtipos_op:
                sub_alt = st.selectbox(
                    "¿En realidad corresponde a una causa operativa?",
                    options=list(subtipos_op.keys()),
                    format_func=lambda k: f"{k} — {subtipos_op.get(k, k)}",
                    label_visibility="collapsed",
                    key="fabrica_gob_reclas_sel",
                )
                if st.button(
                    "🔄 Continuar con esta causa operativa",
                    use_container_width=True,
                    key="fabrica_gob_btn_reclas",
                ):
                    return {
                        "subtipo_forzado": sub_alt,
                        "plan": plan,
                        "instruccion": bloqueo_data.get("instruccion", ""),
                    }
        with c_close:
            if st.button("✖️ Cerrar aviso", use_container_width=True, key="fabrica_gob_btn_cerrar"):
                st.session_state.pop("fabrica_bloqueo_gobernanza", None)
                st.rerun()

    return None


def _renderizar_seccion_entrada(modelo_seleccionado: str) -> Tuple[str, bool]:
    """Sección 01 · Entrada de Solicitud Técnica con chips de ejemplos rápidos."""
    with st.container(border=True):
        st.markdown(
            """
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">
                <div>
                    <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">
                        01 · ENTRADA DE SOLICITUD TÉCNICA
                    </div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.32rem;font-weight:700;color:#001c37;margin-top:2px;">
                        Generación Automatizada de Documentos SGC
                    </div>
                </div>
                <span style="font-size:0.76rem;color:#43474f;font-weight:500;">
                    Ejemplos rápidos de auditoría:
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        cols_ej = st.columns(len(EJEMPLOS_RAPIDOS))
        for col, (etiqueta, texto_ej) in zip(cols_ej, EJEMPLOS_RAPIDOS.items(), strict=True):
            with col:
                if st.button(etiqueta, use_container_width=True, key=f"fabrica_chip_{etiqueta}"):
                    st.session_state.pop("fabrica_prevuelo_activo", None)
                    st.session_state.pop("fabrica_bloqueo_gobernanza", None)
                    st.session_state["fabrica_instruccion_input"] = texto_ej
                    st.rerun()

        instruccion = st.text_area(
            "Descripción técnica del cambio o requerimiento normativo (lenguaje natural)",
            key="fabrica_instruccion_input",
            height=115,
            placeholder=(
                "Ej. Se solicita Gestión del Cambio (MOC) para actualizar el procedimiento PAC-31 "
                "debido a la incorporación de un nuevo equipo de ultrasonido Phased Array..."
            ),
        )

        c_info, c_btn = st.columns([2.3, 1.1])
        with c_info:
            nivel_visible = etiqueta_nivel_inteligencia(modelo_seleccionado)
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;gap:8px;color:#43474f;font-size:0.79rem;padding-top:8px;">
                    <span class="ms-icon" style="color:#003366;font-size:18px;">verified_user</span>
                    <span>Validación automática contra <strong>API Spec Q1</strong>, <strong>ISO 9001:2015</strong> y código <strong>ASME</strong> · Capacidad: <strong>{html.escape(nivel_visible)}</strong></span>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c_btn:
            ejecutar = st.button(
                "✨ Generar Documento Oficial",
                type="primary",
                use_container_width=True,
                key="fabrica_btn_generar",
            )
    return instruccion, ejecutar


def _renderizar_panel_prevuelo(prevuelo_activo: Dict[str, Any], slot_prevuelo) -> Optional[Dict[str, Any]]:
    """Renderiza el panel 01B de Pre-vuelo Inteligente y retorna parámetros si el usuario confirma."""
    plan_pv = prevuelo_activo["plan"]
    pregs_pv = plan_pv.get("preguntas_aclaratorias") or []
    subtipos_disp = plan_pv.get("subtipos_operativos") or plan_pv.get("subtipos_disponibles") or {}
    subtipo_det = plan_pv.get("subtipo_detectado", "GENERAL")
    entornos_txt = " · ".join(plan_pv.get("entornos_rag") or ["API_ISO"]).replace("API_ISO", "API Q1 / ISO 9001")

    with slot_prevuelo.container(border=True):
        st.markdown(
            f"""
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
                <div>
                    <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#ac3231;">
                        01B · PRE-VUELO INTELIGENTE · CONTEXTO RECOMENDADO
                    </div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.10rem;font-weight:700;color:#001c37;">
                        Aclara estos puntos para lograr una redacción 100% auditable
                    </div>
                </div>
                <span style="background:#dce9ff;color:#001e40;padding:4px 11px;border-radius:999px;font-size:0.72rem;font-weight:700;">
                    {html.escape(plan_pv.get('tipo_formato_detectado', 'MOC'))} · Normas: {html.escape(entornos_txt)}
                </span>
            </div>
            {html_mascota_prevuelo(modo="aclaracion")}
            """,
            unsafe_allow_html=True,
        )

        subtipo_elegido_pv = subtipo_det
        if subtipos_disp:
            claves_sub = list(subtipos_disp.keys())
            idx_sub = claves_sub.index(subtipo_det) if subtipo_det in claves_sub else 0
            subtipo_elegido_pv = st.selectbox(
                "Causa Raíz / Playbook SGC detectado (puedes ajustarlo antes de generar):",
                options=claves_sub,
                index=idx_sub,
                format_func=lambda k: f"{k} — {subtipos_disp.get(k, k)}",
                key="fabrica_prevuelo_subtipo_sel",
            )

        alcance_seleccionado_pv: Optional[list] = None
        if subtipo_elegido_pv == "IMPACTO_CRUZADO":
            red_doc_pv = plan_pv.get("red_documental")
            cod_orig_pv = plan_pv.get("codigo_origen_detectado", "")
            if not red_doc_pv and cod_orig_pv:
                red_doc_pv = _mapear_red_documentos_cacheado(cod_orig_pv)
            rels_pv = (red_doc_pv or {}).get("relacionados") or []
            if rels_pv:
                st.markdown(
                    f"""
                    <div style="background:#eff4ff;border-left:4px solid #003366;border-radius:8px;padding:10px 14px;margin:6px 0 8px 0;font-size:0.79rem;color:#001c37;">
                        <strong>🔗 Red documental detectada automáticamente para <code>{html.escape(cod_orig_pv)}</code> ({len(rels_pv)} documentos relacionados):</strong><br/>
                        Se cruzaron referencias salientes, referencias entrantes y formatos hijos desde tus Inventarios Maestros Excel. Puedes acotar el alcance abajo:
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
                mapa_etq_rel = {
                    r["codigo"]: f"{r['codigo']} · {r['nombre_oficial'][:44]} ({r['relacion']})"
                    for r in rels_pv
                }
                cods_disp_rel = list(mapa_etq_rel.keys())
                alcance_seleccionado_pv = st.multiselect(
                    "Documentos relacionados incluidos en el Análisis de Impacto Cruzado (MOC #2):",
                    options=cods_disp_rel,
                    default=cods_disp_rel,
                    format_func=lambda c: mapa_etq_rel.get(c, c),
                    key="fabrica_prevuelo_alcance_sel",
                )

        respuestas_usuario_pv: Dict[str, str] = {}
        for idx_q, preg in enumerate(pregs_pv):
            respuestas_usuario_pv[preg] = st.text_input(
                f"{idx_q + 1}. {preg}",
                placeholder="Escribe una respuesta breve y concreta (o déjalo vacío para omitir)...",
                key=f"fabrica_prevuelo_resp_{idx_q}",
            )

        pv_c1, pv_c2, pv_c3 = st.columns([1.4, 1.2, 0.7])
        with pv_c1:
            if st.button(
                "🚀 Confirmar y Generar Documento",
                type="primary",
                use_container_width=True,
                key="fabrica_prevuelo_btn_confirmar",
            ):
                st.session_state.pop("fabrica_prevuelo_activo", None)
                slot_prevuelo.empty()
                return {
                    "plan": plan_pv,
                    "subtipo": subtipo_elegido_pv,
                    "respuestas": respuestas_usuario_pv,
                    "alcance": alcance_seleccionado_pv,
                    "texto": prevuelo_activo["instruccion"],
                }
        with pv_c2:
            if st.button(
                "⏭️ Omitir preguntas y generar directo",
                use_container_width=True,
                key="fabrica_prevuelo_btn_omitir",
            ):
                st.session_state.pop("fabrica_prevuelo_activo", None)
                slot_prevuelo.empty()
                return {
                    "plan": plan_pv,
                    "subtipo": subtipo_elegido_pv,
                    "respuestas": None,
                    "alcance": alcance_seleccionado_pv,
                    "texto": prevuelo_activo["instruccion"],
                }
        with pv_c3:
            if st.button("✖️ Cancelar", use_container_width=True, key="fabrica_prevuelo_btn_cancelar"):
                st.session_state.pop("fabrica_prevuelo_activo", None)
                st.rerun()
    return None


def _ejecutar_o_mostrar_pipeline(
    ejecutar_pipeline_directo: bool,
    modelo_seleccionado: str,
    texto_para_ejecutar: str,
    plan_para_ejecutar: Optional[Dict[str, Any]],
    subtipo_confirmado: Optional[str],
    respuestas_confirmadas: Optional[Dict[str, str]],
    alcance_impacto_confirmado: Optional[list],
) -> None:
    """Sección 02 · Stepper en vivo de 6 etapas y ejecución del orquestador."""
    resultado_previo: Optional[Dict[str, Any]] = st.session_state.get("fabrica_ultimo_resultado")
    slot_stepper = st.empty()

    if ejecutar_pipeline_directo:
        slot_stepper.markdown(
            renderizar_stepper_pipeline(
                paso_actual=1,
                completado=False,
                mensaje_estado="Iniciando Agente 1 · Coordinador y Playbook...",
            ),
            unsafe_allow_html=True,
        )
        paso_en_curso = [1]

        def _on_progress(paso: int, total: int, msg: str) -> None:
            paso_en_curso[0] = paso
            slot_stepper.markdown(
                renderizar_stepper_pipeline(
                    paso_actual=paso,
                    completado=False,
                    mensaje_estado=f"[{paso}/{total}] {msg}",
                ),
                unsafe_allow_html=True,
            )

        try:
            nuevo_res = orquestador_formatos.fabricar_documento(
                instruccion_usuario=texto_para_ejecutar,
                model=modelo_seleccionado,
                on_progress=_on_progress,
                plan_prevuelo=plan_para_ejecutar,
                subtipo_forzado=subtipo_confirmado,
                respuestas_prevuelo=respuestas_confirmadas,
                codigos_alcance_impacto=alcance_impacto_confirmado,
            )
            for k_st in [k for k in st.session_state.keys() if str(k).startswith("fabrica_edit_")]:
                del st.session_state[k_st]
            st.session_state["fabrica_ultimo_resultado"] = nuevo_res
            st.session_state["fabrica_campos_editables"] = dict(nuevo_res.get("campos_inyectados", {}))
            st.session_state["fabrica_ultima_instruccion"] = texto_para_ejecutar
            slot_stepper.markdown(
                renderizar_stepper_pipeline(
                    paso_actual=6,
                    completado=True,
                    tiempos_etapas=nuevo_res.get("tiempos_etapas", {}),
                    tiempo_total=float(nuevo_res.get("tiempo_total_seg", 0.0)),
                ),
                unsafe_allow_html=True,
            )
        except Exception as err:
            slot_stepper.markdown(
                renderizar_stepper_pipeline(
                    paso_actual=paso_en_curso[0],
                    completado=False,
                    mensaje_estado=f"Error en etapa {paso_en_curso[0]}/6 durante la orquestación",
                    en_error=True,
                ),
                unsafe_allow_html=True,
            )
            st.error(f"No se pudo completar la generación del documento: {err}")
    elif resultado_previo:
        slot_stepper.markdown(
            renderizar_stepper_pipeline(
                paso_actual=6,
                completado=True,
                tiempos_etapas=resultado_previo.get("tiempos_etapas", {}),
                tiempo_total=float(resultado_previo.get("tiempo_total_seg", 0.0)),
            ),
            unsafe_allow_html=True,
        )
    else:
        slot_stepper.markdown(
            renderizar_stepper_pipeline(paso_actual=0, completado=False),
            unsafe_allow_html=True,
        )


def _renderizar_kpis_y_descargas(
    resultado: Dict[str, Any],
    campos_actuales: Dict[str, Any],
    tipo_fmt: str,
    codigo_fmt: str,
    modelo_seleccionado: str,
    abrir_modal_rag_callback=None,
) -> Tuple[str, str, str, list]:
    """Renderiza los 4 KPIs ejecutivos y la barra de descargas con SHA-256."""
    datos_inv = resultado.get("inventarios", {})
    datos_invest = resultado.get("investigador", {})
    ficha_cat = buscar_formato_en_catalogo(tipo_fmt) or {}
    nombre_sub_res = resultado.get("nombre_subtipo", "")
    sub_fmt = (
        nombre_sub_res[:38]
        if nombre_sub_res and nombre_sub_res.upper() != "GENERAL"
        else ("Gestión del Cambio" if tipo_fmt.upper() == "MOC" else ficha_cat.get("nombre_oficial", "Formato Oficial SGC")[:34])
    )
    total_inv = len(datos_inv.get("formatos_oficiales", [])) + len(datos_inv.get("procedimientos_oficiales", []))
    fuentes_lista = datos_invest.get("documentos_fuente_citados", [])

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        renderizar_tarjeta_kpi("Formato Detectado", f"{tipo_fmt} · {codigo_fmt}", subtexto=sub_fmt, icono="description", compacto=True)
    with k2:
        renderizar_tarjeta_kpi("Campos Inyectados", str(len(campos_actuales)), subtexto="Celdas mapeadas en plantilla", icono="grid_on")
    with k3:
        renderizar_tarjeta_kpi("Inventarios Verificados", str(total_inv), subtexto="Maestros SGC activos", icono="inventory_2")
    with k4:
        renderizar_tarjeta_kpi("Fuentes Citadas", str(len(fuentes_lista)), subtexto="Cláusulas RAG normativas", icono="menu_book")

    st.write("")

    ruta_archivo = resultado.get("ruta_archivo", "")
    ruta_bitacora = resultado.get("ruta_bitacora", "")
    sha_doc = resultado.get("sha256_documento") or orquestador_formatos.calcular_sha256_archivo(ruta_archivo)
    ext_doc = os.path.splitext(ruta_archivo)[1].lower() or ".xlsx"
    etiqueta_tipo_doc = "Excel Oficial (.xlsx)" if ext_doc == ".xlsx" else f"Documento Oficial ({ext_doc})"

    with st.container(border=True):
        b_left, b_dl1, b_dl2, b_rag = st.columns([2.1, 1.25, 1.25, 1.0])
        with b_left:
            sha_badge = f"SHA-256: {sha_doc[:14]}..." if sha_doc else "Integridad verificada"
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;gap:10px;padding-top:4px;">
                    <span class="ms-icon" style="color:#003366;font-size:22px;">task_alt</span>
                    <div>
                        <div style="font-weight:600;font-size:0.88rem;color:#001c37;">
                            Documento oficial ensamblado y listo para descarga
                        </div>
                        <div style="font-family:monospace;font-size:0.72rem;color:#3a5f94;">
                            {html.escape(os.path.basename(ruta_archivo))} · {html.escape(sha_badge)}
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with b_dl1:
            if es_ruta_segura(ruta_archivo, CARPETA_DOCS_GENERADOS):
                try:
                    with open(ruta_archivo, "rb") as f:
                        bytes_doc = f.read()
                    st.download_button(
                        label=f"📊 Descargar {etiqueta_tipo_doc}",
                        data=bytes_doc,
                        file_name=os.path.basename(ruta_archivo),
                        mime=mime_por_extension(ruta_archivo),
                        type="primary",
                        use_container_width=True,
                        key="fabrica_dl_doc_main",
                    )
                except OSError:
                    st.caption("Archivo temporalmente no disponible.")
        with b_dl2:
            if es_ruta_segura(ruta_bitacora, CARPETA_BITACORAS):
                try:
                    with open(ruta_bitacora, "r", encoding="utf-8", errors="replace") as f:
                        texto_bit = sanitizar_referencias_motor(f.read())
                    st.download_button(
                        label="📄 Bitácora Auditoría (.md)",
                        data=texto_bit.encode("utf-8"),
                        file_name=os.path.basename(ruta_bitacora),
                        mime="text/markdown",
                        use_container_width=True,
                        key="fabrica_dl_bitacora_main",
                    )
                except OSError:
                    st.caption("Bitácora temporalmente no disponible.")
        with b_rag:
            if abrir_modal_rag_callback is not None:
                if st.button("🔬 Modal RAG", use_container_width=True, key="fabrica_btn_modal_rag_gen"):
                    abrir_modal_rag_callback(
                        folio=resultado.get("base_nombre", codigo_fmt),
                        instruccion=st.session_state.get("fabrica_ultima_instruccion", ""),
                        inventarios=datos_inv,
                        trazabilidad_rag=resultado.get("trazabilidad_rag"),
                        sha256_doc=sha_doc,
                        modelo_llm=resultado.get("modelo_llm", modelo_seleccionado),
                    )

    return ruta_archivo, sha_doc, ext_doc, fuentes_lista


def _renderizar_banner_moc2(
    resultado: Dict[str, Any],
    campos_actuales: Dict[str, Any],
    tipo_fmt: str,
) -> None:
    """Acceso directo a MOC #2 (Impacto Cruzado) tras generar MOC #1 de Procedimientos."""
    subtipo_res = str(resultado.get("subtipo_detectado", "")).upper()
    codigo_orig_res = str(resultado.get("codigo_origen", "") or "").strip().upper()
    if tipo_fmt.upper() != "MOC" or subtipo_res != "PROCEDIMIENTOS" or not codigo_orig_res or codigo_orig_res == "DOC":
        return

    red_preview = _mapear_red_documentos_cacheado(codigo_orig_res)
    rels_preview = red_preview.get("relacionados") or []
    if not rels_preview:
        return

    with st.container(border=True):
        c_m2_txt, c_m2_btn = st.columns([2.4, 1.2])
        with c_m2_txt:
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;gap:10px;padding-top:3px;">
                    <span class="ms-icon" style="color:#003366;font-size:22px;">hub</span>
                    <div>
                        <div style="font-weight:700;font-size:0.88rem;color:#001e40;">
                            ¿Preparando auditoría externa? Detectamos {len(rels_preview)} documento(s) relacionados a <code>{html.escape(codigo_orig_res)}</code>
                        </div>
                        <div style="font-size:0.76rem;color:#43474f;">
                            Genera ahora el <strong>MOC #2 (Análisis de Impacto Cruzado)</strong> para dictaminar cuáles sí requieren cambio y cuáles no.
                        </div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c_m2_btn:
            if st.button(
                f"🔗 Generar MOC #2 ({codigo_orig_res})",
                type="primary",
                use_container_width=True,
                key="fabrica_btn_lanzar_moc2",
            ):
                prop_m1 = str(campos_actuales.get("proposito_del_cambio") or st.session_state.get("fabrica_ultima_instruccion", ""))
                prompt_m2 = (
                    f"Realizar el segundo MOC (Análisis de Impacto Cruzado para auditoría externa) "
                    f"derivado del cambio en el documento {codigo_orig_res}: {prop_m1} "
                    f"Evaluar todos los documentos relacionados para determinar cuáles sí requieren cambio y cuáles no."
                )
                ficha_moc = buscar_formato_en_catalogo("MOC") or {}
                sub_cat = ficha_moc.get("subtipos") or {}
                sub_op = obtener_subtipos_operativos(ficha_moc, carpeta_reglas=CARPETA_REGLAS)
                reglas_imp = resolver_archivo_reglas_subtipo(ficha_moc, "IMPACTO_CRUZADO") or "reglas_MOC_impacto_cruzado.json"
                plan_m2 = {
                    "tipo_formato_detectado": "MOC",
                    "subtipo_detectado": "IMPACTO_CRUZADO",
                    "subtipo_etiqueta": sub_cat.get("IMPACTO_CRUZADO", {}).get("etiqueta", "Análisis de Impacto Cruzado (MOC #2 Auditoría)"),
                    "plantilla_requerida": ficha_moc.get("plantilla", "plantilla_MOC.xlsx"),
                    "archivo_reglas_requerido": reglas_imp,
                    "entornos_rag": sub_cat.get("IMPACTO_CRUZADO", {}).get("entornos_rag") or ["API_ISO"],
                    "datos_a_investigar_en_rag": [f"Impacto documental y alcance de {codigo_orig_res}"],
                    "contexto_suficiente": True,
                    "preguntas_aclaratorias": [
                        "¿Quién solicita este MOC #2? Indica sus iniciales y siglas de puesto (ej. LEAD-ENG/JI, ADM-QMS-2/ASC):"
                    ],
                    "estatus_peticion": "COMPLETA",
                    "es_impacto_cruzado": True,
                    "codigo_origen_detectado": codigo_orig_res,
                    "red_documental": red_preview,
                    "subtipos_disponibles": {k: v.get("etiqueta", k) for k, v in sub_cat.items()},
                    "subtipos_operativos": sub_op,
                }
                for k_old in [k for k in st.session_state.keys() if str(k).startswith("fabrica_prevuelo_resp_")]:
                    del st.session_state[k_old]
                st.session_state.pop("fabrica_prevuelo_alcance_sel", None)
                st.session_state.pop("fabrica_prevuelo_subtipo_sel", None)
                st.session_state["fabrica_instruccion_pendiente"] = prompt_m2
                st.session_state["fabrica_prevuelo_activo"] = {
                    "instruccion": prompt_m2,
                    "plan": plan_m2,
                }
                st.rerun()


def _renderizar_matriz_impacto_cruzado(resultado: Dict[str, Any]) -> None:
    """Matriz visual documento por documento cuando la corrida es MOC #2."""
    dictamen_cruzado = resultado.get("dictamen_impacto_cruzado") or []
    if not dictamen_cruzado:
        return
    codigo_orig_res = str(resultado.get("codigo_origen", "") or "").strip().upper()
    n_si = sum(1 for d in dictamen_cruzado if d.get("requiere_cambio"))
    n_no = len(dictamen_cruzado) - n_si
    filas_imp_html = []
    for d in dictamen_cruzado:
        req = bool(d.get("requiere_cambio"))
        pill_v = (
            '<span style="background:#ffdad7;color:#8b191d;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:700;white-space:nowrap;">🔴 SÍ REQUIERE CAMBIO</span>'
            if req
            else '<span style="background:#dcfce7;color:#166534;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:700;white-space:nowrap;">🟢 NO REQUIERE CAMBIO</span>'
        )
        just_txt = html.escape(str(d.get("justificacion", "")))
        acc_txt = html.escape(str(d.get("accion_sugerida", "")))
        det_col = f"{just_txt}<br/><span style='color:#003366;font-weight:600;font-size:0.72rem;'>→ {acc_txt}</span>" if (req and acc_txt) else just_txt
        filas_imp_html.append(
            f"<tr>"
            f"<td style='font-family:monospace;font-weight:700;color:#003366;white-space:nowrap;'>{html.escape(str(d.get('codigo', '')))}</td>"
            f"<td style='font-family:monospace;'>{html.escape(str(d.get('revision_vigente', '')))}</td>"
            f"<td style='font-size:0.74rem;color:#43474f;'>{html.escape(str(d.get('relacion', '')))}</td>"
            f"<td>{pill_v}</td>"
            f"<td style='font-size:0.76rem;color:#001c37;'>{det_col}</td>"
            f"</tr>"
        )

    with st.container(border=True):
        st.markdown(
            f"""
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
                <div>
                    <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">
                        ANEXO DE AUDITORÍA EXTERNA · ANÁLISIS DE IMPACTO CRUZADO (MOC #2)
                    </div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.08rem;font-weight:700;color:#001c37;">
                        Dictamen Documento por Documento desde {html.escape(codigo_orig_res or 'Origen')}
                    </div>
                </div>
                <div style="display:flex;gap:6px;flex-wrap:wrap;">
                    <span style="background:#ffdad7;color:#8b191d;padding:4px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">{n_si} Sí requieren cambio</span>
                    <span style="background:#dcfce7;color:#166534;padding:4px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">{n_no} No requieren cambio</span>
                    <span style="background:#eff4ff;color:#003366;padding:4px 10px;border-radius:999px;font-size:0.72rem;font-weight:600;">Pestaña Anexo_Impacto_Cruzado en .xlsx</span>
                </div>
            </div>
            <div class="stitch-table-wrap">
                <table class="stitch-table">
                    <thead>
                        <tr>
                            <th>Código</th>
                            <th>Rev.</th>
                            <th>Relación con Origen</th>
                            <th>Dictamen</th>
                            <th>Justificación Técnica y Acción</th>
                        </tr>
                    </thead>
                    <tbody>{''.join(filas_imp_html)}</tbody>
                </table>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _renderizar_seccion_edicion_humana(
    resultado: Dict[str, Any],
    campos_actuales: Dict[str, Any],
    tipo_fmt: str,
    ruta_archivo: str,
    ext_doc: str,
) -> None:
    """Sección 03 · Validación humana con edición en 2 columnas y re-inyección inmediata."""
    campos_manuales = _obtener_campos_manuales(tipo_fmt)
    claves_editables = [k for k in campos_actuales.keys() if k.strip().lower() not in campos_manuales]
    claves_bloqueadas = [k for k in campos_actuales.keys() if k.strip().lower() in campos_manuales]

    msg_reinj_ok = st.session_state.pop("fabrica_reinj_ok_msg", None)
    if msg_reinj_ok:
        st.success(msg_reinj_ok)

    with st.container(border=True):
        st.markdown(
            f"""
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;">
                <div>
                    <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">
                        03 · VALIDACIÓN HUMANA
                    </div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.12rem;font-weight:700;color:#001c37;">
                        Revisión y Edición Rápida de Campos
                    </div>
                </div>
                <span style="font-size:0.78rem;color:#43474f;">
                    Edite cualquier celda antes de regenerar el archivo <code>{html.escape(ext_doc)}</code> al instante (re-inyección directa)
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        id_corrida = os.path.splitext(os.path.basename(ruta_archivo))[0] or resultado.get("base_nombre", "doc")
        with st.form("fabrica_form_editar_campos"):
            nuevos_valores: Dict[str, str] = {}
            col_izq, col_der = st.columns(2)

            for idx, clave in enumerate(claves_editables):
                val_str = "" if campos_actuales.get(clave) is None else str(campos_actuales.get(clave))
                etq_info = ETIQUETAS_CAMPOS_AMIGABLES.get(clave)
                label_campo = f"{etq_info[0]} ({etq_info[1]})" if etq_info else clave.replace("_", " ").title()

                contenedor_col = col_izq if idx % 2 == 0 else col_der
                with contenedor_col:
                    es_lista_larga = clave in ("actividad_a_realizar", "responsabilidades_autoridades")
                    if (
                        len(val_str) > 85
                        or "\n" in val_str
                        or es_lista_larga
                        or clave in (
                            "proposito_del_cambio",
                            "riesgo_potencial",
                            "efecto_integridad_sgc",
                            "recursos_necesarios",
                        )
                    ):
                        nuevos_valores[clave] = st.text_area(
                            label_campo,
                            value=val_str,
                            height=145 if es_lista_larga else 92,
                            key=f"fabrica_edit_{id_corrida}_{clave}",
                        )
                    else:
                        nuevos_valores[clave] = st.text_input(
                            label_campo,
                            value=val_str,
                            key=f"fabrica_edit_{id_corrida}_{clave}",
                        )

            if claves_bloqueadas:
                st.markdown("<div style='margin-top:6px;'></div>", unsafe_allow_html=True)
                cols_f = st.columns(min(2, len(claves_bloqueadas)))
                for idx_b, clave_b in enumerate(claves_bloqueadas):
                    nuevos_valores[clave_b] = ""
                    etq_b = ETIQUETAS_CAMPOS_AMIGABLES.get(clave_b, (clave_b.replace("_", " ").title(), "Reservado"))
                    with cols_f[idx_b % len(cols_f)]:
                        st.markdown(
                            f"""
                            <div style="background:#eff4ff;border:1px dashed #a7c8ff;border-radius:10px;padding:12px 14px;margin-bottom:8px;">
                                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
                                    <span style="font-size:0.80rem;font-weight:600;color:#001c37;">{html.escape(etq_b[0])}</span>
                                    <span style="background:#d6e4f9;color:#0f1c2c;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:600;">
                                        Espacio reservado para firma manual
                                    </span>
                                </div>
                                <div style="background:rgba(255,255,255,0.75);border:1px solid #d5e3ff;border-radius:7px;padding:7px 11px;font-size:0.78rem;color:#737780;">
                                    [ Pendiente de firma autógrafa / registro físico en {html.escape(etq_b[1])} ]
                                </div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )

            _, c_submit = st.columns([2, 1.2])
            with c_submit:
                guardar_cambios = st.form_submit_button(
                    "🔄 Guardar ajustes y regenerar documento",
                    use_container_width=True,
                )

            if guardar_cambios:
                ruta_plantilla = resultado.get("ruta_plantilla", "")
                ruta_canonica = resultado.get("ruta_canonica", "")
                if not es_ruta_segura(ruta_plantilla, CARPETA_PLANTILLAS):
                    st.error("No se encontró la plantilla maestra autorizada para re-inyectar.")
                elif not es_ruta_segura(ruta_archivo, CARPETA_DOCS_GENERADOS):
                    st.error("La ruta del documento generado ya no es válida o está fuera del directorio autorizado.")
                else:
                    try:
                        orquestador_formatos.reinyectar_documento(
                            ruta_plantilla=ruta_plantilla,
                            campos_editados=nuevos_valores,
                            ruta_salida=ruta_archivo,
                            ruta_canonica=ruta_canonica if es_ruta_segura(ruta_canonica, CARPETA_DOCS_GENERADOS) else None,
                            dictamen_impacto_cruzado=resultado.get("dictamen_impacto_cruzado") or None,
                            codigo_origen=resultado.get("codigo_origen", ""),
                        )
                        nuevo_sha = orquestador_formatos.calcular_sha256_archivo(ruta_archivo)
                        st.session_state["fabrica_campos_editables"] = dict(nuevos_valores)
                        resultado["campos_inyectados"] = dict(nuevos_valores)
                        resultado["sha256_documento"] = nuevo_sha
                        st.session_state["fabrica_reinj_ok_msg"] = (
                            "✅ Documento OpenXML, telemetría y bitácora de auditoría regenerados y re-sellados con SHA-256."
                        )
                        st.rerun()
                    except PermissionError:
                        st.error(
                            "No se pudo sobrescribir el documento porque parece estar abierto en Microsoft Excel o Word. "
                            "Ciérralo e intenta nuevamente."
                        )
                    except Exception as err_reinj:
                        st.error(f"Error al re-inyectar el documento OpenXML: {err_reinj}")


def _renderizar_acordeon_trazabilidad(resultado: Dict[str, Any], fuentes_lista: list) -> None:
    """Acordeón inferior con inventarios maestros, fuentes RAG y razonamiento CoT."""
    datos_inv = resultado.get("inventarios", {})
    with st.expander("🔗 Trazabilidad Documental (Inventarios Maestros y Fuentes RAG citadas)", expanded=False):
        t_col1, t_col2 = st.columns(2)
        with t_col1:
            todos_inv = datos_inv.get("formatos_oficiales", []) + datos_inv.get("procedimientos_oficiales", [])
            st.markdown(f"**Inventarios Maestros Consultados ({len(todos_inv)})**")
            if todos_inv:
                for item in todos_inv:
                    st.markdown(
                        f"- **`{item['codigo']}`** ({item['clasificacion']} · `{item['fuente_inventario']}`): "
                        f"{item['nombre_oficial']} | Rev: `{item['revision_vigente']}` | Resp: `{item['responsable']}`"
                    )
            else:
                st.caption("Sin coincidencias directas en inventarios Excel.")

        with t_col2:
            st.markdown(f"**Fuentes RAG Normativas Citadas ({len(fuentes_lista)})**")
            if fuentes_lista:
                for f_src in fuentes_lista:
                    st.markdown(f"- `{f_src}`")
            else:
                st.caption("Sin fuentes documentales adicionales.")

        redactor = resultado.get("redactor")
        razonamiento = getattr(redactor, "razonamiento", "") if redactor else ""
        if razonamiento:
            st.markdown("**Razonamiento técnico interno (Chain-of-Thought · Agente Redactor):**")
            st.info(razonamiento)


def renderizar_tab_generador(
    modelo_seleccionado: str,
    abrir_modal_rag_callback=None,
) -> None:
    """Renderiza la vista completa 01 + 02 + Visor Excel + 03 de Generar Documento."""
    if st.session_state.get("fabrica_instruccion_pendiente"):
        st.session_state["fabrica_instruccion_input"] = st.session_state.pop("fabrica_instruccion_pendiente")

    instruccion, ejecutar = _renderizar_seccion_entrada(modelo_seleccionado)

    ejecutar_pipeline_directo = False
    plan_para_ejecutar: Optional[Dict[str, Any]] = None
    subtipo_confirmado: Optional[str] = None
    respuestas_confirmadas: Optional[Dict[str, str]] = None
    alcance_impacto_confirmado: Optional[list] = None
    texto_para_ejecutar: str = ""

    if ejecutar:
        texto_limpio = (instruccion or "").strip()
        if len(texto_limpio) < 12:
            st.warning("Describe la solicitud técnica con al menos 12 caracteres para iniciar el análisis.")
        else:
            with st.spinner("Analizando causa raíz, entorno normativo y suficiencia de contexto..."):
                try:
                    plan_pv = orquestador_formatos.analizar_prevuelo_solicitud(
                        instruccion_usuario=texto_limpio,
                        model=modelo_seleccionado,
                    )
                    if plan_pv.get("bloqueo_gobernanza", False):
                        st.session_state.pop("fabrica_prevuelo_activo", None)
                        st.session_state["fabrica_bloqueo_gobernanza"] = {
                            "instruccion": texto_limpio,
                            "plan": plan_pv,
                        }
                    else:
                        st.session_state.pop("fabrica_bloqueo_gobernanza", None)
                        pregs_pv = plan_pv.get("preguntas_aclaratorias") or []
                        es_cruzado_pv = bool(plan_pv.get("es_impacto_cruzado", False))
                        red_pv = plan_pv.get("red_documental") or {}
                        tiene_red = bool(red_pv.get("relacionados"))

                        if (plan_pv.get("contexto_suficiente", True) and not pregs_pv) and not (es_cruzado_pv and tiene_red):
                            st.session_state.pop("fabrica_prevuelo_activo", None)
                            ejecutar_pipeline_directo = True
                            plan_para_ejecutar = plan_pv
                            texto_para_ejecutar = texto_limpio
                        else:
                            for k_old in [k for k in st.session_state.keys() if str(k).startswith("fabrica_prevuelo_resp_")]:
                                del st.session_state[k_old]
                            st.session_state.pop("fabrica_prevuelo_alcance_sel", None)
                            st.session_state.pop("fabrica_prevuelo_subtipo_sel", None)
                            st.session_state["fabrica_prevuelo_activo"] = {
                                "instruccion": texto_limpio,
                                "plan": plan_pv,
                            }
                except Exception as err_pv:
                    st.error(f"No se pudo analizar la solicitud en pre-vuelo: {err_pv}")

    bloqueo_activo = st.session_state.get("fabrica_bloqueo_gobernanza")
    slot_bloqueo = st.empty()
    if bloqueo_activo and not ejecutar_pipeline_directo:
        with slot_bloqueo.container():
            reclas = _renderizar_ventana_escalamiento_gerencial(bloqueo_activo)
        if reclas:
            st.session_state.pop("fabrica_bloqueo_gobernanza", None)
            slot_bloqueo.empty()
            ejecutar_pipeline_directo = True
            plan_para_ejecutar = reclas["plan"]
            subtipo_confirmado = reclas["subtipo_forzado"]
            texto_para_ejecutar = reclas["instruccion"]
    else:
        slot_bloqueo.empty()

    prevuelo_activo = st.session_state.get("fabrica_prevuelo_activo")
    slot_prevuelo = st.empty()
    if prevuelo_activo and not ejecutar_pipeline_directo:
        confirmado_pv = _renderizar_panel_prevuelo(prevuelo_activo, slot_prevuelo)
        if confirmado_pv:
            ejecutar_pipeline_directo = True
            plan_para_ejecutar = confirmado_pv["plan"]
            subtipo_confirmado = confirmado_pv["subtipo"]
            respuestas_confirmadas = confirmado_pv["respuestas"]
            alcance_impacto_confirmado = confirmado_pv["alcance"]
            texto_para_ejecutar = confirmado_pv["texto"]
    else:
        slot_prevuelo.empty()

    _ejecutar_o_mostrar_pipeline(
        ejecutar_pipeline_directo=ejecutar_pipeline_directo,
        modelo_seleccionado=modelo_seleccionado,
        texto_para_ejecutar=texto_para_ejecutar,
        plan_para_ejecutar=plan_para_ejecutar,
        subtipo_confirmado=subtipo_confirmado,
        respuestas_confirmadas=respuestas_confirmadas,
        alcance_impacto_confirmado=alcance_impacto_confirmado,
    )

    resultado: Optional[Dict[str, Any]] = st.session_state.get("fabrica_ultimo_resultado")
    if not resultado:
        if not prevuelo_activo and not bloqueo_activo and not ejecutar_pipeline_directo:
            renderizar_empty_state_qmsbot(
                titulo="¿Listo para generar tu próximo documento oficial SGC?",
                descripcion=(
                    "Selecciona uno de los ejemplos rápidos de arriba o redacta en lenguaje natural el cambio "
                    "que necesitas documentar. Cruzaré automáticamente tus Inventarios Maestros Excel y la base "
                    "normativa (API Spec Q1, ISO 9001:2015 y ASME) antes de sellar el archivo OpenXML."
                ),
                sugerencia="Incluye el código del procedimiento o área afectada (ej. PAC-12, PAC-31) para un mapeo inmediato.",
                pose="saludo",
                etiqueta_modulo="QMS-BOT · MÓDULO GENERACIÓN DOCUMENTAL",
            )
        return

    datos_coord = resultado.get("coordinador", {})
    campos_actuales: Dict[str, Any] = st.session_state.get(
        "fabrica_campos_editables",
        resultado.get("campos_inyectados", {}),
    )
    tipo_fmt = datos_coord.get("tipo_formato_detectado", "MOC")
    ficha_cat = buscar_formato_en_catalogo(tipo_fmt) or {}
    codigo_fmt = ficha_cat.get("codigo_formato", "PAC-30-01")

    ruta_archivo, sha_doc, ext_doc, fuentes_lista = _renderizar_kpis_y_descargas(
        resultado=resultado,
        campos_actuales=campos_actuales,
        tipo_fmt=tipo_fmt,
        codigo_fmt=codigo_fmt,
        modelo_seleccionado=modelo_seleccionado,
        abrir_modal_rag_callback=abrir_modal_rag_callback,
    )

    _renderizar_banner_moc2(resultado, campos_actuales, tipo_fmt)
    _renderizar_matriz_impacto_cruzado(resultado)

    renderizar_visor_excel_interactivo(
        ruta_archivo=ruta_archivo,
        campos_actuales=campos_actuales,
        tipo_formato=tipo_fmt,
        codigo_formato=codigo_fmt,
        sha256_doc=sha_doc,
        base_nombre=resultado.get("base_nombre", ""),
        fuentes_citadas=fuentes_lista,
    )

    auditor = resultado.get("auditor")
    informe_auditor = getattr(auditor, "informe_auditoria", "") if auditor else ""
    advertencias = str(resultado.get("advertencias", "") or "")
    renderizar_cajas_dictamen_stitch(informe_auditor=informe_auditor, advertencias=advertencias)
    st.write("")

    _renderizar_seccion_edicion_humana(resultado, campos_actuales, tipo_fmt, ruta_archivo, ext_doc)
    _renderizar_acordeon_trazabilidad(resultado, fuentes_lista)
