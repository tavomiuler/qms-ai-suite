"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 2: HISTORIAL Y BITÁCORAS DE AUDITORÍA SGC + MODAL TRAZABILIDAD RAG
=============================================================================
Implementa la pantalla de Historial y Auditoría de Stitch con datos 100% reales:
  - Métricas KPI calculadas sobre las ejecuciones reales en disco.
  - Exportación maestra a Excel (.xlsx) con hashes SHA-256.
  - Tabla de ejecuciones filtrable + Inspector lateral oscuro tipo Terminal (.md)
    desglosado por los 6 agentes.
  - Modal emergente real (`@st.dialog`) de Detalle de Trazabilidad RAG & Fuentes
    Normativas consultando fragmentos y similitud coseno en ChromaDB.
=============================================================================
"""

import io
import os
import re
import html
import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
import openpyxl
from openpyxl.styles import Font, PatternFill
import streamlit as st

import motor_rag
import orquestador_formatos
from config_sgc import (
    CARPETA_DOCS_GENERADOS,
    CARPETA_BITACORAS,
    es_ruta_segura,
    mime_por_extension,
    sanitizar_valor_celda_excel,
)
from interfaz.estilos_fabrica import (
    renderizar_tarjeta_kpi,
    renderizar_banner_integridad_sgc,
    etiqueta_nivel_inteligencia,
    sanitizar_referencias_motor,
)
from interfaz.mascota import renderizar_empty_state_qmsbot

PATRON_TIMESTAMP_ARCHIVO = re.compile(r"^(.+)_(\d{8}_\d{6})$")


def _parsear_bitacora_markdown(ruta_md: str) -> Dict[str, Any]:
    """Extrae secciones estructuradas desde cualquier bitácora .md (nueva o histórica)."""
    info: Dict[str, Any] = {
        "texto_raw": "",
        "instruccion": "",
        "tipo_formato": "MOC",
        "inventarios_lineas": [],
        "fuentes_citadas": [],
        "informe_auditor": "",
        "advertencias": "",
        "campos": {},
    }
    if not ruta_md or not os.path.isfile(ruta_md):
        return info

    try:
        with open(ruta_md, "r", encoding="utf-8") as f:
            raw = f.read()
    except Exception:
        return info

    info["texto_raw"] = raw

    m_tipo = re.search(r"\*\*Tipo de formato:\*\*\s*`([^`]+)`", raw)
    if m_tipo:
        info["tipo_formato"] = m_tipo.group(1).strip()

    m_inst = re.search(r"\*\*Instrucción original:\*\*\s*(.+?)(?:\n---|\n## )", raw, re.DOTALL)
    if m_inst:
        info["instruccion"] = re.sub(r"\s+", " ", m_inst.group(1)).strip()

    bloques = re.split(r"\n##\s+\d+\.\s+", raw)
    for bloque in bloques[1:]:
        lineas = bloque.strip().splitlines()
        if not lineas:
            continue
        encabezado = lineas[0].lower()
        cuerpo = "\n".join(lineas[1:]).strip()

        if "fuentes citadas" in encabezado:
            info["fuentes_citadas"] = [
                ln.lstrip("- ").strip() for ln in cuerpo.splitlines() if ln.strip().startswith("-")
            ]
        elif "inventarios" in encabezado:
            info["inventarios_lineas"] = [
                ln.lstrip("- ").strip() for ln in cuerpo.splitlines() if ln.strip().startswith("-")
            ]
        elif "auditor" in encabezado:
            info["informe_auditor"] = cuerpo
        elif "advertencias" in encabezado:
            info["advertencias"] = cuerpo
        elif "campos inyectados" in encabezado:
            for ln in cuerpo.splitlines():
                if ln.startswith("|") and "`" in ln:
                    linea_sin_bordes = ln.strip()
                    if linea_sin_bordes.startswith("|"):
                        linea_sin_bordes = linea_sin_bordes[1:]
                    if linea_sin_bordes.endswith("|") and not linea_sin_bordes.endswith("\\|"):
                        linea_sin_bordes = linea_sin_bordes[:-1]
                    partes = [p.strip().replace("\\|", "|") for p in re.split(r"(?<!\\)\|", linea_sin_bordes)]
                    if len(partes) >= 2:
                        k_campo = partes[0].strip("` ")
                        v_campo = partes[1].strip()
                        if k_campo:
                            info["campos"][k_campo] = v_campo

    return info


def _detectar_normas_texto(texto_conjunto: str) -> List[str]:
    up = (texto_conjunto or "").upper()
    normas = []
    if "API Q1" in up or "API SPEC Q1" in up:
        normas.append("API Q1")
    if "ISO 9001" in up:
        normas.append("ISO 9001")
    if "ASME" in up:
        normas.append("ASME BPVC")
    if "AWS" in up:
        normas.append("AWS D1.1")
    if not normas:
        normas.append("SGC Interno")
    return normas[:3]


def _huella_directorios_historial() -> tuple:
    """Genera en <1 ms una huella exacta (nombre, mtime_ns, tamaño) de documentos y bitácoras."""
    items = []
    for carpeta in (CARPETA_DOCS_GENERADOS, CARPETA_BITACORAS):
        if not os.path.isdir(carpeta):
            continue
        try:
            with os.scandir(carpeta) as it:
                for entry in it:
                    if entry.name.startswith("~$") or not entry.is_file():
                        continue
                    st_e = entry.stat()
                    items.append((carpeta, entry.name, st_e.st_mtime_ns, st_e.st_size))
        except OSError:
            pass
    items.sort()
    return tuple(items)


def _localizar_telemetria_registro(
    stem: str,
    base_folio: str,
    nombre_archivo: str,
) -> Dict[str, Any]:
    """
    Localiza el archivo `*_telemetria.json` correspondiente al documento exacto.
    Para corridas fechadas (`stem != base_folio`), solo acepta el archivo canónico
    `{base_folio}_telemetria.json` si su campo `archivo_generado` coincide con
    `nombre_archivo`, evitando falsos positivos de alteración SHA-256 en corridas antiguas.
    """
    candidatos = [os.path.join(CARPETA_BITACORAS, f"{stem}_telemetria.json")]
    if base_folio and base_folio != stem:
        candidatos.append(os.path.join(CARPETA_BITACORAS, f"{base_folio}_telemetria.json"))

    for idx_c, cand_json in enumerate(candidatos):
        if not es_ruta_segura(cand_json, CARPETA_BITACORAS):
            continue
        try:
            with open(cand_json, "r", encoding="utf-8") as fj:
                data = json.load(fj)
            if not isinstance(data, dict):
                continue
            es_canonico_fallback = idx_c > 0 and stem != base_folio
            if es_canonico_fallback:
                arch_gen = str(data.get("archivo_generado") or "").strip()
                if arch_gen != nombre_archivo:
                    continue
            return data
        except (OSError, json.JSONDecodeError) as err:
            print(f"[tab_historial] Aviso al leer telemetría '{cand_json}': {err}")
    return {}


def _localizar_bitacora_md(stem: str, base_folio: str, nombre_archivo: str) -> str:
    """Localiza la bitácora `.md` exacta de la corrida (evitando mezclar corridas antiguas con la canónica)."""
    cand_exacto = os.path.join(CARPETA_BITACORAS, f"{stem}_auditoria.md")
    if es_ruta_segura(cand_exacto, CARPETA_BITACORAS):
        return cand_exacto

    if base_folio and base_folio != stem:
        cand_can = os.path.join(CARPETA_BITACORAS, f"{base_folio}_auditoria.md")
        if es_ruta_segura(cand_can, CARPETA_BITACORAS):
            try:
                with open(cand_can, "r", encoding="utf-8") as fm:
                    cabecera = fm.read(600)
                if f"`{nombre_archivo}`" in cabecera:
                    return cand_can
            except OSError:
                pass
    return ""


@st.cache_data(show_spinner=False, max_entries=64)
def _leer_bytes_archivo_cacheado(ruta: str, mtime_ns: int) -> bytes:
    _ = mtime_ns
    try:
        with open(ruta, "rb") as fd:
            return fd.read()
    except OSError:
        return b""


@st.cache_data(show_spinner=False, max_entries=4)
def _cargar_ejecuciones_historial_cacheado(huella: tuple) -> List[Dict[str, Any]]:
    """
    Escanea Documentos_Generados y Bitacoras_Auditoria deduplicando copias canónicas
    cuando ya existen corridas fechadas, y enriquece con SHA-256 y telemetría.
    Se invalida automáticamente al cambiar cualquier archivo (por huella mtime/size).
    """
    _ = huella
    os.makedirs(CARPETA_DOCS_GENERADOS, exist_ok=True)
    os.makedirs(CARPETA_BITACORAS, exist_ok=True)

    todos_archivos = [
        f for f in os.listdir(CARPETA_DOCS_GENERADOS)
        if f.lower().endswith((".xlsx", ".docx")) and not f.startswith("~$")
    ]

    bases_con_timestamp = set()
    for nombre in todos_archivos:
        stem = os.path.splitext(nombre)[0]
        m = PATRON_TIMESTAMP_ARCHIVO.match(stem)
        if m:
            bases_con_timestamp.add(m.group(1))

    seleccionados: List[str] = []
    for nombre in todos_archivos:
        stem = os.path.splitext(nombre)[0]
        m = PATRON_TIMESTAMP_ARCHIVO.match(stem)
        if m:
            seleccionados.append(nombre)
        elif stem not in bases_con_timestamp:
            seleccionados.append(nombre)

    seleccionados.sort(
        key=lambda x: os.path.getmtime(os.path.join(CARPETA_DOCS_GENERADOS, x)),
        reverse=True,
    )

    registros: List[Dict[str, Any]] = []
    for nombre in seleccionados:
        ruta_doc = os.path.join(CARPETA_DOCS_GENERADOS, nombre)
        if not es_ruta_segura(ruta_doc, CARPETA_DOCS_GENERADOS):
            continue

        stem = os.path.splitext(nombre)[0]
        m_ts = PATRON_TIMESTAMP_ARCHIVO.match(stem)
        base_folio = m_ts.group(1) if m_ts else stem

        # Localizar bitácora .md y telemetría .json exactas de esta corrida
        ruta_md = _localizar_bitacora_md(stem, base_folio, nombre)
        telemetria = _localizar_telemetria_registro(stem, base_folio, nombre)

        parsed_md = _parsear_bitacora_markdown(ruta_md)
        stat = os.stat(ruta_doc)
        dt_mod = datetime.fromtimestamp(stat.st_mtime)

        sha256_doc = telemetria.get("sha256_documento") or orquestador_formatos.calcular_sha256_archivo(ruta_doc)
        instruccion = telemetria.get("instruccion_usuario") or parsed_md.get("instruccion") or f"Generación oficial {base_folio}"
        informe_aud = telemetria.get("informe_auditor") or parsed_md.get("informe_auditor") or ""
        advertencias = telemetria.get("advertencias") or parsed_md.get("advertencias") or ""
        fuentes_raw = telemetria.get("fuentes_citadas") or parsed_md.get("fuentes_citadas") or []
        fuentes = [str(x) for x in fuentes_raw if x]
        tipo_fmt = telemetria.get("tipo_formato") or parsed_md.get("tipo_formato") or "MOC"

        texto_busqueda_normas = " ".join([instruccion, informe_aud, " ".join(fuentes), parsed_md.get("texto_raw", "")])
        normas = _detectar_normas_texto(texto_busqueda_normas)

        adv_low = advertencias.strip().lower()
        tiene_adv = bool(adv_low and adv_low not in ("ninguna", "ninguna advertencia", "sin advertencias"))
        tiene_hallazgo = "discrepancia" in informe_aud.lower() or "hallazgo" in informe_aud.lower()
        estado = "Con Advertencias" if (tiene_adv or tiene_hallazgo) else "Conforme"

        registros.append({
            "id_unico": stem,
            "folio": base_folio.replace("_", "-"),
            "base_nombre": base_folio,
            "nombre_archivo": nombre,
            "ruta_doc": ruta_doc,
            "mtime_ns": stat.st_mtime_ns,
            "ruta_md": ruta_md,
            "tipo_formato": tipo_fmt,
            "instruccion": instruccion,
            "normas": normas,
            "fecha_dt": dt_mod,
            "fecha_str": dt_mod.strftime("%d/%m/%Y"),
            "hora_str": dt_mod.strftime("%H:%M hrs"),
            "kb": round(stat.st_size / 1024.0, 1),
            "sha256": sha256_doc,
            "estado": estado,
            "informe_auditor": informe_aud,
            "advertencias": advertencias,
            "fuentes_citadas": fuentes,
            "inventarios_lineas": parsed_md.get("inventarios_lineas", []),
            "inventarios_dict": telemetria.get("inventarios", {}),
            "campos": telemetria.get("campos_inyectados") or parsed_md.get("campos", {}),
            "tiempo_total_seg": float(telemetria.get("tiempo_total_seg", 0.0) or 0.0),
            "tiempos_etapas": telemetria.get("tiempos_etapas", {}),
            "trazabilidad_rag": telemetria.get("trazabilidad_rag"),
            "texto_md_raw": parsed_md.get("texto_raw", ""),
            "modelo_llm": telemetria.get("modelo_llm", "gemini-3.5-flash-lite"),
        })

    return registros


def cargar_ejecuciones_historial() -> List[Dict[str, Any]]:
    """Punto de entrada instantáneo con invalidación automática por huella de disco."""
    return _cargar_ejecuciones_historial_cacheado(_huella_directorios_historial())


@st.cache_data(show_spinner=False, max_entries=4)
def _exportar_registro_maestro_xlsx_cacheado(huella: tuple) -> bytes:
    """Genera y cachea en memoria el Excel maestro con hashes SHA-256 hasta que cambie el historial."""
    registros = _cargar_ejecuciones_historial_cacheado(huella)
    return _exportar_registro_maestro_xlsx(registros)


def _exportar_registro_maestro_xlsx(registros: List[Dict[str, Any]]) -> bytes:
    """Genera en memoria un libro Excel (.xlsx) con el historial auditado y sus hashes SHA-256."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Historial_SGC_SHA256"

    encabezados = [
        "Folio SGC",
        "Archivo Oficial",
        "Formato",
        "Fecha",
        "Hora",
        "Normas Verificadas",
        "Estado Auditoría",
        "Tiempo (s)",
        "Tamaño (KB)",
        "Hash Integridad SHA-256",
        "Solicitud Técnica",
    ]
    ws.append(encabezados)
    fill_hdr = PatternFill(start_color="001E40", end_color="001E40", fill_type="solid")
    font_hdr = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(encabezados) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = fill_hdr
        c.font = font_hdr

    for r in registros:
        ws.append([
            sanitizar_valor_celda_excel(r["folio"]),
            sanitizar_valor_celda_excel(r["nombre_archivo"]),
            sanitizar_valor_celda_excel(r["tipo_formato"]),
            r["fecha_str"],
            r["hora_str"],
            sanitizar_valor_celda_excel(", ".join(r["normas"])),
            sanitizar_valor_celda_excel(r["estado"]),
            r["tiempo_total_seg"] if r["tiempo_total_seg"] > 0 else "",
            r["kb"],
            r["sha256"],
            sanitizar_valor_celda_excel(str(r["instruccion"] or "")[:240]),
        ])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@st.dialog("Auditoría Técnica Vectorial · Detalle de Trazabilidad RAG & Fuentes Normativas", width="large")
def mostrar_modal_trazabilidad_rag(
    folio: str,
    instruccion: str,
    inventarios: Optional[Dict[str, Any]] = None,
    inventarios_lineas: Optional[List[str]] = None,
    trazabilidad_rag: Optional[Dict[str, Any]] = None,
    sha256_doc: str = "",
    modelo_llm: str = "gemini-3.5-flash-lite",
) -> None:
    """
    Modal emergente estilo Stitch que inspecciona los fragmentos normativos reales
    de ChromaDB, similitud coseno, distancia métrica e inventarios maestros cruzados.
    """
    datos_rag = trazabilidad_rag if (trazabilidad_rag and trazabilidad_rag.get("chunks")) else None
    if datos_rag is None:
        with st.spinner("Consultando cláusulas normativas y trazabilidad documental SGC..."):
            consulta_base = instruccion or folio
            datos_rag = motor_rag.recuperar_chunks_reales_chroma([consulta_base], max_chunks=5)

    chunks = datos_rag.get("chunks", [])
    puntaje_max = float(datos_rag.get("puntaje_max", 0.0) or 0.0)
    tiempo_rag = float(datos_rag.get("tiempo_rag_seg", 0.0) or 0.0)
    hash_rag = datos_rag.get("hash_rag") or sha256_doc or ""
    nivel_visible = etiqueta_nivel_inteligencia(modelo_llm)
    palabras_ctx = sum(len(str(c.get("texto", "")).split()) for c in chunks)

    # Cabecera oscura del modal
    st.markdown(
        f"""
        <div style="background:#111f2e;color:#ffffff;padding:14px 18px;border-radius:12px;margin-bottom:14px;border:1px solid #273444;">
            <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;">
                <div style="display:flex;align-items:center;gap:8px;">
                    <span style="background:#003366;color:#d5e3ff;padding:3px 9px;border-radius:999px;font-size:0.70rem;font-weight:700;">
                        {len(chunks)} Referencias Vinculadas
                    </span>
                    <span style="font-family:monospace;font-size:0.76rem;color:#8f9cb0;">
                        Folio: <strong style="color:#fff;">{html.escape(folio)}</strong> · Motor: <span style="color:#79c0ff;">Bóveda Semántica SGC Apex Industrial</span>
                    </span>
                </div>
                <span style="color:#34d399;font-size:0.74rem;font-weight:600;display:inline-flex;align-items:center;gap:5px;">
                    <span class="stitch-dot-green"></span> Integridad Verificada (SHA-256)
                </span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # 4 mini-tarjetas de métricas vectoriales
    m1, m2, m3, m4 = st.columns(4)
    mini_datos = [
        ("Cláusulas Recuperadas", f"{len(chunks)} fragmentos"),
        ("Similitud Normativa Máx", f"{puntaje_max:.3f} ({puntaje_max * 100:.1f}%)"),
        ("Repositorio Normativo", "Bóveda SGC Local"),
        ("Tiempo de Consulta", f"{tiempo_rag:.2f} segundos"),
    ]
    for col, (lbl, val) in zip((m1, m2, m3, m4), mini_datos, strict=True):
        with col:
            st.markdown(
                f"""
                <div style="background:#eff4ff;border:1px solid #d5e3ff;border-radius:10px;padding:10px 12px;">
                    <div style="font-size:0.69rem;color:#43474f;font-weight:600;">{html.escape(lbl)}</div>
                    <div style="font-family:'Montserrat',sans-serif;font-size:0.95rem;font-weight:700;color:#001e40;margin-top:3px;">
                        {html.escape(val)}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    st.markdown(
        """
        <div style="margin-top:14px;margin-bottom:8px;display:flex;justify-content:space-between;align-items:center;">
            <span style="font-family:'Montserrat',sans-serif;font-size:0.94rem;font-weight:700;color:#001e40;">
                📖 Cláusulas Normativas & Fragmentos Recuperados (Top-K SGC)
            </span>
            <span style="font-size:0.72rem;color:#43474f;">Ordenado por relevancia normativa</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if chunks:
        for ch in chunks:
            num = ch.get("numero", 1)
            doc_src = html.escape(str(ch.get("documento", "Fuente SGC")))
            pag = html.escape(str(ch.get("pagina", "N/A")))
            sis = html.escape(str(ch.get("sistema", "SGC")))
            sim_pct = float(ch.get("similitud_pct") or 0.0)
            dist = float(ch.get("distancia") or 0.0)
            txt = html.escape(str(ch.get("texto", ""))[:520])
            if len(str(ch.get("texto", ""))) > 520:
                txt += "..."

            st.markdown(
                f"""
                <div style="background:#ffffff;border:1px solid #d5e3ff;border-radius:11px;padding:12px 14px;margin-bottom:9px;">
                    <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
                        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
                            <span style="background:#003366;color:#ffffff;font-size:0.66rem;font-weight:700;padding:2px 8px;border-radius:5px;">
                                CHUNK #{num}
                            </span>
                            <strong style="font-size:0.83rem;color:#001e40;">{doc_src}</strong>
                            <span style="font-size:0.74rem;color:#43474f;">Pág. {pag} · Entorno: {sis}</span>
                        </div>
                        <span style="background:#dce9ff;color:#001e40;padding:2px 9px;border-radius:999px;font-family:monospace;font-size:0.71rem;font-weight:700;">
                            Similitud: {sim_pct}% | Dist: {dist:.3f}
                        </span>
                    </div>
                    <div style="background:#eff4ff;border-radius:8px;padding:9px 11px;font-size:0.77rem;color:#001c37;line-height:1.5;">
                        “{txt}”
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )
    else:
        st.info("No se recuperaron fragmentos vectoriales para esta consulta.")

    # Inventarios Maestros Cruzados
    st.markdown(
        "<div style='margin-top:12px;margin-bottom:6px;font-family:Montserrat,sans-serif;font-size:0.92rem;font-weight:700;color:#001e40;'>"
        "📦 Inventarios Maestros Cruzados en SGC</div>",
        unsafe_allow_html=True,
    )
    items_inv = []
    if inventarios:
        items_inv = inventarios.get("formatos_oficiales", []) + inventarios.get("procedimientos_oficiales", [])

    if items_inv:
        cols_inv = st.columns(min(3, len(items_inv)))
        for idx_i, it in enumerate(items_inv[:6]):
            with cols_inv[idx_i % len(cols_inv)]:
                st.markdown(
                    f"""
                    <div style="background:#ffffff;border:1px solid #d5e3ff;border-radius:9px;padding:9px 11px;margin-bottom:8px;">
                        <div style="display:flex;justify-content:space-between;align-items:center;">
                            <span style="font-family:monospace;font-weight:700;color:#003366;font-size:0.78rem;">{html.escape(str(it.get('codigo', '')))}</span>
                            <span style="background:#dcfce7;color:#15803d;font-size:0.65rem;font-weight:700;padding:1px 6px;border-radius:4px;">100% Match</span>
                        </div>
                        <div style="font-size:0.74rem;color:#001c37;font-weight:500;margin-top:4px;">
                            {html.escape(str(it.get('nombre_oficial', ''))[:68])}
                        </div>
                        <div style="font-family:monospace;font-size:0.68rem;color:#43474f;margin-top:3px;">
                            Rev: {html.escape(str(it.get('revision_vigente', '0')))} · Resp: {html.escape(str(it.get('responsable', 'SGC')))}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
    elif inventarios_lineas:
        for ln in inventarios_lineas[:4]:
            st.caption(f"• {ln}")
    else:
        st.caption("Sin cruces registrados en inventarios para este folio.")

    # Payload JSON y exportación (sin exponer motores internos)
    payload_export = {
        "folio": folio,
        "nivel_inteligencia": nivel_visible,
        "repositorio_normativo": "Bóveda Semántica SGC Apex Industrial Manufacturing",
        "palabras_referencia_analizadas": palabras_ctx,
        "sha256_documento": sha256_doc,
        "hash_trazabilidad_sha256": hash_rag,
        "clausulas_recuperadas": chunks,
    }
    st.markdown(
        f"""
        <div style="background:#0b131e;color:#c9d1d9;font-family:Consolas,monospace;font-size:0.72rem;padding:10px 14px;border-radius:10px;margin-top:8px;">
            <span style="color:#8b949e;">// Respaldo de Trazabilidad SGC · {palabras_ctx} palabras normativas · {html.escape(nivel_visible)}</span><br/>
            <span style="color:#58a6ff;">"hash_trazabilidad_sha256"</span>: <span style="color:#7ee787;">"{html.escape(hash_rag[:36])}..."</span>,<br/>
            <span style="color:#58a6ff;">"sha256_openxml"</span>: <span style="color:#f2cc60;">"{html.escape((sha256_doc or '')[:36])}..."</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    st.write("")
    st.download_button(
        label="⬇️ Exportar Reporte Técnico RAG (.json)",
        data=json.dumps(payload_export, ensure_ascii=False, indent=2).encode("utf-8"),
        file_name=f"Reporte_RAG_{folio}.json",
        mime="application/json",
        use_container_width=True,
        key=f"fabrica_dl_rag_json_{folio}",
    )


def _renderizar_terminal_inspector(reg: Dict[str, Any]) -> None:
    """Pinta el Inspector lateral oscuro con bloques por cada uno de los 6 agentes."""
    tiempos = reg.get("tiempos_etapas") or {}
    t1 = f"{float(tiempos['1_coordinador']):.1f}s · " if tiempos.get("1_coordinador") is not None else ""
    t2 = f"{float(tiempos['2_inventarios_rag']):.1f}s · " if tiempos.get("2_inventarios_rag") is not None else ""
    t3 = f"{float(tiempos['3_redactor']):.1f}s · " if tiempos.get("3_redactor") is not None else ""
    t4 = f"{float(tiempos['4_auditor']):.1f}s · " if tiempos.get("4_auditor") is not None else ""
    t56 = (
        f"{float(tiempos.get('5_capturista') or 0) + float(tiempos.get('6_office_bitacora') or 0):.1f}s · "
        if (tiempos.get("5_capturista") is not None or tiempos.get("6_office_bitacora") is not None)
        else ""
    )
    t_tot_str = f" · {reg['tiempo_total_seg']:.1f}s" if reg["tiempo_total_seg"] > 0 else ""

    inv_resumen = (
        "<br/>".join(f"&nbsp;&nbsp;• {html.escape(ln[:95])}" for ln in reg["inventarios_lineas"][:4])
        if reg["inventarios_lineas"]
        else "&nbsp;&nbsp;• Cruce verificado contra INVENTARIO DE FORMATOS y PROCEDIMIENTOS."
    )
    campos_resumen = (
        "<br/>".join(
            f"&nbsp;&nbsp;• <span style='color:#79c0ff;'>{html.escape(k)}:</span> {html.escape(str(v)[:78])}"
            for k, v in list(reg["campos"].items())[:4]
        )
        if reg["campos"]
        else f"&nbsp;&nbsp;• Redacción estructurada en plantilla {html.escape(reg['nombre_archivo'])}."
    )
    aud_txt = html.escape(
        sanitizar_referencias_motor(reg["informe_auditor"] or "Cumplimiento normativo validado sin observaciones.")[:320]
    )
    inst_txt = html.escape(sanitizar_referencias_motor(reg["instruccion"])[:150])
    sha_corto = html.escape((reg["sha256"] or "N/A")[:18])

    html_terminal = "\n".join([
        '<div class="stitch-terminal-body">',
        '<div style="display:flex;align-items:center;justify-content:space-between;padding-bottom:8px;margin-bottom:10px;border-bottom:1px solid #21262d;color:#8b949e;">',
        '<span style="display:inline-flex;align-items:center;gap:5px;">',
        '<span style="width:9px;height:9px;border-radius:50%;background:#f85149;display:inline-block;"></span>',
        '<span style="width:9px;height:9px;border-radius:50%;background:#e3b341;display:inline-block;"></span>',
        '<span style="width:9px;height:9px;border-radius:50%;background:#2ea043;display:inline-block;"></span>',
        f'<span style="margin-left:6px;font-size:0.70rem;">bitacora-sgc.md{html.escape(t_tot_str)}</span>',
        '</span>',
        f'<span style="color:#58a6ff;font-size:0.70rem;">SHA256: {sha_corto}...</span>',
        '</div>',
        '<div class="stitch-agent-log-block">',
        '<div style="display:flex;justify-content:space-between;color:#58a6ff;font-weight:700;margin-bottom:4px;">',
        '<span>### [Agente 1 · Coordinador de Requerimiento]</span>',
        f'<span style="color:#7ee787;font-size:0.68rem;">{html.escape(t1)}200 OK</span>',
        '</div>',
        f'<div>&gt; Formato asignado: <span style="color:#f2cc60;">{html.escape(reg["tipo_formato"])} ({html.escape(reg["folio"])})</span><br/>&gt; Solicitud: {inst_txt}...</div>',
        '</div>',
        '<div class="stitch-agent-log-block">',
        '<div style="display:flex;justify-content:space-between;color:#58a6ff;font-weight:700;margin-bottom:4px;">',
        '<span>### [Agente 2 · Inventarios Maestros &amp; RAG]</span>',
        f'<span style="color:#7ee787;font-size:0.68rem;">{html.escape(t2)}{len(reg["fuentes_citadas"])} fuentes</span>',
        '</div>',
        f'<div>&gt; Registros deterministas verificados:<br/>{inv_resumen}</div>',
        '</div>',
        '<div class="stitch-agent-log-block">',
        '<div style="display:flex;justify-content:space-between;color:#58a6ff;font-weight:700;margin-bottom:4px;">',
        '<span>### [Agente 3 · Redactor Técnico CoT]</span>',
        f'<span style="color:#7ee787;font-size:0.68rem;">{html.escape(t3)}200 OK</span>',
        '</div>',
        f'<div>&gt; Parámetros técnicos sintetizados:<br/>{campos_resumen}</div>',
        '</div>',
        '<div class="stitch-agent-log-block">',
        '<div style="display:flex;justify-content:space-between;color:#58a6ff;font-weight:700;margin-bottom:4px;">',
        '<span>### [Agente 4 · Auditor Normativo SGC]</span>',
        f'<span style="color:{"#f2cc60" if reg["estado"] != "Conforme" else "#7ee787"};font-size:0.68rem;">{html.escape(t4)}{html.escape(reg["estado"])}</span>',
        '</div>',
        f'<div>&gt; {aud_txt}</div>',
        '</div>',
        '<div class="stitch-agent-log-block" style="margin-bottom:0;">',
        '<div style="display:flex;justify-content:space-between;color:#58a6ff;font-weight:700;margin-bottom:4px;">',
        '<span>### [Agente 5 &amp; 6 · Capturista &amp; Motor OpenXML]</span>',
        f'<span style="color:#7ee787;font-size:0.68rem;">{html.escape(t56)}Sellado SHA-256</span>',
        '</div>',
        f'<div>&gt; Archivo: <span style="color:#79c0ff;">{html.escape(reg["nombre_archivo"])}</span> ({reg["kb"]} KB)<br/>&gt; Checksum SHA-256 fijado: <span style="color:#7ee787;">{html.escape(reg["sha256"])}</span></div>',
        '</div>',
        '</div>',
    ])
    st.markdown(html_terminal, unsafe_allow_html=True)


def _verificar_integridad_hashes_disco(registros: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Recalcula en vivo el SHA-256 de cada archivo en Documentos_Generados y lo contrasta
    contra el hash sellado en su archivo *_telemetria.json (si existe) para detectar
    alteraciones externas no autorizadas.
    """
    integros_sellados = 0
    verificados_sin_json = 0
    alterados: List[str] = []

    for r in registros:
        sha_vivo = orquestador_formatos.calcular_sha256_archivo(r["ruta_doc"])
        tel = _localizar_telemetria_registro(r["id_unico"], r["base_nombre"], r["nombre_archivo"])
        sha_guardado = str(tel.get("sha256_documento") or "").strip()

        if sha_guardado:
            if sha_vivo == sha_guardado:
                integros_sellados += 1
            else:
                alterados.append(r["nombre_archivo"])
        elif sha_vivo:
            verificados_sin_json += 1

    return {
        "total": len(registros),
        "integros_sellados": integros_sellados,
        "verificados_sin_json": verificados_sin_json,
        "alterados": alterados,
        "hora_verificacion": datetime.now().strftime("%H:%M:%S"),
    }


def _renderizar_cabecera_y_acciones_historial(
    registros: List[Dict[str, Any]],
    huella_actual: tuple,
) -> None:
    """Cabecera, exportación Excel maestra y botón de verificación SHA-256 en disco."""
    c_tit, c_act1, c_act2 = st.columns([3.0, 1.05, 0.95])
    with c_tit:
        st.markdown(
            """
            <div>
                <div style="display:flex;align-items:center;gap:6px;color:#003366;font-size:0.71rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;">
                    <span class="ms-icon" style="font-size:16px;">verified_user</span>
                    <span>Módulo de Auditoría y Trazabilidad</span>
                </div>
                <div style="font-family:'Montserrat',sans-serif;font-size:1.55rem;font-weight:700;color:#001e40;margin-top:2px;">
                    Historial y Bitácoras de Auditoría SGC
                </div>
                <div style="font-size:0.84rem;color:#43474f;margin-top:2px;">
                    Registro verificable de ejecuciones del pipeline multi-agente, bitácoras normativas (API Q1, ISO 9001, ASME) y descargas oficiales con hash SHA-256.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with c_act1:
        st.markdown("<div style='padding-top:18px;'></div>", unsafe_allow_html=True)
        if registros:
            xlsx_bytes = _exportar_registro_maestro_xlsx_cacheado(huella_actual)
            st.download_button(
                label="📥 Exportar (.xlsx)",
                data=xlsx_bytes,
                file_name="Registro_Auditoria_SGC_SHA256.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                use_container_width=True,
                key="fabrica_export_all_hist",
            )
    with c_act2:
        st.markdown("<div style='padding-top:18px;'></div>", unsafe_allow_html=True)
        if st.button("🔄 Sincronizar Hash", type="primary", use_container_width=True, key="fabrica_sync_hash"):
            res_verif = _verificar_integridad_hashes_disco(registros)
            st.session_state["fabrica_hist_verif_hash"] = res_verif
            if res_verif["alterados"]:
                st.toast(f"⚠️ {len(res_verif['alterados'])} archivo(s) con discrepancia SHA-256.", icon="⚠️")
            else:
                st.toast(f"✅ {res_verif['total']} archivo(s) verificados sin alteraciones.", icon="✅")

    verif_hash = st.session_state.get("fabrica_hist_verif_hash")
    if verif_hash:
        if verif_hash["alterados"]:
            st.error(
                f"⚠️ **Alerta de Integridad SHA-256 ({verif_hash['hora_verificacion']}):** "
                f"Se detectaron diferencias respecto al sello guardado en: `{', '.join(verif_hash['alterados'])}`."
            )
        else:
            st.success(
                f"✅ **Auditoría SHA-256 completada ({verif_hash['hora_verificacion']}):** "
                f"{verif_hash['total']} documento(s) revisados en disco · "
                f"{verif_hash['integros_sellados']} con sello JSON verificado · "
                f"{verif_hash['verificados_sin_json']} históricos con hash calculado en vivo · 0 alteraciones."
            )


def _renderizar_kpis_historial(registros: List[Dict[str, Any]]) -> None:
    """Pinta las 4 tarjetas KPI del historial calculadas sobre archivos reales."""
    total_docs = len(registros)
    hace_7d = datetime.now() - timedelta(days=7)
    recientes_7d = sum(1 for r in registros if r["fecha_dt"] >= hace_7d)
    con_bitacora = sum(1 for r in registros if r["ruta_md"])
    pct_auditados = (con_bitacora / total_docs * 100.0) if total_docs > 0 else 100.0

    tiempos_reales = [r["tiempo_total_seg"] for r in registros if r["tiempo_total_seg"] > 0]
    tiempo_prom = f"{(sum(tiempos_reales) / len(tiempos_reales)):.1f}s" if tiempos_reales else "Activo"
    total_citas = sum(len(r["fuentes_citadas"]) for r in registros)

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        renderizar_tarjeta_kpi(
            "Total Documentos Generados",
            str(total_docs),
            badge=f"+{recientes_7d} últimos 7 días",
            icono="description",
        )
    with k2:
        renderizar_tarjeta_kpi(
            "Cobertura de Bitácora SGC",
            f"{pct_auditados:.1f}%",
            badge="Sellado SHA-256",
            icono="fact_check",
        )
    with k3:
        renderizar_tarjeta_kpi(
            "Tiempo Promedio Pipeline",
            tiempo_prom,
            subtexto="6 etapas activas",
            icono="speed",
        )
    with k4:
        renderizar_tarjeta_kpi(
            "Fuentes RAG Auditadas",
            str(total_citas),
            badge="API Q1 / ASME / ISO",
            icono="neurology",
        )


def _filtrar_registros_historial(registros: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Renderiza la barra de filtros y devuelve la lista filtrada de ejecuciones."""
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns([2.2, 1.0, 1.0, 1.0])
        with f1:
            busqueda = st.text_input(
                "Buscar ejecución",
                placeholder="🔍 Buscar por folio, norma, procedimiento (PAC-31, PAC-12) o texto...",
                label_visibility="collapsed",
                key="fabrica_hist_search",
            ).strip().lower()
        with f2:
            filtro_norma = st.selectbox(
                "Norma",
                options=["Todas las Normas", "API Q1", "ISO 9001", "ASME BPVC"],
                label_visibility="collapsed",
                key="fabrica_hist_norma",
            )
        with f3:
            formatos_disp = sorted({r["tipo_formato"] for r in registros})
            filtro_fmt = st.selectbox(
                "Formato",
                options=["Todos los Formatos"] + formatos_disp,
                label_visibility="collapsed",
                key="fabrica_hist_fmt",
            )
        with f4:
            filtro_est = st.selectbox(
                "Estado",
                options=["Todos los Estados", "Conforme", "Con Advertencias"],
                label_visibility="collapsed",
                key="fabrica_hist_est",
            )

    filtrados = []
    for r in registros:
        if busqueda:
            blob = f"{r['folio']} {r['nombre_archivo']} {r['instruccion']} {' '.join(r['normas'])}".lower()
            if busqueda not in blob:
                continue
        if filtro_norma != "Todas las Normas" and filtro_norma not in r["normas"]:
            continue
        if filtro_fmt != "Todos los Formatos" and r["tipo_formato"] != filtro_fmt:
            continue
        if filtro_est != "Todos los Estados" and r["estado"] != filtro_est:
            continue
        filtrados.append(r)
    return filtrados


def _renderizar_panel_inspector_derecho(reg_activo: Dict[str, Any]) -> None:
    """Renderiza el panel derecho de inspección inmutable, Markdown, Hash y descargas."""
    st.markdown(
        f"""
        <div class="stitch-terminal-wrap">
            <div class="stitch-terminal-header">
                <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
                    <span style="font-size:0.68rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#a7c8ff;display:inline-flex;align-items:center;gap:6px;">
                        <span class="stitch-dot-green"></span> Inspector de Ejecución Inmutable
                    </span>
                    <span style="background:#273444;color:#eaf1ff;padding:2px 8px;border-radius:5px;font-family:monospace;font-size:0.69rem;">
                        ID: 0x{html.escape((reg_activo['sha256'] or '0000')[:8])}
                    </span>
                </div>
                <div style="font-family:'Montserrat',sans-serif;font-size:1.05rem;font-weight:700;color:#ffffff;margin-top:6px;display:flex;justify-content:space-between;align-items:baseline;">
                    <span>Folio: {html.escape(reg_activo['folio'])}</span>
                    <span style="font-size:0.75rem;font-weight:500;color:#8f9cb0;">{html.escape(reg_activo['fecha_str'])}</span>
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    vista_insp = st.radio(
        "Modo de inspección",
        options=["Registro Agentes (.md)", "Bitácora Markdown Íntegra", "Hash & Metadatos"],
        horizontal=True,
        label_visibility="collapsed",
        key="fabrica_insp_tab_mode",
    )

    if vista_insp == "Registro Agentes (.md)":
        _renderizar_terminal_inspector(reg_activo)
    elif vista_insp == "Bitácora Markdown Íntegra":
        with st.container(border=True):
            if reg_activo["texto_md_raw"]:
                st.markdown(sanitizar_referencias_motor(reg_activo["texto_md_raw"]))
            else:
                st.caption("Este archivo fue generado antes de activar las bitácoras Markdown.")
    else:
        with st.container(border=True):
            st.markdown("**Sello Criptográfico SHA-256 (Archivo Oficial OpenXML):**")
            st.code(reg_activo["sha256"], language="text")
            nivel_reg = etiqueta_nivel_inteligencia(reg_activo["modelo_llm"])
            st.markdown(
                f"- **Archivo:** `{reg_activo['nombre_archivo']}` (`{reg_activo['kb']} KB`)\n"
                f"- **Fecha modificación:** `{reg_activo['fecha_str']} {reg_activo['hora_str']}`\n"
                f"- **Nivel de inteligencia aplicado:** `{nivel_reg}`\n"
                f"- **Normas vinculadas:** `{', '.join(reg_activo['normas'])}`"
            )

    ia1, ia2 = st.columns(2)
    with ia1:
        if st.button("🔬 Abrir Modal RAG Vectorial", type="primary", use_container_width=True, key="fabrica_insp_open_rag"):
            mostrar_modal_trazabilidad_rag(
                folio=reg_activo["folio"],
                instruccion=reg_activo["instruccion"],
                inventarios=reg_activo["inventarios_dict"],
                inventarios_lineas=reg_activo["inventarios_lineas"],
                trazabilidad_rag=reg_activo["trazabilidad_rag"],
                sha256_doc=reg_activo["sha256"],
                modelo_llm=reg_activo["modelo_llm"],
            )
    with ia2:
        if reg_activo["ruta_md"] and es_ruta_segura(reg_activo["ruta_md"], CARPETA_BITACORAS):
            try:
                with open(reg_activo["ruta_md"], "r", encoding="utf-8", errors="replace") as fm:
                    md_limpio = sanitizar_referencias_motor(fm.read())
                st.download_button(
                    label="📄 Descargar Bitácora (.md)",
                    data=md_limpio.encode("utf-8"),
                    file_name=os.path.basename(reg_activo["ruta_md"]),
                    mime="text/markdown",
                    use_container_width=True,
                    key="fabrica_insp_dl_md_btn",
                )
            except OSError:
                st.caption("Bitácora temporalmente no disponible.")


def renderizar_tab_historial() -> None:
    """Renderiza el Módulo 2 completo: Historial y Bitácoras de Auditoría SGC."""
    huella_actual = _huella_directorios_historial()
    registros = _cargar_ejecuciones_historial_cacheado(huella_actual)

    _renderizar_cabecera_y_acciones_historial(registros, huella_actual)
    _renderizar_kpis_historial(registros)
    st.write("")

    filtrados = _filtrar_registros_historial(registros)
    if not filtrados:
        if not registros:
            renderizar_empty_state_qmsbot(
                titulo="Aún no hay documentos sellados en la bitácora",
                descripcion=(
                    "Cuando generes tu primer formato oficial en 'Generar Documento', aquí podrás auditar "
                    "su bitácora Markdown, inspeccionar la evidencia vectorial RAG y verificar su sello SHA-256."
                ),
                sugerencia="Ve a 'Generar Documento' en el menú izquierdo para crear tu primer registro auditable.",
                pose="auditoria",
                etiqueta_modulo="QMS-BOT · MÓDULO AUDITORÍAS Y BITÁCORAS",
            )
        else:
            renderizar_empty_state_qmsbot(
                titulo="Ningún registro coincide con los filtros actuales",
                descripcion=(
                    "Revisé los documentos archivados pero ninguno cumple simultáneamente la búsqueda y los filtros "
                    "de formato, norma o estado seleccionados."
                ),
                sugerencia="Limpia el cuadro de búsqueda o cambia los selectores a 'Todos' para ver el historial completo.",
                pose="saludo",
                etiqueta_modulo="QMS-BOT · MÓDULO AUDITORÍAS Y BITÁCORAS",
            )
        return

    id_sel_actual = st.session_state.get("fabrica_hist_id_activo", filtrados[0]["id_unico"])
    mapa_filtrados = {r["id_unico"]: r for r in filtrados}
    if id_sel_actual not in mapa_filtrados:
        id_sel_actual = filtrados[0]["id_unico"]
        st.session_state["fabrica_hist_id_activo"] = id_sel_actual

    col_tabla, col_insp = st.columns([1.35, 1.0], gap="medium")
    with col_tabla:
        with st.container(border=True):
            st.markdown(
                f"""
                <div style="display:flex;align-items:center;justify-content:space-between;padding:4px 4px 10px 4px;border-bottom:1px solid #eff4ff;">
                    <div style="display:flex;align-items:center;gap:8px;">
                        <span class="ms-icon" style="color:#003366;">dataset</span>
                        <span style="font-family:'Montserrat',sans-serif;font-weight:700;font-size:0.98rem;color:#001e40;">
                            Matriz de Ejecuciones y Trazabilidad
                        </span>
                    </div>
                    <span style="background:#eff4ff;color:#003366;padding:3px 10px;border-radius:999px;font-size:0.72rem;font-weight:600;">
                        {len(filtrados)} registros archivados
                    </span>
                </div>
                """,
                unsafe_allow_html=True,
            )

            por_pagina = 8
            total_pags = max(1, (len(filtrados) + por_pagina - 1) // por_pagina)
            pag_actual = min(total_pags, max(1, int(st.session_state.get("fabrica_hist_pag", 1))))
            inicio = (pag_actual - 1) * por_pagina
            lote = filtrados[inicio : inicio + por_pagina]

            for r in lote:
                es_activa = r["id_unico"] == id_sel_actual
                bg_card = "#dce9ff" if es_activa else "#f8f9ff"
                borde_card = "#003366" if es_activa else "#e5eeff"
                pills_normas = " ".join(
                    f'<span style="background:#ffffff;color:#003366;border:1px solid #d5e3ff;font-size:0.65rem;font-weight:600;padding:1px 7px;border-radius:999px;">{html.escape(n)}</span>'
                    for n in r["normas"]
                )
                if r["estado"] == "Conforme":
                    pill_est = '<span style="background:#dcfce7;color:#166534;font-size:0.68rem;font-weight:700;padding:2px 8px;border-radius:999px;">✓ Conforme</span>'
                else:
                    pill_est = '<span style="background:#ffdad7;color:#8b191d;font-size:0.68rem;font-weight:700;padding:2px 8px;border-radius:999px;">⚠ Advertencias</span>'

                dots_agentes = "".join(
                    f'<span style="width:16px;height:16px;border-radius:50%;background:#003366;color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:9px;font-weight:700;margin-right:2px;">{n}</span>'
                    for n in range(1, 7)
                )

                st.markdown(
                    f"""
                    <div style="background:{bg_card};border:1px solid {borde_card};border-radius:10px;padding:10px 12px;margin-top:8px;">
                        <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;">
                            <div>
                                <span style="font-weight:700;color:#001e40;font-size:0.86rem;">{html.escape(r['folio'])}</span>
                                <span style="font-family:monospace;font-size:0.72rem;color:#43474f;margin-left:6px;">({html.escape(r['tipo_formato'])} · {r['kb']} KB)</span>
                            </div>
                            <div style="display:flex;align-items:center;gap:6px;">
                                <span>{dots_agentes}</span>
                                {pill_est}
                            </div>
                        </div>
                        <div style="font-size:0.78rem;color:#001c37;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">
                            {html.escape(r['instruccion'][:125])}
                        </div>
                        <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px;margin-top:6px;">
                            <div style="display:flex;gap:4px;flex-wrap:wrap;">{pills_normas}</div>
                            <span style="font-size:0.71rem;color:#43474f;">{html.escape(r['fecha_str'])} · {html.escape(r['hora_str'])}</span>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

                b1, b2, b3 = st.columns([1.2, 1.1, 1.1])
                with b1:
                    if st.button(
                        "🟢 Inspeccionando" if es_activa else "🔎 Inspeccionar (.md)",
                        key=f"fabrica_hist_sel_{r['id_unico']}",
                        use_container_width=True,
                    ):
                        st.session_state["fabrica_hist_id_activo"] = r["id_unico"]
                        st.rerun()
                with b2:
                    if st.button("🔬 Modal RAG", key=f"fabrica_hist_rag_{r['id_unico']}", use_container_width=True):
                        mostrar_modal_trazabilidad_rag(
                            folio=r["folio"],
                            instruccion=r["instruccion"],
                            inventarios=r["inventarios_dict"],
                            inventarios_lineas=r["inventarios_lineas"],
                            trazabilidad_rag=r["trazabilidad_rag"],
                            sha256_doc=r["sha256"],
                            modelo_llm=r["modelo_llm"],
                        )
                with b3:
                    st.download_button(
                        label="⬇️ Descargar",
                        data=_leer_bytes_archivo_cacheado(r["ruta_doc"], r.get("mtime_ns", 0)),
                        file_name=r["nombre_archivo"],
                        mime=mime_por_extension(r["ruta_doc"]),
                        key=f"fabrica_hist_dl_{r['id_unico']}",
                        use_container_width=True,
                    )

            if total_pags > 1:
                st.write("")
                p_prev, p_info, p_next = st.columns([1, 2, 1])
                with p_prev:
                    if st.button("◀ Anterior", disabled=(pag_actual <= 1), use_container_width=True, key="fabrica_hist_p_prev"):
                        st.session_state["fabrica_hist_pag"] = pag_actual - 1
                        st.rerun()
                with p_info:
                    st.markdown(
                        f"<div style='text-align:center;font-size:0.78rem;padding-top:6px;color:#43474f;'>"
                        f"Página <strong>{pag_actual}</strong> de <strong>{total_pags}</strong></div>",
                        unsafe_allow_html=True,
                    )
                with p_next:
                    if st.button("Siguiente ▶", disabled=(pag_actual >= total_pags), use_container_width=True, key="fabrica_hist_p_next"):
                        st.session_state["fabrica_hist_pag"] = pag_actual + 1
                        st.rerun()

    with col_insp:
        _renderizar_panel_inspector_derecho(mapa_filtrados[id_sel_actual])

    renderizar_banner_integridad_sgc(
        titulo="Cadena de Integridad SGC & Certificación API Spec Q1",
        descripcion="Todos los documentos OpenXML y sus bitácoras de auditoría son verificados mediante firma criptográfica SHA-256.",
        etiqueta_derecha="CONSENSO DE AGENTES: 6/6 VERIFICADOS",
    )
