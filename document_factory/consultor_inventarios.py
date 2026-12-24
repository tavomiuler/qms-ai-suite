"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO DETERMINISTA: CONSULTOR DE INVENTARIOS MAESTROS Y CATÁLOGO DE FORMATOS
=============================================================================
Propósito:
    Resolver de forma 100% exacta (sin depender de que los formatos vacíos
    estén indexados en la base vectorial del chat) los metadatos oficiales de:
      1. INVENTARIO DE FORMATOS.xlsx (180+ formatos oficiales, ej. PAC-30-01)
      2. INVENTARIO DE PROCEDIMIENTOS.xlsx (127+ procedimientos/manuales, ej. PAC-31)
      3. Fabrica_Formatos/catalogo_formatos.json (formatos habilitados en la fábrica)
=============================================================================
"""

import os
import re
import json
import threading
from datetime import datetime, date
from typing import Dict, Any, List, Optional, Tuple
import openpyxl
from config_sgc import (
    DIRECTORIO_PROYECTO as DIRECTORIO_ACTUAL,
    RUTA_CATALOGO_JSON as RUTA_CATALOGO_DEFAULT,
    CARPETA_REGLAS as CARPETA_REGLAS_DEFAULT,
)

PATRON_CODIGOS_SGC = re.compile(
    r'\b(P[A-Z]{2}-\d+(?:-\d+)?|MSC-[A-Z0-9-]+|MRH-\d+(?:-\d+)?|WPS-[A-Z0-9-]+|ASME-\d+-\d+|CA-[A-Z]{2}-\d+|PC-[A-Z]{2}-\d+|ATS-\d+)\b',
    re.IGNORECASE,
)

# Caché thread-safe en memoria por (ruta_real, mtime_ns) para evitar reabrir Excels repetidamente
_LOCK_CACHE_EXCEL = threading.Lock()
_CACHE_EXCEL_INVENTARIOS: Dict[str, Tuple[int, List[Tuple[Any, ...]], Dict[str, Optional[int]]]] = {}


def limpiar_cache_inventarios() -> None:
    """Invalida la caché en RAM de inventarios Excel (útil en sincronización o pruebas)."""
    with _LOCK_CACHE_EXCEL:
        _CACHE_EXCEL_INVENTARIOS.clear()


def cargar_catalogo_formatos(ruta_catalogo: str = RUTA_CATALOGO_DEFAULT) -> List[Dict[str, Any]]:
    """
    Carga los formatos activos configurados en Fabrica_Formatos/catalogo_formatos.json.
    """
    if not ruta_catalogo or not os.path.isfile(ruta_catalogo):
        return []
    try:
        with open(ruta_catalogo, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as err:
        print(f"[consultor_inventarios] Aviso al leer catálogo '{ruta_catalogo}': {err}")
        return []
    if not isinstance(data, dict):
        return []
    return [fmt for fmt in data.get("formatos", []) if isinstance(fmt, dict) and fmt.get("activo", True)]


def buscar_formato_en_catalogo(tipo_formato: str, ruta_catalogo: str = RUTA_CATALOGO_DEFAULT) -> Optional[Dict[str, Any]]:
    """
    Devuelve la entrada del catálogo para un tipo_formato dado (ej. 'MOC')
    o por código oficial (ej. 'PAC-30-01') como respaldo determinista.
    """
    objetivo = (tipo_formato or "").strip().lower()
    if not objetivo:
        return None
    formatos = cargar_catalogo_formatos(ruta_catalogo)
    for fmt in formatos:
        if fmt.get("tipo_formato", "").strip().lower() == objetivo:
            return fmt
    for fmt in formatos:
        cod = fmt.get("codigo_formato", "").strip().lower()
        if cod and (cod == objetivo or cod in objetivo):
            return fmt
    return None


def _playbook_vacio(campos: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    return {
        "es_playbook": False,
        "subtipo": "GENERAL",
        "nombre_subtipo": "General",
        "valor_exacto_cambio_propuesto": "",
        "bloqueo_gobernanza": False,
        "es_impacto_cruzado": False,
        "gobernanza": {},
        "enfoque_normativo": "",
        "entornos_rag_recomendados": ["API_ISO"],
        "consultas_rag_obligatorias": [],
        "checklist_prevuelo": [],
        "campos": dict(campos or {}),
        "ejemplo_dorado": {},
    }


def cargar_playbook_reglas(ruta_reglas: str) -> Dict[str, Any]:
    """
    Lee un archivo JSON de reglas soportando tanto el esquema enriquecido de Playbook
    (con claves `campos`, `checklist_prevuelo`, `ejemplo_dorado`, `valor_exacto_cambio_propuesto`, etc.)
    como el esquema plano clásico (`{ "campo": "instruccion" }`).
    """
    if not ruta_reglas or not os.path.isfile(ruta_reglas):
        return _playbook_vacio()

    try:
        with open(ruta_reglas, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as err:
        print(f"[consultor_inventarios] Aviso al leer playbook '{ruta_reglas}': {err}")
        return _playbook_vacio()

    if isinstance(data, dict) and isinstance(data.get("campos"), dict):
        return {
            "es_playbook": True,
            "subtipo": str(data.get("subtipo", "GENERAL")),
            "nombre_subtipo": str(data.get("nombre_subtipo", "General")),
            "valor_exacto_cambio_propuesto": str(data.get("valor_exacto_cambio_propuesto", "")),
            "bloqueo_gobernanza": bool(data.get("bloqueo_gobernanza", False)),
            "es_impacto_cruzado": bool(data.get("es_impacto_cruzado", False)),
            "gobernanza": dict(data.get("gobernanza") or {}),
            "enfoque_normativo": str(data.get("enfoque_normativo", "")),
            "entornos_rag_recomendados": list(data.get("entornos_rag_recomendados") or ["API_ISO"]),
            "consultas_rag_obligatorias": list(data.get("consultas_rag_obligatorias") or []),
            "checklist_prevuelo": list(data.get("checklist_prevuelo") or []),
            "campos": dict(data.get("campos") or {}),
            "ejemplo_dorado": dict(data.get("ejemplo_dorado") or {}),
        }

    # Esquema plano retrocompatible
    campos_planos = data if isinstance(data, dict) else {}
    return _playbook_vacio(campos_planos)


def resolver_archivo_reglas_subtipo(
    entrada_catalogo: Optional[Dict[str, Any]],
    subtipo: Optional[str],
) -> Optional[str]:
    """
    Resuelve el nombre de archivo de reglas correspondiente al subtipo detectado
    (ej. MOC + 'PROVEEDORES' -> 'reglas_MOC_proveedores.json').
    """
    if not entrada_catalogo:
        return None
    subtipos = entrada_catalogo.get("subtipos") or {}
    clave = (subtipo or "").strip().upper()
    if clave and clave in subtipos:
        return subtipos[clave].get("reglas")
    return entrada_catalogo.get("reglas")


def obtener_subtipos_operativos(
    entrada_catalogo: Optional[Dict[str, Any]],
    carpeta_reglas: str = CARPETA_REGLAS_DEFAULT,
) -> Dict[str, str]:
    """
    Devuelve el mapa `{subtipo: etiqueta}` de subtipos habilitados para generación
    operativa (excluyendo los que tienen `bloqueo_gobernanza: true` en su Playbook).
    """
    if not entrada_catalogo:
        return {}
    subtipos_cat = entrada_catalogo.get("subtipos") or {}
    operativos: Dict[str, str] = {}
    for k_sub, v_sub in subtipos_cat.items():
        arch_rg = (v_sub or {}).get("reglas", "")
        ruta_sub = os.path.join(carpeta_reglas, arch_rg) if arch_rg else ""
        pb_s = cargar_playbook_reglas(ruta_sub) if (ruta_sub and os.path.isfile(ruta_sub)) else {}
        if not pb_s.get("bloqueo_gobernanza", False):
            operativos[k_sub] = (v_sub or {}).get("etiqueta", k_sub)
    return operativos


def _resolver_ruta_inventario(env_var: str, nombre_archivo: str) -> Optional[str]:
    """
    Busca el inventario oficial en el repositorio maestro único (`assistant_rag`),
    priorizando la variable de entorno específica o `RUTA_MIS_HERRAMIENTAS`.
    """
    ruta_mh_env = os.environ.get("RUTA_MIS_HERRAMIENTAS", "").strip().strip('"')
    candidatos = [
        os.environ.get(env_var, "").strip().strip('"'),
        os.path.join(ruta_mh_env, nombre_archivo) if ruta_mh_env else "",
        os.path.join(
            os.path.dirname(DIRECTORIO_ACTUAL),
            "assistant_rag",
            nombre_archivo,
        ),
    ]
    for ruta in candidatos:
        if ruta and os.path.isfile(ruta):
            return ruta
    return None


def _formatear_valor_celda(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (datetime, date)):
        return val.strftime("%d/%m/%Y")
    return re.sub(r'\s+', ' ', str(val)).strip()


def _normalizar_codigo(texto: str) -> str:
    return re.sub(r'\s+', '', (texto or "").upper())


def _leer_tabla_excel_inventario(
    ruta_excel: str,
) -> Tuple[List[Tuple[Any, ...]], Dict[str, Optional[int]]]:
    """
    Lee una hoja de inventario maestro Excel devolviendo `(filas_datos, mapa_columnas)`.
    Cachea automáticamente en RAM por `(ruta_real, mtime_ns)` y evita falsos positivos
    al distinguir `REVISION` de `ULTIMA REVISION`.
    """
    if not ruta_excel or not os.path.isfile(ruta_excel):
        return [], {}

    ruta_real = os.path.realpath(ruta_excel)
    try:
        mtime_ns = os.stat(ruta_real).st_mtime_ns
    except OSError:
        return [], {}

    with _LOCK_CACHE_EXCEL:
        cacheado = _CACHE_EXCEL_INVENTARIOS.get(ruta_real)
        if cacheado and cacheado[0] == mtime_ns:
            return cacheado[1], cacheado[2]

    try:
        wb = openpyxl.load_workbook(ruta_real, data_only=True, read_only=True)
        try:
            ws = wb.active
            filas = list(ws.iter_rows(values_only=True))
        finally:
            wb.close()
    except Exception as err:
        print(f"[consultor_inventarios] Aviso al leer inventario '{ruta_real}': {err}")
        return [], {}

    if not filas:
        return [], {}

    encabezados = [_formatear_valor_celda(h).upper() for h in filas[0]]

    def _col_idx(palabras: Tuple[str, ...], excluir: Tuple[str, ...] = ()) -> Optional[int]:
        for i, h in enumerate(encabezados):
            if any(p in h for p in palabras) and not any(ex in h for ex in excluir):
                return i
        return None

    cols: Dict[str, Optional[int]] = {
        "sistema": _col_idx(("SISTEMA",)),
        "clasif": _col_idx(("CLASIF",)),
        "codigo": _col_idx(("CODIGO", "CÓDIGO")),
        "nombre": _col_idx(("NOM:", "NOMBRE", "PROCEDIMIENTO", "TITULO", "TÍTULO")),
        "desc": _col_idx(("DESCRIP",)),
        "rev": _col_idx(("REVISION", "REVISIÓN"), excluir=("ULTIMA", "ÚLTIMA")),
        "alta": _col_idx(("ALTA",)),
        "ultima": _col_idx(("ULTIMA", "ÚLTIMA")),
        "resp": _col_idx(("RESPONSABLE",)),
        "refs": _col_idx(("REFERENCIA",)),
    }
    filas_datos = filas[1:]

    with _LOCK_CACHE_EXCEL:
        _CACHE_EXCEL_INVENTARIOS[ruta_real] = (mtime_ns, filas_datos, cols)

    return filas_datos, cols


def _celda_col(fila: Tuple[Any, ...], cols: Dict[str, Optional[int]], clave: str) -> str:
    idx = cols.get(clave)
    if idx is None or idx >= len(fila):
        return ""
    return _formatear_valor_celda(fila[idx])


def _buscar_en_excel_inventario(ruta_excel: str, codigos: List[str], origen_label: str) -> List[Dict[str, Any]]:
    if not ruta_excel or not codigos:
        return []

    filas_datos, cols = _leer_tabla_excel_inventario(ruta_excel)
    idx_codigo = cols.get("codigo")
    if idx_codigo is None:
        return []

    objetivos = {_normalizar_codigo(c) for c in codigos if c}
    resultados: List[Dict[str, Any]] = []

    for fila in filas_datos:
        if idx_codigo >= len(fila) or not fila[idx_codigo]:
            continue
        celda_codigo_raw = _formatear_valor_celda(fila[idx_codigo])
        celda_norm = _normalizar_codigo(celda_codigo_raw)

        # Coincidencia exacta por código o dentro de celdas multilínea (ej. "(EXHIBIT 01) ASME-02-01")
        codigos_en_celda = {_normalizar_codigo(m.group(1)) for m in PATRON_CODIGOS_SGC.finditer(celda_codigo_raw)}
        coincide = (celda_norm in objetivos) or bool(codigos_en_celda & objetivos)
        if not coincide:
            continue

        registro = {
            "fuente_inventario": origen_label,
            "codigo": celda_codigo_raw,
            "clasificacion": _celda_col(fila, cols, "clasif"),
            "sistema": _celda_col(fila, cols, "sistema"),
            "nombre_oficial": _celda_col(fila, cols, "nombre"),
            "revision_vigente": _celda_col(fila, cols, "rev"),
            "ultima_revision": _celda_col(fila, cols, "ultima"),
            "responsable": _celda_col(fila, cols, "resp"),
        }
        refs = _celda_col(fila, cols, "refs")
        if refs:
            registro["documentos_referenciados"] = refs
        resultados.append(registro)

    return resultados


def extraer_codigos_mencionados(texto: str) -> List[str]:
    vistos = []
    for m in PATRON_CODIGOS_SGC.finditer(texto or ""):
        cod = m.group(1).upper()
        if cod not in vistos:
            vistos.append(cod)
    return vistos


def consultar_inventarios_maestros(
    instruccion_usuario: str,
    codigos_extra: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Consulta deterministamente INVENTARIO DE FORMATOS.xlsx e INVENTARIO DE PROCEDIMIENTOS.xlsx
    para todos los códigos SGC detectados en la instrucción y los extra proporcionados.
    """
    codigos = extraer_codigos_mencionados(instruccion_usuario)
    for c in (codigos_extra or []):
        if c:
            cu = c.strip().upper()
            if cu and cu not in codigos:
                codigos.append(cu)

    # Si aparece un formato hijo como PAC-30-01, consultar también su procedimiento padre PAC-30
    padres = []
    for c in codigos:
        m = re.match(r'^(P[A-Z]{2}-\d+)-\d+$', c)
        if m and m.group(1) not in codigos and m.group(1) not in padres:
            padres.append(m.group(1))
    codigos.extend(padres)

    ruta_fmt = _resolver_ruta_inventario("ARCHIVO_INVENTARIO_FORMATOS", "INVENTARIO DE FORMATOS.xlsx")
    ruta_proc = _resolver_ruta_inventario("ARCHIVO_INVENTARIO_PROCEDIMIENTOS", "INVENTARIO DE PROCEDIMIENTOS.xlsx")

    hallazgos_fmt = _buscar_en_excel_inventario(ruta_fmt, codigos, "INVENTARIO DE FORMATOS.xlsx") if ruta_fmt else []
    hallazgos_proc = _buscar_en_excel_inventario(ruta_proc, codigos, "INVENTARIO DE PROCEDIMIENTOS.xlsx") if ruta_proc else []

    fuentes_usadas = []
    if hallazgos_fmt:
        fuentes_usadas.append("INVENTARIO DE FORMATOS.xlsx")
    if hallazgos_proc:
        fuentes_usadas.append("INVENTARIO DE PROCEDIMIENTOS.xlsx")

    return {
        "codigos_buscados": codigos,
        "formatos_oficiales": hallazgos_fmt,
        "procedimientos_oficiales": hallazgos_proc,
        "fuentes_citadas": fuentes_usadas,
    }


def listar_inventario_completo_formatos() -> List[Dict[str, Any]]:
    """
    Lee todas las filas válidas de INVENTARIO DE FORMATOS.xlsx devolviendo
    metadatos limpios para alimentar el Catálogo y Biblioteca de Formatos SGC.
    """
    ruta_fmt = _resolver_ruta_inventario("ARCHIVO_INVENTARIO_FORMATOS", "INVENTARIO DE FORMATOS.xlsx")
    filas_datos, cols = _leer_tabla_excel_inventario(ruta_fmt or "")
    idx_codigo = cols.get("codigo")
    if idx_codigo is None:
        return []

    registros: List[Dict[str, Any]] = []
    for fila in filas_datos:
        if idx_codigo >= len(fila) or not fila[idx_codigo]:
            continue

        codigo_raw = _celda_col(fila, cols, "codigo")
        if not codigo_raw:
            continue

        coincidencias_cod = [m.group(1).upper() for m in PATRON_CODIGOS_SGC.finditer(codigo_raw)]
        codigo_canonico = coincidencias_cod[-1] if coincidencias_cod else codigo_raw.strip()

        # Inferir procedimiento padre si el código sigue patrón XXX-NN-MM
        m_padre = re.match(r'^([A-Z]{2,4}-\d+)-\d+$', codigo_canonico)
        proc_padre_inferido = m_padre.group(1) if m_padre else ""

        nombre_raw = _celda_col(fila, cols, "nombre")
        desc_raw = _celda_col(fila, cols, "desc")
        refs_raw = _celda_col(fila, cols, "refs")

        registros.append({
            "codigo_canonico": codigo_canonico,
            "codigo_raw": codigo_raw,
            "sistema": _celda_col(fila, cols, "sistema") or "SGC General",
            "clasificacion": _celda_col(fila, cols, "clasif") or "FORMATO",
            "nombre_oficial": nombre_raw or desc_raw or codigo_canonico,
            "descripcion": desc_raw or nombre_raw or "Formato controlado del Sistema de Gestión de Calidad.",
            "procedimiento_padre": proc_padre_inferido or (refs_raw if refs_raw.upper() != "NINGUNO" and refs_raw else "SGC"),
            "revision_vigente": _celda_col(fila, cols, "rev") or "00",
            "fecha_alta": _celda_col(fila, cols, "alta"),
            "ultima_revision": _celda_col(fila, cols, "ultima"),
            "responsable": _celda_col(fila, cols, "resp") or "SGC",
            "referencias": refs_raw,
        })

    return registros


def _listar_excel_inventario_generico(ruta_excel: str, tipo_default: str) -> List[Dict[str, Any]]:
    """Lee todas las filas de un inventario maestro Excel (Procedimientos o Formatos)."""
    filas_datos, cols = _leer_tabla_excel_inventario(ruta_excel or "")
    idx_codigo = cols.get("codigo")
    if idx_codigo is None:
        return []

    salida: List[Dict[str, Any]] = []
    for fila in filas_datos:
        if idx_codigo >= len(fila) or not fila[idx_codigo]:
            continue

        codigo_raw = _celda_col(fila, cols, "codigo")
        if not codigo_raw:
            continue
        coinc = [m.group(1).upper() for m in PATRON_CODIGOS_SGC.finditer(codigo_raw)]
        codigo_canonico = coinc[-1] if coinc else codigo_raw.strip().upper()
        refs_raw = _celda_col(fila, cols, "refs")
        refs_codigos = extraer_codigos_mencionados(refs_raw) if refs_raw and refs_raw.upper() != "NINGUNO" else []
        nombre_raw = _celda_col(fila, cols, "nombre")
        desc_raw = _celda_col(fila, cols, "desc")

        salida.append({
            "codigo": codigo_canonico,
            "clasificacion": _celda_col(fila, cols, "clasif") or tipo_default,
            "sistema": _celda_col(fila, cols, "sistema") or "SGC",
            "nombre_oficial": nombre_raw or desc_raw or codigo_canonico,
            "descripcion": desc_raw or nombre_raw or "",
            "revision_vigente": _celda_col(fila, cols, "rev") or "00",
            "ultima_revision": _celda_col(fila, cols, "ultima") or "",
            "responsable": _celda_col(fila, cols, "resp") or "SGC",
            "referencias_codigos": refs_codigos,
            "fuente_inventario": os.path.basename(ruta_excel),
        })
    return salida


def mapear_red_documentos_afectados(
    codigo_origen: str,
    codigos_extra_usuario: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Construye de forma 100% determinista (sin IA) la red de documentos relacionados
    alrededor de `codigo_origen` cruzando INVENTARIO DE PROCEDIMIENTOS.xlsx e
    INVENTARIO DE FORMATOS.xlsx:
      1) Referencias salientes: códigos listados en DOCUMENTOS QUE REFERENCIAN del origen.
      2) Referencias entrantes: otros documentos que citan al origen en su columna de referencias.
      3) Formatos hijos directos: formatos con prefijo `{codigo_origen}-*`.
      4) Códigos adicionales indicados explícitamente por el usuario (si aplica).
    """
    cod_norm = _normalizar_codigo(codigo_origen)
    if not cod_norm:
        return {"codigo_origen": "", "origen": None, "relacionados": []}

    ruta_proc = _resolver_ruta_inventario("ARCHIVO_INVENTARIO_PROCEDIMIENTOS", "INVENTARIO DE PROCEDIMIENTOS.xlsx")
    ruta_fmt = _resolver_ruta_inventario("ARCHIVO_INVENTARIO_FORMATOS", "INVENTARIO DE FORMATOS.xlsx")

    procs = _listar_excel_inventario_generico(ruta_proc, "PROCEDIMIENTO") if ruta_proc else []
    fmts = _listar_excel_inventario_generico(ruta_fmt, "FORMATO") if ruta_fmt else []
    todos = procs + fmts

    mapa_por_codigo: Dict[str, Dict[str, Any]] = {}
    for item in todos:
        k = _normalizar_codigo(item["codigo"])
        if k and k not in mapa_por_codigo:
            mapa_por_codigo[k] = item

    origen_info = mapa_por_codigo.get(cod_norm)
    relaciones_por_codigo: Dict[str, List[str]] = {}

    def _agregar_rel(cod_cand: str, motivo: str) -> None:
        ck = _normalizar_codigo(cod_cand)
        if not ck or ck == cod_norm:
            return
        lista = relaciones_por_codigo.setdefault(ck, [])
        if motivo not in lista:
            lista.append(motivo)

    # 1. Salientes desde el documento origen
    if origen_info:
        for ref_c in origen_info.get("referencias_codigos", []):
            _agregar_rel(ref_c, f"Referenciado por {cod_norm}")

    # 2. Entrantes (documentos que citan al origen) + 3. Formatos hijos directos
    prefijo_hijo = f"{cod_norm}-"
    for item in todos:
        ck = _normalizar_codigo(item["codigo"])
        if ck == cod_norm:
            continue
        refs_item = {_normalizar_codigo(r) for r in item.get("referencias_codigos", [])}
        if cod_norm in refs_item:
            _agregar_rel(ck, f"Referencia a {cod_norm}")
        if ck.startswith(prefijo_hijo):
            _agregar_rel(ck, f"Formato/registro hijo de {cod_norm}")

    # 4. Códigos adicionales solicitados explícitamente por el usuario
    for c_usr in (codigos_extra_usuario or []):
        ck = _normalizar_codigo(c_usr)
        if ck and ck != cod_norm and ck != "PAC-30-01":
            _agregar_rel(ck, "Incluido en alcance por el usuario")

    relacionados: List[Dict[str, Any]] = []
    for ck, motivos in relaciones_por_codigo.items():
        ficha = mapa_por_codigo.get(ck)
        if ficha:
            relacionados.append({
                "codigo": ficha["codigo"],
                "clasificacion": ficha["clasificacion"],
                "sistema": ficha["sistema"],
                "nombre_oficial": ficha["nombre_oficial"],
                "descripcion": ficha["descripcion"],
                "revision_vigente": ficha["revision_vigente"],
                "ultima_revision": ficha["ultima_revision"],
                "responsable": ficha["responsable"],
                "fuente_inventario": ficha["fuente_inventario"],
                "relacion": " · ".join(motivos),
            })
        else:
            relacionados.append({
                "codigo": ck,
                "clasificacion": "DOCUMENTO REFERENCIADO",
                "sistema": "SGC",
                "nombre_oficial": f"Documento referenciado ({ck})",
                "descripcion": "Código citado en inventario maestro o solicitud; verificar vigencia documental.",
                "revision_vigente": "N/D",
                "ultima_revision": "",
                "responsable": "SGC",
                "fuente_inventario": "Referencia cruzada",
                "relacion": " · ".join(motivos),
            })

    # Ordenar priorizando formatos hijos y luego orden alfabético
    relacionados.sort(key=lambda x: (0 if "hijo" in x["relacion"].lower() else 1, x["codigo"]))

    return {
        "codigo_origen": cod_norm,
        "origen": origen_info,
        "relacionados": relacionados,
    }


def inspeccionar_mapeo_plantilla(
    ruta_plantilla: str,
    ruta_reglas: str,
    campos_manuales: Optional[List[str]] = None,
) -> List[Dict[str, str]]:
    """
    Cruza en tiempo real las coordenadas reales de una plantilla OpenXML (.xlsx / .docx)
    con su diccionario JSON de reglas de llenado para mostrar la matriz exacta de mapeo.
    """
    manuales_set = {c.strip().lower() for c in (campos_manuales or []) if c}
    playbook = cargar_playbook_reglas(ruta_reglas) if (ruta_reglas and os.path.isfile(ruta_reglas)) else {}
    reglas_dict: Dict[str, str] = dict(playbook.get("campos") or {})

    norm_a_original = {
        re.sub(r'[\s"\'_]', '', k.lower()): k for k in reglas_dict.keys()
    }
    coordenadas_por_campo: Dict[str, Dict[str, str]] = {}
    filas_extra: List[Dict[str, str]] = []

    ruta_pl_str = ruta_plantilla or ""
    if ruta_pl_str and os.path.isfile(ruta_pl_str) and ruta_pl_str.lower().endswith(".xlsx"):
        try:
            wb = openpyxl.load_workbook(ruta_pl_str, data_only=False)
        except Exception as err:
            print(f"[consultor_inventarios] Aviso al inspeccionar plantilla '{ruta_pl_str}': {err}")
            wb = None
        if wb is not None:
            try:
                hoja = wb["Hoja"] if "Hoja" in wb.sheetnames else wb.active
                nombre_hoja = hoja.title
                formulas_firma = []
                for r in range(1, hoja.max_row + 1):
                    for c in range(1, hoja.max_column + 1):
                        cell = hoja.cell(row=r, column=c)
                        val = cell.value
                        if not isinstance(val, str):
                            continue
                        if val.startswith("=") and "Fecha" in val:
                            formulas_firma.append(cell.coordinate)
                            continue
                        clave_celda = re.sub(r'[\s"\'_]', '', val.lower())
                        if clave_celda in norm_a_original:
                            campo_orig = norm_a_original[clave_celda]
                            coord = f"{nombre_hoja}!{cell.coordinate}"
                            encabezado_sup = ""
                            if r > 1:
                                val_sup = hoja.cell(row=r - 1, column=c).value
                                if isinstance(val_sup, str) and val_sup.strip():
                                    encabezado_sup = re.sub(r'\s+', ' ', val_sup).strip()
                            coordenadas_por_campo[campo_orig] = {
                                "celda": coord,
                                "etiqueta_plantilla": encabezado_sup,
                            }

                if formulas_firma:
                    rango_f = f"{nombre_hoja}!{formulas_firma[0]}:{formulas_firma[-1]}"
                    filas_extra.append({
                        "celda": rango_f,
                        "campo": "bloque_firmas_autografas",
                        "etiqueta": "Bloques de Firmas Autógrafas y Fechas (=IF)",
                        "regla": "Fórmulas y celdas protegidas para firmas autógrafas de responsables SGC.",
                        "agente": "Sistema Base OpenXML",
                        "estado": "Bloque Protegido",
                        "es_manual": "true",
                    })
            finally:
                wb.close()
    elif ruta_pl_str and os.path.isfile(ruta_pl_str) and ruta_pl_str.lower().endswith(".docx"):
        try:
            from docx import Document

            doc_w = Document(ruta_pl_str)
            bloques_texto: List[str] = [p.text for p in doc_w.paragraphs if p.text]

            def _extraer_tablas(tablas) -> None:
                for tbl in tablas:
                    for row in tbl.rows:
                        for cell in row.cells:
                            if cell.text:
                                bloques_texto.append(cell.text)
                            if cell.tables:
                                _extraer_tablas(cell.tables)

            _extraer_tablas(doc_w.tables)
            for sec in doc_w.sections:
                for hdr_ftr in (sec.header, sec.footer):
                    bloques_texto.extend(p.text for p in hdr_ftr.paragraphs if p.text)
                    _extraer_tablas(hdr_ftr.tables)

            texto_word = "\n".join(bloques_texto)
            for campo in reglas_dict.keys():
                patron_w = re.compile(
                    rf"\{{\{{\s*{re.escape(campo)}\s*\}}\}}|\[{re.escape(campo)}\]",
                    re.IGNORECASE,
                )
                if patron_w.search(texto_word):
                    coordenadas_por_campo[campo] = {
                        "celda": f"Word {{{{ {campo} }}}}",
                        "etiqueta_plantilla": campo.replace("_", " ").title(),
                    }
        except Exception as err:
            print(f"[consultor_inventarios] Aviso al inspeccionar plantilla Word '{ruta_pl_str}': {err}")

    def _inferir_agente(campo: str, desc: str, es_manual: bool) -> str:
        if es_manual:
            return "Reserva Firma Manual"
        cl = campo.lower()
        dl = desc.lower()
        if "cambio_propuesto" in cl or "folio" in cl or "clasifica" in dl:
            return "Agente Coordinador"
        if "fecha" in cl or "responsab" in cl or "lista maestra" in dl:
            return "Agente Capturista + RAG"
        if "riesgo" in cl or "efecto" in cl or "integridad" in cl or "norma" in cl:
            return "Agente Auditor + Redactor"
        return "Agente Redactor Técnico"

    resultado_matriz: List[Dict[str, str]] = []
    for campo, regla in reglas_dict.items():
        regla_str = str(regla or "")
        es_manual = (
            campo.strip().lower() in manuales_set
            or "dejar vacío" in regla_str.lower()
            or "dejar vacio" in regla_str.lower()
            or "espacio reservado" in regla_str.lower()
        )
        info_coord = coordenadas_por_campo.get(campo, {})
        celda = info_coord.get("celda") or "Mapeo JSON"
        etiqueta = info_coord.get("etiqueta_plantilla") or campo.replace("_", " ").title()
        regla_resumen = regla_str if len(regla_str) <= 165 else regla_str[:162] + "..."

        resultado_matriz.append({
            "celda": celda,
            "campo": campo,
            "etiqueta": etiqueta,
            "regla": regla_resumen,
            "agente": _inferir_agente(campo, regla_str, es_manual),
            "estado": "Espacio Firma Manual" if es_manual else "100% Enlazado",
            "es_manual": "true" if es_manual else "false",
        })

    resultado_matriz.extend(filas_extra)
    return resultado_matriz
