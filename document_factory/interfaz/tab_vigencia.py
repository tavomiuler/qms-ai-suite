"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 4: VIGENCIA DOCUMENTAL Y GESTOR VISUAL DE BASE DE CONOCIMIENTO SGC
=============================================================================
Interfaz limpia, cacheada y guiada (con acompañamiento de QMS-Bot) para:
  - Subir o actualizar procedimientos, manuales, DPS, formatos, WPS y normas
    con pre-análisis visual antes de modificar la base de datos.
  - Jubilar automáticamente versiones anteriores por `codigo_doc` (moviéndolas
    a `historico_obsoletos/` y retirando sus vectores previos en ChromaDB).
  - Aplicar OCR inteligente con Gemini ÚNICAMENTE cuando un PDF es imagen.
  - Auditar salud de la BD: desfases vs. Excel Maestro, pendientes en disco,
    cobertura multi-norma y bitácora inmutable de vigencia (`sgc_maestro.db`).
=============================================================================
"""

import html
import re
from pathlib import Path
from typing import Any, Dict, List
import streamlit as st

import gestor_vigencia as gv
from interfaz.estilos_fabrica import (
    renderizar_tarjeta_kpi,
    renderizar_banner_integridad_sgc,
)
from interfaz.mascota import (
    html_mascota_prevuelo,
    renderizar_empty_state_qmsbot,
)


@st.cache_data(ttl=30, show_spinner=False)
def _diagnosticar_salud_cacheado() -> Dict[str, Any]:
    """Cachea el diagnóstico de salud (30s) para que filtros y búsquedas en UI sean instantáneos."""
    return gv.diagnosticar_salud_bd()


@st.cache_data(max_entries=16, show_spinner=False)
def _analizar_carga_cacheado(nombre_archivo: str, sha256_archivo: str, contenido_bytes: bytes) -> Dict[str, Any]:
    """Cachea el pre-análisis del archivo cargado por (nombre, sha256) al alternar checkboxes."""
    _ = sha256_archivo
    return gv.analizar_carga_propuesta(nombre_archivo, contenido_bytes)


def _limpiar_caches_vigencia() -> None:
    _diagnosticar_salud_cacheado.clear()
    _analizar_carga_cacheado.clear()


def _renderizar_cabecera_vigencia(salud: Dict[str, Any]) -> None:
    """Cabecera Stitch + botón de sincronización y banner de estado con QMS-Bot."""
    c_tit, c_btn = st.columns([2.6, 1.1])
    with c_tit:
        st.markdown(
            """
            <div style="margin-bottom:6px;">
                <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">
                    MÓDULO DE CONTROL DOCUMENTAL · REPOSITORIO ÚNICO SGC
                </div>
                <div style="font-family:'Montserrat',sans-serif;font-size:1.50rem;font-weight:700;color:#001c37;margin-top:2px;">
                    Vigencia y Base de Conocimiento Documental
                </div>
                <div style="font-size:0.84rem;color:#43474f;margin-top:2px;">
                    Actualiza documentos vigentes (Procedimientos, DPS, Formatos, WPS y Normas) jubilando automáticamente revisiones obsoletas.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c_btn:
        st.markdown("<div style='padding-top:12px;'></div>", unsafe_allow_html=True)
        if st.button(
            "🔄 Sincronizar Base y Excels",
            type="primary",
            use_container_width=True,
            key="fabrica_vig_btn_sync",
        ):
            with st.spinner("Sincronizando catálogo maestro SQLite (WAL) y banderas multi-norma en ChromaDB..."):
                try:
                    res = gv.sincronizar_catalogo_y_metadatos_multinorma()
                    _limpiar_caches_vigencia()
                    st.session_state["fabrica_vig_flash_ok"] = (
                        f"✅ Base sincronizada: {res['documentos_sincronizados']} documentos en catálogo maestro "
                        f"({res['documentos_multinorma']} multi-norma API+ASME · {res['huerfanos_depurados']} huérfanos depurados)."
                    )
                    st.rerun()
                except Exception as err:
                    st.error(f"Error durante la sincronización: {err}")

    flash_ok = st.session_state.pop("fabrica_vig_flash_ok", None)
    if flash_ok:
        st.success(flash_ok)

    n_desf = len(salud["desfases_revision"])
    n_pend = len(salud["pendientes_disco"])
    if n_desf == 0 and n_pend == 0:
        st.markdown(
            html_mascota_prevuelo(
                modo="aclaracion",
                titulo="QMS-Bot · Base documental saludable y sin archivos pendientes",
                detalle=(
                    f"Todos los archivos en disco están indexados ({salud['total_vigentes']} vigentes · "
                    f"{salud['total_multinorma']} compartidos API+ASME). Cuando necesites cargar una nueva revisión o una DPS, súbela abajo."
                ),
            ),
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            html_mascota_prevuelo(
                modo="bloqueo" if n_desf > 0 else "aclaracion",
                titulo=f"QMS-Bot detectó {n_desf} desfase(s) de versión y {n_pend} archivo(s) por indexar",
                detalle=(
                    "Revisa la pestaña 'Desfases y Pendientes' abajo o sube directamente el PDF vigente "
                    "en el cargador guiado para reemplazar versiones anteriores sin riesgo de duplicados."
                ),
            ),
            unsafe_allow_html=True,
        )


def _renderizar_kpis_vigencia(salud: Dict[str, Any]) -> None:
    """4 tarjetas KPI del estado de la Base de Datos Dual (SQLite WAL + ChromaDB)."""
    por_tipo = salud["por_tipo"]
    resumen_tipos = (
        f"Proc: {por_tipo.get('procedimiento', 0)} · WPS: {por_tipo.get('wps', 0)} · "
        f"DPS: {por_tipo.get('dps', 0)} · Fmt: {por_tipo.get('formato', 0)}"
    )
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        renderizar_tarjeta_kpi("Documentos Vigentes", str(salud["total_vigentes"]), subtexto=resumen_tipos, icono="folder_managed")
    with k2:
        renderizar_tarjeta_kpi(
            "Fragmentos Activos",
            f"{salud['total_chunks_vigentes']:,}",
            subtexto=f"ChromaDB · {salud['chroma_mb']} MB",
            icono="database",
        )
    with k3:
        renderizar_tarjeta_kpi(
            "Multi-Norma (API+ASME)",
            str(salud["total_multinorma"]),
            subtexto="Visibles en ambos entornos",
            icono="hub",
            badge="Sin duplicar",
        )
    with k4:
        alertas = len(salud["desfases_revision"]) + len(salud["pendientes_disco"])
        renderizar_tarjeta_kpi(
            "Alertas de Vigencia",
            str(alertas),
            subtexto=f"{len(salud['desfases_revision'])} desfases · {len(salud['pendientes_disco'])} pendientes",
            icono="verified" if alertas == 0 else "notification_important",
            badge="Al día" if alertas == 0 else "Revisar",
        )


def _renderizar_tarjeta_preanalisis(analisis: Dict[str, Any]) -> None:
    """Muestra la tarjeta de confirmación visual antes de escribir en la base de datos."""
    leg = analisis["legibilidad"]
    previos = analisis["versiones_previas_vigentes"]

    if analisis["alerta_downgrade"]:
        st.error(
            "⚠️ **Cuidado · Posible versión más antigua:** El archivo cargado parece tener una revisión "
            "menor a la actualmente vigente en la base de datos. Verifica antes de confirmar."
        )
    elif analisis["es_identico_al_vigente"]:
        st.info("ℹ️ **Archivo idéntico (mismo SHA-256):** Este archivo exacto ya se encuentra publicado y vigente.")

    pill_accion = (
        f'<span style="background:#dbeafe;color:#1e40af;padding:3px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">'
        f'🔄 ACTUALIZACIÓN · Jubilará {len(previos)} versión(es) previa(s)</span>'
        if previos
        else '<span style="background:#dcfce7;color:#166534;padding:3px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">'
        '🆕 NUEVO DOCUMENTO EN SGC</span>'
    )
    pill_ocr = (
        '<span style="background:#fef3c7;color:#92400e;padding:3px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">'
        '📷 PDF Escaneado · Aplicará OCR con IA</span>'
        if leg["requiere_ocr"]
        else '<span style="background:#ecfdf5;color:#065f46;padding:3px 10px;border-radius:999px;font-size:0.72rem;font-weight:700;">'
        '⚡ Texto Nativo · Indexación local (0 costo API)</span>'
    )

    detalle_previos = ""
    if previos:
        lista_p = ", ".join(
            f"<code>{html.escape(p['nombre_archivo'])}</code> ({p['num_fragmentos']} fragmentos)"
            for p in previos
        )
        detalle_previos = (
            f'<div style="margin-top:6px;font-size:0.77rem;color:#1e3a8a;">'
            f'<strong>Al confirmar se archivará en <code>historico_obsoletos/</code> y se retirará de ChromaDB:</strong> {lista_p}'
            f'</div>'
        )

    st.markdown(
        f"""
        <div style="background:#f8faff;border:1px solid #c7d9ff;border-radius:10px;padding:12px 15px;margin:8px 0 12px 0;">
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px;">
                {pill_accion}
                {pill_ocr}
                <span style="font-family:monospace;font-size:0.71rem;color:#475569;">
                    {leg['paginas']} pág/hoja(s) · SHA-256: {analisis['sha256'][:14]}...
                </span>
            </div>
            {detalle_previos}
        </div>
        """,
        unsafe_allow_html=True,
    )


def _renderizar_formulario_publicacion(
    nombre_archivo: str,
    datos_bytes: bytes,
    analisis: Dict[str, Any],
    modelo_seleccionado: str,
) -> None:
    """Campos editables pre-llenados y botón de confirmación para publicar el documento vigente."""
    meta = analisis["meta"]
    leg = analisis["legibilidad"]
    suf = analisis["sha256"][:8]

    f1, f2, f3 = st.columns([1.1, 0.9, 1.3])
    with f1:
        cod_edit = st.text_input(
            "Código canónico del documento",
            value=meta["codigo_doc"],
            key=f"fabrica_vig_cod_{suf}",
            help="Código único usado para detectar y jubilar versiones anteriores (ej. PAC-12, DPS-AC-01, WPS-05-09).",
        ).strip().upper()
    with f2:
        rev_edit = st.text_input("Revisión / Versión", value=meta["revision"] or "Ver 01", key=f"fabrica_vig_rev_{suf}").strip()
    with f3:
        claves_tipo = list(gv.TIPOS_DOCUMENTO_SGC.keys())
        idx_t = claves_tipo.index(meta["tipo_doc"]) if meta["tipo_doc"] in claves_tipo else 0
        tipo_edit = st.selectbox(
            "Categoría documental",
            options=claves_tipo,
            index=idx_t,
            format_func=lambda k: gv.TIPOS_DOCUMENTO_SGC.get(k, k),
            key=f"fabrica_vig_tipo_{suf}",
        )

    st.markdown(
        '<div style="font-size:0.76rem;font-weight:600;color:#001c37;margin:4px 0 2px 0;">'
        'Entornos normativos donde aplicará este documento (evita la trampa multi-sistema):</div>',
        unsafe_allow_html=True,
    )
    chk1, chk2, chk3, c_pub = st.columns([0.85, 0.85, 0.85, 1.65])
    with chk1:
        ap_api = st.checkbox("API Q1 / 5L", value=bool(meta["aplica_api"]), key=f"fabrica_vig_api_{suf}")
    with chk2:
        ap_iso = st.checkbox("ISO 9001", value=bool(meta["aplica_iso"]), key=f"fabrica_vig_iso_{suf}")
    with chk3:
        ap_asme = st.checkbox("ASME", value=bool(meta["aplica_asme"]), key=f"fabrica_vig_asme_{suf}")
    with c_pub:
        btn_publicar = st.button("✅ Confirmar y Publicar Versión Vigente", type="primary", use_container_width=True, key=f"fabrica_vig_btn_pub_{suf}")

    if not btn_publicar:
        return
    if not cod_edit:
        st.error("Indica un código canónico válido antes de publicar.")
        return
    if not (ap_api or ap_iso or ap_asme):
        st.error("Selecciona al menos un entorno normativo (API Q1, ISO 9001 o ASME).")
        return

    m_rnum = re.search(r"(\d+)(?!.*\d)", rev_edit)
    rev_num_val = int(m_rnum.group(1)) if m_rnum else meta["revision_num"]
    msg_spin = (
        "Aplicando OCR inteligente con IA e indexando..."
        if leg["requiere_ocr"]
        else "Indexando nueva versión y jubilando registros previos..."
    )
    with st.spinner(msg_spin):
        try:
            res_pub = gv.publicar_documento_vigente(
                nombre_archivo=nombre_archivo,
                contenido_bytes=datos_bytes,
                codigo_doc=cod_edit,
                tipo_doc=tipo_edit,
                revision=rev_edit,
                revision_num=rev_num_val,
                aplica_api=ap_api,
                aplica_iso=ap_iso,
                aplica_asme=ap_asme,
                titulo=meta["titulo"],
                usar_ocr_gemini=True,
                modelo_ocr=modelo_seleccionado,
            )
            _limpiar_caches_vigencia()
            jub_txt = f" · Versiones jubiladas: {', '.join(res_pub['versiones_jubiladas'])}" if res_pub["versiones_jubiladas"] else ""
            st.session_state["fabrica_vig_flash_ok"] = (
                f"✅ **{res_pub['accion']} completada para `{res_pub['codigo_doc']}`:** "
                f"{res_pub['fragmentos_insertados']} fragmentos vigentes indexados "
                f"({res_pub['fragmentos_eliminados']} retirados · método: `{res_pub['metodo_extraccion']}`){jub_txt}."
            )
            st.rerun()
        except Exception as err_pub:
            st.error(f"No se pudo publicar el documento: {err_pub}")


def _renderizar_zona_carga_vigente(modelo_seleccionado: str) -> None:
    """Flujo visual guiado en 3 pasos para subir o actualizar un documento vigente."""
    with st.container(border=True):
        st.markdown(
            """
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;">
                <div>
                    <div style="font-size:0.70rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#003366;">
                        01 · CARGA Y ACTUALIZACIÓN ANTI-VERSIONES OBSOLETAS
                    </div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.15rem;font-weight:700;color:#001c37;margin-top:2px;">
                        Subir Nuevo Documento o Reemplazar Revisión Vigente
                    </div>
                </div>
                <span style="background:#eff4ff;color:#003366;padding:4px 11px;border-radius:999px;font-size:0.72rem;font-weight:600;">
                    1. Sube archivo · 2. Verifica tarjeta · 3. Publica
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )

        archivo_up = st.file_uploader(
            "Selecciona el archivo oficial vigente (.pdf, .docx o .xlsx)",
            type=["pdf", "docx", "xlsx"],
            key="fabrica_vig_uploader",
            help=(
                "Si el archivo corresponde a un código ya existente (ej. PAC-12 Ver 06 sobre Ver 05), "
                "el sistema jubilará automáticamente la versión anterior antes de indexar la nueva."
            ),
        )
        if archivo_up is None:
            st.caption(
                "💡 Acepta Procedimientos, Manuales, Descripciones de Puesto (DPS), Formatos, WPS y Normas. "
                "Si el PDF es escaneado (imagen), QMS-Bot activará OCR inteligente con IA automáticamente."
            )
            return

        datos_bytes = archivo_up.getvalue()
        sha_up = gv.calcular_sha256_bytes(datos_bytes)
        try:
            analisis = _analizar_carga_cacheado(archivo_up.name, sha_up, datos_bytes)
        except Exception as err_an:
            st.error(f"No se pudo analizar el archivo '{archivo_up.name}': {err_an}")
            return

        _renderizar_tarjeta_preanalisis(analisis)
        _renderizar_formulario_publicacion(archivo_up.name, datos_bytes, analisis, modelo_seleccionado)


def _renderizar_tabla_desfases(desfases: List[Dict[str, Any]]) -> None:
    st.markdown(f"#### ⚠️ Desfases de Revisión: Excel Maestro vs. Base Vectorial ({len(desfases)})")
    st.caption(
        "El Inventario Maestro Excel reporta una revisión más reciente que la indexada en ChromaDB. "
        "Sube el PDF de la revisión oficial en la Sección 01 arriba para actualizarlo en 1 paso."
    )
    filas_d = "".join(
        f"<tr>"
        f"<td><strong><code>{html.escape(d['codigo_doc'])}</code></strong></td>"
        f"<td>{html.escape(d['titulo'][:62])}</td>"
        f"<td><span style='background:#dcfce7;color:#166534;padding:2px 8px;border-radius:999px;font-weight:700;'>Rev {d['rev_excel']}</span></td>"
        f"<td><span style='background:#ffdad7;color:#8b191d;padding:2px 8px;border-radius:999px;font-weight:700;'>Ver {d['rev_bd']:02d}</span></td>"
        f"<td style='font-family:monospace;font-size:0.74rem;'>{html.escape(d['archivo_bd'])}</td>"
        f"</tr>"
        for d in desfases
    )
    st.markdown(
        f'<div class="stitch-table-wrap" style="margin-bottom:16px;">'
        f'<table class="stitch-table"><thead><tr>'
        f'<th>Código</th><th>Documento</th><th>Excel Maestro</th><th>En BD Vectorial</th><th>Archivo actual en BD</th>'
        f'</tr></thead><tbody>{filas_d}</tbody></table></div>',
        unsafe_allow_html=True,
    )


def _renderizar_tab_desfases_y_pendientes(salud: Dict[str, Any], modelo_seleccionado: str) -> None:
    """Sub-pestaña A: Desfases de revisión Excel vs BD y archivos en disco sin indexar."""
    desfases = salud["desfases_revision"]
    pendientes = salud["pendientes_disco"]

    if not desfases and not pendientes:
        renderizar_empty_state_qmsbot(
            titulo="¡Base Documental 100% sincronizada y al día!",
            descripcion=(
                "No se detectaron desfases de revisión contra el Inventario Maestro Excel ni archivos "
                "pendientes de indexar en las carpetas oficiales."
            ),
            sugerencia="Cuando liberes una nueva revisión o una DPS, cárgala arriba en la Sección 01.",
            pose="auditoria",
            etiqueta_modulo="QMS-BOT · AUDITORÍA DE VIGENCIA SGC",
        )
        return

    if desfases:
        _renderizar_tabla_desfases(desfases)

    if pendientes:
        c_p1, c_p2 = st.columns([2.2, 1.0])
        with c_p1:
            st.markdown(f"#### 📂 Archivos en Carpeta aún sin Indexar ({len(pendientes)})")
        with c_p2:
            if st.button(f"⚡ Indexar {len(pendientes)} Pendiente(s)", type="primary", use_container_width=True, key="fabrica_vig_btn_index_pend"):
                prog = st.progress(0.0, text="Iniciando indexación de archivos pendientes...")
                rutas_p = [Path(p["ruta_completa"]) for p in pendientes]

                def _cb_progreso(i: int, tot: int, msg: str) -> None:
                    prog.progress(min(1.0, i / max(1, tot)), text=f"[{i}/{tot}] {msg}")

                res_lote = gv.indexar_archivos_pendientes_en_lote(
                    archivos_pendientes=rutas_p,
                    usar_ocr_gemini=True,
                    modelo_ocr=modelo_seleccionado,
                    on_progress=_cb_progreso,
                )
                prog.empty()
                _limpiar_caches_vigencia()
                if res_lote["errores"]:
                    st.warning(f"Completado con {len(res_lote['errores'])} aviso(s): " + " · ".join(res_lote["errores"][:4]))
                st.session_state["fabrica_vig_flash_ok"] = (
                    f"✅ Indexados {res_lote['procesados']} archivo(s) pendientes ({res_lote['ocr_usados']} con OCR inteligente IA)."
                )
                st.rerun()

        filas_p = "".join(
            f"<tr><td><code>{html.escape(p['codigo_doc'])}</code></td>"
            f"<td>{html.escape(gv.TIPOS_DOCUMENTO_SGC.get(p['tipo_doc'], p['tipo_doc']))}</td>"
            f"<td>{html.escape(p['nombre_archivo'])}</td>"
            f"<td style='font-family:monospace;font-size:0.74rem;'>{html.escape(p['ruta_relativa'])}</td>"
            f"<td>{p['kb']} KB</td></tr>"
            for p in pendientes[:50]
        )
        st.markdown(
            f'<div class="stitch-table-wrap"><table class="stitch-table"><thead><tr>'
            f'<th>Código</th><th>Tipo</th><th>Archivo</th><th>Ubicación</th><th>Tamaño</th>'
            f'</tr></thead><tbody>{filas_p}</tbody></table></div>',
            unsafe_allow_html=True,
        )


def _renderizar_tab_biblioteca_vigente(salud: Dict[str, Any]) -> None:
    """Sub-pestaña B: Buscador y tabla filtrable de documentos vigentes en `sgc_maestro.db`."""
    docs: List[Dict[str, Any]] = salud["documentos_vigentes"]
    f1, f2, f3 = st.columns([2.0, 1.2, 1.0])
    with f1:
        q = st.text_input(
            "Buscar documento vigente",
            placeholder="🔍 Buscar por código (PAC-12, WPS-05, DPS-01), título o nombre de archivo...",
            label_visibility="collapsed",
            key="fabrica_vig_search",
        ).strip().lower()
    with f2:
        opciones_t = ["Todos los tipos"] + list(gv.TIPOS_DOCUMENTO_SGC.keys())
        f_tipo = st.selectbox(
            "Tipo",
            options=opciones_t,
            format_func=lambda k: "Todos los tipos" if k == "Todos los tipos" else gv.TIPOS_DOCUMENTO_SGC.get(k, k),
            label_visibility="collapsed",
            key="fabrica_vig_filtro_tipo",
        )
    with f3:
        f_ent = st.selectbox(
            "Entorno",
            options=["Todos los entornos", "API Q1 / ISO", "ASME", "Multi-Norma (Ambos)"],
            label_visibility="collapsed",
            key="fabrica_vig_filtro_ent",
        )

    filtrados = [
        d for d in docs
        if (f_tipo == "Todos los tipos" or d.get("tipo_doc") == f_tipo)
        and (
            f_ent == "Todos los entornos"
            or (f_ent == "API Q1 / ISO" and d.get("aplica_api"))
            or (f_ent == "ASME" and d.get("aplica_asme"))
            or (f_ent == "Multi-Norma (Ambos)" and d.get("aplica_api") and d.get("aplica_asme"))
        )
        and (
            not q
            or q in f"{d.get('codigo_doc', '')} {d.get('titulo', '')} {d.get('nombre_archivo', '')} {d.get('tipo_doc', '')}".lower()
        )
    ]

    if not filtrados:
        renderizar_empty_state_qmsbot(
            titulo="No se encontraron documentos vigentes con ese filtro",
            descripcion=(
                "Ningún documento en el Catálogo Maestro coincide con la búsqueda o categoría seleccionada "
                "(si buscas DPS o Formatos y aún no los cargas, puedes subirlos en la Sección 01 arriba)."
            ),
            sugerencia="Limpia los filtros o sube el primer documento de esa categoría en el cargador superior.",
            pose="documentos",
            etiqueta_modulo="QMS-BOT · BIBLIOTECA VIGENTE SGC",
        )
        return

    st.caption(f"Mostrando {min(len(filtrados), 100)} de {len(filtrados)} documentos vigentes.")
    filas_b = []
    for d in filtrados[:100]:
        pills = []
        if d.get("aplica_api"):
            pills.append('<span style="background:#dbeafe;color:#1e40af;padding:1px 7px;border-radius:999px;font-size:0.67rem;font-weight:700;">API/ISO</span>')
        if d.get("aplica_asme"):
            pills.append('<span style="background:#fee2e2;color:#991b1b;padding:1px 7px;border-radius:999px;font-size:0.67rem;font-weight:700;">ASME</span>')
        met = d.get("metodo_extraccion", "texto_nativo")
        etq_met = "OCR IA" if met == "ocr_gemini" else met.replace("_", " ").title()
        filas_b.append(
            f"<tr><td><strong><code>{html.escape(d.get('codigo_doc', ''))}</code></strong></td>"
            f"<td>{html.escape(gv.TIPOS_DOCUMENTO_SGC.get(d.get('tipo_doc', ''), d.get('tipo_doc', '')))}</td>"
            f"<td>{html.escape((d.get('titulo') or d.get('nombre_archivo') or '')[:64])}</td>"
            f"<td><code>{html.escape(d.get('revision') or '—')}</code></td>"
            f"<td>{' '.join(pills)}</td>"
            f"<td>{int(d.get('num_fragmentos', 0)):,}</td>"
            f"<td style='font-size:0.73rem;color:#475569;'>{html.escape(etq_met)}</td></tr>"
        )

    st.markdown(
        f'<div class="stitch-table-wrap"><table class="stitch-table"><thead><tr>'
        f'<th>Código</th><th>Categoría</th><th>Título / Archivo</th><th>Rev.</th><th>Alcance</th><th>Chunks</th><th>Extracción</th>'
        f'</tr></thead><tbody>{"".join(filas_b)}</tbody></table></div>',
        unsafe_allow_html=True,
    )


def _renderizar_tab_historial_vigencia(salud: Dict[str, Any]) -> None:
    """Sub-pestaña C: Bitácora inmutable de cambios de vigencia (`historial_vigencia`)."""
    hist = salud["historial_reciente"]
    if not hist:
        renderizar_empty_state_qmsbot(
            titulo="Sin movimientos de vigencia registrados todavía",
            descripcion="Cada alta, reemplazo de revisión, jubilación automática o sincronización quedará auditada aquí.",
            pose="auditoria",
            etiqueta_modulo="QMS-BOT · BITÁCORA DE VIGENCIA",
        )
        return

    filas_h = "".join(
        f"<tr><td style='font-family:monospace;font-size:0.73rem;'>{html.escape(h['fecha_utc'])}</td>"
        f"<td><strong>{html.escape(h['accion'])}</strong></td>"
        f"<td><code>{html.escape(h['codigo_doc'])}</code></td>"
        f"<td style='font-size:0.76rem;'>{html.escape(h['archivo_nuevo'] or '—')}</td>"
        f"<td style='font-size:0.76rem;color:#8b191d;'>{html.escape(h['archivo_obsoleto'] or '—')}</td>"
        f"<td style='font-family:monospace;font-size:0.74rem;'>-{h['fragmentos_eliminados']} / +{h['fragmentos_insertados']}</td>"
        f"<td style='font-size:0.74rem;color:#475569;'>{html.escape(h['detalle'][:90])}</td></tr>"
        for h in hist
    )
    st.markdown(
        f'<div class="stitch-table-wrap"><table class="stitch-table"><thead><tr>'
        f'<th>Fecha (UTC)</th><th>Acción</th><th>Código</th><th>Archivo Nuevo</th><th>Jubilado</th><th>Chunks</th><th>Detalle</th>'
        f'</tr></thead><tbody>{filas_h}</tbody></table></div>',
        unsafe_allow_html=True,
    )


def renderizar_tab_vigencia(modelo_seleccionado: str = "gemini-3.5-flash-lite") -> None:
    """Punto de entrada del Módulo 4: Vigencia Documental y Base de Conocimiento SGC."""
    salud = _diagnosticar_salud_cacheado()
    _renderizar_cabecera_vigencia(salud)
    _renderizar_kpis_vigencia(salud)
    st.write("")

    _renderizar_zona_carga_vigente(modelo_seleccionado=modelo_seleccionado)
    st.write("")

    t_desf, t_bib, t_hist = st.tabs([
        f"⚠️ Desfases y Pendientes ({len(salud['desfases_revision']) + len(salud['pendientes_disco'])})",
        f"📚 Biblioteca Vigente ({salud['total_vigentes']})",
        f"🧾 Historial de Vigencia ({len(salud['historial_reciente'])})",
    ])
    with t_desf:
        _renderizar_tab_desfases_y_pendientes(salud, modelo_seleccionado=modelo_seleccionado)
    with t_bib:
        _renderizar_tab_biblioteca_vigente(salud)
    with t_hist:
        _renderizar_tab_historial_vigencia(salud)

    renderizar_banner_integridad_sgc(
        titulo="Control Documental Dual SGC (SQLite WAL + ChromaDB Vectorial)",
        descripcion=(
            "Cada actualización jubila automáticamente las revisiones obsoletas por código canónico, "
            "conserva respaldo físico en historico_obsoletos/ y aplica OCR inteligente solo en documentos escaneados."
        ),
        etiqueta_derecha="CERO VERSIONES FANTASMA · API Q1 / ISO 9001 / ASME",
    )
