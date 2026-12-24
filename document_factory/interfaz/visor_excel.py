"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: VISOR INTERACTIVO DE HOJA DE CÁLCULO EXCEL (.XLSX) Y WORD
=============================================================================
Renderiza el componente interactivo de vista previa fidedigna de Stitch:
  - Barra superior verde Excel (#0f4c3a) con controles reales de Zoom,
    Cuadrícula, Impresión y Altura expandida.
  - Barra de fórmulas interactiva (Celda activa + `fx =...`) al hacer clic
    en cualquier celda de la hoja.
  - Pestaña 1: Vista Ejecutiva SGC (formato institucional limpio con membrete,
    campos inyectados, bloques reservados para firmas autógrafas y SHA-256).
  - Pestaña 2: Cuadrícula OpenXML Real leída directamente con `openpyxl` desde
    el archivo `.xlsx` generado en disco (coordenadas exactas A..K y fórmulas).
=============================================================================
"""

import os
import re
import html
from functools import lru_cache
from typing import Dict, Any, List, Optional
from openpyxl.utils import get_column_letter
import openpyxl
import streamlit as st
import streamlit.components.v1 as components

_RUTA_PLANTILLA_VISOR_HTML = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "assets",
    "visor_excel.html",
)
_PATRON_PLACEHOLDER_VISOR = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


@lru_cache(maxsize=4)
def _leer_plantilla_visor_html_cacheada(ruta: str, mtime_ns: int) -> str:
    """Lee la plantilla estática HTML/CSS/JS del visor Excel invalidando si cambia en disco."""
    _ = mtime_ns
    with open(ruta, "r", encoding="utf-8") as fh:
        return fh.read()


def _cargar_plantilla_visor_html() -> str:
    mtime_ns = os.stat(_RUTA_PLANTILLA_VISOR_HTML).st_mtime_ns
    return _leer_plantilla_visor_html_cacheada(_RUTA_PLANTILLA_VISOR_HTML, mtime_ns)


def _renderizar_plantilla_visor(reemplazos: Dict[str, str]) -> str:
    """Sustitución en una sola pasada para evitar colisiones entre valores inyectados y tokens."""
    plantilla = _cargar_plantilla_visor_html()
    return _PATRON_PLACEHOLDER_VISOR.sub(
        lambda m: reemplazos.get(m.group(1), m.group(0)),
        plantilla,
    )


@st.cache_data(show_spinner=False, max_entries=32)
def _leer_cuadricula_openpyxl_cacheado(
    ruta_xlsx: str,
    mtime_ns: int,
    max_filas: int = 45,
    max_cols: int = 11,
) -> Dict[str, Any]:
    """Extrae y cachea por (ruta, mtime_ns) las celdas reales del archivo .xlsx,
    incluyendo la hoja secundaria 'Anexo_Impacto_Cruzado' cuando existe (MOC #2)."""
    _ = mtime_ns  # Participa en la clave de caché para invalidación automática tras re-inyección
    datos: Dict[str, Any] = {
        "nombre_hoja": "Hoja1",
        "num_hojas": 1,
        "filas": [],
        "max_col": 6,
        "total_celdas_con_valor": 0,
        "anexo_hoja": None,
    }
    if not ruta_xlsx or not os.path.isfile(ruta_xlsx) or not ruta_xlsx.lower().endswith(".xlsx"):
        return datos

    def _extraer_hoja(ws_f, ws_v, lim_f: int, lim_c: int, min_filas_vacias: int = 6):
        filas_lim = min(lim_f, ws_f.max_row or 1)
        cols_lim = min(lim_c, ws_f.max_column or 1)
        celdas_ocupadas = 0
        filas_extraidas = []
        for r in range(1, filas_lim + 1):
            fila_actual: List[Dict[str, str]] = []
            tiene_algo = False
            for c in range(1, cols_lim + 1):
                coord = f"{get_column_letter(c)}{r}"
                raw_f = ws_f.cell(row=r, column=c).value
                raw_v = ws_v.cell(row=r, column=c).value

                es_formula = isinstance(raw_f, str) and raw_f.startswith("=")
                if raw_f is not None:
                    celdas_ocupadas += 1
                    tiene_algo = True

                if es_formula:
                    if raw_v is not None:
                        mostrado = str(raw_v)
                    elif "Fecha" in str(raw_f):
                        mostrado = "Fecha:"
                    else:
                        mostrado = str(raw_f)
                    barra_fx = str(raw_f)
                else:
                    mostrado = "" if raw_f is None else str(raw_f)
                    barra_fx = mostrado if mostrado else "(Celda vacía / reservada)"

                fila_actual.append({
                    "coord": coord,
                    "valor": mostrado,
                    "fx": barra_fx,
                    "es_formula": "1" if es_formula else "0",
                })
            if tiene_algo or r <= min_filas_vacias:
                filas_extraidas.append({"num_fila": r, "celdas": fila_actual})
        return filas_extraidas, cols_lim, celdas_ocupadas

    wb_formulas = openpyxl.load_workbook(ruta_xlsx, data_only=False)
    wb_valores = openpyxl.load_workbook(ruta_xlsx, data_only=True)
    try:
        datos["num_hojas"] = len(wb_formulas.sheetnames)
        ws_f = wb_formulas["Hoja"] if "Hoja" in wb_formulas.sheetnames else wb_formulas.active
        ws_v = wb_valores[ws_f.title] if ws_f.title in wb_valores.sheetnames else wb_valores.active
        datos["nombre_hoja"] = ws_f.title

        filas_main, cols_main, ocup_main = _extraer_hoja(ws_f, ws_v, max_filas, max_cols, min_filas_vacias=6)
        datos["filas"] = filas_main
        datos["max_col"] = cols_main
        datos["total_celdas_con_valor"] = ocup_main

        if "Anexo_Impacto_Cruzado" in wb_formulas.sheetnames:
            ws_af = wb_formulas["Anexo_Impacto_Cruzado"]
            ws_av = wb_valores["Anexo_Impacto_Cruzado"]
            filas_an, cols_an, ocup_an = _extraer_hoja(ws_af, ws_av, 40, 7, min_filas_vacias=2)
            datos["anexo_hoja"] = {
                "nombre": "Anexo_Impacto_Cruzado",
                "filas": filas_an,
                "max_col": max(7, cols_an),
                "total_celdas": ocup_an,
            }
            datos["total_celdas_con_valor"] += ocup_an
    except Exception as err_xl:
        print(f"[visor_excel] Aviso al leer cuadrícula OpenXML '{ruta_xlsx}': {err_xl}")
    finally:
        wb_formulas.close()
        wb_valores.close()

    return datos


def _leer_cuadricula_openpyxl(ruta_xlsx: str, max_filas: int = 45, max_cols: int = 11) -> Dict[str, Any]:
    """Wrapper inteligente con invalidación inmediata por timestamp de modificación."""
    if not ruta_xlsx or not os.path.isfile(ruta_xlsx) or not ruta_xlsx.lower().endswith(".xlsx"):
        return {
            "nombre_hoja": "Hoja1",
            "num_hojas": 1,
            "filas": [],
            "max_col": 6,
            "total_celdas_con_valor": 0,
            "anexo_hoja": None,
        }
    try:
        mtime_ns = os.stat(ruta_xlsx).st_mtime_ns
    except OSError:
        mtime_ns = 0
    return _leer_cuadricula_openpyxl_cacheado(ruta_xlsx, mtime_ns, max_filas=max_filas, max_cols=max_cols)


def _renderizar_vista_word(
    nombre_archivo: str,
    campos_actuales: Dict[str, Any],
    sha256_doc: str,
) -> None:
    """Renderiza una vista previa tabular limpia para formatos Word (.docx)."""
    filas_w = "".join(
        f"<tr><td style='padding:8px 12px;font-weight:600;color:#003366;background:#eff4ff;width:240px;'>"
        f"{html.escape(str(k))}</td>"
        f"<td style='padding:8px 12px;color:#001c37;'>"
        f"{html.escape(str(v)) if str(v or '') != '' else '<em>[Reservado para firma manual]</em>'}</td></tr>"
        for k, v in (campos_actuales or {}).items()
    )
    st.markdown(
        f"""
        <div style="background:#ffffff;border-radius:14px;overflow:hidden;border:1px solid #c3c6d1;box-shadow:0 2px 12px rgba(0,30,64,0.06);">
            <div style="background:#1e3a8a;color:#fff;padding:12px 18px;display:flex;justify-content:space-between;align-items:center;">
                <div>
                    <strong style="font-family:'Montserrat',sans-serif;">W · {html.escape(nombre_archivo)}</strong>
                    <span style="background:rgba(255,255,255,0.2);padding:2px 8px;border-radius:999px;font-size:11px;margin-left:8px;">Vista Previa Word (.docx)</span>
                </div>
                <span style="font-family:monospace;font-size:11px;color:#bfdbfe;">SHA-256: {html.escape((sha256_doc or '')[:16])}...</span>
            </div>
            <table style="width:100%;border-collapse:collapse;font-size:13px;">{filas_w}</table>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _construir_tabla_openxml_real(info_xlsx: Dict[str, Any]) -> str:
    """Construye la Pestaña 2 (cuadrícula OpenXML real leída con openpyxl)."""
    num_cols_real = max(6, info_xlsx["max_col"])
    ths_real = "".join(
        f'<th class="col-hdr">{get_column_letter(c)}</th>'
        for c in range(1, num_cols_real + 1)
    )
    trs_real_list: List[str] = []
    for fila_obj in info_xlsx["filas"]:
        r_num = fila_obj["num_fila"]
        tds: List[str] = [f'<td class="row-num">{r_num}</td>']
        for cel in fila_obj["celdas"]:
            coord_e = html.escape(cel["coord"])
            val_e = html.escape(cel["valor"])
            fx_e = html.escape(cel["fx"]).replace('"', "&quot;")
            clase_cel = "cell-data"
            if r_num == 4:
                clase_cel += " cell-header-row"
            elif r_num == 5 and val_e:
                clase_cel += " cell-injected"
            elif cel["es_formula"] == "1":
                clase_cel += " cell-formula"
            tds.append(
                f'<td class="{clase_cel}" data-coord="{coord_e}" data-fx="{fx_e}" onclick="selCell(this)">{val_e}</td>'
            )
        trs_real_list.append(f"<tr>{''.join(tds)}</tr>")
    tbody_real = (
        "".join(trs_real_list)
        if trs_real_list
        else "<tr><td colspan='7' style='padding:14px;'>Plantilla lista.</td></tr>"
    )
    return (
        '<table class="xl-grid" id="tab-raw" style="display:none;">'
        f'<thead><tr><th class="col-hdr" style="width:34px;"></th>{ths_real}</tr></thead>'
        f'<tbody>{tbody_real}</tbody></table>'
    )


def _construir_tabla_anexo_impacto(anexo_obj: Optional[Dict[str, Any]]) -> tuple:
    """Construye la Pestaña 3 opcional (`Anexo_Impacto_Cruzado` para MOC #2)."""
    if not anexo_obj or not anexo_obj.get("filas"):
        return "", ""
    ths_anexo = "".join(
        f'<th class="col-hdr">{get_column_letter(c)}</th>'
        for c in range(1, anexo_obj["max_col"] + 1)
    )
    trs_anexo = []
    for fila_a in anexo_obj["filas"]:
        r_a = fila_a["num_fila"]
        tds_a = [f'<td class="row-num">{r_a}</td>']
        for cel in fila_a["celdas"]:
            coord_e = html.escape(f"Anexo!{cel['coord']}")
            val_e = html.escape(cel["valor"])
            fx_e = html.escape(cel["fx"]).replace('"', "&quot;")
            estilo_extra = ""
            if r_a == 1:
                estilo_extra = " style='background:#001e40;color:#ffffff;font-weight:700;'"
            elif r_a == 2:
                estilo_extra = " style='background:#003366;color:#ffffff;font-weight:700;'"
            elif "SÍ REQUIERE CAMBIO" in cel["valor"]:
                estilo_extra = " style='background:#ffdad7;color:#8b191d;font-weight:700;'"
            elif "NO REQUIERE CAMBIO" in cel["valor"]:
                estilo_extra = " style='background:#dcfce7;color:#166534;font-weight:700;'"
            tds_a.append(
                f'<td class="cell-data"{estilo_extra} data-coord="{coord_e}" data-fx="{fx_e}" onclick="selCell(this)">{val_e}</td>'
            )
        trs_anexo.append(f"<tr>{''.join(tds_a)}</tr>")
    html_tabla = (
        '<table class="xl-grid" id="tab-anexo" style="display:none;">'
        f'<thead><tr><th class="col-hdr" style="width:34px;"></th>{ths_anexo}</tr></thead>'
        f'<tbody>{"".join(trs_anexo)}</tbody></table>'
    )
    html_btn = (
        '<button class="sheet-tab" id="btn-tab-anexo" onclick="switchSheet(\'anexo\')" type="button">'
        '<span class="ms" style="font-size:14px;color:#003366;">hub</span>'
        '<span>Anexo_Impacto_Cruzado</span>'
        '</button>'
    )
    return html_tabla, html_btn


def _construir_tabla_ejecutiva_generica(
    campos_seg: Dict[str, Any],
    tipo_formato: str,
    cod_fmt_esc: str,
    folio_txt: str,
    sha_corto: str,
    sha_full: str,
) -> tuple:
    """Vista Ejecutiva SGC dinámica para cualquier formato Excel distinto de MOC."""
    filas_dinamicas: List[str] = []
    primer_campo = "campo"
    primer_val_corto = ""
    for idx, (k, v) in enumerate(campos_seg.items(), start=4):
        k_str = str(k)
        v_raw = "" if v is None else str(v)
        if idx == 4:
            primer_campo = html.escape(k_str)
            primer_val_corto = html.escape(v_raw[:110])
        val_html = html.escape(v_raw) if v_raw.strip() else "<em>[Reservado para firma / llenado manual]</em>"
        fx_val = html.escape(f'{k_str} = "{v_raw}"').replace('"', "&quot;")
        sel_cls = " cell-selected" if idx == 4 else ""
        filas_dinamicas.append(
            f'<tr>'
            f'<td class="row-num">{idx}</td>'
            f'<td class="cell-data" colspan="2" style="background:#f8fafc;font-weight:600;">{html.escape(k_str.replace("_", " ").title())}:</td>'
            f'<td class="cell-data{sel_cls}" colspan="4" style="background:#fbfdff;" data-coord="{html.escape(k_str)}" data-fx="{fx_val}" onclick="selCell(this)">{val_html}</td>'
            f'</tr>'
        )
    if not filas_dinamicas:
        filas_dinamicas.append(
            '<tr><td class="row-num">4</td><td class="cell-data" colspan="6">Sin campos capturados.</td></tr>'
        )
    row_sha = 4 + len(filas_dinamicas)
    tabla_html = f"""
      <table class="xl-grid" id="tab-exec">
        <thead>
          <tr>
            <th class="col-hdr" style="width:34px;"></th>
            <th class="col-hdr" style="width:125px;">A</th>
            <th class="col-hdr">B</th>
            <th class="col-hdr" style="width:125px;">C</th>
            <th class="col-hdr" style="width:140px;">D</th>
            <th class="col-hdr" style="width:110px;">E</th>
            <th class="col-hdr" style="width:130px;">F</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="row-num">1</td>
            <td class="cell-data" colspan="6" style="background:#001e40;color:#fff;font-weight:700;padding:8px 12px;" data-coord="A1:F1" data-fx="MEMBRETE INSTITUCIONAL APEX INDUSTRIAL MANUFACTURING S.A. DE C.V." onclick="selCell(this)">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span>APEX INDUSTRIAL MANUFACTURING, S.A. DE C.V. — SISTEMA DE GESTIÓN DE CALIDAD</span>
                <span style="background:rgba(255,255,255,0.18);padding:2px 8px;border-radius:4px;font-family:monospace;font-size:10px;">CERTIFICADO API Q1 / ISO 9001 / ASME</span>
              </div>
            </td>
          </tr>
          <tr>
            <td class="row-num">2</td>
            <td class="cell-data" colspan="4" style="background:#f1f5f9;font-weight:700;text-align:center;font-size:12.5px;color:#0f172a;">
              FORMATO CONTROLADO SGC ({html.escape(tipo_formato)})
            </td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Código:</td>
            <td class="cell-data" style="font-family:monospace;font-weight:700;color:#003366;">{cod_fmt_esc}</td>
          </tr>
          <tr>
            <td class="row-num">3</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Folio / Ref:</td>
            <td class="cell-data" colspan="3" style="font-family:monospace;font-weight:700;color:#003366;">{folio_txt}</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Estado:</td>
            <td class="cell-data" style="font-weight:700;color:#0f4c3a;">Vigente · Auditado</td>
          </tr>
          {"".join(filas_dinamicas)}
          <tr>
            <td class="row-num">{row_sha}</td>
            <td class="cell-data" colspan="6" style="text-align:center;font-family:monospace;font-size:10px;color:#475569;background:#f8fafc;" data-coord="SHA256" data-fx="SHA256={sha_full}" onclick="selCell(this)">
              Sello Criptográfico OpenXML SHA-256: {sha_corto} · Validado por Agente Auditor Normativo
            </td>
          </tr>
        </tbody>
      </table>"""
    return tabla_html, "A4", f'=SGC_FIELD("{primer_campo}", "{primer_val_corto}")'


def _construir_tabla_ejecutiva_moc(
    campos_seg: Dict[str, Any],
    tipo_formato: str,
    cod_fmt_esc: str,
    folio_txt: str,
    sha_corto: str,
    sha_full: str,
    fuentes_citadas: Optional[List[str]] = None,
) -> tuple:
    """Construye la Pestaña 1 ejecutiva especializada para el formato MOC (PAC-30-01)."""
    def _raw_c(clave: str, por_defecto: str = "—") -> str:
        v = campos_seg.get(clave)
        if v is None or str(v).strip() == "":
            return por_defecto
        return str(v)

    def _c(clave: str, por_defecto: str = "—") -> str:
        return html.escape(_raw_c(clave, por_defecto))

    tipo_cambio = _c("cambio_propuesto", "Changes to the Management System Procedures / Cambios en los Procedimientos del SGC")
    fecha_emision = _c("fecha_cambio", _raw_c("fecha_solicitud", "Hoy"))
    proposito_raw = _raw_c("proposito_del_cambio", _raw_c("descripcion", "Sin descripción capturada"))
    proposito = html.escape(proposito_raw)
    proposito_fx_corto = html.escape(proposito_raw[:110])
    riesgo = _c("riesgo_potencial", "Evaluado conforme a matriz SGC")
    efecto_sgc = _c("efecto_integridad_sgc", "Controlado bajo trazabilidad documental")
    actividad = _c("actividad_a_realizar", "Acción de control documentada")
    recursos = _c("recursos_necesarios", "Recursos asignados en SGC")
    responsables_raw = _raw_c("responsabilidades_autoridades", "Jefatura / Aseguramiento de Calidad (ASC)")
    responsables = html.escape(responsables_raw)
    responsables_corto = html.escape(responsables_raw[:42])
    normas_str = html.escape(
        " / ".join((fuentes_citadas or ["API Spec Q1 Cl. 5.11", "ISO 9001:2015 Cl. 6.3"])[:3])
    )
    fx_coord_ini = "C5"
    fx_val_ini = f'=SGC_FIELD("proposito_del_cambio", "{proposito_fx_corto}")'
    tabla_html = f"""
      <table class="xl-grid" id="tab-exec">
        <thead>
          <tr>
            <th class="col-hdr" style="width:34px;"></th>
            <th class="col-hdr" style="width:125px;">A</th>
            <th class="col-hdr">B</th>
            <th class="col-hdr" style="width:125px;">C</th>
            <th class="col-hdr" style="width:140px;">D</th>
            <th class="col-hdr" style="width:110px;">E</th>
            <th class="col-hdr" style="width:130px;">F</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td class="row-num">1</td>
            <td class="cell-data" colspan="6" style="background:#001e40;color:#fff;font-weight:700;padding:8px 12px;" data-coord="A1:F1" data-fx="MEMBRETE INSTITUCIONAL APEX INDUSTRIAL MANUFACTURING S.A. DE C.V." onclick="selCell(this)">
              <div style="display:flex;justify-content:space-between;align-items:center;">
                <span>APEX INDUSTRIAL MANUFACTURING, S.A. DE C.V. — SISTEMA DE GESTIÓN DE CALIDAD</span>
                <span style="background:rgba(255,255,255,0.18);padding:2px 8px;border-radius:4px;font-family:monospace;font-size:10px;">CERTIFICADO API Q1 / ISO 9001 / ASME</span>
              </div>
            </td>
          </tr>
          <tr>
            <td class="row-num">2</td>
            <td class="cell-data" colspan="4" style="background:#f1f5f9;font-weight:700;text-align:center;font-size:12.5px;color:#0f172a;" data-coord="A2:D2" data-fx='=SGC_HEADER("SOLICITUD Y REGISTRO DE RIESGO POTENCIAL ASOCIADO CON EL CAMBIO")' onclick="selCell(this)">
              SOLICITUD Y REGISTRO DE GESTIÓN DEL CAMBIO ({html.escape(tipo_formato)})
            </td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Código:</td>
            <td class="cell-data" style="font-family:monospace;font-weight:700;color:#003366;" data-coord="F2" data-fx="{cod_fmt_esc}" onclick="selCell(this)">{cod_fmt_esc}</td>
          </tr>
          <tr>
            <td class="row-num">3</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Folio / Ref:</td>
            <td class="cell-data" style="font-family:monospace;font-weight:700;color:#003366;" data-coord="B3" data-fx="{folio_txt}" onclick="selCell(this)">{folio_txt}</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Fecha Cambio:</td>
            <td class="cell-data" style="font-family:monospace;" data-coord="B5" data-fx='=FECHA_CAMBIO("{fecha_emision}")' onclick="selCell(this)">{fecha_emision}</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Estado:</td>
            <td class="cell-data" style="font-weight:700;color:#0f4c3a;" data-coord="F3" data-fx="AUDITADO SGC" onclick="selCell(this)">Vigente · Auditado</td>
          </tr>
          <tr>
            <td class="row-num">4</td>
            <td class="cell-data" colspan="6" style="background:#eaf1ff;color:#001e40;font-weight:700;" data-coord="A4:F4" data-fx="SECCIÓN 1 · DESCRIPCIÓN Y CLASIFICACIÓN TÉCNICA DEL CAMBIO" onclick="selCell(this)">
              1. DESCRIPCIÓN Y CLASIFICACIÓN TÉCNICA DEL CAMBIO (CELDAS Hoja!A5:C5)
            </td>
          </tr>
          <tr>
            <td class="row-num">5</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Cambio Propuesto:</td>
            <td class="cell-data" colspan="2" style="font-weight:600;color:#065f46;" data-coord="Hoja!A5" data-fx='cambio_propuesto = "{tipo_cambio}"' onclick="selCell(this)">[X] {tipo_cambio}</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Fuentes / Normas:</td>
            <td class="cell-data" colspan="2" style="font-family:monospace;font-size:10.5px;" data-coord="E5:F5" data-fx="{normas_str}" onclick="selCell(this)">{normas_str}</td>
          </tr>
          <tr>
            <td class="row-num">6</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Propósito:</td>
            <td class="cell-data cell-selected" colspan="5" style="background:#fbfdff;" data-coord="Hoja!C5" data-fx='proposito_del_cambio = "{proposito}"' onclick="selCell(this)">{proposito}</td>
          </tr>
          <tr>
            <td class="row-num">7</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Efecto en SGC:</td>
            <td class="cell-data" colspan="5" style="background:#fbfdff;" data-coord="Hoja!E5" data-fx='efecto_integridad_sgc = "{efecto_sgc}"' onclick="selCell(this)">{efecto_sgc}</td>
          </tr>
          <tr>
            <td class="row-num">8</td>
            <td class="cell-data" colspan="6" style="background:#eaf1ff;color:#001e40;font-weight:700;" data-coord="A8:F8" data-fx="SECCIÓN 2 · EVALUACIÓN DE RIESGOS Y PLAN DE MITIGACIÓN (API Q1 / ISO 9001)" onclick="selCell(this)">
              2. EVALUACIÓN DE RIESGOS Y PLAN DE MITIGACIÓN (CELDAS Hoja!D5, F5, G5, H5)
            </td>
          </tr>
          <tr>
            <td class="row-num">9</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Riesgo Potencial:</td>
            <td class="cell-data" colspan="5" style="color:#92400e;font-weight:500;" data-coord="Hoja!D5" data-fx='riesgo_potencial = "{riesgo}"' onclick="selCell(this)">{riesgo}</td>
          </tr>
          <tr>
            <td class="row-num">10</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Actividad a Realizar:</td>
            <td class="cell-data" colspan="5" data-coord="Hoja!F5" data-fx='actividad_a_realizar = "{actividad}"' onclick="selCell(this)">{actividad}</td>
          </tr>
          <tr>
            <td class="row-num">11</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Recursos Req.:</td>
            <td class="cell-data" colspan="2" data-coord="Hoja!G5" data-fx='recursos_necesarios = "{recursos}"' onclick="selCell(this)">{recursos}</td>
            <td class="cell-data" style="background:#f8fafc;font-weight:600;">Responsables:</td>
            <td class="cell-data" colspan="2" data-coord="Hoja!H5" data-fx='responsabilidades_autoridades = "{responsables}"' onclick="selCell(this)">{responsables}</td>
          </tr>
          <tr>
            <td class="row-num">12</td>
            <td class="cell-data" colspan="6" style="background:#eaf1ff;color:#001e40;font-weight:700;" data-coord="Hoja!I5:J5" data-fx="SECCIÓN 3 · CAMPOS PROTEGIDOS RESERVADOS PARA FIRMA AUTÓGRAFA MANUAL" onclick="selCell(this)">
              3. DICTAMEN DE AUTORIZACIÓN Y FIRMAS AUTÓGRAFAS SGC (Hoja!I5, J5 y A26:J30)
            </td>
          </tr>
          <tr>
            <td class="row-num">13</td>
            <td class="cell-data" colspan="3" style="text-align:center;background:#f8fafc;" data-coord="Hoja!I5" data-fx='aprobacion_del_cambio = "" (Bloqueado para firma manual posterior)' onclick="selCell(this)">
              <div class="sig-box">
                <span class="ms" style="font-size:15px;">draw</span>
                <span>[ Espacio reservado para firma autógrafa · Aprobación del Cambio ]</span>
              </div>
              <div style="margin-top:4px;font-weight:600;font-size:11px;color:#334155;">Comité de Aprobación SGC (DIR-GEN/GG · MGR-QMS/GSC · ADM-QMS-1/ASC)</div>
            </td>
            <td class="cell-data" colspan="3" style="text-align:center;background:#f8fafc;" data-coord="Hoja!J5" data-fx='fecha_actividad = "" (Bloqueado para cierre manual de actividad)' onclick="selCell(this)">
              <div class="sig-box">
                <span class="ms" style="font-size:15px;">event_available</span>
                <span>[ Espacio reservado · Fecha Real de Cierre de la Actividad ]</span>
              </div>
              <div style="margin-top:4px;font-weight:600;font-size:11px;color:#334155;">Verificación de Implementación · {responsables_corto}</div>
            </td>
          </tr>
          <tr>
            <td class="row-num">14</td>
            <td class="cell-data" colspan="6" style="text-align:center;font-family:monospace;font-size:10px;color:#475569;background:#f8fafc;" data-coord="SHA256" data-fx="SHA256={sha_full}" onclick="selCell(this)">
              Sello Criptográfico OpenXML SHA-256: {sha_corto} · Validado por Agente Auditor Normativo
            </td>
          </tr>
        </tbody>
      </table>"""
    return tabla_html, fx_coord_ini, fx_val_ini


def renderizar_visor_excel_interactivo(
    ruta_archivo: str,
    campos_actuales: Dict[str, Any],
    tipo_formato: str = "MOC",
    codigo_formato: str = "PAC-30-01",
    sha256_doc: str = "",
    base_nombre: str = "",
    fuentes_citadas: Optional[List[str]] = None,
) -> None:
    """
    Renderiza la tarjeta interactiva de vista previa de hoja Excel (o documento Word)
    con barra de fórmulas activa, conmutador de pestañas, cuadrícula y zoom.
    """
    nombre_archivo = os.path.basename(ruta_archivo) if ruta_archivo else f"{base_nombre or 'Documento_SGC'}.xlsx"
    ext = os.path.splitext(nombre_archivo)[1].lower()

    if ext == ".docx":
        _renderizar_vista_word(nombre_archivo, campos_actuales, sha256_doc)
        return

    info_xlsx = _leer_cuadricula_openpyxl(ruta_archivo)
    campos_seg = campos_actuales or {}

    folio_txt = html.escape(base_nombre or codigo_formato)
    cod_fmt_esc = html.escape(codigo_formato or "PAC-30-01")
    sha_corto = html.escape(sha256_doc[:24] + "..." if sha256_doc else "Verificado por Agente Capturista")
    sha_full = html.escape(sha256_doc or "Pendiente")

    es_vista_moc = (tipo_formato or "MOC").strip().upper() == "MOC" or any(
        k in campos_seg for k in ("cambio_propuesto", "proposito_del_cambio", "riesgo_potencial")
    )

    if es_vista_moc:
        html_tabla_exec, fx_coord_ini, fx_val_ini = _construir_tabla_ejecutiva_moc(
            campos_seg=campos_seg,
            tipo_formato=tipo_formato,
            cod_fmt_esc=cod_fmt_esc,
            folio_txt=folio_txt,
            sha_corto=sha_corto,
            sha_full=sha_full,
            fuentes_citadas=fuentes_citadas,
        )
    else:
        html_tabla_exec, fx_coord_ini, fx_val_ini = _construir_tabla_ejecutiva_generica(
            campos_seg=campos_seg,
            tipo_formato=tipo_formato,
            cod_fmt_esc=cod_fmt_esc,
            folio_txt=folio_txt,
            sha_corto=sha_corto,
            sha_full=sha_full,
        )

    html_tabla_real = _construir_tabla_openxml_real(info_xlsx)
    html_tabla_anexo, html_btn_anexo = _construir_tabla_anexo_impacto(info_xlsx.get("anexo_hoja"))

    html_componente = _renderizar_plantilla_visor({
        "NOMBRE_ARCHIVO": html.escape(nombre_archivo),
        "NUM_HOJAS": str(info_xlsx["num_hojas"]),
        "FX_COORD_INI": fx_coord_ini,
        "FX_VAL_INI": fx_val_ini,
        "HTML_TABLA_EXEC": html_tabla_exec,
        "HTML_TABLA_REAL": html_tabla_real,
        "HTML_TABLA_ANEXO": html_tabla_anexo,
        "COD_FMT_ESC": cod_fmt_esc,
        "NOMBRE_HOJA": html.escape(info_xlsx["nombre_hoja"]),
        "HTML_BTN_ANEXO": html_btn_anexo,
        "TOTAL_CELDAS_CON_VALOR": str(info_xlsx["total_celdas_con_valor"]),
    })
    components.html(html_componente, height=620, scrolling=True)
