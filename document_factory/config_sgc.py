"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO COMPARTIDO: CONFIGURACIÓN CANÓNICA, SEGURIDAD Y UTILIDADES SIN UI
=============================================================================
Fuente única de verdad sin dependencia de Streamlit para:
  - Rutas oficiales de la Fábrica de Documentos SGC
  - Niveles de Inteligencia SGC y sanitización de nombres internos de motor
  - Normalización de entornos normativos (API_ISO / ASME)
  - Validación anti-Path-Traversal (`es_ruta_segura`) y tipos MIME
  - Protección contra Formula Injection en Excel (`sanitizar_valor_celda_excel`)
  - Escritura atómica de archivos JSON (`escribir_json_atomico`)
=============================================================================
"""

import os
import re
import json
import tempfile
from typing import Any, Dict, Iterable, List, Optional

# =============================================================================
# RUTAS CANÓNICAS DE LA FÁBRICA DE DOCUMENTOS SGC
# =============================================================================
DIRECTORIO_PROYECTO: str = os.path.dirname(os.path.abspath(__file__))
CARPETA_FABRICA: str = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos")
CARPETA_DOCS_GENERADOS: str = os.path.join(CARPETA_FABRICA, "Documentos_Generados")
CARPETA_BITACORAS: str = os.path.join(CARPETA_FABRICA, "Bitacoras_Auditoria")
CARPETA_PLANTILLAS: str = os.path.join(CARPETA_FABRICA, "Plantillas_Vacias")
CARPETA_REGLAS: str = os.path.join(CARPETA_FABRICA, "Reglas_Llenado")
RUTA_CATALOGO_JSON: str = os.path.join(CARPETA_FABRICA, "catalogo_formatos.json")

# =============================================================================
# NIVELES DE INTELIGENCIA SGC (FUENTE ÚNICA PARA BACKEND Y FRONTEND)
# =============================================================================
NIVELES_INTELIGENCIA_SGC: Dict[str, str] = {
    "⚡ Nivel 1 · Ágil (Rápido)": "gemini-3.1-flash-lite",
    "⚙️ Nivel 2 · Estándar (Equilibrado)": "gemini-3.5-flash-lite",
    "🧠 Nivel 3 · Avanzado (Análisis Profundo)": "gemini-3.5-flash",
    "🏆 Nivel 4 · Máxima Inteligencia (Auditor Senior)": "gemini-3.8-flash",
}

NIVEL_INTELIGENCIA_DEFAULT: str = "⚙️ Nivel 2 · Estándar (Equilibrado)"

_ETIQUETA_POR_MODELO_INTERNO: Dict[str, str] = {
    v.lower(): k for k, v in NIVELES_INTELIGENCIA_SGC.items()
}
_ETIQUETA_POR_MODELO_INTERNO["gemini-flash-lite-latest"] = "⚡ Nivel 1 · Ágil (Rápido)"

_PATRON_MOTOR_EXTERNO = re.compile(
    r"\b(?:gemini(?:-[a-z0-9.]+)*|chromadb|chroma\s*db|paraphrase-multilingual-minilm-l12-v2)\b",
    re.IGNORECASE,
)


def etiqueta_nivel_inteligencia(
    modelo_interno: Optional[str],
    con_emoji: bool = True,
) -> str:
    """Traduce cualquier identificador interno de motor a su nivel de inteligencia SGC."""
    clave = (modelo_interno or "").strip().lower()
    if clave in _ETIQUETA_POR_MODELO_INTERNO:
        etq = _ETIQUETA_POR_MODELO_INTERNO[clave]
    elif clave in {k.lower() for k in NIVELES_INTELIGENCIA_SGC.keys()}:
        etq = str(modelo_interno)
    else:
        etq = NIVEL_INTELIGENCIA_DEFAULT

    if not con_emoji:
        etq = re.sub(r"^[^\w]+", "", etq).strip()
    return etq


def sanitizar_referencias_motor(texto: str) -> str:
    """Oculta en textos históricos cualquier mención a identificadores de motores externos."""
    if not texto:
        return ""
    return _PATRON_MOTOR_EXTERNO.sub("Motor Cognitivo SGC", texto)


def normalizar_entornos_normativos(
    *listas_entornos: Optional[Iterable[str]],
    default: str = "API_ISO",
) -> List[str]:
    """Combina y deduplica entornos normativos solicitados ('API_ISO', 'ASME')."""
    entornos: List[str] = []
    for lista in listas_entornos:
        if not lista:
            continue
        if isinstance(lista, str):
            lista = [lista]
        for ent in lista:
            e_up = str(ent or "").strip().upper()
            if "ASME" in e_up and "ASME" not in entornos:
                entornos.append("ASME")
            elif ("API" in e_up or "ISO" in e_up) and "API_ISO" not in entornos:
                entornos.append("API_ISO")
    return entornos or [default]


def es_ruta_segura(ruta: str, directorio_permitido: str) -> bool:
    """Valida contra Path Traversal que la ruta pertenezca al directorio autorizado y sea archivo."""
    try:
        if not ruta or not directorio_permitido:
            return False
        real_ruta = os.path.realpath(ruta)
        real_dir = os.path.realpath(directorio_permitido)
        return os.path.commonpath([real_ruta, real_dir]) == real_dir and os.path.isfile(real_ruta)
    except Exception:
        return False


def mime_por_extension(ruta: str) -> str:
    """Devuelve el tipo MIME oficial para archivos Office OpenXML o binario genérico."""
    ext = os.path.splitext(ruta or "")[1].lower()
    if ext == ".xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if ext == ".docx":
        return "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return "application/octet-stream"


def sanitizar_valor_celda_excel(valor: Any) -> Any:
    """
    Evita que texto generado por LLM o usuario que inicie con '=' sea interpretado
    por Excel/openpyxl como una fórmula (#NAME? / Formula Injection).
    """
    if isinstance(valor, str) and valor.lstrip().startswith("="):
        return "'" + valor
    return valor


def escribir_json_atomico(ruta: str, datos: Any) -> None:
    """
    Escribe un archivo JSON de forma atómica (archivo temporal en el mismo directorio
    + `os.replace`) para prevenir corrupción parcial ante cierres abruptos o concurrencia.
    """
    carpeta = os.path.dirname(os.path.abspath(ruta))
    os.makedirs(carpeta, exist_ok=True)
    fd, ruta_tmp = tempfile.mkstemp(prefix=".sgc_tmp_", suffix=".json", dir=carpeta)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
        os.replace(ruta_tmp, ruta)
    except Exception:
        try:
            if os.path.exists(ruta_tmp):
                os.remove(ruta_tmp)
        except OSError:
            pass
        raise
