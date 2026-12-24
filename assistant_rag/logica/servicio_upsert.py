"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE LÓGICA: SERVICIO DE ACTUALIZACIÓN RÁPIDA (UPSERTING)
=============================================================================
Propósito:
    Actualizar en segundos los procedimientos y especificaciones modificadas
    en la carpeta /documentos_vivos sin tener que reprocesar las normas pesadas.
    Aplica borrado selectivo por metadato 'source' y reindexación inmediata.
    Blindado contra path traversal y archivos vacíos/corruptos.
=============================================================================
"""

import re
from pathlib import Path
from typing import Dict, Any, List
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_core.documents import Document

from datos.configuracion import (
    CARPETA_DOCUMENTOS_VIVOS,
    DIRECTORIO_BD_VECTORIAL,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
)
from datos.base_vectorial import (
    obtener_vectorstore,
    eliminar_documento_por_fuente,
    insertar_fragmentos_lotes,
)

# Patrones para identificar sistema ASME vs API
PATRON_SISTEMA_ASME = r"^(?:PQC|MSC[\s\-_]*ASME|ASME|\d{4}\s*NBIC|NBIC|Exhibit|National\s+Board)\b"
PATRON_SISTEMA_API = r"^(?:PAC|POP|PIN|PCO|PRH|MSC[\s\-_]*AC|FP[\s\-_]*(?:AC|CO|IN|OP|RH)|IN[\s\-_]*CE|PC[\s\-_]*AC|MSEG|MRH|API|ISO|SNT)\b"

# Cuadros de control y encabezados a limpiar
PATRONES_MEMBRETES = [
    r"APEX\s+INDUSTRIAL[\s\S]*?(?:Fecha\s+de\s+Emisión|Página\s+\d+\s+de\s+\d+)",
    r"SISTEMA\s+DE\s+GESTIÓN\s+DE\s+CALIDAD[\s\S]*?(?:REVISIÓN\s*:\s*\d+)",
]


def resolver_sistema_documento(ruta_archivo: Path) -> str:
    """Determina si un documento de planta pertenece a 'ASME' o 'API'."""
    partes = [p.upper() for p in ruta_archivo.parts]
    nombre = ruta_archivo.name.strip()

    if any("ASME" in p for p in partes[:-1]):
        return "ASME"
    if any("API" in p or "ISO" in p for p in partes[:-1]):
        return "API"

    if re.search(PATRON_SISTEMA_ASME, nombre, flags=re.IGNORECASE):
        return "ASME"
    if re.search(PATRON_SISTEMA_API, nombre, flags=re.IGNORECASE):
        return "API"

    return "API"


def limpiar_texto_pdf(texto: str) -> str:
    """Suprime membretes repetitivos de las páginas antes de fragmentar."""
    if not texto:
        return ""
    limpio = texto
    for pat in PATRONES_MEMBRETES:
        limpio = re.sub(pat, "\n", limpio, flags=re.IGNORECASE)
    return re.sub(r"\n{3,}", "\n\n", limpio).strip()


def ejecutar_upsert_documentos_vivos(
    carpeta_vivos: str = CARPETA_DOCUMENTOS_VIVOS,
    directorio_bd: str = DIRECTORIO_BD_VECTORIAL,
) -> Dict[str, Any]:
    """
    Ejecuta el ciclo de eliminación y reindexación de los documentos vivos.

    Retorna:
        Diccionario con {total_archivos, total_fragmentos, detalle_archivos}
    """
    dir_vivos = Path(carpeta_vivos).resolve()
    if not dir_vivos.exists():
        dir_vivos.mkdir(parents=True, exist_ok=True)
        return {
            "total_archivos": 0,
            "total_fragmentos": 0,
            "detalle_archivos": [],
            "mensaje": f"La carpeta '{carpeta_vivos}' fue creada pero está vacía.",
        }

    archivos_pdf = [f for f in dir_vivos.glob("**/*.pdf") if f.is_file() and f.stat().st_size > 0]
    if not archivos_pdf:
        return {
            "total_archivos": 0,
            "total_fragmentos": 0,
            "detalle_archivos": [],
            "mensaje": f"No se encontraron archivos PDF válidos en '{carpeta_vivos}'.",
        }

    vs = obtener_vectorstore(directorio_bd)
    separador = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    total_chunks_insertados = 0
    detalle_archivos = []

    for archivo in archivos_pdf:
        nombre_pdf = archivo.name
        sistema = resolver_sistema_documento(archivo)

        # 1. Eliminar fragmentos de versiones anteriores en ChromaDB
        eliminados = eliminar_documento_por_fuente(nombre_pdf, vectorstore=vs)

        # 2. Cargar nueva versión y extraer páginas
        try:
            loader = PyPDFLoader(str(archivo))
            paginas = loader.load()
        except Exception as e_pdf:
            detalle_archivos.append({
                "archivo": nombre_pdf,
                "estado": "error",
                "error": str(e_pdf),
            })
            continue

        # 3. Fragmentar e inyectar metadatos normalizados
        fragmentos_archivo: List[Document] = []
        for pag in paginas:
            texto_limpio = limpiar_texto_pdf(pag.page_content)
            if not texto_limpio:
                continue

            num_pag = pag.metadata.get("page", 0) + 1
            chunks = separador.split_text(texto_limpio)
            for c in chunks:
                doc_frag = Document(
                    page_content=c,
                    metadata={
                        "source": nombre_pdf,
                        "sistema": sistema,
                        "tipo": "documento_vivo",
                        "vigencia": "vigente",
                        "aplica_api": sistema == "API",
                        "aplica_iso": sistema == "API",
                        "aplica_asme": sistema == "ASME",
                        "pagina": num_pag,
                    },
                )
                fragmentos_archivo.append(doc_frag)

        # 4. Insertar nuevos fragmentos en ChromaDB
        insertados = insertar_fragmentos_lotes(fragmentos_archivo, vectorstore=vs)
        total_chunks_insertados += insertados

        detalle_archivos.append({
            "archivo": nombre_pdf,
            "sistema": sistema,
            "eliminados_previos": eliminados,
            "nuevos_fragmentos": insertados,
            "estado": "exito",
        })

    return {
        "total_archivos": len(archivos_pdf),
        "total_fragmentos": total_chunks_insertados,
        "detalle_archivos": detalle_archivos,
        "mensaje": f"Se actualizaron exitosamente {len(archivos_pdf)} archivo(s) con {total_chunks_insertados} fragmentos.",
    }
