"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 3: CATÁLOGO Y BIBLIOTECA DE FORMATOS SGC + MAPEO OPENXML
=============================================================================
Implementa la pantalla de Catálogo de Stitch con datos 100% reales:
  - Cruza `Fabrica_Formatos/catalogo_formatos.json` (plantillas automatizadas)
    con los 179 formatos oficiales de `INVENTARIO DE FORMATOS.xlsx` (marcando
    los restantes como 'Pendiente de plantilla').
  - Selector de vista Tarjetas / Matriz, filtros por Sistema y Automatización.
  - Matriz técnica de mapeo celda por celda leída en tiempo real con `openpyxl`
    desde la plantilla activa (`Hoja!A5` .. `Hoja!J5` y bloques de firma).
  - Editor modal de esquema JSON (`reglas_*.json`) y registro de nuevas plantillas.
=============================================================================
"""

import io
import os
import re
import json
import html
import zipfile
from typing import Dict, Any, List, Optional, Callable
import openpyxl
import streamlit as st

import orquestador_formatos
from config_sgc import (
    CARPETA_PLANTILLAS,
    CARPETA_REGLAS,
    RUTA_CATALOGO_JSON,
    es_ruta_segura,
    mime_por_extension,
    escribir_json_atomico,
)
from consultor_inventarios import (
    cargar_catalogo_formatos,
    listar_inventario_completo_formatos,
    inspeccionar_mapeo_plantilla,
    cargar_playbook_reglas,
    limpiar_cache_inventarios,
)
from interfaz.estilos_fabrica import (
    renderizar_tarjeta_kpi,
    renderizar_banner_integridad_sgc,
)
from interfaz.mascota import renderizar_empty_state_qmsbot


def _validar_bytes_plantilla_openxml(contenido: bytes, ext: str) -> Optional[str]:
    """
    Valida que el archivo cargado sea un libro `.xlsx` o documento `.docx` OpenXML íntegro
    antes de escribirlo en `Plantillas_Vacias/`. Devuelve mensaje de error o `None` si es válido.
    """
    if ext not in (".xlsx", ".docx"):
        return f"Extensión no permitida '{ext}'. Solo se aceptan `.xlsx` o `.docx`."
    if not contenido:
        return "El archivo de plantilla está vacío."

    buf = io.BytesIO(contenido)
    if ext == ".xlsx":
        try:
            wb = openpyxl.load_workbook(buf, read_only=True)
            try:
                if not wb.sheetnames:
                    return "El libro Excel no contiene ninguna hoja válida."
            finally:
                wb.close()
        except Exception as err:
            return f"El archivo `.xlsx` está dañado o no es un Excel OpenXML válido ({type(err).__name__})."
    else:
        try:
            with zipfile.ZipFile(buf, "r") as zf:
                if "word/document.xml" not in zf.namelist():
                    return "El archivo `.docx` no contiene `word/document.xml`."
        except Exception as err:
            return f"El archivo `.docx` está dañado o no es un Word OpenXML válido ({type(err).__name__})."
    return None


@st.cache_data(ttl=60, show_spinner=False)
def obtener_inventario_formatos_cacheado() -> List[Dict[str, Any]]:
    """Lee INVENTARIO DE FORMATOS.xlsx con caché en RAM (60s) para navegación instantánea."""
    return listar_inventario_completo_formatos()


@st.cache_data(show_spinner=False, max_entries=32)
def _inspeccionar_mapeo_cacheado(
    ruta_plantilla: str,
    mtime_pl: int,
    ruta_reglas: str,
    mtime_rg: int,
    campos_manuales: tuple,
) -> List[Dict[str, str]]:
    """Cachea el cruce OpenXML vs JSON por timestamp de ambos archivos para evitar releer Excels."""
    _ = (mtime_pl, mtime_rg)
    return inspeccionar_mapeo_plantilla(
        ruta_plantilla,
        ruta_reglas,
        campos_manuales=list(campos_manuales),
    )


def _inspeccionar_mapeo_rapido(
    ruta_plantilla: str,
    ruta_reglas: str,
    campos_manuales: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    m_pl = os.stat(ruta_plantilla).st_mtime_ns if (ruta_plantilla and os.path.isfile(ruta_plantilla)) else 0
    m_rg = os.stat(ruta_reglas).st_mtime_ns if (ruta_reglas and os.path.isfile(ruta_reglas)) else 0
    return _inspeccionar_mapeo_cacheado(
        ruta_plantilla or "",
        m_pl,
        ruta_reglas or "",
        m_rg,
        tuple(campos_manuales or []),
    )


@st.cache_data(show_spinner=False, max_entries=16)
def _sha256_plantilla_cacheado(ruta_plantilla: str, mtime_ns: int) -> str:
    _ = mtime_ns
    return orquestador_formatos.calcular_sha256_archivo(ruta_plantilla)


def _auditar_plantillas_catalogo() -> Dict[str, Any]:
    """
    Limpia la caché del inventario y verifica la integridad real de cada formato activo
    en `catalogo_formatos.json`: existencia de plantilla, validez del JSON de reglas y
    coincidencia real de marcadores OpenXML.
    """
    limpiar_cache_inventarios()
    obtener_inventario_formatos_cacheado.clear()
    _inspeccionar_mapeo_cacheado.clear()
    _sha256_plantilla_cacheado.clear()
    activos = cargar_catalogo_formatos()
    inv = obtener_inventario_formatos_cacheado()
    problemas: List[str] = []
    verificados_ok = 0
    playbooks_ok = 0

    for fmt in activos:
        cod = fmt.get("codigo_formato") or fmt.get("tipo_formato") or "FMT"
        pl = fmt.get("plantilla", "")
        rg = fmt.get("reglas", "")
        ruta_pl = os.path.join(CARPETA_PLANTILLAS, pl) if pl else ""
        ruta_rg = os.path.join(CARPETA_REGLAS, rg) if rg else ""

        if not (ruta_pl and os.path.isfile(ruta_pl)):
            problemas.append(f"{cod}: falta plantilla `{pl}`")
            continue
        if not (ruta_rg and os.path.isfile(ruta_rg)):
            problemas.append(f"{cod}: falta archivo de reglas `{rg}`")
            continue
        try:
            with open(ruta_rg, "r", encoding="utf-8") as fr:
                reglas_obj = json.load(fr)
            if not isinstance(reglas_obj, dict) or not reglas_obj:
                problemas.append(f"{cod}: `{rg}` no contiene un objeto JSON válido")
                continue
        except Exception as err:
            problemas.append(f"{cod}: error de sintaxis JSON en `{rg}` ({err})")
            continue

        ext_pl = os.path.splitext(ruta_pl)[1].lower()
        etiqueta_office = "Excel" if ext_pl == ".xlsx" else "Word"
        if ext_pl in (".xlsx", ".docx"):
            mapeo = inspeccionar_mapeo_plantilla(
                ruta_pl, ruta_rg, campos_manuales=fmt.get("campos_manuales_vacios", [])
            )
            sin_coord = [m["campo"] for m in mapeo if m.get("celda") == "Mapeo JSON"]
            if sin_coord:
                problemas.append(f"{cod}: campos sin marcador en {etiqueta_office} ({', '.join(sin_coord)})")
                continue

        # Auditar también cada Playbook especializado (subtipos)
        subtipos_ok_fmt = True
        for clave_sub, info_sub in (fmt.get("subtipos") or {}).items():
            rg_sub = info_sub.get("reglas", "")
            ruta_sub = os.path.join(CARPETA_REGLAS, rg_sub) if rg_sub else ""
            if not (ruta_sub and os.path.isfile(ruta_sub)):
                problemas.append(f"{cod}/{clave_sub}: falta Playbook `{rg_sub}`")
                subtipos_ok_fmt = False
                continue
            try:
                pb_data = cargar_playbook_reglas(ruta_sub)
                if not pb_data.get("campos"):
                    problemas.append(f"{cod}/{clave_sub}: Playbook `{rg_sub}` sin diccionario de campos")
                    subtipos_ok_fmt = False
                    continue
                if ext_pl in (".xlsx", ".docx"):
                    mapeo_sub = inspeccionar_mapeo_plantilla(
                        ruta_pl, ruta_sub, campos_manuales=fmt.get("campos_manuales_vacios", [])
                    )
                    sin_c_sub = [m["campo"] for m in mapeo_sub if m.get("celda") == "Mapeo JSON"]
                    if sin_c_sub:
                        problemas.append(f"{cod}/{clave_sub}: campos sin marcador en {etiqueta_office} ({', '.join(sin_c_sub)})")
                        subtipos_ok_fmt = False
                        continue
                playbooks_ok += 1
            except Exception as err_sub:
                problemas.append(f"{cod}/{clave_sub}: error en `{rg_sub}` ({err_sub})")
                subtipos_ok_fmt = False

        if subtipos_ok_fmt:
            verificados_ok += 1

    return {
        "activos_ok": verificados_ok,
        "total_activos": len(activos),
        "playbooks_ok": playbooks_ok,
        "total_inventario": len(inv),
        "problemas": problemas,
    }


def _construir_lista_unificada_formatos() -> List[Dict[str, Any]]:
    """
    Une los formatos activos de `catalogo_formatos.json` con todos los registros
    oficiales de `INVENTARIO DE FORMATOS.xlsx` sin duplicar códigos.
    """
    activos_cat = cargar_catalogo_formatos()
    inv_excel = obtener_inventario_formatos_cacheado()

    mapa_inv_por_cod = {
        re.sub(r"\s+", "", it["codigo_canonico"].upper()): it for it in inv_excel
    }

    unificados: List[Dict[str, Any]] = []
    codigos_ya_incluidos = set()

    # 1. Primero los formatos con plantilla activa en la Fábrica
    for fmt in activos_cat:
        cod = (fmt.get("codigo_formato") or fmt.get("tipo_formato") or "FMT").strip()
        cod_norm = re.sub(r"\s+", "", cod.upper())
        codigos_ya_incluidos.add(cod_norm)

        ficha_inv = mapa_inv_por_cod.get(cod_norm, {})
        archivo_plantilla = fmt.get("plantilla", "")
        archivo_reglas = fmt.get("reglas", "")
        ruta_pl = os.path.join(CARPETA_PLANTILLAS, archivo_plantilla) if archivo_plantilla else ""
        ruta_rg = os.path.join(CARPETA_REGLAS, archivo_reglas) if archivo_reglas else ""
        ok_pl = os.path.isfile(ruta_pl)
        ok_rg = os.path.isfile(ruta_rg)

        mapeo = (
            _inspeccionar_mapeo_rapido(
                ruta_pl,
                ruta_rg,
                campos_manuales=fmt.get("campos_manuales_vacios", []),
            )
            if (ok_pl or ok_rg)
            else []
        )
        ext = os.path.splitext(archivo_plantilla)[1].lower() or ".xlsx"
        manuales = fmt.get("campos_manuales_vacios", [])

        unificados.append({
            "automatizado": ok_pl and ok_rg,
            "tipo_formato": fmt.get("tipo_formato", "DOC"),
            "codigo": cod,
            "nombre": fmt.get("nombre_oficial") or ficha_inv.get("nombre_oficial") or cod,
            "descripcion": (
                f"Plantilla automatizada en Fábrica SGC ({archivo_plantilla}). "
                f"Palabras clave: {', '.join(fmt.get('palabras_clave', [])[:5])}."
            ),
            "sistema": ficha_inv.get("sistema") or "API Q1 · ISO 9001 · ASME",
            "procedimiento_padre": fmt.get("procedimiento_padre") or ficha_inv.get("procedimiento_padre") or "SGC",
            "revision": ficha_inv.get("revision_vigente") or "Vigente",
            "ultima_revision": ficha_inv.get("ultima_revision") or "Oficial",
            "responsable": ficha_inv.get("responsable") or "ASC",
            "tipo_archivo": "Libro Excel (.xlsx) OpenXML" if ext == ".xlsx" else "Documento Word (.docx)",
            "ext": ext,
            "plantilla_nombre": archivo_plantilla,
            "reglas_nombre": archivo_reglas,
            "ruta_plantilla": ruta_pl if ok_pl else "",
            "ruta_reglas": ruta_rg if ok_rg else "",
            "num_celdas_mapeadas": len([m for m in mapeo if m.get("campo") != "bloque_firmas_autografas"]),
            "num_firmas_manuales": len(manuales),
            "mapeo_detalle": mapeo,
            "campos_manuales": manuales,
            "subtipos": fmt.get("subtipos") or {},
        })

    # 2. Después todos los demás formatos oficiales de INVENTARIO DE FORMATOS.xlsx
    for it in inv_excel:
        cod_norm = re.sub(r"\s+", "", it["codigo_canonico"].upper())
        if cod_norm in codigos_ya_incluidos:
            continue
        codigos_ya_incluidos.add(cod_norm)

        unificados.append({
            "automatizado": False,
            "tipo_formato": it["codigo_canonico"],
            "codigo": it["codigo_canonico"],
            "nombre": it["nombre_oficial"],
            "descripcion": it["descripcion"],
            "sistema": it["sistema"],
            "procedimiento_padre": it["procedimiento_padre"],
            "revision": it["revision_vigente"],
            "ultima_revision": it["ultima_revision"] or "Registrado",
            "responsable": it["responsable"],
            "tipo_archivo": "Sin plantilla (.xlsx/.docx)",
            "ext": "",
            "plantilla_nombre": "",
            "reglas_nombre": "",
            "ruta_plantilla": "",
            "ruta_reglas": "",
            "num_celdas_mapeadas": 0,
            "num_firmas_manuales": 0,
            "mapeo_detalle": [],
            "campos_manuales": [],
            "subtipos": {},
        })

    return unificados


@st.dialog("Esquema JSON de Reglas de Llenado IA", width="large")
def _modal_editar_reglas_json(codigo: str, ruta_reglas: str) -> None:
    """Permite inspeccionar y actualizar de forma validada el diccionario JSON de reglas."""
    if not es_ruta_segura(ruta_reglas, CARPETA_REGLAS):
        st.error("Archivo de reglas fuera del directorio permitido.")
        return

    try:
        with open(ruta_reglas, "r", encoding="utf-8") as f:
            contenido_actual = f.read()
    except OSError as err:
        st.error(f"No se pudo leer el archivo de reglas: {err}")
        return

    st.caption(
        f"Editando `{os.path.basename(ruta_reglas)}` para el formato **{codigo}**. "
        "Cada clave corresponde al marcador en la plantilla OpenXML y su valor define la regla para Redactor y Capturista."
    )
    nuevo_json_txt = st.text_area(
        "Diccionario JSON de campos:",
        value=contenido_actual,
        height=340,
        key=f"fabrica_cat_editor_json_{codigo}",
    )

    if st.button(
        "💾 Validar y Guardar Esquema JSON",
        type="primary",
        use_container_width=True,
        key=f"fabrica_cat_save_json_{codigo}",
    ):
        try:
            obj = json.loads(nuevo_json_txt)
            if not isinstance(obj, dict) or not obj:
                st.error("El esquema debe ser un objeto JSON no vacío `{ \"campo\": \"instrucción\" }`.")
                return
            if ("subtipo" in obj or "campos" in obj) and (
                not isinstance(obj.get("campos"), dict) or not obj.get("campos")
            ):
                st.error("En un esquema tipo Playbook, la clave `campos` debe ser un objeto JSON no vacío.")
                return
            escribir_json_atomico(ruta_reglas, obj)
            limpiar_cache_inventarios()
            obtener_inventario_formatos_cacheado.clear()
            _inspeccionar_mapeo_cacheado.clear()
            st.session_state["fabrica_cat_flash_ok"] = (
                f"✅ Esquema JSON `{os.path.basename(ruta_reglas)}` actualizado correctamente."
            )
            st.rerun()
        except json.JSONDecodeError as err:
            st.error(f"JSON inválido (corrige la sintaxis antes de guardar): {err}")
        except OSError as err_io:
            st.error(f"No se pudo guardar el archivo de reglas en disco: {err_io}")


@st.dialog("Registrar / Vincular Nueva Plantilla Oficial SGC", width="large")
def _modal_registrar_formato(prefill: Optional[Dict[str, str]] = None) -> None:
    """Permite subir una plantilla .xlsx/.docx, su reglas_*.json y darla de alta en catalogo_formatos.json."""
    datos_pre = prefill or {}
    sufijo_k = re.sub(r"[^A-Za-z0-9]", "_", datos_pre.get("codigo", "nuevo")) or "nuevo"
    st.caption(
        "Sube la plantilla maestra vacía (`.xlsx` o `.docx`) con marcadores de campo y su esquema JSON de reglas "
        "para habilitar la generación automatizada con los 6 agentes."
    )

    c1, c2 = st.columns(2)
    with c1:
        tipo_id = st.text_input(
            "Identificador corto (ej. PNC, ITP, WPS)",
            value=datos_pre.get("tipo_sugerido", ""),
            placeholder="PNC",
            key=f"fabrica_cat_reg_tipo_{sufijo_k}",
        ).strip().upper()
        codigo_fmt = st.text_input(
            "Código Oficial SGC",
            value=datos_pre.get("codigo", ""),
            placeholder="PAC-08-01",
            key=f"fabrica_cat_reg_cod_{sufijo_k}",
        ).strip().upper()
    with c2:
        proc_padre = st.text_input(
            "Procedimiento Padre",
            value=datos_pre.get("procedimiento_padre", ""),
            placeholder="PAC-08",
            key=f"fabrica_cat_reg_padre_{sufijo_k}",
        ).strip().upper()
        manuales_str = st.text_input(
            "Campos reservados firma manual (separados por coma)",
            value="aprobacion, fecha_cierre",
            key=f"fabrica_cat_reg_man_{sufijo_k}",
        )

    nombre_oficial = st.text_input(
        "Nombre Oficial del Formato",
        value=datos_pre.get("nombre", ""),
        placeholder="Reporte de Producto No Conforme",
        key=f"fabrica_cat_reg_nom_{sufijo_k}",
    ).strip()

    palabras_str = st.text_input(
        "Palabras clave para el Agente Coordinador (separadas por coma)",
        value=f"{codigo_fmt}, {nombre_oficial}" if codigo_fmt else "",
        key=f"fabrica_cat_reg_kw_{sufijo_k}",
    )

    archivo_pl = st.file_uploader(
        "Plantilla maestra vacía (.xlsx o .docx)",
        type=["xlsx", "docx"],
        key=f"fabrica_cat_reg_file_{sufijo_k}",
    )
    json_reglas_txt = st.text_area(
        "Esquema JSON de Reglas de Llenado (`{\"campo\": \"regla técnica...\"}`)",
        value='{\n  "fecha_solicitud": "Fecha oficial en formato DD/MM/AAAA.",\n  "descripcion_tecnica": "Descripción técnica detallada conforme a normas SGC.",\n  "aprobacion": "DEJAR VACÍO (cadena vacía \'\'). Espacio reservado exclusivamente para firma manual."\n}',
        height=170,
        key=f"fabrica_cat_reg_json_{sufijo_k}",
    )

    if st.button(
        "🚀 Guardar Plantilla y Activar en Catálogo",
        type="primary",
        use_container_width=True,
        key=f"fabrica_cat_reg_submit_{sufijo_k}",
    ):
        tipo_seguro = re.sub(r"[^A-Z0-9_-]", "", tipo_id)
        if not tipo_seguro or not codigo_fmt or not nombre_oficial or archivo_pl is None:
            st.warning("Completa el identificador, código, nombre oficial y sube el archivo `.xlsx`/`.docx`.")
            return
        try:
            reglas_obj = json.loads(json_reglas_txt)
            if not isinstance(reglas_obj, dict) or not reglas_obj:
                raise ValueError("El JSON debe ser un objeto clave-valor no vacío.")
        except Exception as err:
            st.error(f"Error en el JSON de reglas: {err}")
            return

        # Leer catálogo actual antes de escribir archivos para evitar sobrescribirlo si está corrupto
        data_cat: Dict[str, Any] = {"version_catalogo": "1.1", "formatos": []}
        if os.path.isfile(RUTA_CATALOGO_JSON):
            try:
                with open(RUTA_CATALOGO_JSON, "r", encoding="utf-8") as fc:
                    cargado = json.load(fc)
                if not isinstance(cargado, dict) or not isinstance(cargado.get("formatos", []), list):
                    raise ValueError("Estructura de catalogo_formatos.json inválida.")
                data_cat = cargado
            except Exception as err_cat:
                st.error(
                    f"No se pudo leer `catalogo_formatos.json` de forma segura ({err_cat}). "
                    "Operación cancelada para evitar pérdida de formatos existentes."
                )
                return

        ext = os.path.splitext(archivo_pl.name)[1].lower()
        bytes_pl = archivo_pl.getvalue()
        err_pl = _validar_bytes_plantilla_openxml(bytes_pl, ext)
        if err_pl:
            st.error(err_pl)
            return

        os.makedirs(CARPETA_PLANTILLAS, exist_ok=True)
        os.makedirs(CARPETA_REGLAS, exist_ok=True)

        nombre_pl = f"plantilla_{tipo_seguro}{ext}"
        nombre_rg = f"reglas_{tipo_seguro}.json"

        try:
            with open(os.path.join(CARPETA_PLANTILLAS, nombre_pl), "wb") as fp:
                fp.write(bytes_pl)
            escribir_json_atomico(os.path.join(CARPETA_REGLAS, nombre_rg), reglas_obj)

            existente = next(
                (f for f in data_cat.get("formatos", []) if f.get("tipo_formato", "").upper() == tipo_seguro),
                None,
            )
            lista_fmt = [
                f for f in data_cat.get("formatos", [])
                if f.get("tipo_formato", "").upper() != tipo_seguro
            ]
            nueva_entrada: Dict[str, Any] = {
                "tipo_formato": tipo_seguro,
                "codigo_formato": codigo_fmt,
                "nombre_oficial": nombre_oficial,
                "procedimiento_padre": proc_padre or "SGC",
                "plantilla": nombre_pl,
                "reglas": nombre_rg,
                "palabras_clave": [p.strip() for p in palabras_str.split(",") if p.strip()],
                "campos_manuales_vacios": [m.strip() for m in manuales_str.split(",") if m.strip()],
                "activo": True,
            }
            if existente and isinstance(existente.get("subtipos"), dict):
                nueva_entrada["subtipos"] = existente["subtipos"]
            lista_fmt.append(nueva_entrada)
            data_cat["formatos"] = lista_fmt
            escribir_json_atomico(RUTA_CATALOGO_JSON, data_cat)
        except OSError as err_io:
            st.error(f"Error de escritura al registrar la plantilla: {err_io}")
            return

        limpiar_cache_inventarios()
        obtener_inventario_formatos_cacheado.clear()
        _inspeccionar_mapeo_cacheado.clear()
        st.session_state["fabrica_cat_flash_ok"] = (
            f"✅ Formato `{codigo_fmt}` ({tipo_seguro}) activado en la Fábrica de Documentos."
        )
        st.rerun()


def _renderizar_kpis_catalogo(
    formatos_todos: List[Dict[str, Any]],
    activos: List[Dict[str, Any]],
    pendientes: List[Dict[str, Any]],
) -> None:
    """Renderiza las 4 tarjetas KPI del Catálogo de Formatos."""
    total_celdas = sum(f["num_celdas_mapeadas"] for f in activos)
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        renderizar_tarjeta_kpi(
            "Formatos Oficiales SGC",
            str(len(formatos_todos)),
            badge=f"{len(activos)} Activo(s)",
            subtexto=f"{len(pendientes)} en Inventario",
            icono="description",
        )
    with k2:
        renderizar_tarjeta_kpi(
            "Celdas Mapeadas por IA",
            str(total_celdas),
            subtexto="Coordenadas OpenXML verificadas",
            icono="schema",
        )
    with k3:
        renderizar_tarjeta_kpi(
            "Marcos Normativos",
            "4 Marcos",
            subtexto="API Q1 · ISO 9001 · ASME · SGC",
            icono="verified",
            compacto=True,
        )
    with k4:
        cod_principal = activos[0]["codigo"] if activos else "Sin plantilla"
        renderizar_tarjeta_kpi(
            "Plantillas Automatizadas",
            f"{len(activos)} Lista(s)",
            badge=cod_principal,
            subtexto="Excel (.xlsx) + Word (.docx)",
            icono="inventory_2",
            compacto=True,
        )


def _renderizar_vista_matriz_catalogo(filtrados: List[Dict[str, Any]]) -> None:
    """Tabla HTML compacta de hasta 60 formatos en modo Matriz."""
    filas_html = []
    for f in filtrados[:60]:
        badge_est = (
            '<span style="background:#dcfce7;color:#166534;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:700;">● Automatizado</span>'
            if f["automatizado"]
            else '<span style="background:#f1f5f9;color:#475569;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:600;">Pendiente plantilla</span>'
        )
        filas_html.append(
            f"<tr>"
            f"<td style='font-family:monospace;font-weight:700;color:#003366;'>{html.escape(f['codigo'])}</td>"
            f"<td style='font-weight:600;color:#001c37;'>{html.escape(f['nombre'][:75])}</td>"
            f"<td>{html.escape(f['sistema'])}</td>"
            f"<td style='font-family:monospace;'>{html.escape(str(f['revision']))}</td>"
            f"<td>{html.escape(f['responsable'])}</td>"
            f"<td>{badge_est}</td>"
            f"</tr>"
        )
    st.markdown(
        f"""
        <div class="stitch-table-wrap">
            <table class="stitch-table">
                <thead>
                    <tr>
                        <th>Código</th>
                        <th>Nombre Oficial del Formato</th>
                        <th>Sistema Normativo</th>
                        <th>Revisión</th>
                        <th>Responsable</th>
                        <th>Estado en Fábrica</th>
                    </tr>
                </thead>
                <tbody>{''.join(filas_html)}</tbody>
            </table>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if len(filtrados) > 60:
        st.caption(f"Mostrando primeros 60 de {len(filtrados)} formatos. Usa el buscador para filtrar por código específico.")


def _renderizar_vista_tarjetas_catalogo(
    filtrados: List[Dict[str, Any]],
    ir_a_generador_callback: Optional[Callable[[str], None]],
) -> None:
    """Grid paginado de 3 columnas con tarjetas Stitch y acciones rápidas."""
    por_pag = 6
    tot_pags = max(1, (len(filtrados) + por_pag - 1) // por_pag)
    pag_cat = min(tot_pags, max(1, int(st.session_state.get("fabrica_cat_pag", 1))))
    ini = (pag_cat - 1) * por_pag
    lote_cards = filtrados[ini : ini + por_pag]

    for fila_idx in range(0, len(lote_cards), 3):
        sub_lote = lote_cards[fila_idx : fila_idx + 3]
        cols = st.columns(3)
        for col, item in zip(cols, sub_lote, strict=False):
            with col:
                es_auto = item["automatizado"]
                clase_top = "active-fmt" if es_auto else "pending-fmt"
                if es_auto:
                    pill_vig = (
                        f'<span style="background:#dce9ff;color:#001e40;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:700;">'
                        f'● Activo · Rev. {html.escape(str(item["revision"]))}</span>'
                    )
                    celdas_txt = f"{item['num_celdas_mapeadas']} campos ({item['num_firmas_manuales']} reserva firma)"
                else:
                    pill_vig = (
                        f'<span style="background:#f1f5f9;color:#475569;padding:2px 8px;border-radius:999px;font-size:0.68rem;font-weight:600;">'
                        f'Pendiente de plantilla · Rev. {html.escape(str(item["revision"]))}</span>'
                    )
                    celdas_txt = "Sin esquema JSON vinculado"

                st.markdown(
                    f"""
                    <div class="stitch-format-card {clase_top}">
                        <div>
                            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;">
                                <div style="display:flex;align-items:center;gap:6px;">
                                    <span style="background:#003366;color:#ffffff;padding:2px 8px;border-radius:5px;font-size:0.70rem;font-weight:700;font-family:monospace;">
                                        {html.escape(item['codigo'])}
                                    </span>
                                    {pill_vig}
                                </div>
                                <span style="background:#eff4ff;color:#43474f;padding:2px 7px;border-radius:5px;font-size:0.66rem;font-weight:600;">
                                    {html.escape(item['sistema'][:24])}
                                </span>
                            </div>
                            <div style="font-family:'Montserrat',sans-serif;font-size:0.98rem;font-weight:700;color:#001c37;margin-top:10px;line-height:1.3;">
                                {html.escape(item['nombre'][:85])}
                            </div>
                            <div style="font-size:0.75rem;color:#43474f;margin-top:5px;line-height:1.4;">
                                {html.escape(item['descripcion'][:125])}
                            </div>
                            <div class="stitch-meta-box">
                                <div class="stitch-meta-row">
                                    <span style="color:#43474f;">📄 Tipo:</span>
                                    <strong style="color:#001c37;">{html.escape(item['tipo_archivo'][:30])}</strong>
                                </div>
                                <div class="stitch-meta-row">
                                    <span style="color:#43474f;"># Celdas IA:</span>
                                    <strong style="color:#003366;">{html.escape(celdas_txt)}</strong>
                                </div>
                                <div class="stitch-meta-row">
                                    <span style="color:#43474f;">👤 Responsable:</span>
                                    <strong style="color:#001c37;">{html.escape(item['responsable'])} · Padre: {html.escape(item['procedimiento_padre'][:14])}</strong>
                                </div>
                            </div>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                if es_auto:
                    b_map, b_pl = st.columns(2)
                    with b_map:
                        if st.button("📐 Mapeo", key=f"fabrica_cat_map_{item['codigo']}", use_container_width=True):
                            st.session_state["fabrica_cat_formato_mapeo"] = item["codigo"]
                            st.rerun()
                    with b_pl:
                        if item["ruta_plantilla"] and es_ruta_segura(item["ruta_plantilla"], CARPETA_PLANTILLAS):
                            try:
                                with open(item["ruta_plantilla"], "rb") as fp:
                                    bytes_pl = fp.read()
                                st.download_button(
                                    label="⬇️ Plantilla",
                                    data=bytes_pl,
                                    file_name=item["plantilla_nombre"],
                                    mime=mime_por_extension(item["ruta_plantilla"]),
                                    key=f"fabrica_cat_dl_pl_{item['codigo']}",
                                    use_container_width=True,
                                )
                            except OSError:
                                st.caption("Plantilla no disponible.")
                    if st.button(
                        "▶️ Generar Documento",
                        type="primary",
                        key=f"fabrica_cat_gen_{item['codigo']}",
                        use_container_width=True,
                    ):
                        prompt_sug = (
                            f"Elaborar el formato {item['codigo']} ({item['nombre']}) vinculado al procedimiento "
                            f"{item['procedimiento_padre']} cumpliendo trazabilidad API Q1 e ISO 9001."
                        )
                        if ir_a_generador_callback:
                            ir_a_generador_callback(prompt_sug)
                else:
                    if st.button(
                        "➕ Vincular Plantilla (.xlsx / .docx)",
                        key=f"fabrica_cat_link_{item['codigo']}_{fila_idx}",
                        use_container_width=True,
                    ):
                        _modal_registrar_formato({
                            "tipo_sugerido": re.sub(r"[^A-Z0-9]", "", item["codigo"])[:8],
                            "codigo": item["codigo"],
                            "nombre": item["nombre"],
                            "procedimiento_padre": item["procedimiento_padre"],
                        })

        st.write("")

    if tot_pags > 1:
        cp1, cp2, cp3 = st.columns([1, 2.5, 1])
        with cp1:
            if st.button("◀ Anterior", disabled=(pag_cat <= 1), use_container_width=True, key="fabrica_cat_prev_p"):
                st.session_state["fabrica_cat_pag"] = pag_cat - 1
                st.rerun()
        with cp2:
            st.markdown(
                f"<div style='text-align:center;font-size:0.79rem;padding-top:6px;color:#43474f;'>"
                f"Mostrando página <strong>{pag_cat}</strong> de <strong>{tot_pags}</strong> "
                f"({len(filtrados)} formatos en catálogo e inventario maestro)</div>",
                unsafe_allow_html=True,
            )
        with cp3:
            if st.button("Siguiente ▶", disabled=(pag_cat >= tot_pags), use_container_width=True, key="fabrica_cat_next_p"):
                st.session_state["fabrica_cat_pag"] = pag_cat + 1
                st.rerun()


def _renderizar_panel_mapeo_openxml(
    activos: List[Dict[str, Any]],
    ir_a_generador_callback: Optional[Callable[[str], None]],
) -> None:
    """Panel inferior de inspección y edición de esquema OpenXML vs JSON."""
    if not activos:
        return

    cod_sel = st.session_state.get("fabrica_cat_formato_mapeo", activos[0]["codigo"])
    fmt_sel = next((a for a in activos if a["codigo"] == cod_sel), activos[0])
    m_pl_sel = os.stat(fmt_sel["ruta_plantilla"]).st_mtime_ns if (fmt_sel["ruta_plantilla"] and os.path.isfile(fmt_sel["ruta_plantilla"])) else 0
    sha_plantilla = _sha256_plantilla_cacheado(fmt_sel["ruta_plantilla"], m_pl_sel) if fmt_sel["ruta_plantilla"] else ""

    with st.container(border=True):
        subtipos_fmt = fmt_sel.get("subtipos") or {}
        ruta_reglas_activa = fmt_sel["ruta_reglas"]
        nombre_reglas_activo = fmt_sel["reglas_nombre"]
        mapeo_activo = fmt_sel["mapeo_detalle"]
        etiqueta_playbook = "Esquema Base"
        info_pb: Dict[str, Any] = {}

        if subtipos_fmt:
            opciones_pb = list(subtipos_fmt.keys()) + ["GENERAL"]
            pb_sel = st.selectbox(
                "Playbook / Causa Raíz a inspeccionar y editar:",
                options=opciones_pb,
                format_func=lambda k: (
                    f"Playbook {k} — {subtipos_fmt[k].get('etiqueta', k)}"
                    if k in subtipos_fmt
                    else f"Respaldo General ({fmt_sel['reglas_nombre']})"
                ),
                key=f"fabrica_cat_playbook_sel_{fmt_sel['codigo']}",
            )
            if pb_sel in subtipos_fmt:
                arch_sub = subtipos_fmt[pb_sel].get("reglas", fmt_sel["reglas_nombre"])
                ruta_sub = os.path.join(CARPETA_REGLAS, arch_sub)
                if os.path.isfile(ruta_sub):
                    ruta_reglas_activa = ruta_sub
                    nombre_reglas_activo = arch_sub
                    etiqueta_playbook = subtipos_fmt[pb_sel].get("etiqueta", pb_sel)
                    mapeo_activo = _inspeccionar_mapeo_rapido(
                        fmt_sel["ruta_plantilla"],
                        ruta_sub,
                        campos_manuales=fmt_sel.get("campos_manuales", []),
                    )
                    info_pb = cargar_playbook_reglas(ruta_sub)

        m_head, m_b1, m_b2 = st.columns([2.4, 1.0, 1.25])
        with m_head:
            st.markdown(
                f"""
                <div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:1.08rem;font-weight:700;color:#001c37;">
                        Esquema Técnico de Mapeo de Celdas: {html.escape(fmt_sel['codigo'])} · {html.escape(etiqueta_playbook)}
                    </div>
                    <div style="font-size:0.78rem;color:#43474f;margin-top:2px;">
                        Plantilla: <code>{html.escape(fmt_sel['plantilla_nombre'])}</code> · Reglas: <code>{html.escape(nombre_reglas_activo)}</code>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with m_b1:
            if st.button("</> Editar Esquema JSON", use_container_width=True, key="fabrica_cat_edit_json_btn"):
                _modal_editar_reglas_json(
                    f"{fmt_sel['codigo']}_{os.path.splitext(nombre_reglas_activo)[0]}",
                    ruta_reglas_activa,
                )
        with m_b2:
            if st.button("▶️ Probar Inyección con Caso", type="primary", use_container_width=True, key="fabrica_cat_test_inj_btn"):
                if str(fmt_sel.get("tipo_formato", "")).upper() == "MOC":
                    caso_prueba = (
                        "Desarrollar el registro PAC-30-01 Riesgo Potencial Asociado con el Cambio "
                        "para actualizar el procedimiento PAC-31 Ver 01 incorporando verificación metrológica "
                        "de equipos de ultrasonido bajo API Spec Q1 e ISO 9001:2015."
                    )
                else:
                    caso_prueba = (
                        f"Elaborar el formato {fmt_sel['codigo']} ({fmt_sel['nombre']}) vinculado al procedimiento "
                        f"{fmt_sel['procedimiento_padre']} con caso técnico de verificación bajo API Spec Q1 e ISO 9001:2015."
                    )
                if ir_a_generador_callback:
                    ir_a_generador_callback(caso_prueba)

        if info_pb.get("bloqueo_gobernanza"):
            gob_pb = info_pb.get("gobernanza") or {}
            st.markdown(
                f"""
                <div style="background:#ffdad7;border-left:4px solid #ac3231;border-radius:8px;padding:10px 14px;margin:8px 0;font-size:0.79rem;color:#410004;">
                    <strong>🔒 Política de Gobernanza Activa (Escalamiento a Gerencia / Dirección):</strong>
                    {html.escape(gob_pb.get('mensaje', 'Generación operativa bloqueada; requiere análisis humano de Dirección.'))}
                </div>
                """,
                unsafe_allow_html=True,
            )
        elif info_pb.get("enfoque_normativo"):
            ent_pb = " · ".join(info_pb.get("entornos_rag_recomendados") or ["API_ISO"]).replace("API_ISO", "API Q1 / ISO 9001")
            n_pregs = len(info_pb.get("checklist_prevuelo") or [])
            st.markdown(
                f"""
                <div style="background:#eff4ff;border-left:4px solid #003366;border-radius:8px;padding:10px 14px;margin:8px 0;font-size:0.78rem;color:#001c37;">
                    <strong>Enfoque Normativo del Playbook:</strong> {html.escape(info_pb['enfoque_normativo'])}<br/>
                    <span style="color:#3a5f94;font-weight:600;">Entornos consultados: {html.escape(ent_pb)} · Preguntas de Pre-vuelo configuradas: {n_pregs} · Ejemplo Dorado: {'Sí' if info_pb.get('ejemplo_dorado') else 'Pendiente'}</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

        filas_mapeo_html = []
        for m in mapeo_activo:
            es_man = m.get("es_manual") == "true"
            if es_man:
                est_badge = (
                    f'<span style="background:#f1f5f9;color:#334155;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:600;">'
                    f'🔒 {html.escape(m["estado"])}</span>'
                )
            else:
                est_badge = (
                    f'<span style="background:#dcfce7;color:#166534;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:700;">'
                    f'✓ {html.escape(m["estado"])}</span>'
                )

            filas_mapeo_html.append(
                f"<tr>"
                f"<td style='font-family:monospace;font-weight:700;color:#003366;white-space:nowrap;'>{html.escape(m['celda'])}</td>"
                f"<td><strong style='color:#001c37;'>{html.escape(m['campo'])}</strong><br/>"
                f"<span style='font-size:0.71rem;color:#43474f;'>{html.escape(m['etiqueta'][:62])}</span></td>"
                f"<td style='color:#43474f;font-size:0.76rem;max-width:420px;'>{html.escape(m['regla'])}</td>"
                f"<td><span style='background:#eff4ff;color:#003366;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:600;white-space:nowrap;'>"
                f"● {html.escape(m['agente'])}</span></td>"
                f"<td style='text-align:right;white-space:nowrap;'>{est_badge}</td>"
                f"</tr>"
            )

        st.markdown(
            f"""
            <div class="stitch-table-wrap" style="margin-top:8px;">
                <table class="stitch-table">
                    <thead>
                        <tr>
                            <th>Celda OpenXML</th>
                            <th>Campo del Sistema SGC</th>
                            <th>Regla de Validación IA</th>
                            <th>Agente Responsable</th>
                            <th style="text-align:right;">Estado de Mapeo</th>
                        </tr>
                    </thead>
                    <tbody>{''.join(filas_mapeo_html)}</tbody>
                </table>
            </div>
            """,
            unsafe_allow_html=True,
        )

    renderizar_banner_integridad_sgc(
        titulo="Control de Documentos e Integridad Inmutable",
        descripcion="Toda plantilla maestra verificada conserva intactas sus fórmulas, logotipos y bloques de firma conforme a PAC-02.",
        etiqueta_derecha=f"SHA256 PLANTILLA: {sha_plantilla[:18]}..." if sha_plantilla else "PLANTILLA VERIFICADA",
    )


def renderizar_tab_catalogo(ir_a_generador_callback: Optional[Callable[[str], None]] = None) -> None:
    """Renderiza el Módulo 3 completo: Catálogo y Biblioteca de Formatos SGC."""
    formatos_todos = _construir_lista_unificada_formatos()
    activos = [f for f in formatos_todos if f["automatizado"]]
    pendientes = [f for f in formatos_todos if not f["automatizado"]]

    with st.container(border=True):
        c_head, c_b1, c_b2 = st.columns([2.7, 1.05, 1.25])
        with c_head:
            st.markdown(
                """
                <div>
                    <div style="display:flex;align-items:center;gap:10px;">
                        <span style="width:8px;height:24px;background:#003366;border-radius:3px;display:inline-block;"></span>
                        <span style="font-family:'Montserrat',sans-serif;font-size:1.45rem;font-weight:700;color:#001c37;">
                            Catálogo y Biblioteca de Formatos SGC
                        </span>
                    </div>
                    <div style="font-size:0.83rem;color:#43474f;margin-top:4px;">
                        Matriz maestra conectada en vivo con <code>catalogo_formatos.json</code> e <code>INVENTARIO DE FORMATOS.xlsx</code>, esquemas de mapeo OpenXML y vigencia normativa.
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with c_b1:
            st.markdown("<div style='padding-top:10px;'></div>", unsafe_allow_html=True)
            if st.button("🔄 Sincronizar Plantillas", use_container_width=True, key="fabrica_cat_btn_sync"):
                rep_sync = _auditar_plantillas_catalogo()
                st.session_state["fabrica_cat_sync_report"] = rep_sync
                st.rerun()
        with c_b2:
            st.markdown("<div style='padding-top:10px;'></div>", unsafe_allow_html=True)
            if st.button("➕ Registrar Nuevo Formato", type="primary", use_container_width=True, key="fabrica_cat_btn_add"):
                _modal_registrar_formato()

    flash_ok = st.session_state.pop("fabrica_cat_flash_ok", None)
    if flash_ok:
        st.success(flash_ok)

    rep_sync_guardado: Optional[Dict[str, Any]] = st.session_state.get("fabrica_cat_sync_report")
    if rep_sync_guardado:
        if rep_sync_guardado["problemas"]:
            st.warning(
                "⚠️ **Sincronización completada con observaciones:** "
                + " · ".join(rep_sync_guardado["problemas"])
            )
        else:
            st.success(
                f"✅ **Plantillas, Playbooks e Inventario sincronizados:** {rep_sync_guardado['activos_ok']}/{rep_sync_guardado['total_activos']} "
                f"plantilla(s) activa(s) y {rep_sync_guardado.get('playbooks_ok', 0)} Playbook(s) especializados verificados "
                f"(OpenXML + JSON íntegros) · {rep_sync_guardado['total_inventario']} formatos recargados desde Excel."
            )

    _renderizar_kpis_catalogo(formatos_todos, activos, pendientes)
    st.write("")

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2.1, 1.25, 1.0, 0.95])
        with f1:
            q_cat = st.text_input(
                "Buscar formato",
                placeholder="🔍 Buscar por código (ej. PAC-30, PAC-10, ASME-04), nombre o responsable...",
                label_visibility="collapsed",
                key="fabrica_cat_search",
            ).strip().lower()
        with f2:
            f_estado = st.selectbox(
                "Estado plantilla",
                options=[
                    "Todos (Automatizados primero)",
                    "Solo Automatizados (Plantilla Activa)",
                    "Pendientes de Plantilla (Inventario)",
                ],
                label_visibility="collapsed",
                key="fabrica_cat_estado",
            )
        with f3:
            f_sis = st.selectbox(
                "Sistema",
                options=["Sistema: Todos", "API Q1", "ISO 9001", "ASME"],
                label_visibility="collapsed",
                key="fabrica_cat_sis",
            )
        with f4:
            modo_vista = st.segmented_control(
                "Vista",
                options=["Tarjetas", "Matriz"],
                default="Tarjetas",
                label_visibility="collapsed",
                key="fabrica_cat_modo",
            ) or "Tarjetas"

    filtrados: List[Dict[str, Any]] = []
    for f in formatos_todos:
        if f_estado == "Solo Automatizados (Plantilla Activa)" and not f["automatizado"]:
            continue
        if f_estado == "Pendientes de Plantilla (Inventario)" and f["automatizado"]:
            continue
        if f_sis != "Sistema: Todos" and f_sis.upper() not in f["sistema"].upper():
            continue
        if q_cat:
            blob = f"{f['codigo']} {f['tipo_formato']} {f['nombre']} {f['procedimiento_padre']} {f['responsable']} {f['sistema']}".lower()
            if q_cat not in blob:
                continue
        filtrados.append(f)

    if not filtrados:
        renderizar_empty_state_qmsbot(
            titulo="Sin formatos para ese criterio de búsqueda",
            descripcion=(
                "No encontré registros en el Catálogo ni en el Inventario Maestro que coincidan con el texto "
                "o los filtros de sistema y automatización activos."
            ),
            sugerencia="Prueba buscando por código corto (ej. PAC-30, PAC-12) o usa '➕ Registrar Nuevo Formato' arriba.",
            pose="documentos",
            etiqueta_modulo="QMS-BOT · BIBLIOTECA DE FORMATOS SGC",
        )
    elif modo_vista == "Matriz":
        _renderizar_vista_matriz_catalogo(filtrados)
    else:
        _renderizar_vista_tarjetas_catalogo(filtrados, ir_a_generador_callback)

    _renderizar_panel_mapeo_openxml(activos, ir_a_generador_callback)
