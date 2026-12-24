"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE DATOS: GESTOR DE BASE DE DATOS VECTORIAL (CHROMADB / SQLITE)
=============================================================================
Propósito:
    Abstraer y unificar todas las operaciones sobre ChromaDB local:
    - Inicialización de embeddings locales en memoria RAM (CPU, 0s latencia).
    - Consultas por similitud con filtrado de metadatos y validación de Top-K.
    - Lectura del catálogo de fuentes indexadas mediante consultas SQL 100%
      parametrizadas protegidas contra inyección.
    - Eliminación dirigida de documentos sanitizando rutas contra path traversal.
    - Inserción segura por lotes para evitar saturación de variables SQLite.
=============================================================================
"""

import os
import sqlite3
from typing import Dict, Any, List, Optional
from langchain_chroma import Chroma
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.documents import Document

from datos.configuracion import (
    DIRECTORIO_BD_VECTORIAL,
    MODELO_EMBEDDINGS_LOCAL,
)

# Caché singleton en memoria RAM para acelerar consultas recurrentes
_CACHE_EMBEDDINGS: Optional[HuggingFaceEmbeddings] = None
_CACHE_VECTORSTORE: Dict[str, Chroma] = {}
_CACHE_CATALOGO_FUENTES: Optional[List[str]] = None


def obtener_embeddings_locales() -> HuggingFaceEmbeddings:
    """
    Retorna la instancia del modelo de embeddings local HuggingFace en memoria.
    Configurado con 'local_files_only: True' para garantizar ejecución sin conexión.
    """
    global _CACHE_EMBEDDINGS
    if _CACHE_EMBEDDINGS is None:
        _CACHE_EMBEDDINGS = HuggingFaceEmbeddings(
            model_name=MODELO_EMBEDDINGS_LOCAL,
            model_kwargs={"local_files_only": True},
            encode_kwargs={"normalize_embeddings": False},
        )
    return _CACHE_EMBEDDINGS


def obtener_vectorstore(directorio_bd: str = DIRECTORIO_BD_VECTORIAL) -> Chroma:
    """
    Conecta y cachea la base de datos vectorial ChromaDB local.

    Parámetros:
        directorio_bd: Ruta al directorio de ChromaDB en disco.

    Retorna:
        Instancia activa de LangChain Chroma.
    """
    global _CACHE_VECTORSTORE

    if not os.path.exists(directorio_bd):
        raise FileNotFoundError(
            f"[base_vectorial] La base de datos vectorial no existe en '{directorio_bd}'. "
            "Ejecuta el servicio de ingesta para inicializarla."
        )

    clave_dir = os.path.abspath(directorio_bd)
    if clave_dir in _CACHE_VECTORSTORE:
        return _CACHE_VECTORSTORE[clave_dir]

    embeddings = obtener_embeddings_locales()
    vectorstore = Chroma(
        persist_directory=directorio_bd,
        embedding_function=embeddings,
    )
    _CACHE_VECTORSTORE[clave_dir] = vectorstore
    return vectorstore


def limpiar_cache_fuentes():
    """Invalida la caché del catálogo de fuentes para forzar una nueva lectura."""
    global _CACHE_CATALOGO_FUENTES
    _CACHE_CATALOGO_FUENTES = None


def obtener_catalogo_fuentes_bd(
    directorio_bd: str = DIRECTORIO_BD_VECTORIAL,
    vectorstore: Optional[Chroma] = None,
) -> List[str]:
    """
    Obtiene la lista única de nombres de archivo ('source') VIGENTES en ChromaDB.
    Ejecuta una consulta SQL 100% parametrizada (con '?') blindada contra inyecciones.
    """
    global _CACHE_CATALOGO_FUENTES
    if _CACHE_CATALOGO_FUENTES is not None:
        return _CACHE_CATALOGO_FUENTES

    ruta_sqlite = os.path.join(directorio_bd, "chroma.sqlite3")
    res_fuentes: List[str] = []

    if os.path.exists(ruta_sqlite):
        try:
            with sqlite3.connect(ruta_sqlite) as conn:
                cur = conn.cursor()
                # Consulta parametrizada obligatoria
                query_sql = """
                    SELECT DISTINCT s.string_value
                    FROM embedding_metadata s
                    LEFT JOIN embedding_metadata v ON s.id = v.id AND v.key = ?
                    WHERE s.key = ?
                      AND s.string_value IS NOT NULL
                      AND (v.string_value IS NULL OR v.string_value != ?)
                """
                cur.execute(query_sql, ("vigencia", "source", "obsoleto"))
                res_fuentes = [fila[0] for fila in cur.fetchall() if fila[0]]
        except Exception:
            pass

    # Respaldo paginado a través de la API de ChromaDB si SQLite directo no responde
    if not res_fuentes:
        try:
            vs = vectorstore or obtener_vectorstore(directorio_bd)
            col = vs._collection
            total = col.count()
            paso = 2500
            fuentes_set = set()
            for offset in range(0, total + paso, paso):
                res = col.get(limit=paso, offset=offset, include=["metadatas"])
                for m in res.get("metadatas", []):
                    if m and "source" in m:
                        fuentes_set.add(m["source"])
            res_fuentes = sorted(fuentes_set)
        except Exception:
            pass

    _CACHE_CATALOGO_FUENTES = res_fuentes
    return res_fuentes


def eliminar_documento_por_fuente(
    nombre_archivo: str,
    directorio_bd: str = DIRECTORIO_BD_VECTORIAL,
    vectorstore: Optional[Chroma] = None,
) -> int:
    """
    Elimina selectivamente todos los fragmentos vectorizados asociados a un archivo PDF.
    Sanitiza el nombre de archivo contra ataques de Directory Traversal (../).

    Parámetros:
        nombre_archivo: Nombre del archivo (ej. 'PAC-02 Control de Documentos.pdf').
        directorio_bd: Ruta al directorio de ChromaDB.
        vectorstore: Instancia opcional de Chroma.

    Retorna:
        Cantidad de fragmentos eliminados.
    """
    if not nombre_archivo:
        return 0

    # Blindaje contra path traversal
    nombre_seguro = os.path.basename(str(nombre_archivo)).strip()
    if not nombre_seguro:
        return 0

    vs = vectorstore or obtener_vectorstore(directorio_bd)
    limpiar_cache_fuentes()

    try:
        resultado_previo = vs._collection.get(
            where={"source": nombre_seguro},
            include=["metadatas"],
        )
        total_a_eliminar = len(resultado_previo.get("ids", []))

        if total_a_eliminar > 0:
            vs.delete(where={"source": nombre_seguro})

        return total_a_eliminar
    except Exception as error_eliminar:
        raise RuntimeError(
            f"[base_vectorial] Error al eliminar vectores de '{nombre_seguro}': {error_eliminar}"
        )


def insertar_fragmentos_lotes(
    documentos: List[Document],
    directorio_bd: str = DIRECTORIO_BD_VECTORIAL,
    vectorstore: Optional[Chroma] = None,
    tamaño_lote: int = 500,
) -> int:
    """
    Inserta fragmentos en ChromaDB en lotes seguros.

    Parámetros:
        documentos: Lista de fragmentos (Document) con contenido y metadatos.
        directorio_bd: Ruta a ChromaDB.
        vectorstore: Instancia de Chroma.
        tamaño_lote: Cantidad de documentos por lote (default: 500).

    Retorna:
        Total de fragmentos insertados.
    """
    if not documentos:
        return 0

    vs = vectorstore or obtener_vectorstore(directorio_bd)
    limpiar_cache_fuentes()

    total_insertados = 0
    total_docs = len(documentos)
    tamaño_seguro = max(10, min(tamaño_lote, 1000))

    for i in range(0, total_docs, tamaño_seguro):
        lote = documentos[i : i + tamaño_seguro]
        if lote:
            vs.add_documents(lote)
            total_insertados += len(lote)

    return total_insertados


def buscar_similitud(
    pregunta: str,
    filtro: Optional[Dict[str, Any]] = None,
    k: int = 16,
    directorio_bd: str = DIRECTORIO_BD_VECTORIAL,
    vectorstore: Optional[Chroma] = None,
) -> List[Document]:
    """
    Ejecuta una búsqueda de similitud semántica en ChromaDB.
    Valida y restringe el parámetro k para evitar sobrecargas de memoria.

    Parámetros:
        pregunta: Texto de la consulta.
        filtro: Diccionario de metadatos.
        k: Número máximo de fragmentos a recuperar (limitado entre 1 y 50).

    Retorna:
        Lista de documentos relevantes ordenados por similitud.
    """
    if not pregunta or not pregunta.strip():
        return []

    k_seguro = max(1, min(int(k), 50))
    vs = vectorstore or obtener_vectorstore(directorio_bd)

    argumentos_busqueda: Dict[str, Any] = {"k": k_seguro}
    if filtro:
        argumentos_busqueda["filter"] = filtro

    retriever = vs.as_retriever(
        search_type="similarity",
        search_kwargs=argumentos_busqueda,
    )
    return retriever.invoke(pregunta.strip())
