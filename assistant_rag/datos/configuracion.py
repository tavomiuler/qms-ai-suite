"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE DATOS: CONFIGURACIÓN GLOBAL Y CONSTANTES
=============================================================================
Propósito:
    Centralizar rutas de almacenamiento, modelos de IA, umbrales de búsqueda,
    etiquetas de entornos normativos y filtros de metadatos.
    Carga dinámicamente desde el archivo .env para evitar rutas o parámetros fijos.
=============================================================================
"""

import os
from typing import Dict, Any, List
from dotenv import load_dotenv

# Cargar variables de entorno locales
load_dotenv(override=True)

# =============================================================================
# === RUTAS DE ALMACENAMIENTO Y ARCHIVOS ===
# =============================================================================
DIRECTORIO_BD_VECTORIAL: str = os.getenv("DIRECTORIO_BD_VECTORIAL", "./bd_vectorial")
RUTA_SQLITE_CHROMA: str = os.getenv(
    "RUTA_SQLITE_CHROMA", os.path.join(DIRECTORIO_BD_VECTORIAL, "chroma.sqlite3")
)

CARPETA_DOCUMENTOS_VIVOS: str = os.getenv("CARPETA_DOCUMENTOS_VIVOS", "./documentos_vivos")
CARPETA_NORMAS: str = os.getenv("CARPETA_NORMAS", "./normas")
CARPETA_PROCEDIMIENTOS: str = os.getenv("CARPETA_PROCEDIMIENTOS", "./procedimientos")

LOGO_PATH: str = os.getenv("LOGO_PATH", "logo_empresa.png")

# Archivos Excel del Sistema de Gestión de Calidad
ARCHIVO_MATRIZ_ISO: str = os.getenv("ARCHIVO_MATRIZ_ISO", "MATRIS DE CUMPLIMIENTO ISO9001.xlsx")
ARCHIVO_MATRIZ_API: str = os.getenv("ARCHIVO_MATRIZ_API", "MATRIS DE CUMPLIMIENTO APIQ1-5L.xlsx")
ARCHIVO_INVENTARIO_PROCEDIMIENTOS: str = os.getenv(
    "ARCHIVO_INVENTARIO_PROCEDIMIENTOS", "INVENTARIO DE PROCEDIMIENTOS.xlsx"
)
ARCHIVO_INVENTARIO_FORMATOS: str = os.getenv(
    "ARCHIVO_INVENTARIO_FORMATOS", "INVENTARIO DE FORMATOS.xlsx"
)

ARCHIVOS_MATRICES: Dict[str, str] = {
    "Matriz de Cumplimiento ISO 9001": ARCHIVO_MATRIZ_ISO,
    "Matriz de Cumplimiento API Q1 / 5L": ARCHIVO_MATRIZ_API,
}

ARCHIVOS_INVENTARIOS: Dict[str, str] = {
    "Inventario Maestro de Procedimientos": ARCHIVO_INVENTARIO_PROCEDIMIENTOS,
    "Inventario Maestro de Formatos": ARCHIVO_INVENTARIO_FORMATOS,
}

RUTA_INVENTARIO_PROCEDIMIENTOS_XLSX: str = ARCHIVO_INVENTARIO_PROCEDIMIENTOS

# =============================================================================
# === PARÁMETROS DE MODELOS IA Y PROCESAMIENTO ===
# =============================================================================
# Modelo local de HuggingFace para embeddings de 384 dimensiones en CPU
MODELO_EMBEDDINGS_LOCAL: str = os.getenv(
    "MODELO_EMBEDDINGS_LOCAL",
    "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
)

# Modelos Google Gemini (SDK google-genai)
MODELO_LLM: str = os.getenv("MODELO_LLM", "gemini-3.5-flash")
MODELO_FALLBACK: str = os.getenv("MODELO_FALLBACK", "gemini-3.5-flash-lite")

# Temperatura determinista para auditoría rigurosa
try:
    TEMPERATURA_AUDITOR: float = float(os.getenv("TEMPERATURA_AUDITOR", "0.1"))
except ValueError:
    TEMPERATURA_AUDITOR = 0.1

# Reintentos y pausas ante saturación temporal (HTTP 503 / 429)
try:
    MAX_REINTENTOS_API: int = int(os.getenv("MAX_REINTENTOS_API", "2"))
except ValueError:
    MAX_REINTENTOS_API = 2

try:
    TIEMPO_BASE_ESPERA_SEG: float = float(os.getenv("TIEMPO_BASE_ESPERA_SEG", "1.0"))
except ValueError:
    TIEMPO_BASE_ESPERA_SEG = 1.0

# Límites de recuperación vectorial (Top-K)
try:
    TOP_K_MIN: int = int(os.getenv("TOP_K_MIN", "4"))
except ValueError:
    TOP_K_MIN = 4

try:
    TOP_K_MAX: int = int(os.getenv("TOP_K_MAX", "16"))
except ValueError:
    TOP_K_MAX = 16

try:
    TOP_K_DEFAULT: int = int(os.getenv("TOP_K_DEFAULT", "16"))
except ValueError:
    TOP_K_DEFAULT = 16

# Memoria conversacional: últimos turnos de diálogo
try:
    TURNOS_MEMORIA_DEFAULT: int = int(os.getenv("TURNOS_MEMORIA_DEFAULT", "2"))
except ValueError:
    TURNOS_MEMORIA_DEFAULT = 2

# Longitud máxima permitida de consulta del usuario (Blindaje contra buffer/DoS)
try:
    MAX_LONGITUD_CONSULTA: int = int(os.getenv("MAX_LONGITUD_CONSULTA", "2500"))
except ValueError:
    MAX_LONGITUD_CONSULTA = 2500

# Parámetros de particionado de texto (chunking)
CHUNK_SIZE: int = 1000
CHUNK_OVERLAP: int = 200

# =============================================================================
# === ENTORNOS NORMATIVOS Y FILTROS METADATOS ===
# =============================================================================
ENTORNO_ASME: str = "ASME_FABRICACION"
ENTORNO_API_ISO: str = "API_ISO_OPERATIVOS"
ENTORNO_DEFAULT: str = ENTORNO_API_ISO

ETIQUETA_ENTORNO_ASME: str = "🔴 Entorno ASME y Procedimientos de Fabricación"
ETIQUETA_ENTORNO_API_ISO: str = "🔵 Entorno API Q1, ISO 9001 y Procedimientos Operativos"

OPCIONES_ENTORNO_NORMATIVO: Dict[str, str] = {
    ETIQUETA_ENTORNO_ASME: ENTORNO_ASME,
    ETIQUETA_ENTORNO_API_ISO: ENTORNO_API_ISO,
}

MAPA_ALIAS_ENTORNO: Dict[str, str] = {
    "ASME": ENTORNO_ASME,
    "ASME_FABRICACION": ENTORNO_ASME,
    "API": ENTORNO_API_ISO,
    "ISO": ENTORNO_API_ISO,
    "API_ISO_OPERATIVOS": ENTORNO_API_ISO,
}

# Filtros obligatorios de ChromaDB para aislar los entornos soportando documentos multi-norma
FILTROS_ENTORNO_CHROMA: Dict[str, Dict[str, Any]] = {
    ENTORNO_ASME: {
        "$and": [
            {"aplica_asme": True},
            {"vigencia": {"$ne": "obsoleto"}},
        ]
    },
    ENTORNO_API_ISO: {
        "$and": [
            {"aplica_api": True},
            {"vigencia": {"$ne": "obsoleto"}},
        ]
    },
}

# Consultas rápidas sugeridas en la interfaz por entorno
CONSULTAS_SUGERIDAS_POR_ENTORNO: Dict[str, List[str]] = {
    ENTORNO_ASME: [
        "Consultar criterios de aceptación de inspección visual en norma ASME",
        "¿Cuáles son los requisitos para pruebas hidrostáticas en recipientes a presión?",
        "¿Qué procedimientos aplican para el control de soldadura y materiales en el Sistema ASME?",
        "Requisitos de ensayos no destructivos (NDT) aplicables a fabricación ASME",
    ],
    ENTORNO_API_ISO: [
        "¿Cuáles son los requisitos de calibración de equipos según ISO 9001 y API Q1?",
        "¿Cómo se realiza el control y distribución de documentos según PAC-02?",
        "¿Cuál es el procedimiento de control de producto no conforme y acciones correctivas?",
        "¿Cómo se gestionan las auditorías internas y la revisión por la dirección en el SGC?",
    ],
}
