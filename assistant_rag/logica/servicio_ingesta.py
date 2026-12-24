"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE LÓGICA: SERVICIO DE INGESTA INCREMENTAL DE DOCUMENTOS
=============================================================================
Propósito:
    Escanear carpetas normativas (/normas y /procedimientos), comparar contra
    los archivos ya indexados en ChromaDB y procesar de forma incremental solo
    los archivos nuevos o pendientes, excluyendo subcarpetas como WPS.
    Blindado contra archivos corruptos y fallos de lectura individuales.
=============================================================================
"""

from pathlib import Path
from typing import Dict, Any, List
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document

from datos.configuracion import (
    DIRECTORIO_BD_VECTORIAL,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
)
from datos.base_vectorial import (
    obtener_vectorstore,
    obtener_catalogo_fuentes_bd,
    insertar_fragmentos_lotes,
)
from logica.servicio_upsert import (
    resolver_sistema_documento,
    limpiar_texto_pdf,
)

CONFIGURACION_RUTAS_INGESTA = [
    {
        "nombre": "Normas Oficiales API / ISO",
        "ruta": "normas/consulta APIQ1-5L-ISO9001",
        "sistema": "API",
        "tipo": "norma",
        "recursivo": True,
        "excluir": [],
    },
    {
        "nombre": "Normas y Códigos ASME",
        "ruta": "normas/consulta asme",
        "sistema": "ASME",
        "tipo": "norma",
        "recursivo": True,
        "excluir": [],
    },
    {
        "nombre": "Soporte Normativo y NDT",
        "ruta": "normas/Consulta de soporte normativo",
        "sistema": "API",
        "tipo": "soporte_normativo",
        "recursivo": True,
        "excluir": [],
    },
    {
        "nombre": "Manuales de Calidad (Raíz)",
        "ruta": "procedimientos",
        "sistema": "API",
        "tipo": "manual_calidad",
        "recursivo": False,
        "excluir": ["WPS", "wps", "DPS", "dps", "FORMATOS", "formatos", "SISTEMA API", "SISTEMA ASME", "FLUJO DE PROCESOS"],
    },
    {
        "nombre": "Procedimientos Sistema API",
        "ruta": "procedimientos/SISTEMA API",
        "sistema": "API",
        "tipo": "procedimiento",
        "recursivo": True,
        "excluir": ["WPS", "wps"],
    },
    {
        "nombre": "Procedimientos Sistema ASME",
        "ruta": "procedimientos/SISTEMA ASME",
        "sistema": "ASME",
        "tipo": "procedimiento",
        "recursivo": True,
        "excluir": ["WPS", "wps"],
    },
    {
        "nombre": "Flujo de Procesos",
        "ruta": "procedimientos/FLUJO DE PROCESOS",
        "sistema": "API",
        "tipo": "flujo",
        "recursivo": True,
        "excluir": ["WPS", "wps"],
    },
    {
        "nombre": "Especificaciones de Soldadura (WPS/PQR)",
        "ruta": "procedimientos/WPS",
        "sistema": "ASME",
        "tipo": "wps",
        "recursivo": True,
        "excluir": [],
    },
    {
        "nombre": "Descripciones de Puesto (DPS)",
        "ruta": "procedimientos/DPS",
        "sistema": "API",
        "tipo": "dps",
        "recursivo": True,
        "excluir": [],
    },
    {
        "nombre": "Formatos y Registros SGC",
        "ruta": "procedimientos/FORMATOS",
        "sistema": "API",
        "tipo": "formato",
        "recursivo": True,
        "excluir": [],
    },
]


def obtener_archivos_carpeta(config_ruta: Dict[str, Any]) -> List[Path]:
    """Obtiene archivos PDF respetando filtros de exclusión."""
    directorio = Path(config_ruta["ruta"])
    if not directorio.exists():
        return []

    patron = "**/*.pdf" if config_ruta.get("recursivo", False) else "*.pdf"
    archivos = []
    for f in directorio.glob(patron):
        partes = [p.lower() for p in f.parts]
        excluido = any(exc.lower() in partes for exc in config_ruta.get("excluir", []))
        if not excluido and f.is_file() and f.stat().st_size > 0:
            archivos.append(f)
    return archivos


def ejecutar_ingesta_incremental(directorio_bd: str = DIRECTORIO_BD_VECTORIAL) -> Dict[str, Any]:
    """
    Ejecuta el pipeline de ingesta omitiendo los documentos que ya están en ChromaDB.

    Retorna:
        Resumen del procesamiento.
    """
    vs = obtener_vectorstore(directorio_bd)
    fuentes_indexadas = set(obtener_catalogo_fuentes_bd(directorio_bd, vs))

    archivos_pendientes = []
    for conf in CONFIGURACION_RUTAS_INGESTA:
        pdfs = obtener_archivos_carpeta(conf)
        for pdf in pdfs:
            if pdf.name not in fuentes_indexadas:
                sistema = resolver_sistema_documento(pdf) if conf["sistema"] == "AUTO" else conf["sistema"]
                archivos_pendientes.append({
                    "path": pdf,
                    "sistema": sistema,
                    "tipo": conf["tipo"],
                })

    if not archivos_pendientes:
        return {
            "archivos_nuevos": 0,
            "fragmentos_insertados": 0,
            "mensaje": "Todos los documentos ya se encuentran indexados en ChromaDB.",
        }

    separador = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    total_chunks = 0
    for item in archivos_pendientes:
        ruta = item["path"]
        sistema = item["sistema"]
        tipo = item["tipo"]

        try:
            loader = PyPDFLoader(str(ruta))
            paginas = loader.load()
            docs_a_insertar = []
            for pag in paginas:
                texto_limpio = limpiar_texto_pdf(pag.page_content)
                if not texto_limpio:
                    continue
                num_pag = pag.metadata.get("page", 0) + 1
                for c in separador.split_text(texto_limpio):
                    docs_a_insertar.append(
                        Document(
                            page_content=c,
                            metadata={
                                "source": ruta.name,
                                "sistema": sistema,
                                "tipo": tipo,
                                "vigencia": "vigente",
                                "aplica_api": sistema == "API" or tipo == "dps",
                                "aplica_iso": sistema == "API" or tipo == "dps",
                                "aplica_asme": sistema == "ASME" or tipo == "dps",
                                "pagina": num_pag,
                            },
                        )
                    )
            insertados = insertar_fragmentos_lotes(docs_a_insertar, vectorstore=vs)
            total_chunks += insertados
        except Exception:
            pass

    return {
        "archivos_nuevos": len(archivos_pendientes),
        "fragmentos_insertados": total_chunks,
        "mensaje": f"Se indexaron {len(archivos_pendientes)} archivos nuevos con {total_chunks} fragmentos.",
    }
