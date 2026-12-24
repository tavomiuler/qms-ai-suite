# Archivo: orquestador_formatos.py
"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
FÁBRICA DE DOCUMENTOS AUTOMATIZADA: ORQUESTADOR PRINCIPAL DE FORMATOS
=============================================================================
Orquesta el pipeline completo de 6 etapas:
  1. Agente Coordinador Enrutador (Clasificación de formato y entidades)
  2. Motor RAG + Agente Investigador (Extracción rigurosa de evidencias)
  3. Agente Redactor Técnico (Generación de justificaciones con CoT)
  4. Agente Auditor Normativo (Evaluación estricta API Q1 / ISO 9001 / ASME)
  5. Agente Capturista (Serialización Pydantic a JSON para plantillas)
  6. Inyector de Documentos (openpyxl / docxtpl -> Excel / Word oficial)
=============================================================================
"""

import os
import sys
import json
import re
import time
import shutil
import hashlib
import tempfile
import threading
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Callable, List
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente, extraer_json_seguro
from config_sgc import (
    etiqueta_nivel_inteligencia,
    normalizar_entornos_normativos,
    sanitizar_valor_celda_excel,
    escribir_json_atomico,
)

# Asegurar carga de variables de entorno
from dotenv import load_dotenv
_RUTA_ENV_LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.isfile(_RUTA_ENV_LOCAL):
    load_dotenv(dotenv_path=_RUTA_ENV_LOCAL, override=True)
else:
    load_dotenv(override=True)

# Configurar rutas de búsqueda para módulos
DIRECTORIO_ACTUAL = os.path.dirname(os.path.abspath(__file__))

if DIRECTORIO_ACTUAL not in sys.path:
    sys.path.insert(0, DIRECTORIO_ACTUAL)

# Importar agentes oficiales y puente RAG (que resuelve RUTA_MIS_HERRAMIENTAS)
import motor_rag
RUTA_MIS_HERRAMIENTAS = motor_rag.RUTA_MIS_HERRAMIENTAS
from agente_coordinador import AgenteCoordinadorEnrutador
from agente_investigador import AgenteInvestigadorRAG
from agente_redactor import AgenteRedactorTecnico
from agente_auditor import AgenteAuditorNormativo
from agente_capturista import AgenteCapturistaFormateador
from consultor_inventarios import (
    cargar_catalogo_formatos,
    buscar_formato_en_catalogo,
    consultar_inventarios_maestros,
    cargar_playbook_reglas,
    resolver_archivo_reglas_subtipo,
    obtener_subtipos_operativos,
    mapear_red_documentos_afectados,
    extraer_codigos_mencionados,
)

_LOCK_ESCRITURA_DOC = threading.RLock()


def _encontrar_archivo_plantilla(nombre_requerido: str, carpeta_plantillas: str) -> str:
    """
    Localiza el archivo de plantilla tolerando variaciones de mayúsculas/minúsculas
    o nombres equivalentes del mismo formato, sin mezclar formatos distintos.
    """
    if not os.path.isdir(carpeta_plantillas):
        raise FileNotFoundError(f"Carpeta de plantillas no encontrada: {carpeta_plantillas}")

    archivos = [f for f in os.listdir(carpeta_plantillas) if not f.startswith("~$")]
    # Coincidencia exacta
    if nombre_requerido in archivos:
        return os.path.join(carpeta_plantillas, nombre_requerido)

    # Coincidencia sin distinguir mayúsculas
    nombre_req_lower = nombre_requerido.lower()
    for archivo in archivos:
        if archivo.lower() == nombre_req_lower:
            return os.path.join(carpeta_plantillas, archivo)

    # Coincidencia parcial por tipo de formato (ej. 'moc' o 'solicitud') con misma extensión
    ext = os.path.splitext(nombre_req_lower)[1]
    base_stem = (
        os.path.splitext(nombre_req_lower)[0]
        .replace("plantilla_", "")
        .replace("plantilla", "")
        .replace("lantilla_", "")
        .strip("_- ")
    )
    if base_stem:
        for archivo in archivos:
            if archivo.lower().endswith(ext) and base_stem in archivo.lower():
                return os.path.join(carpeta_plantillas, archivo)

    raise FileNotFoundError(
        f"No se encontró la plantilla '{nombre_requerido}' en {carpeta_plantillas}. "
        f"Asegúrate de colocar la plantilla correspondiente para este tipo de documento."
    )


def _encontrar_archivo_reglas(nombre_requerido: str, tipo_formato: str, carpeta_reglas: str) -> str:
    """
    Localiza el archivo JSON de reglas de llenado tolerando diferencias de mayúsculas.
    Si el formato es distinto de MOC y no existe su archivo de reglas, falla de forma explícita.
    """
    if not os.path.isdir(carpeta_reglas):
        raise FileNotFoundError(f"Carpeta de reglas no encontrada: {carpeta_reglas}")

    archivos = os.listdir(carpeta_reglas)
    if nombre_requerido in archivos:
        return os.path.join(carpeta_reglas, nombre_requerido)

    nombre_req_lower = nombre_requerido.lower()
    for archivo in archivos:
        if archivo.lower() == nombre_req_lower:
            return os.path.join(carpeta_reglas, archivo)

    if tipo_formato.upper() == "MOC":
        fallback_moc = os.path.join(carpeta_reglas, "reglas_MOC.json")
        if os.path.isfile(fallback_moc):
            return fallback_moc

    raise FileNotFoundError(
        f"No se encontró el archivo de reglas '{nombre_requerido}' para el formato '{tipo_formato}' "
        f"en {carpeta_reglas}. Crea el diccionario JSON de campos antes de generar este formato."
    )


def _sanitizar_valor_celda_excel(valor: Any) -> Any:
    """Alias retrocompatible hacia `config_sgc.sanitizar_valor_celda_excel`."""
    return sanitizar_valor_celda_excel(valor)


def _inyectar_datos_excel(ruta_plantilla: str, campos: Dict[str, Any], ruta_salida: str) -> str:
    """
    Inyecta los campos serializados en cualquier plantilla Excel del SGC.
    Mapea claves normalizadas y ajusta dinámicamente la altura de las filas modificadas.
    """
    wb = openpyxl.load_workbook(ruta_plantilla)
    try:
        hoja = wb["Hoja"] if "Hoja" in wb.sheetnames else wb.active

        # Mapeo normalizado (sin comillas, espacios ni guiones bajos)
        campos_normalizados = {
            re.sub(r'[\s"\'_]', '', k.lower()): v for k, v in (campos or {}).items()
        }

        reemplazos_realizados = 0
        filas_modificadas: Dict[int, int] = {}

        for r in range(1, hoja.max_row + 1):
            for c in range(1, hoja.max_column + 1):
                cell = hoja.cell(row=r, column=c)
                val = cell.value
                if isinstance(val, str):
                    clave_celda = re.sub(r'[\s"\'_]', '', val.lower())
                    if clave_celda in campos_normalizados:
                        valor_nuevo = _sanitizar_valor_celda_excel(campos_normalizados[clave_celda])
                        cell.value = valor_nuevo
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                        cell.font = Font(name="Arial Narrow", size=10)
                        reemplazos_realizados += 1
                        largo = len(str(valor_nuevo or ""))
                        filas_modificadas[r] = max(filas_modificadas.get(r, 0), largo)

        # Ajuste dinámico de altura en cada fila modificada (compatible con MOC y futuros formatos)
        for fila, max_chars in filas_modificadas.items():
            if max_chars > 120:
                hoja.row_dimensions[fila].height = min(180, max(110, int(max_chars * 0.42)))
            elif max_chars > 40:
                hoja.row_dimensions[fila].height = max(60, hoja.row_dimensions[fila].height or 60)

        dir_salida = os.path.dirname(os.path.abspath(ruta_salida))
        os.makedirs(dir_salida, exist_ok=True)
        wb.save(ruta_salida)
        print(f"-> Excel inyectado con éxito: {reemplazos_realizados} campos reemplazados en {ruta_salida}")
        return ruta_salida
    finally:
        wb.close()


def _agregar_hoja_anexo_impacto_excel(
    ruta_xlsx: str,
    codigo_origen: str,
    dictamen_impacto: list,
) -> None:
    """
    Agrega una segunda pestaña 'Anexo_Impacto_Cruzado' al libro Excel generado (sin modificar
    la hoja oficial PAC-30-01) con la matriz completa documento por documento para auditoría externa.
    """
    if not ruta_xlsx or not os.path.isfile(ruta_xlsx) or not ruta_xlsx.lower().endswith(".xlsx"):
        return
    if not dictamen_impacto:
        return

    wb = openpyxl.load_workbook(ruta_xlsx)
    try:
        nombre_hoja = "Anexo_Impacto_Cruzado"
        if nombre_hoja in wb.sheetnames:
            del wb[nombre_hoja]
        ws = wb.create_sheet(title=nombre_hoja)

        fill_hdr = PatternFill(start_color="001E40", end_color="001E40", fill_type="solid")
        font_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
        fill_si = PatternFill(start_color="FFDAD7", end_color="FFDAD7", fill_type="solid")
        font_si = Font(name="Calibri", size=10, bold=True, color="8B191D")
        fill_no = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
        font_no = Font(name="Calibri", size=10, bold=True, color="166534")
        font_body = Font(name="Calibri", size=10, color="001C37")

        ws.merge_cells("A1:G1")
        ws["A1"] = f"ANEXO DE AUDITORÍA — ANÁLISIS DE IMPACTO CRUZADO DESDE {codigo_origen} (APEX INDUSTRIAL MANUFACTURING)"
        ws["A1"].fill = fill_hdr
        ws["A1"].font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        ws["A1"].alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 24

        encabezados = [
            "Código",
            "Tipo / Clasificación",
            "Nombre Oficial del Documento",
            "Rev. Vigente",
            "Relación con Origen",
            "Dictamen de Impacto",
            "Justificación Técnica y Acción Requerida",
        ]
        ws.append(encabezados)
        for col_i in range(1, len(encabezados) + 1):
            cel = ws.cell(row=2, column=col_i)
            cel.fill = PatternFill(start_color="003366", end_color="003366", fill_type="solid")
            cel.font = font_hdr
            cel.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[2].height = 22

        for idx_r, item in enumerate(dictamen_impacto, start=3):
            req = bool(item.get("requiere_cambio"))
            veredicto = "SÍ REQUIERE CAMBIO" if req else "NO REQUIERE CAMBIO"
            justif = str(item.get("justificacion") or "").strip()
            acc = str(item.get("accion_sugerida") or "").strip()
            detalle = f"{justif} | Acción: {acc}" if (req and acc) else justif

            ws.append([
                _sanitizar_valor_celda_excel(item.get("codigo", "")),
                _sanitizar_valor_celda_excel(item.get("clasificacion", "")),
                _sanitizar_valor_celda_excel(item.get("nombre_oficial", "")),
                _sanitizar_valor_celda_excel(item.get("revision_vigente", "")),
                _sanitizar_valor_celda_excel(item.get("relacion", "")),
                veredicto,
                _sanitizar_valor_celda_excel(detalle),
            ])
            for col_i in range(1, 8):
                cel = ws.cell(row=idx_r, column=col_i)
                cel.font = font_body
                cel.alignment = Alignment(vertical="top", wrap_text=True)
            cel_v = ws.cell(row=idx_r, column=6)
            cel_v.fill = fill_si if req else fill_no
            cel_v.font = font_si if req else font_no
            cel_v.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.row_dimensions[idx_r].height = max(28, min(90, int(len(detalle) * 0.35) + 18))

        anchos = {"A": 15, "B": 18, "C": 36, "D": 12, "E": 26, "F": 22, "G": 56}
        for col_l, w in anchos.items():
            ws.column_dimensions[col_l].width = w

        wb.save(ruta_xlsx)
        print(f"-> Anexo_Impacto_Cruzado agregado con {len(dictamen_impacto)} documentos en {ruta_xlsx}")
    finally:
        wb.close()


def _evaluar_impacto_cruzado_documentos(
    codigo_origen: str,
    instruccion_cambio: str,
    documentos_relacionados: list,
    model: str = "gemini-3.5-flash-lite",
) -> list:
    """
    Evalúa de forma individual (1 por 1) cada documento de la red relacionada al
    documento origen usando evidencia de inventarios y fragmentos reales del RAG,
    dictaminando estrictamente SÍ REQUIERE CAMBIO vs NO REQUIERE CAMBIO.
    """
    if not documentos_relacionados:
        return []

    candidatos_lim = documentos_relacionados[:25]
    # Recuperar contexto RAG real para los procedimientos/manuales del alcance
    consultas_ctx = [f"{codigo_origen} {instruccion_cambio[:180]}"]
    codigos_procs = [
        d["codigo"] for d in candidatos_lim
        if "FORMATO" not in str(d.get("clasificacion", "")).upper()
    ][:4]
    if codigos_procs:
        consultas_ctx.append("Alcance y contenido de " + ", ".join(codigos_procs))
    rag_ctx = motor_rag.recuperar_chunks_reales_chroma(
        consultas_ctx,
        max_chunks=6,
        entornos=["API_ISO"],
    )
    extractos_rag = "\n".join(
        f"- [{c.get('documento')} p.{c.get('pagina')}]: {str(c.get('texto', ''))[:320]}"
        for c in rag_ctx.get("chunks", [])
    )

    lista_resumida = [
        {
            "codigo": d.get("codigo"),
            "clasificacion": d.get("clasificacion"),
            "nombre_oficial": d.get("nombre_oficial"),
            "descripcion": d.get("descripcion"),
            "revision_vigente": d.get("revision_vigente"),
            "responsable": d.get("responsable"),
            "relacion": d.get("relacion"),
        }
        for d in candidatos_lim
    ]

    prompt_sys = (
        "Eres un Auditor Líder del SGC de Apex Industrial Manufacturing (API Spec Q1 10ª Ed., ISO 9001:2015, ASME). "
        "Tu tarea es hacer un Análisis de Impacto Cruzado riguroso (MOC #2 de auditoría). "
        "Dado un cambio concreto en un documento origen y la lista exacta de documentos relacionados, "
        "debes evaluar CADA documento de la lista sin omitir ninguno y dictaminar si SÍ REQUIERE CAMBIO "
        "o NO REQUIERE CAMBIO.\n"
        "Criterios estrictos:\n"
        "- Marca `requiere_cambio: true` ÚNICAMENTE cuando el cambio en el documento origen obligue a agregar "
        "un campo/columna en un formato hijo, modificar una regla/criterio en otro procedimiento, o eliminar una "
        "contradicción directa.\n"
        "- Marca `requiere_cambio: false` cuando el documento relacionado conserva su alcance vigente sin contradicción "
        "con el cambio (explica brevemente por qué no requiere modificación).\n"
        "- Responde ÚNICAMENTE con un objeto JSON válido: {\"dictamen\": [{\"codigo\": \"...\", "
        "\"requiere_cambio\": true/false, \"justificacion\": \"...\", \"accion_sugerida\": \"...\"}]}."
    )

    prompt_usr = (
        f"DOCUMENTO ORIGEN MODIFICADO: {codigo_origen}\n"
        f"DESCRIPCIÓN DEL CAMBIO EN {codigo_origen}:\n{instruccion_cambio}\n\n"
        f"EVIDENCIA NORMATIVA Y DOCUMENTAL (RAG):\n{extractos_rag or 'Sin fragmentos adicionales.'}\n\n"
        f"LISTA OBLIGATORIA DE DOCUMENTOS RELACIONADOS A EVALUAR ({len(lista_resumida)}):\n"
        f"{json.dumps(lista_resumida, ensure_ascii=False, indent=2)}"
    )

    client = crear_cliente_genai()
    config = types.GenerateContentConfig(
        system_instruction=prompt_sys,
        temperature=0.1,
        response_mime_type="application/json",
    )
    resp = generar_contenido_resiliente(
        client=client,
        model=model,
        contents=prompt_usr,
        config=config,
    )
    lista_llm: list = []
    try:
        parsed = extraer_json_seguro(resp.text, esperar_objeto=True)
        if isinstance(parsed, dict) and isinstance(parsed.get("dictamen"), list):
            lista_llm = parsed["dictamen"]
    except Exception as err_json:
        print(f"[orquestador] Aviso al parsear JSON de impacto cruzado ({type(err_json).__name__}): {err_json}")

    def _norm_cod(c: Any) -> str:
        return re.sub(r"\s+", "", str(c or "").upper())

    mapa_llm = {
        _norm_cod(it.get("codigo")): it
        for it in lista_llm
        if isinstance(it, dict) and it.get("codigo")
    }

    dictamen_final = []
    for d in candidatos_lim:
        cod = _norm_cod(d.get("codigo"))
        ev = mapa_llm.get(cod, {})
        req = bool(ev.get("requiere_cambio", False))
        dictamen_final.append({
            "codigo": d.get("codigo", cod),
            "clasificacion": d.get("clasificacion", ""),
            "nombre_oficial": d.get("nombre_oficial", ""),
            "revision_vigente": d.get("revision_vigente", "N/D"),
            "responsable": d.get("responsable", "SGC"),
            "relacion": d.get("relacion", ""),
            "requiere_cambio": req,
            "veredicto": "SÍ REQUIERE CAMBIO" if req else "NO REQUIERE CAMBIO",
            "justificacion": str(
                ev.get("justificacion")
                or ("Requiere ajuste documental alineado al cambio origen." if req else "No se detecta afectación directa en su alcance vigente.")
            ).strip(),
            "accion_sugerida": str(ev.get("accion_sugerida") or ("Actualizar documento conforme a PAC-02" if req else "Ninguna")).strip(),
        })

    # Ordenar poniendo primero los que SÍ requieren cambio
    dictamen_final.sort(key=lambda x: (0 if x["requiere_cambio"] else 1, x["codigo"]))
    return dictamen_final


def _inyectar_datos_word_python_docx(ruta_plantilla: str, campos: Dict[str, Any], ruta_salida: str) -> str:
    """
    Respaldo determinista con `python-docx` cuando `docxtpl` no está disponible.
    Reemplaza únicamente marcadores explícitos (`{{ campo }}`, `[campo]`) o párrafos/celdas
    que coinciden íntegramente con el nombre del campo, preservando el formato de los
    párrafos intactos y recorriendo tablas anidadas, encabezados y pies de página.
    """
    try:
        from docx import Document
    except ImportError as exc:
        raise ImportError(
            "Para generar formatos Word (.docx) instala `docxtpl` o `python-docx`."
        ) from exc

    doc = Document(ruta_plantilla)
    reemplazos = 0
    pares_ordenados = sorted(
        [(str(k).strip(), "" if v is None else str(v)) for k, v in (campos or {}).items() if str(k).strip()],
        key=lambda kv: len(kv[0]),
        reverse=True,
    )
    patrones_campo = [
        (
            k,
            v,
            re.compile(rf"\{{\{{\s*{re.escape(k)}\s*\}}\}}|\[{re.escape(k)}\]", re.IGNORECASE),
        )
        for k, v in pares_ordenados
    ]
    mapa_exacto = {k.lower(): v for k, v in pares_ordenados}

    def _reemplazar_en_texto(texto: str) -> str:
        nonlocal reemplazos
        if not texto:
            return texto
        limpio_eq = texto.strip().strip('"\'').lower()
        if limpio_eq in mapa_exacto:
            reemplazos += 1
            return mapa_exacto[limpio_eq]

        nuevo = texto
        for _, val, pat in patrones_campo:
            def _sustituir_literal(_m: Any, _v: str = val) -> str:
                return _v
            nuevo_sub, n = pat.subn(_sustituir_literal, nuevo)
            if n > 0:
                nuevo = nuevo_sub
                reemplazos += n
        return nuevo

    def _procesar_parrafos(parrafos) -> None:
        for p in parrafos:
            if p.text:
                reemplazado = _reemplazar_en_texto(p.text)
                if reemplazado != p.text:
                    p.text = reemplazado

    def _procesar_tablas(tablas) -> None:
        for table in tablas:
            for row in table.rows:
                for cell in row.cells:
                    _procesar_parrafos(cell.paragraphs)
                    if cell.tables:
                        _procesar_tablas(cell.tables)

    _procesar_parrafos(doc.paragraphs)
    _procesar_tablas(doc.tables)
    for sec in doc.sections:
        for zona in (sec.header, sec.footer):
            _procesar_parrafos(zona.paragraphs)
            _procesar_tablas(zona.tables)

    doc.save(ruta_salida)
    print(f"-> Word inyectado con éxito (python-docx): {reemplazos} reemplazos en {ruta_salida}")
    return ruta_salida


def _inyectar_datos_word(ruta_plantilla: str, campos: Dict[str, Any], ruta_salida: str) -> str:
    """
    Inyecta los campos serializados en una plantilla Word (.docx) del SGC.
    Soporta plantillas Jinja2 con `docxtpl` ({{ campo }}) y respaldo seguro con `python-docx`.
    """
    os.makedirs(os.path.dirname(os.path.abspath(ruta_salida)), exist_ok=True)
    try:
        from docxtpl import DocxTemplate
        doc = DocxTemplate(ruta_plantilla)
        doc.render(campos)
        doc.save(ruta_salida)
        print(f"-> Word inyectado con éxito (docxtpl): {len(campos)} campos en {ruta_salida}")
        return ruta_salida
    except ImportError:
        return _inyectar_datos_word_python_docx(ruta_plantilla, campos, ruta_salida)


def _inyectar_documento(ruta_plantilla: str, campos: Dict[str, Any], ruta_salida: str) -> str:
    """
    Despacha la inyección según la extensión de la plantilla (.xlsx o .docx).
    """
    ext = os.path.splitext(ruta_plantilla)[1].lower()
    if ext == ".xlsx":
        return _inyectar_datos_excel(ruta_plantilla, campos, ruta_salida)
    if ext == ".docx":
        return _inyectar_datos_word(ruta_plantilla, campos, ruta_salida)
    raise ValueError(f"Extensión de plantilla no soportada: '{ext}' ({ruta_plantilla})")


def _extraer_codigo_afectado(instruccion_usuario: str, datos_coord: Dict[str, Any]) -> str:
    """
    Identifica el código del documento afectado (ej. PAC-31, PAC-12, MSC-...)
    evitando confundirlo con el código del propio registro/formato del catálogo (ej. PAC-30-01).
    """
    patron_codigo = re.compile(
        r'\b(P[A-Z]{2}-\d+(?:-\d+)?|MSC-[A-Z0-9-]+|MRH-\d+(?:-\d+)?|WPS-[A-Z0-9-]+|ASME-\d+-\d+|CA-[A-Z]{2}-\d+|PC-[A-Z]{2}-\d+|ATS-\d+|IT-[A-Z0-9-]+)\b',
        re.IGNORECASE,
    )
    codigos_formato_catalogo = {
        fmt.get("codigo_formato", "").strip().upper()
        for fmt in cargar_catalogo_formatos()
        if fmt.get("codigo_formato")
    }
    codigos_formato_catalogo.add("PAC-30-01")

    # 1. Priorizar lo que extrajo el Coordinador en parametros_proporcionados
    params = datos_coord.get("parametros_proporcionados", {}) or {}
    for clave in (
        "codigo_afectado",
        "documento_afectado",
        "procedimiento_afectado",
        "codigo_documento",
        "procedimiento",
        "documento",
    ):
        val = params.get(clave)
        if val:
            m = patron_codigo.search(str(val))
            if m:
                candidato = m.group(1).upper()
                if candidato not in codigos_formato_catalogo:
                    return candidato

    # 2. Buscar todos los códigos en la instrucción excluyendo códigos de formato/registro
    coincidencias = list(patron_codigo.finditer(instruccion_usuario))
    candidatos_validos = []
    for m in coincidencias:
        codigo = m.group(1).upper()
        if codigo in codigos_formato_catalogo:
            continue
        prefijo_izq = instruccion_usuario[max(0, m.start() - 20):m.start()].lower()
        es_registro_formato = bool(re.search(r'\b(registro|formato|plantilla)\s*$', prefijo_izq))
        if not es_registro_formato:
            candidatos_validos.append(codigo)

    if candidatos_validos:
        # Preferir códigos de procedimiento/manual (sin sufijo de registro -01) si existen
        sin_sufijo_registro = [c for c in candidatos_validos if not re.match(r'^P[A-Z]{2}-\d+-\d+$', c)]
        return sin_sufijo_registro[0] if sin_sufijo_registro else candidatos_validos[0]

    if coincidencias:
        return coincidencias[-1].group(1).upper()

    return "DOC"


def _extraer_revision(instruccion_usuario: str, datos_coord: Dict[str, Any]) -> str:
    """
    Extrae la revisión/versión destino del documento (ej. 'Ver 01', 'versión 6', 'Rev 04').
    Si se expresa una transición ('de versión 5 a versión 6'), toma la versión destino.
    """
    # 1. Transición explícita ("de la version 5 a la version 6", "de rev 03 a rev 04")
    m_trans = re.search(
        r'\ba\s+(?:la\s+)?(?:nueva\s+)?(?:versi[oó]n|ver\.?|revisi[oó]n|rev\.?)\s*0*(\d+)\b',
        instruccion_usuario,
        re.IGNORECASE,
    )
    if m_trans:
        return f"Rev{int(m_trans.group(1)):02d}"

    # 2. Mención directa ("Ver 01", "Rev 04", "Versión 2")
    m_rev = re.search(
        r'\b(?:nueva\s+versi[oó]n|versi[oó]n|ver\.?|revisi[oó]n|rev\.?)\s*0*(\d+)\b',
        instruccion_usuario,
        re.IGNORECASE,
    )
    if m_rev:
        return f"Rev{int(m_rev.group(1)):02d}"

    # 3. Revisar parametros_proporcionados del Coordinador
    params = datos_coord.get("parametros_proporcionados", {}) or {}
    for clave in ("version_nueva", "nueva_version", "revision_nueva", "version", "revision"):
        val = params.get(clave)
        if val is not None:
            nums = re.findall(r'(\d+)', str(val))
            if nums:
                return f"Rev{int(nums[-1]):02d}"

    return "Rev01"


def _limpiar_campos_manuales(
    campos: Dict[str, Any],
    reglas_dict: Dict[str, Any],
    entrada_catalogo: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Garantiza por código que los campos reservados para firma manual o cierre posterior
    queden estrictamente vacíos (''), sin depender de si el LLM obedeció la instrucción.
    """
    campos_vacios = set()
    if entrada_catalogo:
        for c in entrada_catalogo.get("campos_manuales_vacios", []):
            campos_vacios.add(c.strip().lower())

    # Detección automática en cualquier reglas_*.json futuro (evitando falsos positivos como "no escribas nada más")
    for clave, desc in (reglas_dict or {}).items():
        desc_lower = str(desc or "").lower()
        if any(
            frase in desc_lower
            for frase in ("dejar vacío", "dejar vacio", "cadena vacía", "cadena vacia", "espacio reservado exclusivamente")
        ):
            campos_vacios.add(clave.strip().lower())

    for k in list(campos.keys()):
        if k.strip().lower() in campos_vacios:
            if campos[k] != "":
                print(f" -> Campo manual '{k}' forzado a vacío ('') para llenado/firma posterior.")
            campos[k] = ""

    # Asegurar que existan en el diccionario para borrar los placeholders de la plantilla
    for k_regla in (reglas_dict or {}).keys():
        if k_regla.strip().lower() in campos_vacios and k_regla not in campos:
            campos[k_regla] = ""

    return campos


_PATRON_FECHA_EXPLICITA = re.compile(
    r"\b(?:"
    r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"
    r"|20\d{2}[/-]\d{1,2}[/-]\d{1,2}"
    r"|\d{1,2}\s+de\s+(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|octubre|noviembre|diciembre)(?:\s+de\s+20\d{2})?"
    r")\b",
    re.IGNORECASE,
)


def _asegurar_fecha_oficial(
    campos: Dict[str, Any],
    instruccion_usuario: str,
    fecha_hoy: str,
    reglas_dict: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Si el usuario no especificó una fecha real explícita en su instrucción (ignorando
    años de normas como 'ISO 9001:2015') y el LLM generó una fecha de otro año o vacía
    en campos de fecha de solicitud/cambio, normaliza al valor oficial de hoy (DD/MM/AAAA).
    """
    usuario_indico_fecha = bool(_PATRON_FECHA_EXPLICITA.search(instruccion_usuario or ""))
    claves_fecha_actual = {"fecha_cambio", "fecha_solicitud", "fecha_emision", "fecha"}

    # Garantizar existencia de clave de fecha definida en reglas si el Capturista la omitió
    for k_regla in (reglas_dict or {}).keys():
        if k_regla.lower() in claves_fecha_actual and k_regla not in campos:
            campos[k_regla] = fecha_hoy

    if usuario_indico_fecha:
        return campos

    for k, v in list(campos.items()):
        if k.lower() in claves_fecha_actual:
            val_str = str(v or "").strip()
            if val_str != fecha_hoy:
                campos[k] = fecha_hoy
                print(f" -> Fecha '{k}' normalizada a la fecha oficial del sistema: {fecha_hoy}")
    return campos


def calcular_sha256_archivo(ruta_archivo: str) -> str:
    """Calcula el hash criptográfico SHA-256 real del archivo binario generado."""
    if not ruta_archivo or not os.path.isfile(ruta_archivo):
        return ""
    sha = hashlib.sha256()
    with open(ruta_archivo, "rb") as f:
        for bloque in iter(lambda: f.read(65536), b""):
            sha.update(bloque)
    return sha.hexdigest()


def _guardar_bitacora_auditoria(
    base_nombre: str,
    timestamp: str,
    fecha_hoy: str,
    instruccion_usuario: str,
    tipo_formato: str,
    ruta_documento: str,
    datos_inventarios: Dict[str, Any],
    datos_investigador: Dict[str, Any],
    borrador_auditado: Any,
    advertencias: str,
    campos_finales: Dict[str, Any],
    sha256_doc: str = "",
    tiempos_etapas: Optional[Dict[str, float]] = None,
    tiempo_total_seg: float = 0.0,
    trazabilidad_rag: Optional[Dict[str, Any]] = None,
    modelo_usado: str = "",
    dictamen_impacto_cruzado: Optional[list] = None,
) -> str:
    """
    Genera una bitácora Markdown de trazabilidad por cada documento generado,
    conservando fuentes del RAG, inventarios consultados, veredicto del Auditor,
    hash SHA-256 y telemetría estructurada JSON por etapa.
    """
    carpeta_bitacoras = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Bitacoras_Auditoria")
    os.makedirs(carpeta_bitacoras, exist_ok=True)

    nivel_analisis_md = etiqueta_nivel_inteligencia(modelo_usado, con_emoji=False)

    lineas = [
        f"# Bitácora de Auditoría SGC — {base_nombre}",
        "",
        f"- **Fecha de generación:** {fecha_hoy} ({timestamp})",
        f"- **Tipo de formato:** `{tipo_formato}`",
        f"- **Documento generado:** `{os.path.basename(ruta_documento)}`",
        f"- **Hash SHA-256 (Integridad OpenXML):** `{sha256_doc or 'N/A'}`",
        f"- **Tiempo total de pipeline:** `{tiempo_total_seg:.2f}s`" if tiempo_total_seg else "- **Tiempo total de pipeline:** `N/A`",
        f"- **Nivel de inteligencia SGC:** `{nivel_analisis_md}`",
        f"- **Instrucción original:** {instruccion_usuario}",
        "",
        "---",
        "",
        "## 1. Verificación en Inventarios Maestros (Determinista)",
    ]

    formatos_inv = datos_inventarios.get("formatos_oficiales", [])
    procs_inv = datos_inventarios.get("procedimientos_oficiales", [])
    if formatos_inv or procs_inv:
        for item in formatos_inv + procs_inv:
            lineas.append(
                f"- **{item['codigo']}** ({item['clasificacion']} — {item['fuente_inventario']}): "
                f"{item['nombre_oficial']} | Rev: `{item['revision_vigente']}` | "
                f"Última rev.: `{item['ultima_revision']}` | Responsable: `{item['responsable']}` | "
                f"Sistema: `{item['sistema']}`"
            )
    else:
        lineas.append("- No se detectaron coincidencias directas en los inventarios Excel.")

    lineas += [
        "",
        "## 2. Fuentes Citadas (RAG + Inventarios)",
    ]
    for fuente in datos_investigador.get("documentos_fuente_citados", []):
        lineas.append(f"- {fuente}")

    lineas += [
        "",
        "## 3. Informe del Agente Auditor Normativo",
        borrador_auditado.informe_auditoria or "_Sin observaciones._",
        "",
        "## 4. Advertencias y Acciones Posteriores (Capturista)",
        advertencias or "Ninguna",
        "",
        "## 5. Campos Inyectados al Documento",
        "| Campo | Valor inyectado |",
        "| :--- | :--- |",
    ]
    for k, v in campos_finales.items():
        val_txt = str(v).replace("\n", " ").replace("|", "\\|") if v != "" else "_(Vacío — llenado/firma manual)_"
        lineas.append(f"| `{k}` | {val_txt} |")

    if dictamen_impacto_cruzado:
        lineas += [
            "",
            "## 6. Matriz de Dictamen de Impacto Cruzado (MOC #2)",
            "| Código | Rev. | Relación | Dictamen | Justificación Técnica |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for d_it in dictamen_impacto_cruzado:
            j_clean = str(d_it.get("justificacion", "")).replace("\n", " ").replace("|", "\\|")
            lineas.append(
                f"| `{d_it.get('codigo', '')}` | `{d_it.get('revision_vigente', '')}` | "
                f"{d_it.get('relacion', '')} | **{d_it.get('veredicto', '')}** | {j_clean} |"
            )

    contenido = "\n".join(lineas) + "\n"
    ruta_bitacora = os.path.join(carpeta_bitacoras, f"{base_nombre}_{timestamp}_auditoria.md")
    ruta_bitacora_fija = os.path.join(carpeta_bitacoras, f"{base_nombre}_auditoria.md")
    for ruta in (ruta_bitacora, ruta_bitacora_fija):
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(contenido)

    # Guardar archivo lateral JSON con telemetría completa para el Inspector y Modal RAG
    telemetria_payload = {
        "folio_base": base_nombre,
        "timestamp": timestamp,
        "fecha_generacion": fecha_hoy,
        "tipo_formato": tipo_formato,
        "archivo_generado": os.path.basename(ruta_documento),
        "sha256_documento": sha256_doc,
        "modelo_llm": modelo_usado,
        "tiempo_total_seg": round(tiempo_total_seg, 2),
        "tiempos_etapas": tiempos_etapas or {},
        "instruccion_usuario": instruccion_usuario,
        "inventarios": {
            "formatos_oficiales": formatos_inv,
            "procedimientos_oficiales": procs_inv,
        },
        "fuentes_citadas": datos_investigador.get("documentos_fuente_citados", []),
        "informe_auditor": borrador_auditado.informe_auditoria or "",
        "advertencias": advertencias or "",
        "campos_inyectados": campos_finales,
        "dictamen_impacto_cruzado": dictamen_impacto_cruzado or [],
        "trazabilidad_rag": {
            k: v
            for k, v in (trazabilidad_rag or {}).items()
            if k != "fuentes_consultor"
        },
    }
    ruta_tel = os.path.join(carpeta_bitacoras, f"{base_nombre}_{timestamp}_telemetria.json")
    ruta_tel_fija = os.path.join(carpeta_bitacoras, f"{base_nombre}_telemetria.json")
    for r_json in (ruta_tel, ruta_tel_fija):
        try:
            escribir_json_atomico(r_json, telemetria_payload)
        except Exception as err_j:
            print(f"[orquestador] Aviso al escribir telemetría JSON: {err_j}")

    print(f"-> Bitácora de auditoría guardada en: {ruta_bitacora}")
    return ruta_bitacora


def _copiar_atomico(origen: str, destino: str) -> None:
    """Copia un archivo al destino mediante archivo temporal + `os.replace` en el mismo directorio."""
    carpeta_dest = os.path.dirname(os.path.abspath(destino))
    os.makedirs(carpeta_dest, exist_ok=True)
    ext = os.path.splitext(destino)[1] or ".tmp"
    fd, ruta_tmp = tempfile.mkstemp(prefix=".sgc_doc_", suffix=ext, dir=carpeta_dest)
    os.close(fd)
    try:
        shutil.copy2(origen, ruta_tmp)
        os.replace(ruta_tmp, destino)
    except Exception:
        try:
            if os.path.exists(ruta_tmp):
                os.remove(ruta_tmp)
        except OSError:
            pass
        raise


def _escribir_y_duplicar_documento(
    ruta_plantilla: str,
    campos: Dict[str, Any],
    ruta_salida: str,
    ruta_canonica: Optional[str] = None,
    dictamen_impacto_cruzado: Optional[list] = None,
    codigo_origen: str = "",
) -> str:
    """
    Inyecta una sola vez en `ruta_salida` (y agrega Anexo_Impacto_Cruzado si aplica)
    y luego clona byte a byte de forma atómica hacia `ruta_canonica`, garantizando
    que ambas copias compartan exactamente el mismo sello criptográfico SHA-256.
    """
    with _LOCK_ESCRITURA_DOC:
        _inyectar_documento(ruta_plantilla, campos, ruta_salida)
        if dictamen_impacto_cruzado and ruta_salida.lower().endswith(".xlsx"):
            _agregar_hoja_anexo_impacto_excel(ruta_salida, codigo_origen or "SGC", dictamen_impacto_cruzado)

        if ruta_canonica and os.path.abspath(ruta_canonica) != os.path.abspath(ruta_salida):
            _copiar_atomico(ruta_salida, ruta_canonica)
    return ruta_salida


def _sincronizar_bitacora_md_reinyeccion(
    ruta_md: str,
    nuevo_sha: str,
    campos_editados: Dict[str, Any],
) -> None:
    """
    Actualiza el sello SHA-256 y la tabla de Sección 5 (`Campos Inyectados al Documento`)
    en la bitácora `.md` tras una re-inyección manual para evitar desfases en auditoría.
    """
    if not ruta_md or not os.path.isfile(ruta_md):
        return
    try:
        with open(ruta_md, "r", encoding="utf-8") as fm:
            contenido = fm.read()
    except OSError as err:
        print(f"[orquestador] Aviso al leer bitácora '{ruta_md}': {err}")
        return

    contenido = re.sub(
        r"(- \*\*Hash SHA-256 \(Integridad OpenXML\):\*\* `)[^`]*(`)",
        rf"\g<1>{nuevo_sha}\g<2>",
        contenido,
        count=1,
    )

    filas_tabla = [
        "## 5. Campos Inyectados al Documento",
        "| Campo | Valor inyectado |",
        "| :--- | :--- |",
    ]
    for k, v in (campos_editados or {}).items():
        val_txt = str(v).replace("\n", " ").replace("|", "\\|") if v != "" else "_(Vacío — llenado/firma manual)_"
        filas_tabla.append(f"| `{k}` | {val_txt} |")
    bloque_tabla = "\n".join(filas_tabla) + "\n"

    patron_sec5 = re.compile(r"## 5\. Campos Inyectados al Documento.*?(?=\n## 6\. |\Z)", re.DOTALL)
    if patron_sec5.search(contenido):
        contenido = patron_sec5.sub(lambda _m: bloque_tabla, contenido, count=1)

    try:
        with open(ruta_md, "w", encoding="utf-8") as fm:
            fm.write(contenido)
    except OSError as err:
        print(f"[orquestador] Aviso al actualizar bitácora '{ruta_md}': {err}")


def reinyectar_documento(
    ruta_plantilla: str,
    campos_editados: Dict[str, Any],
    ruta_salida: str,
    ruta_canonica: Optional[str] = None,
    dictamen_impacto_cruzado: Optional[list] = None,
    codigo_origen: str = "",
) -> str:
    """
    Re-inyecta campos editados manualmente por el Ingeniero de Calidad desde la interfaz
    en la misma plantilla oficial (.xlsx / .docx) sin volver a invocar los agentes LLM,
    preservando el Anexo de Impacto Cruzado (si aplica) y sincronizando SHA-256 y campos
    tanto en `*_telemetria.json` como en `*_auditoria.md`.
    """
    _escribir_y_duplicar_documento(
        ruta_plantilla=ruta_plantilla,
        campos=campos_editados,
        ruta_salida=ruta_salida,
        ruta_canonica=ruta_canonica,
        dictamen_impacto_cruzado=dictamen_impacto_cruzado,
        codigo_origen=codigo_origen,
    )

    nuevo_sha = calcular_sha256_archivo(ruta_salida)
    nombre_salida = os.path.basename(ruta_salida)
    stem = os.path.splitext(nombre_salida)[0]
    carpeta_bitacoras = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Bitacoras_Auditoria")

    pares_stems = [(stem, False)]
    if ruta_canonica:
        stem_can = os.path.splitext(os.path.basename(ruta_canonica))[0]
        if stem_can and stem_can != stem:
            pares_stems.append((stem_can, True))

    for stem_actual, es_canonico in pares_stems:
        ruta_t = os.path.join(carpeta_bitacoras, f"{stem_actual}_telemetria.json")
        if os.path.isfile(ruta_t):
            try:
                with open(ruta_t, "r", encoding="utf-8") as fj:
                    data_t = json.load(fj)
                if isinstance(data_t, dict):
                    data_t["sha256_documento"] = nuevo_sha
                    data_t["campos_inyectados"] = dict(campos_editados)
                    if es_canonico:
                        data_t["archivo_generado"] = nombre_salida
                    escribir_json_atomico(ruta_t, data_t)
            except Exception as err_t:
                print(f"[orquestador] Aviso al actualizar telemetría '{ruta_t}': {err_t}")

        ruta_md = os.path.join(carpeta_bitacoras, f"{stem_actual}_auditoria.md")
        if os.path.isfile(ruta_md):
            _sincronizar_bitacora_md_reinyeccion(ruta_md, nuevo_sha, campos_editados)

    return ruta_salida


def analizar_prevuelo_solicitud(
    instruccion_usuario: str,
    model: str = "gemini-3.5-flash-lite",
) -> Dict[str, Any]:
    """
    Ejecuta el análisis rápido de Pre-vuelo (Agente Coordinador) para:
      1) Detectar formato oficial y causa raíz (subtipo Playbook).
      2) Verificar si el subtipo tiene bloqueo de gobernanza (escalamiento a Gerencia/Dirección).
      3) Determinar entornos normativos (API/ISO y/o ASME) y preguntas de pre-vuelo.
    """
    coordinador = AgenteCoordinadorEnrutador(model=model)
    plan = coordinador.analizar_prevuelo(instruccion_usuario)
    entrada = buscar_formato_en_catalogo(plan.get("tipo_formato_detectado", ""))
    subtipos_cat = (entrada or {}).get("subtipos") or {}
    subtipo_actual = plan.get("subtipo_detectado", "GENERAL")
    info_sub = subtipos_cat.get(subtipo_actual, {})
    plan["subtipo_etiqueta"] = info_sub.get("etiqueta", subtipo_actual)
    plan["subtipos_disponibles"] = {
        k: v.get("etiqueta", k) for k, v in subtipos_cat.items()
    }

    # Cargar metadatos de gobernanza del Playbook resuelto
    carpeta_reglas = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Reglas_Llenado")
    arch_reglas = resolver_archivo_reglas_subtipo(entrada, subtipo_actual) or plan.get("archivo_reglas_requerido", "")
    ruta_rg = os.path.join(carpeta_reglas, arch_reglas) if arch_reglas else ""
    pb = cargar_playbook_reglas(ruta_rg) if (ruta_rg and os.path.isfile(ruta_rg)) else {}
    plan["bloqueo_gobernanza"] = bool(pb.get("bloqueo_gobernanza", False))
    plan["gobernanza"] = dict(pb.get("gobernanza") or {})

    # Identificar qué subtipos son operativos (no bloqueados) para permitir reclasificación si aplica
    plan["subtipos_operativos"] = obtener_subtipos_operativos(entrada, carpeta_reglas=carpeta_reglas)

    if entrada and entrada.get("plantilla"):
        plan["ruta_plantilla_vacia"] = os.path.join(
            DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Plantillas_Vacias", entrada["plantilla"]
        )

    # Si se trata de Análisis de Impacto Cruzado (MOC #2), pre-mapear deterministamente la red documental
    plan["es_impacto_cruzado"] = bool(pb.get("es_impacto_cruzado", False) or subtipo_actual == "IMPACTO_CRUZADO")
    codigo_origen = _extraer_codigo_afectado(instruccion_usuario, plan)
    plan["codigo_origen_detectado"] = codigo_origen if codigo_origen != "DOC" else ""
    if plan["es_impacto_cruzado"] and plan["codigo_origen_detectado"]:
        cods_extra = [
            c for c in extraer_codigos_mencionados(instruccion_usuario)
            if c.upper() != plan["codigo_origen_detectado"].upper() and c.upper() != "PAC-30-01"
        ]
        plan["red_documental"] = mapear_red_documentos_afectados(
            plan["codigo_origen_detectado"],
            codigos_extra_usuario=cods_extra,
        )
    else:
        plan["red_documental"] = None

    return plan


def _enriquecer_instruccion_prevuelo(
    instruccion_usuario: str,
    respuestas_prevuelo: Optional[Dict[str, str]],
) -> str:
    """Combina la solicitud original con las respuestas confirmadas por el ingeniero en Pre-vuelo."""
    base = (instruccion_usuario or "").strip()
    respuestas_limpias = {
        str(q).strip(): str(a).strip()
        for q, a in (respuestas_prevuelo or {}).items()
        if str(a).strip()
    }
    if not respuestas_limpias:
        return base
    bloque_resp = "\n".join(f"- {q}: {a}" for q, a in respuestas_limpias.items())
    return (
        f"{base}\n\n"
        f"[ACLARACIONES CONFIRMADAS POR EL INGENIERO EN PRE-VUELO]:\n{bloque_resp}"
    )


def _normalizar_entornos_normativos(
    entornos_coord: Optional[List[str]],
    entornos_playbook: Optional[List[str]],
) -> List[str]:
    """Combina y deduplica los entornos normativos solicitados ('API_ISO', 'ASME')."""
    return normalizar_entornos_normativos(entornos_coord, entornos_playbook)


def _preparar_consultas_rag(
    playbook: Dict[str, Any],
    datos_coord: Dict[str, Any],
    instruccion_completa: str,
    max_consultas: int = 5,
) -> List[str]:
    """Prioriza consultas obligatorias del Playbook y complementa con las del Coordinador."""
    preguntas: List[str] = []
    for q_ob in playbook.get("consultas_rag_obligatorias") or []:
        if q_ob and all(q_ob.lower() not in p.lower() for p in preguntas):
            preguntas.append(q_ob)
    for q_co in datos_coord.get("datos_a_investigar_en_rag") or []:
        if q_co and all(q_co.lower() not in p.lower() for p in preguntas):
            preguntas.append(q_co)
    if not preguntas:
        preguntas = [instruccion_completa]
    return preguntas[:max_consultas]


def _completar_campos_desde_borradores(
    campos_capturista: Dict[str, Any],
    reglas_dict: Dict[str, Any],
    borrador_auditado: Any,
    borrador_redactor: Any,
) -> Dict[str, Any]:
    """
    Respaldo determinista: si el Agente Capturista falló el parseo JSON o dejó
    vacío/ausente algún campo técnico definido en `reglas_dict`, recupera el texto
    aprobado directamente desde el Auditor (o Redactor) para no inyectar placeholders
    crudos en la plantilla oficial.
    """
    resultado = dict(campos_capturista or {})
    fuentes_respaldo = [
        getattr(borrador_auditado, "borrador_campos", None) or {},
        getattr(borrador_redactor, "borrador_campos", None) or {},
    ]
    mapas_norm = [
        {re.sub(r'[\s"\'_]', "", k.lower()): v for k, v in f.items() if str(v or "").strip()}
        for f in fuentes_respaldo
    ]

    recuperados: List[str] = []
    for clave_regla in (reglas_dict or {}).keys():
        val_actual = resultado.get(clave_regla)
        if val_actual is not None and str(val_actual).strip() != "":
            continue
        norm_k = re.sub(r'[\s"\'_]', "", clave_regla.lower())
        for mapa in mapas_norm:
            if norm_k in mapa:
                resultado[clave_regla] = mapa[norm_k]
                recuperados.append(clave_regla)
                break

    if recuperados:
        print(
            f" -> Respaldo determinista completó {len(recuperados)} campo(s) faltantes "
            f"desde Auditor/Redactor: {recuperados}"
        )
    return resultado


def fabricar_documento(
    instruccion_usuario: str,
    model: str = "gemini-3.5-flash-lite",
    on_progress: Optional[Callable[[int, int, str], None]] = None,
    plan_prevuelo: Optional[Dict[str, Any]] = None,
    subtipo_forzado: Optional[str] = None,
    respuestas_prevuelo: Optional[Dict[str, str]] = None,
    codigos_alcance_impacto: Optional[list] = None,
) -> Dict[str, Any]:
    """
    Ejecuta el ciclo de los 6 pasos y genera el documento oficial de calidad con
    Playbook especializado por causa raíz, RAG multientorno (API/ISO y/o ASME),
    telemetría por agente y sellado SHA-256.
    """
    def _notificar(paso: int, msg: str) -> None:
        if on_progress:
            try:
                on_progress(paso, 6, msg)
            except Exception as err_cb:
                print(f"[orquestador] Aviso en callback on_progress: {err_cb}")

    t_inicio_total = time.perf_counter()
    tiempos_etapas: Dict[str, float] = {}
    fecha_hoy = datetime.now().strftime("%d/%m/%Y")
    instruccion_completa = _enriquecer_instruccion_prevuelo(instruccion_usuario, respuestas_prevuelo)

    print("=" * 70)
    print("INICIANDO FÁBRICA DE DOCUMENTOS - SGC APEX INDUSTRIAL MANUFACTURING")
    print(f"Fecha oficial del sistema: {fecha_hoy}")
    print(f"Instrucción: {instruccion_completa}")
    print(f"Modelo LLM principal: {model} (con fallback automático)")
    print("=" * 70)

    # -------------------------------------------------------------------------
    # PASO 1: Agente Coordinador Enrutador + Resolución de Playbook Especializado
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[1/6] Agente Coordinador Enrutador analizando intención técnica y subtipo...")
    _notificar(1, "Agente Coordinador clasificando formato, causa raíz y entorno normativo...")
    if plan_prevuelo and isinstance(plan_prevuelo, dict):
        datos_coord = dict(plan_prevuelo)
    else:
        coordinador = AgenteCoordinadorEnrutador(model=model)
        datos_coord = coordinador.procesar_peticion(instruccion_completa)

    tipo_formato = datos_coord.get("tipo_formato_detectado", "DOC")
    entrada_catalogo = buscar_formato_en_catalogo(tipo_formato)
    if entrada_catalogo and entrada_catalogo.get("tipo_formato"):
        tipo_formato = entrada_catalogo["tipo_formato"]
        datos_coord["tipo_formato_detectado"] = tipo_formato

    if subtipo_forzado:
        datos_coord["subtipo_detectado"] = subtipo_forzado.strip().upper()
    subtipo_activo = (datos_coord.get("subtipo_detectado") or "GENERAL").strip().upper()

    archivo_reglas_resuelto = resolver_archivo_reglas_subtipo(entrada_catalogo, subtipo_activo)
    if archivo_reglas_resuelto:
        datos_coord["archivo_reglas_requerido"] = archivo_reglas_resuelto
    if entrada_catalogo and entrada_catalogo.get("plantilla") and not datos_coord.get("plantilla_requerida"):
        datos_coord["plantilla_requerida"] = entrada_catalogo["plantilla"]

    carpeta_reglas = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Reglas_Llenado")
    ruta_reglas = _encontrar_archivo_reglas(
        datos_coord.get("archivo_reglas_requerido", ""),
        tipo_formato,
        carpeta_reglas,
    )
    playbook = cargar_playbook_reglas(ruta_reglas)
    if playbook.get("bloqueo_gobernanza", False):
        msg_gob = (playbook.get("gobernanza") or {}).get(
            "mensaje",
            "Este tipo de documento requiere análisis humano directo de Gerencia / Dirección y no puede generarse automáticamente.",
        )
        raise PermissionError(f"[ESCALAMIENTO GERENCIAL SGC] {msg_gob}")

    reglas_dict = dict(playbook.get("campos") or {})
    reglas_formato_campos = json.dumps(reglas_dict, ensure_ascii=False, indent=2)
    nombre_subtipo = playbook.get("nombre_subtipo") or subtipo_activo
    entornos_rag = _normalizar_entornos_normativos(
        datos_coord.get("entornos_rag"),
        playbook.get("entornos_rag_recomendados"),
    )

    tiempos_etapas["1_coordinador"] = round(time.perf_counter() - t_etapa, 2)
    print(f" -> Formato detectado: {tipo_formato} | Subtipo: {subtipo_activo} ({nombre_subtipo})")
    print(f" -> Plantilla requerida: {datos_coord.get('plantilla_requerida')}")
    print(f" -> Playbook de reglas: {os.path.basename(ruta_reglas)} | Entornos RAG: {entornos_rag}")

    if datos_coord.get("estatus_peticion") == "ERROR_FALTA_CONTEXTO":
        raise ValueError("El Agente Coordinador determinó que la instrucción carece de contexto suficiente.")

    # -------------------------------------------------------------------------
    # PASO 2: Inventarios Maestros (Determinista) + Motor RAG Multientorno + Investigador
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[2/6] Consultando Inventarios Maestros y Motor RAG oficial...")
    _notificar(2, f"Consultando Inventarios Maestros y Bóveda Normativa ({' + '.join(entornos_rag)})...")
    codigos_extra = []
    if entrada_catalogo:
        for k_cat in ("codigo_formato", "procedimiento_padre"):
            if entrada_catalogo.get(k_cat):
                codigos_extra.append(entrada_catalogo[k_cat])

    datos_inventarios = consultar_inventarios_maestros(instruccion_completa, codigos_extra=codigos_extra)
    total_inv = len(datos_inventarios["formatos_oficiales"]) + len(datos_inventarios["procedimientos_oficiales"])
    print(f" -> Inventarios Maestros Excel: {total_inv} registros oficiales verificados ({datos_inventarios['codigos_buscados']})")

    preguntas_rag = _preparar_consultas_rag(playbook, datos_coord, instruccion_completa)
    paquete_rag = motor_rag.buscar_en_rag_con_trazabilidad(preguntas_rag, entornos=entornos_rag)
    contexto_rag_crudo = paquete_rag["contexto_acumulado"]
    trazabilidad_rag = paquete_rag["trazabilidad_rag"]

    if total_inv > 0:
        bloque_inv = (
            "\n--- REGISTROS OFICIALES VERIFICADOS EN INVENTARIOS MAESTROS (FUENTE DE VERDAD AUTORITATIVA) ---\n"
            "NOTA IMPORTANTE: Los formatos vacíos del SGC NO están indexados en el chat vectorial, "
            "pero su vigencia oficial está comprobada directamente en INVENTARIO DE FORMATOS.xlsx e "
            "INVENTARIO DE PROCEDIMIENTOS.xlsx:\n"
            + json.dumps(
                {
                    "formatos_oficiales": datos_inventarios["formatos_oficiales"],
                    "procedimientos_oficiales": datos_inventarios["procedimientos_oficiales"],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n"
        )
        contexto_rag_crudo = bloque_inv + "\n" + contexto_rag_crudo

    print(" -> Extrayendo hechos verificables con Agente Investigador RAG...")
    investigador = AgenteInvestigadorRAG(model=model)
    datos_investigador = investigador.investigar(preguntas_rag, contexto_rag_crudo)

    datos_encontrados = datos_investigador.setdefault("datos_encontrados", {})
    datos_encontrados["fecha_actual_sistema"] = fecha_hoy
    datos_encontrados["subtipo_causa_raiz"] = {
        "clave": subtipo_activo,
        "nombre": nombre_subtipo,
        "valor_exacto_cambio_propuesto": playbook.get("valor_exacto_cambio_propuesto", ""),
    }
    if datos_inventarios["formatos_oficiales"]:
        datos_encontrados["inventarios_formatos_verificados"] = datos_inventarios["formatos_oficiales"]
    if datos_inventarios["procedimientos_oficiales"]:
        datos_encontrados["inventarios_procedimientos_verificados"] = datos_inventarios["procedimientos_oficiales"]
    if entrada_catalogo:
        datos_encontrados["formato_oficial_catalogo_fabrica"] = {
            "tipo_formato": entrada_catalogo.get("tipo_formato"),
            "codigo_formato": entrada_catalogo.get("codigo_formato"),
            "nombre_oficial": entrada_catalogo.get("nombre_oficial"),
            "procedimiento_padre": entrada_catalogo.get("procedimiento_padre"),
        }

    fuentes_citadas = datos_investigador.setdefault("documentos_fuente_citados", [])
    for f_inv in datos_inventarios.get("fuentes_citadas", []):
        if f_inv not in fuentes_citadas:
            fuentes_citadas.insert(0, f_inv)

    es_impacto_cruzado = bool(playbook.get("es_impacto_cruzado", False) or subtipo_activo == "IMPACTO_CRUZADO")
    codigo_origen_doc = _extraer_codigo_afectado(instruccion_completa, datos_coord)
    dictamen_impacto_cruzado: list = []

    if es_impacto_cruzado and codigo_origen_doc and codigo_origen_doc != "DOC":
        _notificar(2, f"Evaluando impacto cruzado 1 a 1 de documentos ligados a {codigo_origen_doc}...")
        cods_extra_usr = [
            c for c in extraer_codigos_mencionados(instruccion_completa)
            if c.upper() != codigo_origen_doc.upper() and c.upper() != "PAC-30-01"
        ]
        red_doc = mapear_red_documentos_afectados(codigo_origen_doc, codigos_extra_usuario=cods_extra_usr)
        candidatos_red = list(red_doc.get("relacionados") or [])

        if codigos_alcance_impacto is not None:
            permitidos = {str(c).strip().upper() for c in codigos_alcance_impacto if str(c).strip()}
            candidatos_red = [
                d for d in candidatos_red
                if str(d.get("codigo", "")).strip().upper() in permitidos
            ]

        if candidatos_red:
            print(f" -> Evaluando impacto cruzado 1 a 1 en {len(candidatos_red)} documentos relacionados a {codigo_origen_doc}...")
            dictamen_impacto_cruzado = _evaluar_impacto_cruzado_documentos(
                codigo_origen=codigo_origen_doc,
                instruccion_cambio=instruccion_completa,
                documentos_relacionados=candidatos_red,
                model=model,
            )
            si_cambian = [d["codigo"] for d in dictamen_impacto_cruzado if d["requiere_cambio"]]
            no_cambian = [d["codigo"] for d in dictamen_impacto_cruzado if not d["requiere_cambio"]]
            print(f" -> Dictamen Impacto Cruzado: SÍ cambian={si_cambian} | NO cambian={no_cambian}")
            datos_encontrados["dictamen_impacto_cruzado_obligatorio"] = {
                "documento_origen": codigo_origen_doc,
                "total_revisados": len(dictamen_impacto_cruzado),
                "documentos_que_si_requieren_cambio": si_cambian,
                "documentos_que_no_requieren_cambio": no_cambian,
                "detalle_por_documento": dictamen_impacto_cruzado,
            }

    tiempos_etapas["2_inventarios_rag"] = round(time.perf_counter() - t_etapa, 2)
    print(f" -> Hechos extraídos: {len(datos_encontrados)} atributos identificados")
    print(f" -> Fuentes citadas: {fuentes_citadas}")

    # -------------------------------------------------------------------------
    # PASO 3: Agente Redactor Técnico (con Playbook especializado + Ejemplo Dorado)
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[3/6] Redactor Técnico sintetizando justificaciones con Playbook especializado...")
    _notificar(3, f"Agente Redactor aplicando Playbook ({nombre_subtipo})...")

    instruccion_con_fecha = (
        f"{instruccion_completa}\n\n"
        f"[DATO OFICIAL DEL SISTEMA] Fecha actual: {fecha_hoy}. "
        f"Si el formato solicita la fecha del cambio o de solicitud y el usuario no indicó otra fecha, "
        f"utiliza obligatoriamente {fecha_hoy}."
    )

    redactor = AgenteRedactorTecnico(model=model)
    borrador_redactor = redactor.redactar(
        instruccion_usuario=instruccion_con_fecha,
        datos_rag=datos_investigador,
        reglas_llenado=reglas_dict,
        enfoque_normativo=playbook.get("enfoque_normativo", ""),
        ejemplo_dorado=playbook.get("ejemplo_dorado") or None,
    )
    tiempos_etapas["3_redactor"] = round(time.perf_counter() - t_etapa, 2)
    print(" -> Borrador técnico redactado exitosamente.")

    # -------------------------------------------------------------------------
    # PASO 4: Agente Auditor Normativo (con solicitud + reglas del Playbook)
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[4/6] Auditor Normativo evaluando cumplimiento columna por columna...")
    _notificar(4, "Agente Auditor Normativo validando reglas de columna y trazabilidad SGC...")
    auditor = AgenteAuditorNormativo(model=model)
    borrador_auditado = auditor.auditar(
        datos_rag=datos_investigador,
        redaccion_redactor=borrador_redactor,
        instruccion_usuario=instruccion_con_fecha,
        reglas_llenado=reglas_dict,
        enfoque_normativo=playbook.get("enfoque_normativo", ""),
    )
    tiempos_etapas["4_auditor"] = round(time.perf_counter() - t_etapa, 2)
    print(f" -> Informe de Auditoría:\n{borrador_auditado.informe_auditoria}")

    # -------------------------------------------------------------------------
    # PASO 5: Agente Capturista Formateador + Respaldo Determinista + Causa Raíz
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[5/6] Agente Capturista empaquetando en JSON estructurado...")
    _notificar(5, "Agente Capturista estructurando datos oficiales y reservas de firma...")
    capturista = AgenteCapturistaFormateador(model=model)
    salida_capturista = capturista.formatear_y_empaquetar(
        texto_redactor=borrador_auditado.texto_completo_markdown,
        reglas_llenado=reglas_formato_campos,
    )
    campos_completos = _completar_campos_desde_borradores(
        salida_capturista.campos_para_plantilla,
        reglas_dict,
        borrador_auditado,
        borrador_redactor,
    )
    campos_finales = _asegurar_fecha_oficial(
        campos_completos,
        instruccion_completa,
        fecha_hoy,
        reglas_dict=reglas_dict,
    )
    valor_fijo_cambio = (playbook.get("valor_exacto_cambio_propuesto") or "").strip()
    if valor_fijo_cambio and "cambio_propuesto" in reglas_dict:
        campos_finales["cambio_propuesto"] = valor_fijo_cambio

    campos_finales = _limpiar_campos_manuales(campos_finales, reglas_dict, entrada_catalogo)
    tiempos_etapas["5_capturista"] = round(time.perf_counter() - t_etapa, 2)
    print(f" -> Empaquetado finalizado. Estado: {salida_capturista.estado_extraccion}")
    print(f" -> Advertencias registradas: {salida_capturista.advertencias_registradas}")

    # -------------------------------------------------------------------------
    # PASO 6: Inyección de Office (Excel / Word) + Copia Canónica Idéntica + Bitácora
    # -------------------------------------------------------------------------
    t_etapa = time.perf_counter()
    print("\n[6/6] Generando archivo oficial de Office y bitácora de auditoría...")
    _notificar(6, "Inyectando datos en plantilla Office, sellando SHA-256 y guardando bitácora...")
    carpeta_plantillas = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Plantillas_Vacias")
    plantilla_req = datos_coord.get("plantilla_requerida") or (entrada_catalogo or {}).get("plantilla", "")
    ruta_plantilla = _encontrar_archivo_plantilla(plantilla_req, carpeta_plantillas)
    ext_salida = os.path.splitext(ruta_plantilla)[1].lower()

    prefijo_formato = re.sub(r'[^A-Za-z0-9_-]+', '_', tipo_formato).strip('_') or "DOC"
    if es_impacto_cruzado:
        prefijo_formato = f"{prefijo_formato}_IMPACTO"
    codigo_detectado = _extraer_codigo_afectado(instruccion_completa, datos_coord)
    rev_detectada = _extraer_revision(instruccion_completa, datos_coord)

    base_nombre = f"{prefijo_formato}_{codigo_detectado}_{rev_detectada}"
    carpeta_docs_gen = os.path.join(DIRECTORIO_ACTUAL, "Fabrica_Formatos", "Documentos_Generados")
    os.makedirs(carpeta_docs_gen, exist_ok=True)
    ruta_fija = os.path.join(carpeta_docs_gen, f"{base_nombre}{ext_salida}")

    with _LOCK_ESCRITURA_DOC:
        dt_ts = datetime.now()
        timestamp = dt_ts.strftime("%Y%m%d_%H%M%S")
        nombre_salida = f"{base_nombre}_{timestamp}{ext_salida}"
        ruta_salida = os.path.join(carpeta_docs_gen, nombre_salida)
        while os.path.exists(ruta_salida):
            dt_ts += timedelta(seconds=1)
            timestamp = dt_ts.strftime("%Y%m%d_%H%M%S")
            nombre_salida = f"{base_nombre}_{timestamp}{ext_salida}"
            ruta_salida = os.path.join(carpeta_docs_gen, nombre_salida)

        _escribir_y_duplicar_documento(
            ruta_plantilla=ruta_plantilla,
            campos=campos_finales,
            ruta_salida=ruta_salida,
            ruta_canonica=ruta_fija,
            dictamen_impacto_cruzado=dictamen_impacto_cruzado or None,
            codigo_origen=codigo_detectado,
        )

    sha256_doc = calcular_sha256_archivo(ruta_salida)
    tiempos_etapas["6_office_bitacora"] = round(time.perf_counter() - t_etapa, 2)
    tiempo_total = round(time.perf_counter() - t_inicio_total, 2)

    ruta_bitacora = _guardar_bitacora_auditoria(
        base_nombre=base_nombre,
        timestamp=timestamp,
        fecha_hoy=fecha_hoy,
        instruccion_usuario=instruccion_completa,
        tipo_formato=tipo_formato,
        ruta_documento=ruta_salida,
        datos_inventarios=datos_inventarios,
        datos_investigador=datos_investigador,
        borrador_auditado=borrador_auditado,
        advertencias=salida_capturista.advertencias_registradas,
        campos_finales=campos_finales,
        sha256_doc=sha256_doc,
        tiempos_etapas=tiempos_etapas,
        tiempo_total_seg=tiempo_total,
        trazabilidad_rag=trazabilidad_rag,
        modelo_usado=model,
        dictamen_impacto_cruzado=dictamen_impacto_cruzado,
    )

    print("\n" + "=" * 70)
    print("¡DOCUMENTO GENERADO EXITOSAMENTE!")
    print(f"Ubicación: {ruta_salida}")
    print(f"Ubicación Canónica: {ruta_fija}")
    print(f"Playbook: {subtipo_activo} ({os.path.basename(ruta_reglas)})")
    print(f"SHA-256: {sha256_doc}")
    print(f"Bitácora Auditoría: {ruta_bitacora}")
    print("=" * 70)

    return {
        "coordinador": datos_coord,
        "subtipo_detectado": subtipo_activo,
        "nombre_subtipo": nombre_subtipo,
        "playbook_archivo": os.path.basename(ruta_reglas),
        "entornos_rag": entornos_rag,
        "codigo_origen": codigo_detectado,
        "dictamen_impacto_cruzado": dictamen_impacto_cruzado,
        "inventarios": datos_inventarios,
        "investigador": datos_investigador,
        "redactor": borrador_redactor,
        "auditor": borrador_auditado,
        "capturista": salida_capturista,
        "campos_inyectados": campos_finales,
        "ruta_plantilla": ruta_plantilla,
        "ruta_archivo": ruta_salida,
        "ruta_canonica": ruta_fija,
        "ruta_bitacora": ruta_bitacora,
        "base_nombre": base_nombre,
        "advertencias": salida_capturista.advertencias_registradas,
        "sha256_documento": sha256_doc,
        "tiempos_etapas": tiempos_etapas,
        "tiempo_total_seg": tiempo_total,
        "trazabilidad_rag": trazabilidad_rag,
        "modelo_llm": model,
    }


if __name__ == "__main__":
    peticion = (
        "vamos a cambiar un documento el documento pac-12 va a pasar de la version 5 a la version 6 "
        "se cambiara para señalar que cuando la empresa detecte un producto no conforme despues de que "
        "ya se alla entregado sele debe de notificar al cliente"
    )
    if len(sys.argv) > 1:
        peticion = " ".join(sys.argv[1:])
    fabricar_documento(peticion)
