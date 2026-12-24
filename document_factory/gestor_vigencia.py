"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO DE DATOS: GESTOR DE VIGENCIA DOCUMENTAL Y CATÁLOGO MAESTRO (SQLite WAL + ChromaDB)
=============================================================================
Fuente única de control documental sobre `assistant_rag/`:
  1. Base relacional `sgc_maestro.db` (SQLite en modo WAL):
     - Tabla `documentos_maestros`: registro canónico por `codigo_doc`, revisión,
       vigencia, banderas multi-norma (`aplica_api`, `aplica_iso`, `aplica_asme`),
       SHA-256, tipo (`norma`, `procedimiento`, `manual_calidad`, `flujo`,
       `soporte_normativo`, `wps`, `dps`, `formato`), y conteo de fragmentos.
     - Tabla `historial_vigencia`: bitácora inmutable de altas, actualizaciones,
       jubilaciones automáticas de versiones previas, OCR y sincronizaciones.
  2. Mecanismo Anti-Versiones Antiguas (seguro ante fallos y concurrencia):
     - Identifica cada documento por su `codigo_doc` canónico sin colisiones en
       normas largas/erratas/adendas ni capturas accidentales de prosa.
     - Inserta primero los vectores nuevos en ChromaDB y SOLO tras confirmar
       éxito retira los vectores previos y archiva el archivo antiguo en
       `historico_obsoletos/` (protegido por `_LOCK_VIGENCIA` y escritura atómica).
  3. Extractor Híbrido (Texto Nativo + OCR Gemini solo para PDFs escaneados):
     - PDF con texto seleccionable -> `pypdf` local (0 llamadas a API).
     - PDF imagen (0 texto extraíble) -> OCR inteligente con Google Gemini.
     - Soporte nativo para `.docx` (`python-docx`) y `.xlsx` (`openpyxl`).
=============================================================================
"""

import io
import os
import re
import shutil
import sqlite3
import hashlib
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import openpyxl
from pypdf import PdfReader
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

import motor_rag
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente
from google.genai import types

# =============================================================================
# CONSTANTES, CONCURRENCIA Y RUTAS CANÓNICAS (REPOSITORIO ÚNICO Mis_Herramientas)
# =============================================================================
RUTA_REPO_MAESTRO: str = motor_rag.RUTA_MIS_HERRAMIENTAS
RUTA_BD_MAESTRA_DEFAULT: str = os.path.join(RUTA_REPO_MAESTRO, "sgc_maestro.db")
RUTA_CHROMA_DEFAULT: str = os.path.join(RUTA_REPO_MAESTRO, "bd_vectorial")
CARPETA_OBSOLETOS_DEFAULT: str = os.path.join(RUTA_REPO_MAESTRO, "historico_obsoletos")

_LOCK_VIGENCIA = threading.RLock()

TIPOS_DOCUMENTO_SGC: Dict[str, str] = {
    "procedimiento": "Procedimiento SGC",
    "manual_calidad": "Manual de Calidad",
    "dps": "Descripción de Puesto (DPS)",
    "formato": "Formato / Registro SGC",
    "wps": "Especificación de Soldadura (WPS/PQR)",
    "flujo": "Diagrama / Flujo de Proceso",
    "norma": "Norma Oficial (API / ISO / ASME)",
    "soporte_normativo": "Soporte Normativo / NDT",
}

CARPETA_DESTINO_POR_TIPO: Dict[str, str] = {
    "procedimiento_API": os.path.join("procedimientos", "SISTEMA API"),
    "procedimiento_ASME": os.path.join("procedimientos", "SISTEMA ASME"),
    "manual_calidad": "procedimientos",
    "flujo": os.path.join("procedimientos", "FLUJO DE PROCESOS"),
    "wps": os.path.join("procedimientos", "WPS"),
    "dps": os.path.join("procedimientos", "DPS"),
    "formato": os.path.join("procedimientos", "FORMATOS"),
    "norma_API": os.path.join("normas", "consulta APIQ1-5L-ISO9001"),
    "norma_ASME": os.path.join("normas", "consulta asme"),
    "soporte_normativo": os.path.join("normas", "Consulta de soporte normativo"),
}

PATRONES_MEMBRETES_PDF = [
    re.compile(r"APEX\s+INDUSTRIAL[\s\S]*?(?:Fecha\s+de\s+Emisi[oó]n|P[aá]gina\s+\d+\s+de\s+\d+)", re.IGNORECASE),
    re.compile(r"SISTEMA\s+DE\s+GESTI[OÓ]N\s+DE\s+CALIDAD[\s\S]*?(?:REVISI[OÓ]N\s*:\s*\d+)", re.IGNORECASE),
]

# Patrones estrictos para códigos SGC reales (deteniéndose antes de Ver/Rev o prosa libre)
_PATRON_CODIGO_SGC_ESTRICTO = re.compile(
    r"^("
    r"MSC-(?:AC|ASME)(?:-[A-Z0-9]{1,5}){1,2}"
    r"|MSEG-[A-Z]{2}-\d{1,3}"
    r"|(?:PAC|POP|PIN|PCO|PRH|PCE|PQC|MRH|ATS|ASME|IN|IT)-\d{1,3}(?:-\d{1,3})?"
    r"|(?:FP|CA|PC|IN)-[A-Z]{2}-\d{1,3}"
    r"|(?:DPS|DP)(?:-[A-Z]{2,4})?-\d{1,3}"
    r"|(?:WPS|PQR)[\s-]+\d{1,4}-\d{1,4}"
    r")(?=$|[\s_(.,])",
    re.IGNORECASE,
)

_PATRON_REV_CUALQUIERA = re.compile(
    r"(?:^|[\s_\-(])(?:Ver\.?|Rev\.?|Revisi[oó]n|Versi[oó]n)[\s_\-.]*0*(\d+)(?=$|[\s_\-).])",
    re.IGNORECASE,
)

_PATRON_CHARS_INVALIDOS_ARCHIVO = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

UMBRAL_CHARS_PDF_NATIVO: int = 40
CHUNK_SIZE_SGC: int = 1000
CHUNK_OVERLAP_SGC: int = 200


# =============================================================================
# 1. ESQUEMA RELACIONAL SQLITE EN MODO WAL (`sgc_maestro.db`)
# =============================================================================
def _conectar_bd_maestra(ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(ruta_bd)), exist_ok=True)
    conn = sqlite3.connect(ruta_bd, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def inicializar_bd_maestra(ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT) -> str:
    """Crea o verifica el esquema relacional `sgc_maestro.db` en modo WAL."""
    with _conectar_bd_maestra(ruta_bd) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS documentos_maestros (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                codigo_doc TEXT NOT NULL,
                nombre_archivo TEXT NOT NULL UNIQUE,
                titulo TEXT NOT NULL DEFAULT '',
                tipo_doc TEXT NOT NULL,
                revision TEXT NOT NULL DEFAULT '',
                revision_num INTEGER,
                vigencia TEXT NOT NULL DEFAULT 'vigente',
                aplica_api INTEGER NOT NULL DEFAULT 0,
                aplica_iso INTEGER NOT NULL DEFAULT 0,
                aplica_asme INTEGER NOT NULL DEFAULT 0,
                sistema_principal TEXT NOT NULL DEFAULT 'API',
                ruta_relativa TEXT NOT NULL DEFAULT '',
                hash_sha256 TEXT NOT NULL DEFAULT '',
                num_fragmentos INTEGER NOT NULL DEFAULT 0,
                metodo_extraccion TEXT NOT NULL DEFAULT 'texto_nativo',
                fecha_indexacion TEXT NOT NULL,
                actualizado_por TEXT NOT NULL DEFAULT 'Sistema SGC'
            );

            CREATE INDEX IF NOT EXISTS idx_docs_codigo_vigencia
                ON documentos_maestros (codigo_doc, vigencia);
            CREATE INDEX IF NOT EXISTS idx_docs_tipo_vigencia
                ON documentos_maestros (tipo_doc, vigencia);

            CREATE TABLE IF NOT EXISTS historial_vigencia (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha_utc TEXT NOT NULL,
                accion TEXT NOT NULL,
                codigo_doc TEXT NOT NULL,
                archivo_nuevo TEXT NOT NULL DEFAULT '',
                archivo_obsoleto TEXT NOT NULL DEFAULT '',
                fragmentos_eliminados INTEGER NOT NULL DEFAULT 0,
                fragmentos_insertados INTEGER NOT NULL DEFAULT 0,
                detalle TEXT NOT NULL DEFAULT '',
                usuario TEXT NOT NULL DEFAULT 'Sistema SGC'
            );

            CREATE INDEX IF NOT EXISTS idx_hist_fecha
                ON historial_vigencia (fecha_utc DESC);
            """
        )
    return ruta_bd


def registrar_evento_vigencia(
    accion: str,
    codigo_doc: str,
    archivo_nuevo: str = "",
    archivo_obsoleto: str = "",
    fragmentos_eliminados: int = 0,
    fragmentos_insertados: int = 0,
    detalle: str = "",
    usuario: str = "Sistema SGC",
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
) -> None:
    """Inserta un registro inmutable en `historial_vigencia` para auditoría SGC."""
    inicializar_bd_maestra(ruta_bd)
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with _conectar_bd_maestra(ruta_bd) as conn:
        conn.execute(
            """
            INSERT INTO historial_vigencia (
                fecha_utc, accion, codigo_doc, archivo_nuevo, archivo_obsoleto,
                fragmentos_eliminados, fragmentos_insertados, detalle, usuario
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ahora,
                accion,
                codigo_doc,
                archivo_nuevo,
                archivo_obsoleto,
                int(fragmentos_eliminados),
                int(fragmentos_insertados),
                detalle,
                usuario,
            ),
        )


# =============================================================================
# 2. UTILIDADES DE ARCHIVO, METADATOS CANÓNICOS Y CRUCE CON INVENTARIOS EXCEL
# =============================================================================
def calcular_sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def calcular_sha256_ruta(ruta: str) -> str:
    if not ruta or not os.path.isfile(ruta):
        return ""
    h = hashlib.sha256()
    with open(ruta, "rb") as fp:
        for bloque in iter(lambda: fp.read(65536), b""):
            h.update(bloque)
    return h.hexdigest()


def _sanitizar_nombre_archivo(nombre_archivo: str) -> str:
    """Elimina cualquier ruta padre y caracteres inválidos de Windows del nombre de archivo."""
    base = os.path.basename(str(nombre_archivo or "").replace("\\", "/")).strip()
    limpio = _PATRON_CHARS_INVALIDOS_ARCHIVO.sub("_", base).strip(". ")
    if not limpio or limpio in (".", ".."):
        raise ValueError("El nombre de archivo no es válido.")
    return limpio


def _escribir_archivo_atomico(ruta_destino: str, contenido: bytes) -> None:
    """Escribe bytes en disco de forma atómica (`mkstemp` en mismo directorio + `os.replace`)."""
    carpeta = os.path.dirname(os.path.abspath(ruta_destino))
    os.makedirs(carpeta, exist_ok=True)
    ext = os.path.splitext(ruta_destino)[1] or ".tmp"
    fd, ruta_tmp = tempfile.mkstemp(prefix=".sgc_vig_", suffix=ext, dir=carpeta)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(contenido)
        os.replace(ruta_tmp, ruta_destino)
    except Exception:
        try:
            if os.path.exists(ruta_tmp):
                os.remove(ruta_tmp)
        except OSError:
            pass
        raise


def _leer_filas_inventario_excel(ruta_xlsx: str) -> List[Tuple[Any, ...]]:
    if not os.path.isfile(ruta_xlsx):
        return []
    try:
        wb = openpyxl.load_workbook(ruta_xlsx, read_only=True, data_only=True)
        try:
            ws = wb.active
            return list(ws.iter_rows(values_only=True)) if ws is not None else []
        finally:
            wb.close()
    except Exception:
        return []


def cargar_mapa_inventarios_excel(ruta_repo: str = RUTA_REPO_MAESTRO) -> Dict[str, Dict[str, Any]]:
    """
    Lee `INVENTARIO DE PROCEDIMIENTOS.xlsx` e `INVENTARIO DE FORMATOS.xlsx` para obtener
    las banderas exactas de sistema (`API Q1`, `ISO 9001`, `ASME`) y la revisión oficial vigente.
    """
    mapa: Dict[str, Dict[str, Any]] = {}
    archivos = [
        ("procedimiento", os.path.join(ruta_repo, "INVENTARIO DE PROCEDIMIENTOS.xlsx")),
        ("formato", os.path.join(ruta_repo, "INVENTARIO DE FORMATOS.xlsx")),
    ]
    for origen, ruta_xlsx in archivos:
        filas = _leer_filas_inventario_excel(ruta_xlsx)
        if len(filas) < 2:
            continue
        encabezados = [str(c or "").strip().upper() for c in filas[0]]

        def _idx_col(*palabras: str, cols: List[str] = encabezados) -> Optional[int]:
            for idx, h_txt in enumerate(cols):
                if any(p in h_txt for p in palabras):
                    return idx
            return None

        i_sis = _idx_col("SISTEMA")
        i_clas = _idx_col("CLASIFIC")
        i_cod = _idx_col("CODIGO", "CÓDIGO")
        i_nom = _idx_col("NOM:", "NOMBRE")
        i_rev = next(
            (
                idx
                for idx, h_txt in enumerate(encabezados)
                if ("REVISION" in h_txt or "REVISIÓN" in h_txt)
                and "ULTIMA" not in h_txt
                and "ÚLTIMA" not in h_txt
            ),
            None,
        )
        if i_cod is None:
            continue

        for row in filas[1:]:
            if not row or i_cod >= len(row) or not row[i_cod]:
                continue
            cod_raw = str(row[i_cod]).strip()
            lineas_c = [ln.strip() for ln in cod_raw.splitlines() if ln.strip()]
            cod_norm = re.sub(r"[\s_]+", "-", (lineas_c[-1] if lineas_c else cod_raw).upper()).strip("-")
            if not cod_norm:
                continue

            sis_txt = str(row[i_sis] if (i_sis is not None and i_sis < len(row) and row[i_sis]) else "").upper()
            clas_txt = str(row[i_clas] if (i_clas is not None and i_clas < len(row) and row[i_clas]) else "").upper()
            nom_txt = str(row[i_nom] if (i_nom is not None and i_nom < len(row) and row[i_nom]) else "").strip()
            rev_txt = str(row[i_rev] if (i_rev is not None and i_rev < len(row) and row[i_rev] is not None) else "").strip()
            m_rnum = re.search(r"(\d+)(?!.*\d)", rev_txt) if rev_txt else None

            aplica_api = ("API" in sis_txt) or ("ISO" in sis_txt)
            aplica_iso = ("ISO" in sis_txt) or ("API" in sis_txt)
            aplica_asme = "ASME" in sis_txt
            if not (aplica_api or aplica_iso or aplica_asme):
                aplica_api, aplica_iso = True, True

            mapa[cod_norm] = {
                "codigo_doc": cod_norm,
                "origen_inventario": origen,
                "clasificacion": clas_txt,
                "titulo": re.sub(r"\s+", " ", nom_txt),
                "revision_excel": rev_txt,
                "revision_num_excel": int(m_rnum.group(1)) if m_rnum else None,
                "sistema_excel": re.sub(r"\s+", " / ", sis_txt),
                "aplica_api": aplica_api,
                "aplica_iso": aplica_iso,
                "aplica_asme": aplica_asme,
            }
    return mapa


def _generar_codigo_sin_colision(stem: str) -> str:
    """
    Genera un código único y legible para normas externas o archivos sin código SGC
    (ej. API Q1 Ed 10 + Erratas/Adendas, ASME BPVC Sec II/V/VIII/IX, SNT-TC-1A),
    evitando colisiones por truncamiento a 42 caracteres.
    """
    base_slug = re.sub(r"[^A-Z0-9]+", "-", stem.upper()).strip("-")
    if not base_slug:
        return "DOC-SGC"
    if len(base_slug) <= 36:
        return base_slug
    suf_hash = hashlib.sha1(stem.strip().lower().encode("utf-8")).hexdigest()[:6].upper()
    prefijo = base_slug[:30].rstrip("-")
    return f"{prefijo}-{suf_hash}"


def inferir_metadatos_documento(
    nombre_archivo: str,
    ruta_relativa: str = "",
    mapa_inventarios: Optional[Dict[str, Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Infiere `codigo_doc`, `revision`, `revision_num`, `tipo_doc` y banderas multi-norma
    (`aplica_api`, `aplica_iso`, `aplica_asme`) combinando nombre de archivo, carpeta e Inventarios Excel.
    """
    nombre = os.path.basename(nombre_archivo or "").strip()
    stem = os.path.splitext(nombre)[0].strip()
    ruta_up = (ruta_relativa or "").upper()
    nom_up = stem.upper()

    # 1. Extraer código canónico estricto (sin tragar prosa ni colisionar normas largas)
    stem_para_codigo = re.sub(r"_+", " ", stem).strip()
    m_sgc = _PATRON_CODIGO_SGC_ESTRICTO.match(stem_para_codigo)
    if m_sgc:
        codigo_doc = re.sub(r"[\s_]+", "-", m_sgc.group(1).upper()).strip("-")
    else:
        codigo_doc = _generar_codigo_sin_colision(stem)

    m_rev = _PATRON_REV_CUALQUIERA.search(stem)
    revision_num: Optional[int] = int(m_rev.group(1)) if m_rev else None
    revision_str = f"Ver {revision_num:02d}" if revision_num is not None else ""

    # 2. Clasificar tipo documental
    partes_ruta = [p.upper() for p in Path(ruta_up).parts] if ruta_up else []
    if "WPS" in partes_ruta or re.match(r"^(?:WPS|PQR)\b", nom_up):
        tipo_doc = "wps"
    elif "DPS" in partes_ruta or re.match(r"^(?:DPS|DP[\s\-_]|DESCRIPCI[OÓ]N[\s\-_]+DE[\s\-_]+PUESTO)", nom_up):
        tipo_doc = "dps"
    elif "FORMATOS" in partes_ruta or re.match(r"^P[A-Z]{2}-\d+-\d+$", codigo_doc):
        tipo_doc = "formato"
    elif re.match(r"^MSC[\s\-_]*(?:AC|ASME)\b", nom_up):
        tipo_doc = "manual_calidad"
    elif "FLUJO DE PROCESOS" in ruta_up or re.match(r"^FP[\s\-_]*(?:AC|CO|IN|OP|RH)\b", nom_up):
        tipo_doc = "flujo"
    elif "SOPORTE NORMATIVO" in ruta_up or re.match(r"^(?:ISO[\s\-_]*(?:14001|45001|50001)|SNT[\s\-_]*(?:TC|CP))\b", nom_up):
        tipo_doc = "soporte_normativo"
    elif re.match(r"^(?:ASME\s+B|ASME\s+BPVC|API\s+|ISO[\s\-_]*9001|\d{4}\s*NBIC|NBIC|AWS\s+D)", nom_up):
        tipo_doc = "norma"
    else:
        tipo_doc = "procedimiento"

    # 3. Resolver banderas multi-norma (priorizando Inventarios Maestros Excel)
    inv_entry = (mapa_inventarios or {}).get(codigo_doc)
    if inv_entry:
        aplica_api = bool(inv_entry["aplica_api"])
        aplica_iso = bool(inv_entry["aplica_iso"])
        aplica_asme = bool(inv_entry["aplica_asme"])
        titulo = inv_entry.get("titulo") or stem
        if inv_entry.get("clasificacion") == "MANUAL" and tipo_doc == "procedimiento":
            tipo_doc = "manual_calidad"
        elif inv_entry.get("clasificacion") == "FORMATO":
            tipo_doc = "formato"
    else:
        titulo = stem
        if tipo_doc == "wps" or "ASME" in ruta_up or re.match(r"^(?:PQC|MSC[\s\-_]*ASME|ASME|\d{4}\s*NBIC|NBIC|ATS|AWS)\b", nom_up):
            aplica_api, aplica_iso, aplica_asme = False, False, True
        elif tipo_doc == "dps":
            aplica_api, aplica_iso, aplica_asme = True, True, True
        else:
            aplica_api, aplica_iso, aplica_asme = True, True, False

    sistema_principal = "ASME" if (aplica_asme and not aplica_api) else "API"

    return {
        "codigo_doc": codigo_doc,
        "nombre_archivo": nombre,
        "titulo": titulo,
        "tipo_doc": tipo_doc,
        "revision": revision_str,
        "revision_num": revision_num,
        "aplica_api": aplica_api,
        "aplica_iso": aplica_iso,
        "aplica_asme": aplica_asme,
        "sistema_principal": sistema_principal,
        "en_inventario_excel": inv_entry is not None,
        "revision_excel": inv_entry.get("revision_excel", "") if inv_entry else "",
        "revision_num_excel": inv_entry.get("revision_num_excel") if inv_entry else None,
    }


# =============================================================================
# 3. EXTRACTOR HÍBRIDO (TEXTO NATIVO + OCR GEMINI SOLO PARA IMÁGENES)
# =============================================================================
def limpiar_texto_documento(texto: str) -> str:
    if not texto:
        return ""
    limpio = texto
    for pat in PATRONES_MEMBRETES_PDF:
        limpio = pat.sub("\n", limpio)
    return re.sub(r"\n{3,}", "\n\n", limpio).strip()


def inspeccionar_legibilidad_archivo(nombre_archivo: str, contenido_bytes: bytes) -> Dict[str, Any]:
    """
    Evalúa en <1s si el archivo cargado tiene texto extraíble nativo o si es un PDF
    escaneado (imagen) que requiere OCR inteligente con IA.
    """
    if not contenido_bytes:
        raise ValueError("El archivo cargado está vacío (0 bytes).")
    ext = os.path.splitext(nombre_archivo or "")[1].lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(contenido_bytes))
        total_pags = len(reader.pages)
        chars_totales = 0
        pags_vacias = 0
        for pg in reader.pages:
            txt = (pg.extract_text() or "").strip()
            chars_totales += len(txt)
            if len(txt) < 20:
                pags_vacias += 1
        requiere_ocr = total_pags > 0 and chars_totales < UMBRAL_CHARS_PDF_NATIVO
        return {
            "extension": ext,
            "paginas": total_pags,
            "caracteres_nativos": chars_totales,
            "paginas_sin_texto": pags_vacias,
            "requiere_ocr": requiere_ocr,
        }
    if ext == ".docx":
        from docx import Document as DocxDoc

        doc = DocxDoc(io.BytesIO(contenido_bytes))
        chars = sum(len(p.text.strip()) for p in doc.paragraphs)
        return {
            "extension": ext,
            "paginas": 1,
            "caracteres_nativos": chars,
            "paginas_sin_texto": 0,
            "requiere_ocr": False,
        }
    if ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(contenido_bytes), read_only=True, data_only=True)
        try:
            hojas = len(wb.sheetnames)
        finally:
            wb.close()
        return {
            "extension": ext,
            "paginas": hojas,
            "caracteres_nativos": hojas * 100,
            "paginas_sin_texto": 0,
            "requiere_ocr": False,
        }
    raise ValueError(f"Extensión no soportada para indexación SGC: '{ext}'. Usa .pdf, .docx o .xlsx.")


def _extraer_texto_pdf_con_ocr_gemini(
    contenido_bytes: bytes,
    nombre_archivo: str,
    modelo_ocr: str = "gemini-3.5-flash-lite",
) -> List[Tuple[int, str]]:
    """
    Invoca Google Gemini multimodal SOLO para PDFs escaneados como imagen (0 texto nativo).
    Devuelve una lista de tuplas `(num_pagina, texto_limpio)`.
    """
    client = crear_cliente_genai()
    prompt_ocr = (
        f"Transcribe fielmente todo el contenido técnico y normativo del documento SGC escaneado '{nombre_archivo}'. "
        "Conserva encabezados, cláusulas, tolerancias, valores numéricos, tablas en formato Markdown y textos "
        "tanto en inglés como en español. Omite firmas ilegibles y separa cada página con la marca exacta "
        "'=== PAGINA N ===' (donde N es el número de página empezando en 1). No inventes ni resumas contenido."
    )
    part_pdf = types.Part.from_bytes(data=contenido_bytes, mime_type="application/pdf")
    resp = generar_contenido_resiliente(
        client=client,
        model=modelo_ocr,
        contents=[part_pdf, prompt_ocr],
        config=types.GenerateContentConfig(temperature=0.0),
    )
    texto_ocr = (getattr(resp, "text", None) or "").strip()
    if not texto_ocr:
        return []

    bloques = re.split(r"===\s*P[AÁ]GINA\s+(\d+)\s*===", texto_ocr, flags=re.IGNORECASE)
    paginas: List[Tuple[int, str]] = []
    if len(bloques) >= 3:
        for i in range(1, len(bloques), 2):
            num_p = int(bloques[i])
            cuerpo = limpiar_texto_documento(bloques[i + 1] if i + 1 < len(bloques) else "")
            if cuerpo:
                paginas.append((num_p, cuerpo))
    else:
        cuerpo = limpiar_texto_documento(texto_ocr)
        if cuerpo:
            paginas.append((1, cuerpo))
    return paginas


def extraer_paginas_hibrido(
    nombre_archivo: str,
    contenido_bytes: bytes,
    usar_ocr_gemini: bool = True,
    modelo_ocr: str = "gemini-3.5-flash-lite",
) -> Tuple[List[Tuple[int, str]], str]:
    """
    Extrae `(num_pagina, texto)` de `.pdf`, `.docx` o `.xlsx`.
    Retorna `(paginas, metodo_extraccion)`.
    """
    ext = os.path.splitext(nombre_archivo or "")[1].lower()
    if ext == ".pdf":
        reader = PdfReader(io.BytesIO(contenido_bytes))
        paginas_nativas: List[Tuple[int, str]] = []
        chars_total = 0
        for idx, pg in enumerate(reader.pages, start=1):
            txt = limpiar_texto_documento(pg.extract_text() or "")
            if txt:
                chars_total += len(txt)
                paginas_nativas.append((idx, txt))

        if chars_total >= UMBRAL_CHARS_PDF_NATIVO:
            return paginas_nativas, "texto_nativo"
        if usar_ocr_gemini:
            paginas_ocr = _extraer_texto_pdf_con_ocr_gemini(
                contenido_bytes=contenido_bytes,
                nombre_archivo=nombre_archivo,
                modelo_ocr=modelo_ocr,
            )
            return paginas_ocr, "ocr_gemini"
        return [], "pendiente_ocr"

    if ext == ".docx":
        from docx import Document as DocxDoc

        doc = DocxDoc(io.BytesIO(contenido_bytes))
        partes: List[str] = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
        for tbl in doc.tables:
            for row in tbl.rows:
                celdas = [c.text.strip().replace("\n", " ") for c in row.cells if c.text and c.text.strip()]
                if celdas:
                    partes.append(" | ".join(celdas))
        texto_full = limpiar_texto_documento("\n".join(partes))
        return ([(1, texto_full)] if texto_full else []), "docx"

    if ext == ".xlsx":
        wb = openpyxl.load_workbook(io.BytesIO(contenido_bytes), read_only=True, data_only=True)
        paginas_xl: List[Tuple[int, str]] = []
        try:
            for idx_h, nombre_hoja in enumerate(wb.sheetnames, start=1):
                ws = wb[nombre_hoja]
                lineas_h = [f"Hoja: {nombre_hoja}"]
                for row in ws.iter_rows(values_only=True):
                    vals = [str(c).strip() for c in row if c is not None and str(c).strip()]
                    if vals:
                        lineas_h.append(" | ".join(vals))
                if len(lineas_h) > 1:
                    paginas_xl.append((idx_h, "\n".join(lineas_h)))
        finally:
            wb.close()
        return paginas_xl, "xlsx"

    raise ValueError(f"Extensión no soportada: '{ext}'")


def construir_fragmentos_deduplicados(
    paginas: List[Tuple[int, str]],
    metadata_base: Dict[str, Any],
    chunk_size: int = CHUNK_SIZE_SGC,
    chunk_overlap: int = CHUNK_OVERLAP_SGC,
) -> List[Document]:
    """
    Fragmenta las páginas y deduplica textos idénticos dentro del mismo documento
    (previniendo contaminaciones masivas como el caso histórico PQC-01 de 1,161 copias).
    """
    separador = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", ". ", " ", ""],
    )
    vistos: set = set()
    docs: List[Document] = []
    for num_pag, texto in paginas:
        for trozo in separador.split_text(texto):
            trozo_limpio = trozo.strip()
            if len(trozo_limpio) < 25:
                continue
            firma = hashlib.sha1(trozo_limpio.encode("utf-8")).hexdigest()
            if firma in vistos:
                continue
            vistos.add(firma)
            meta = dict(metadata_base)
            meta["pagina"] = int(num_pag)
            docs.append(Document(page_content=trozo_limpio, metadata=meta))
    return docs


# =============================================================================
# 4. PRE-ANÁLISIS Y PUBLICACIÓN ANTI-VERSIONES ANTIGUAS (TRANSACCIONAL Y SEGURA)
# =============================================================================
def analizar_carga_propuesta(
    nombre_archivo: str,
    contenido_bytes: bytes,
    ruta_repo: str = RUTA_REPO_MAESTRO,
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
) -> Dict[str, Any]:
    """
    Analiza un archivo antes de modificar la base de datos:
    detecta código, revisión, tipo, sistemas aplicables, si es imagen escaneada (OCR),
    y qué versiones previas del mismo `codigo_doc` serán jubiladas automáticamente.
    """
    inicializar_bd_maestra(ruta_bd)
    mapa_inv = cargar_mapa_inventarios_excel(ruta_repo)
    meta = inferir_metadatos_documento(nombre_archivo, mapa_inventarios=mapa_inv)
    legibilidad = inspeccionar_legibilidad_archivo(nombre_archivo, contenido_bytes)
    sha256_nuevo = calcular_sha256_bytes(contenido_bytes)

    with _conectar_bd_maestra(ruta_bd) as conn:
        filas = conn.execute(
            """
            SELECT codigo_doc, nombre_archivo, revision, revision_num, num_fragmentos, hash_sha256
            FROM documentos_maestros
            WHERE codigo_doc = ? AND vigencia = 'vigente'
            ORDER BY revision_num DESC, id DESC
            """,
            (meta["codigo_doc"],),
        ).fetchall()
        previos = [dict(f) for f in filas]

    alerta_downgrade = any(
        meta["revision_num"] is not None
        and prev.get("revision_num") is not None
        and meta["revision_num"] < int(prev["revision_num"])
        for prev in previos
    )
    es_identico = any(prev.get("hash_sha256") == sha256_nuevo for prev in previos if prev.get("hash_sha256"))

    return {
        "meta": meta,
        "legibilidad": legibilidad,
        "sha256": sha256_nuevo,
        "versiones_previas_vigentes": previos,
        "es_actualizacion": len(previos) > 0,
        "es_identico_al_vigente": es_identico,
        "alerta_downgrade": alerta_downgrade,
    }


def _resolver_carpeta_destino(tipo_doc: str, sistema_principal: str, ruta_repo: str) -> str:
    if tipo_doc == "procedimiento":
        clave = f"procedimiento_{sistema_principal}"
    elif tipo_doc == "norma":
        clave = f"norma_{sistema_principal}"
    else:
        clave = tipo_doc
    rel = CARPETA_DESTINO_POR_TIPO.get(clave, os.path.join("procedimientos", "SISTEMA API"))
    destino = os.path.join(ruta_repo, rel)
    os.makedirs(destino, exist_ok=True)
    return destino


def _obtener_ids_chroma_a_eliminar(
    vs: Any,
    directorio_chroma: str,
    codigo_norm: str,
    fuentes: List[str],
) -> List[str]:
    """
    Localiza los `embedding_id` previos en ChromaDB usando consulta SQLite parametrizada
    (evita el bug nativo en `chromadb.api.rust._get(include=[])` en Windows)
    y cae al API de colección solo para vectorstores mock en pruebas.
    """
    ruta_sqlite = os.path.join(directorio_chroma, "chroma.sqlite3") if directorio_chroma else ""
    fuentes_limpias = [s for s in dict.fromkeys(fuentes) if s]

    if ruta_sqlite and os.path.isfile(ruta_sqlite):
        ids_set: set = set()
        try:
            with sqlite3.connect(ruta_sqlite, timeout=30.0) as conn:
                cur = conn.cursor()
                if codigo_norm:
                    cur.execute(
                        "SELECT DISTINCT e.embedding_id "
                        "FROM embeddings e JOIN embedding_metadata m ON e.id = m.id "
                        "WHERE m.key = 'codigo_doc' AND m.string_value = ?",
                        (codigo_norm,),
                    )
                    ids_set.update(r[0] for r in cur.fetchall() if r[0])
                for src in fuentes_limpias:
                    cur.execute(
                        "SELECT DISTINCT e.embedding_id "
                        "FROM embeddings e JOIN embedding_metadata m ON e.id = m.id "
                        "WHERE m.key = 'source' AND m.string_value = ?",
                        (src,),
                    )
                    ids_set.update(r[0] for r in cur.fetchall() if r[0])
            return list(ids_set)
        except Exception:
            pass

    ids_mock: set = set()
    try:
        if codigo_norm:
            prev_cod = vs._collection.get(where={"codigo_doc": codigo_norm}, include=["metadatas"])
            ids_mock.update(prev_cod.get("ids") or [])
    except Exception:
        pass
    for src in fuentes_limpias:
        try:
            prev_src = vs._collection.get(where={"source": src}, include=["metadatas"])
            ids_mock.update(prev_src.get("ids") or [])
        except Exception:
            pass
    return list(ids_mock)


def _archivar_archivo_obsoleto(ruta_antigua: str, carpeta_obsoletos: str) -> str:
    """Mueve el archivo obsoleto a `historico_obsoletos/` preservando trazabilidad sin borrarlo."""
    if not ruta_antigua or not os.path.isfile(ruta_antigua):
        return ""
    os.makedirs(carpeta_obsoletos, exist_ok=True)
    nombre = os.path.basename(ruta_antigua)
    destino = os.path.join(carpeta_obsoletos, nombre)
    if os.path.exists(destino):
        stem, ext = os.path.splitext(nombre)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        destino = os.path.join(carpeta_obsoletos, f"{stem}_obsoleto_{ts}{ext}")
    try:
        shutil.move(ruta_antigua, destino)
        return destino
    except OSError:
        return ""


def _reemplazar_vectores_chroma_seguro(
    vs: Any,
    directorio_chroma: str,
    codigo_norm: str,
    fuentes_previas: List[str],
    fragmentos_nuevos: List[Document],
) -> int:
    """
    Reemplaza vectores en orden NO DESTRUCTIVO:
      1. Captura los `ids_previos` existentes antes de insertar.
      2. Inserta los nuevos fragmentos en lotes (si falla aquí, la versión anterior sigue intacta).
      3. Solo tras confirmar inserción exitosa, elimina los `ids_previos`.
    """
    es_chroma_real = hasattr(vs, "_client")
    dir_chroma_efectivo = directorio_chroma if es_chroma_real else ""
    ids_previos = _obtener_ids_chroma_a_eliminar(
        vs=vs,
        directorio_chroma=dir_chroma_efectivo,
        codigo_norm=codigo_norm,
        fuentes=fuentes_previas,
    )

    for i in range(0, len(fragmentos_nuevos), 500):
        vs.add_documents(fragmentos_nuevos[i : i + 500])

    eliminados = 0
    for i_del in range(0, len(ids_previos), 500):
        lote_ids = ids_previos[i_del : i_del + 500]
        vs._collection.delete(ids=lote_ids)
        eliminados += len(lote_ids)

    try:
        from datos.base_vectorial import limpiar_cache_fuentes

        limpiar_cache_fuentes()
    except Exception:
        pass
    return eliminados


def _persistir_documento_en_bd_maestra(
    ruta_bd: str,
    registro: Dict[str, Any],
    obsoletos_nombres: List[str],
) -> None:
    """Actualiza `documentos_maestros` marcando versiones previas como obsoletas."""
    ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    with _conectar_bd_maestra(ruta_bd) as conn:
        if obsoletos_nombres:
            conn.execute(
                """
                UPDATE documentos_maestros
                SET vigencia = 'obsoleto', num_fragmentos = 0
                WHERE codigo_doc = ? AND nombre_archivo != ? AND vigencia = 'vigente'
                """,
                (registro["codigo_doc"], registro["nombre_archivo"]),
            )
        conn.execute(
            """
            INSERT INTO documentos_maestros (
                codigo_doc, nombre_archivo, titulo, tipo_doc, revision, revision_num,
                vigencia, aplica_api, aplica_iso, aplica_asme, sistema_principal,
                ruta_relativa, hash_sha256, num_fragmentos, metodo_extraccion,
                fecha_indexacion, actualizado_por
            ) VALUES (?, ?, ?, ?, ?, ?, 'vigente', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(nombre_archivo) DO UPDATE SET
                codigo_doc=excluded.codigo_doc,
                titulo=excluded.titulo,
                tipo_doc=excluded.tipo_doc,
                revision=excluded.revision,
                revision_num=excluded.revision_num,
                vigencia='vigente',
                aplica_api=excluded.aplica_api,
                aplica_iso=excluded.aplica_iso,
                aplica_asme=excluded.aplica_asme,
                sistema_principal=excluded.sistema_principal,
                ruta_relativa=excluded.ruta_relativa,
                hash_sha256=excluded.hash_sha256,
                num_fragmentos=excluded.num_fragmentos,
                metodo_extraccion=excluded.metodo_extraccion,
                fecha_indexacion=excluded.fecha_indexacion,
                actualizado_por=excluded.actualizado_por
            """,
            (
                registro["codigo_doc"],
                registro["nombre_archivo"],
                registro["titulo"],
                registro["tipo_doc"],
                registro["revision"],
                registro["revision_num"],
                1 if registro["aplica_api"] else 0,
                1 if registro["aplica_iso"] else 0,
                1 if registro["aplica_asme"] else 0,
                registro["sistema_principal"],
                registro["ruta_relativa"],
                registro["hash_sha256"],
                registro["num_fragmentos"],
                registro["metodo_extraccion"],
                ahora,
                registro["usuario"],
            ),
        )


def publicar_documento_vigente(
    nombre_archivo: str,
    contenido_bytes: bytes,
    codigo_doc: str,
    tipo_doc: str,
    revision: str = "",
    revision_num: Optional[int] = None,
    aplica_api: bool = True,
    aplica_iso: bool = True,
    aplica_asme: bool = False,
    titulo: str = "",
    usar_ocr_gemini: bool = True,
    modelo_ocr: str = "gemini-3.5-flash-lite",
    usuario: str = "Ingeniero SGC",
    ruta_repo: str = RUTA_REPO_MAESTRO,
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
    directorio_chroma: str = RUTA_CHROMA_DEFAULT,
    vectorstore: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Publica e indexa la nueva versión vigente de un documento SGC de forma segura,
    thread-safe y no destructiva: extrae e inserta primero antes de retirar lo obsoleto.
    """
    nombre_seguro = _sanitizar_nombre_archivo(nombre_archivo)
    codigo_norm = re.sub(r"[\s_]+", "-", (codigo_doc or "").strip().upper()).strip("-")
    if not codigo_norm:
        raise ValueError("Debe especificarse un código documental válido (ej. PAC-12, DPS-AC-01).")
    if not contenido_bytes:
        raise ValueError("El contenido del archivo está vacío.")

    sistema_principal = "ASME" if (aplica_asme and not aplica_api) else "API"
    sha256_nuevo = calcular_sha256_bytes(contenido_bytes)

    paginas, metodo_extraccion = extraer_paginas_hibrido(
        nombre_archivo=nombre_seguro,
        contenido_bytes=contenido_bytes,
        usar_ocr_gemini=usar_ocr_gemini,
        modelo_ocr=modelo_ocr,
    )
    if not paginas:
        raise ValueError(
            f"No se pudo extraer texto de '{nombre_seguro}' (método: {metodo_extraccion}). "
            "Verifica que el archivo no esté dañado o habilita el OCR con IA para PDFs escaneados."
        )

    carpeta_dest = _resolver_carpeta_destino(tipo_doc, sistema_principal, ruta_repo)
    ruta_destino = os.path.join(carpeta_dest, nombre_seguro)
    ruta_rel = os.path.relpath(ruta_destino, ruta_repo)

    fragmentos = construir_fragmentos_deduplicados(
        paginas,
        {
            "source": nombre_seguro,
            "codigo_doc": codigo_norm,
            "revision": revision or "",
            "tipo": tipo_doc,
            "vigencia": "vigente",
            "sistema": sistema_principal,
            "aplica_api": bool(aplica_api),
            "aplica_iso": bool(aplica_iso),
            "aplica_asme": bool(aplica_asme),
            "hash_sha256": sha256_nuevo,
            "ruta_completa": ruta_destino,
        },
    )
    if not fragmentos:
        raise ValueError(f"El documento '{nombre_seguro}' no produjo fragmentos útiles tras limpieza.")

    with _LOCK_VIGENCIA:
        inicializar_bd_maestra(ruta_bd)
        with _conectar_bd_maestra(ruta_bd) as conn:
            filas_prev = conn.execute(
                "SELECT nombre_archivo, ruta_relativa FROM documentos_maestros "
                "WHERE (codigo_doc = ? OR nombre_archivo = ?) AND vigencia = 'vigente'",
                (codigo_norm, nombre_seguro),
            ).fetchall()
            fuentes_a_jubilar = [(f["nombre_archivo"], f["ruta_relativa"]) for f in filas_prev]

        vs = vectorstore if vectorstore is not None else motor_rag.obtener_vectorstore(directorio_chroma)
        eliminados_total = _reemplazar_vectores_chroma_seguro(
            vs=vs,
            directorio_chroma=directorio_chroma,
            codigo_norm=codigo_norm,
            fuentes_previas=[s for s, _ in fuentes_a_jubilar] + [nombre_seguro],
            fragmentos_nuevos=fragmentos,
        )

        # Escritura atómica del archivo nuevo y archivado físico de obsoletos solo tras éxito en ChromaDB
        _escribir_archivo_atomico(ruta_destino, contenido_bytes)
        for src_prev, rel_prev in fuentes_a_jubilar:
            if src_prev and src_prev != nombre_seguro and rel_prev:
                ruta_ant = os.path.join(ruta_repo, rel_prev)
                if os.path.abspath(ruta_ant) != os.path.abspath(ruta_destino):
                    _archivar_archivo_obsoleto(ruta_ant, os.path.join(ruta_repo, "historico_obsoletos"))

        obsoletos_nombres = [s for s, _ in fuentes_a_jubilar if s != nombre_seguro]
        _persistir_documento_en_bd_maestra(
            ruta_bd=ruta_bd,
            registro={
                "codigo_doc": codigo_norm,
                "nombre_archivo": nombre_seguro,
                "titulo": titulo or os.path.splitext(nombre_seguro)[0],
                "tipo_doc": tipo_doc,
                "revision": revision or "",
                "revision_num": revision_num,
                "aplica_api": aplica_api,
                "aplica_iso": aplica_iso,
                "aplica_asme": aplica_asme,
                "sistema_principal": sistema_principal,
                "ruta_relativa": ruta_rel,
                "hash_sha256": sha256_nuevo,
                "num_fragmentos": len(fragmentos),
                "metodo_extraccion": metodo_extraccion,
                "usuario": usuario,
            },
            obsoletos_nombres=obsoletos_nombres,
        )

    accion_ev = "ACTUALIZACION" if obsoletos_nombres else "ALTA"
    registrar_evento_vigencia(
        accion=accion_ev,
        codigo_doc=codigo_norm,
        archivo_nuevo=nombre_seguro,
        archivo_obsoleto=", ".join(obsoletos_nombres),
        fragmentos_eliminados=eliminados_total,
        fragmentos_insertados=len(fragmentos),
        detalle=f"Tipo={tipo_doc} | Extracción={metodo_extraccion} | API={aplica_api}, ISO={aplica_iso}, ASME={aplica_asme}",
        usuario=usuario,
        ruta_bd=ruta_bd,
    )
    return {
        "accion": accion_ev,
        "codigo_doc": codigo_norm,
        "nombre_archivo": nombre_seguro,
        "ruta_guardada": ruta_destino,
        "sha256": sha256_nuevo,
        "metodo_extraccion": metodo_extraccion,
        "versiones_jubiladas": obsoletos_nombres,
        "fragmentos_eliminados": eliminados_total,
        "fragmentos_insertados": len(fragmentos),
    }


# =============================================================================
# 5. SINCRONIZACIÓN BIDIRECCIONAL, LOTE Y DIAGNÓSTICO DE SALUD DE LA BD
# =============================================================================
def indexar_archivos_pendientes_en_lote(
    archivos_pendientes: List[Path],
    ruta_repo: str = RUTA_REPO_MAESTRO,
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
    directorio_chroma: str = RUTA_CHROMA_DEFAULT,
    usar_ocr_gemini: bool = True,
    modelo_ocr: str = "gemini-3.5-flash-lite",
    on_progress: Optional[Callable[[int, int, str], None]] = None,
) -> Dict[str, Any]:
    """Indexa en lote archivos en disco (ej. WPS o PDFs escaneados pendientes)."""
    mapa_inv = cargar_mapa_inventarios_excel(ruta_repo)
    vs = motor_rag.obtener_vectorstore(directorio_chroma)
    procesados = 0
    ocr_usados = 0
    errores: List[str] = []
    total = len(archivos_pendientes)

    for idx, ruta_p in enumerate(archivos_pendientes, start=1):
        rel = os.path.relpath(str(ruta_p), ruta_repo)
        if on_progress:
            on_progress(idx, total, f"Indexando {ruta_p.name}...")
        try:
            datos_bytes = ruta_p.read_bytes()
            meta = inferir_metadatos_documento(ruta_p.name, ruta_relativa=rel, mapa_inventarios=mapa_inv)
            res = publicar_documento_vigente(
                nombre_archivo=ruta_p.name,
                contenido_bytes=datos_bytes,
                codigo_doc=meta["codigo_doc"],
                tipo_doc=meta["tipo_doc"],
                revision=meta["revision"],
                revision_num=meta["revision_num"],
                aplica_api=meta["aplica_api"],
                aplica_iso=meta["aplica_iso"],
                aplica_asme=meta["aplica_asme"],
                titulo=meta["titulo"],
                usar_ocr_gemini=usar_ocr_gemini,
                modelo_ocr=modelo_ocr,
                usuario="Sincronización SGC",
                ruta_repo=ruta_repo,
                ruta_bd=ruta_bd,
                directorio_chroma=directorio_chroma,
                vectorstore=vs,
            )
            procesados += 1
            if res["metodo_extraccion"] == "ocr_gemini":
                ocr_usados += 1
        except Exception as err:
            errores.append(f"{ruta_p.name}: {err}")

    return {"procesados": procesados, "ocr_usados": ocr_usados, "errores": errores}


# Alias retrocompatible
_indexar_archivos_pendientes_en_lote = indexar_archivos_pendientes_en_lote


def _recolectar_metadatos_chroma(col: Any) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
    """Lee por lotes los metadatos actuales de ChromaDB agrupados por `source`."""
    total_embs = col.count()
    ids_por_source: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}
    for offset in range(0, total_embs, 2000):
        lote = col.get(limit=2000, offset=offset, include=["metadatas"])
        for emb_id, meta in zip(lote.get("ids") or [], lote.get("metadatas") or [], strict=False):
            m_dict = dict(meta or {})
            src = str(m_dict.get("source", ""))
            if src:
                ids_por_source.setdefault(src, []).append((str(emb_id), m_dict))
    return ids_por_source


def _mapear_archivos_en_disco(ruta_repo: str) -> Dict[str, Path]:
    archivos_disco: Dict[str, Path] = {}
    for sub in ("normas", "procedimientos"):
        base_s = Path(ruta_repo) / sub
        if base_s.exists():
            for p in base_s.rglob("*"):
                if p.is_file():
                    archivos_disco[p.name] = p
    return archivos_disco


def sincronizar_catalogo_y_metadatos_multinorma(
    ruta_repo: str = RUTA_REPO_MAESTRO,
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
    directorio_chroma: str = RUTA_CHROMA_DEFAULT,
) -> Dict[str, Any]:
    """
    Reconciliación bidireccional oficial entre `bd_vectorial` (vía `collection.update`) y `sgc_maestro.db`:
      1. Actualiza metadatos `codigo_doc`, `aplica_api`, `aplica_iso`, `aplica_asme` y `vigencia` en ChromaDB.
      2. Sincroniza `documentos_maestros` y elimina registros fantasma que ya no tienen vectores en ChromaDB.
    """
    with _LOCK_VIGENCIA:
        inicializar_bd_maestra(ruta_bd)
        mapa_inv = cargar_mapa_inventarios_excel(ruta_repo)
        archivos_disco = _mapear_archivos_en_disco(ruta_repo)
        ahora = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

        vs = motor_rag.obtener_vectorstore(directorio_chroma)
        col = vs._collection
        ids_por_source = _recolectar_metadatos_chroma(col)
        tiene_pce01_v13 = any("PCE-01 Ver 13" in s for s in ids_por_source)

        ids_a_actualizar: List[str] = []
        metas_a_actualizar: List[Dict[str, Any]] = []
        filas_maestro: List[Tuple[Any, ...]] = []
        docs_multinorma = 0

        for src, registros in ids_por_source.items():
            vig_actual = str(registros[0][1].get("vigencia", "vigente"))
            if tiene_pce01_v13 and "PCE-01 Ver 12" in src:
                vig_actual = "obsoleto"

            p_disco = archivos_disco.get(src)
            rel_path = os.path.relpath(str(p_disco), ruta_repo) if p_disco else ""
            info = inferir_metadatos_documento(src, ruta_relativa=rel_path, mapa_inventarios=mapa_inv)
            if vig_actual == "vigente" and info["aplica_api"] and info["aplica_asme"]:
                docs_multinorma += 1

            for emb_id, m_orig in registros:
                if (
                    m_orig.get("codigo_doc") != info["codigo_doc"]
                    or m_orig.get("vigencia") != vig_actual
                    or m_orig.get("aplica_api") is not bool(info["aplica_api"])
                    or m_orig.get("aplica_iso") is not bool(info["aplica_iso"])
                    or m_orig.get("aplica_asme") is not bool(info["aplica_asme"])
                ):
                    m_nuevo = dict(m_orig)
                    m_nuevo.update({
                        "codigo_doc": info["codigo_doc"],
                        "vigencia": vig_actual,
                        "aplica_api": bool(info["aplica_api"]),
                        "aplica_iso": bool(info["aplica_iso"]),
                        "aplica_asme": bool(info["aplica_asme"]),
                    })
                    ids_a_actualizar.append(emb_id)
                    metas_a_actualizar.append(m_nuevo)

            filas_maestro.append((
                info["codigo_doc"],
                src,
                info["titulo"],
                info["tipo_doc"],
                info["revision"],
                info["revision_num"],
                vig_actual,
                1 if info["aplica_api"] else 0,
                1 if info["aplica_iso"] else 0,
                1 if info["aplica_asme"] else 0,
                info["sistema_principal"],
                rel_path,
                calcular_sha256_ruta(str(p_disco)) if p_disco else "",
                len(registros),
                "texto_nativo",
                ahora,
                "Sincronización SGC",
            ))

        for i in range(0, len(ids_a_actualizar), 1000):
            col.update(ids=ids_a_actualizar[i : i + 1000], metadatas=metas_a_actualizar[i : i + 1000])

        fuentes_en_chroma = set(ids_por_source.keys())
        huerfanos_eliminados = 0
        with _conectar_bd_maestra(ruta_bd) as conn_m:
            conn_m.executemany(
                """
                INSERT INTO documentos_maestros (
                    codigo_doc, nombre_archivo, titulo, tipo_doc, revision, revision_num,
                    vigencia, aplica_api, aplica_iso, aplica_asme, sistema_principal,
                    ruta_relativa, hash_sha256, num_fragmentos, metodo_extraccion,
                    fecha_indexacion, actualizado_por
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(nombre_archivo) DO UPDATE SET
                    codigo_doc=excluded.codigo_doc,
                    titulo=excluded.titulo,
                    tipo_doc=excluded.tipo_doc,
                    revision=excluded.revision,
                    revision_num=excluded.revision_num,
                    vigencia=excluded.vigencia,
                    aplica_api=excluded.aplica_api,
                    aplica_iso=excluded.aplica_iso,
                    aplica_asme=excluded.aplica_asme,
                    sistema_principal=excluded.sistema_principal,
                    ruta_relativa=excluded.ruta_relativa,
                    hash_sha256=CASE WHEN excluded.hash_sha256 != '' THEN excluded.hash_sha256 ELSE documentos_maestros.hash_sha256 END,
                    num_fragmentos=excluded.num_fragmentos,
                    fecha_indexacion=excluded.fecha_indexacion
                """,
                filas_maestro,
            )
            # Reconciliación bidireccional: depurar registros marcados vigentes que ya no existen en ChromaDB
            vig_bd = [
                r["nombre_archivo"]
                for r in conn_m.execute("SELECT nombre_archivo FROM documentos_maestros WHERE vigencia = 'vigente'").fetchall()
            ]
            huerfanos = [n for n in vig_bd if n not in fuentes_en_chroma]
            if huerfanos:
                conn_m.executemany(
                    "DELETE FROM documentos_maestros WHERE nombre_archivo = ? AND vigencia = 'vigente'",
                    [(n,) for n in huerfanos],
                )
                huerfanos_eliminados = len(huerfanos)

    registrar_evento_vigencia(
        accion="SINCRONIZACION",
        codigo_doc="SGC-GLOBAL",
        detalle=(
            f"Sincronizados {len(filas_maestro)} docs ({docs_multinorma} multi-norma, "
            f"{len(ids_a_actualizar)} metadatos actualizados, {huerfanos_eliminados} huérfanos depurados)."
        ),
        ruta_bd=ruta_bd,
    )
    return {
        "documentos_sincronizados": len(filas_maestro),
        "documentos_multinorma": docs_multinorma,
        "embeddings_actualizados": len(ids_a_actualizar),
        "huerfanos_depurados": huerfanos_eliminados,
    }


def diagnosticar_salud_bd(
    ruta_repo: str = RUTA_REPO_MAESTRO,
    ruta_bd: str = RUTA_BD_MAESTRA_DEFAULT,
    directorio_chroma: str = RUTA_CHROMA_DEFAULT,
) -> Dict[str, Any]:
    """Genera el reporte de salud en tiempo real para el tablero visual de Vigencia Documental."""
    inicializar_bd_maestra(ruta_bd)
    mapa_inv = cargar_mapa_inventarios_excel(ruta_repo)

    with _conectar_bd_maestra(ruta_bd) as conn:
        docs_rows = [dict(r) for r in conn.execute("SELECT * FROM documentos_maestros ORDER BY codigo_doc, revision_num DESC").fetchall()]
        hist_rows = [dict(r) for r in conn.execute("SELECT * FROM historial_vigencia ORDER BY id DESC LIMIT 20").fetchall()]

    vigentes = [d for d in docs_rows if d["vigencia"] == "vigente"]
    obsoletos = [d for d in docs_rows if d["vigencia"] != "vigente"]
    total_chunks = sum(int(d.get("num_fragmentos", 0)) for d in vigentes)
    multinorma = sum(1 for d in vigentes if d.get("aplica_api") and d.get("aplica_asme"))

    por_tipo: Dict[str, int] = {}
    vigentes_por_codigo: Dict[str, List[Dict[str, Any]]] = {}
    nombres_vigentes_bd = {d["nombre_archivo"] for d in vigentes}
    nombres_obsoletos_bd = {d["nombre_archivo"] for d in obsoletos}

    for d in vigentes:
        t = d.get("tipo_doc", "procedimiento")
        por_tipo[t] = por_tipo.get(t, 0) + 1
        vigentes_por_codigo.setdefault(d["codigo_doc"], []).append(d)

    desfases: List[Dict[str, Any]] = []
    for cod, inv in mapa_inv.items():
        rev_xl = inv.get("revision_num_excel")
        if inv.get("origen_inventario") != "procedimiento" or rev_xl is None:
            continue
        hits = vigentes_por_codigo.get(cod, [])
        if not hits:
            continue
        max_bd = max((h["revision_num"] for h in hits if h.get("revision_num") is not None), default=None)
        if max_bd is not None and max_bd != rev_xl:
            desfases.append({
                "codigo_doc": cod,
                "titulo": inv.get("titulo", ""),
                "rev_excel": rev_xl,
                "rev_bd": max_bd,
                "archivo_bd": hits[0]["nombre_archivo"],
            })

    pendientes_disco: List[Dict[str, Any]] = []
    for nombre_f, p in sorted(_mapear_archivos_en_disco(ruta_repo).items()):
        if p.suffix.lower() not in (".pdf", ".docx", ".xlsx"):
            continue
        if nombre_f in nombres_vigentes_bd or nombre_f in nombres_obsoletos_bd:
            continue
        rel = os.path.relpath(str(p), ruta_repo)
        info = inferir_metadatos_documento(nombre_f, ruta_relativa=rel, mapa_inventarios=mapa_inv)
        pendientes_disco.append({
            "nombre_archivo": nombre_f,
            "ruta_completa": str(p),
            "ruta_relativa": rel,
            "codigo_doc": info["codigo_doc"],
            "tipo_doc": info["tipo_doc"],
            "kb": round(p.stat().st_size / 1024.0, 1),
        })

    ruta_sqlite = os.path.join(directorio_chroma, "chroma.sqlite3")
    chroma_mb = round(os.path.getsize(ruta_sqlite) / (1024 * 1024), 1) if os.path.isfile(ruta_sqlite) else 0.0

    return {
        "total_vigentes": len(vigentes),
        "total_obsoletos": len(obsoletos),
        "total_chunks_vigentes": total_chunks,
        "total_multinorma": multinorma,
        "chroma_mb": chroma_mb,
        "por_tipo": por_tipo,
        "desfases_revision": desfases,
        "pendientes_disco": pendientes_disco,
        "documentos_vigentes": vigentes,
        "historial_reciente": hist_rows,
    }
