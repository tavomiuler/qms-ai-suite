"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO DE MANTENIMIENTO: RE-VECTORIZACIÓN DE PROCEDIMIENTOS, MANUALES Y FLUJOS
=============================================================================
Instrucciones de instalación:
    pip install -r requirements.txt
    (o: pip install langchain-huggingface sentence-transformers pypdf langchain-chroma chromadb numpy)

Instrucciones de ejecución:
    python revectorizar_procedimientos.py

Propósito:
    Re-procesar y re-vectorizar ÚNICAMENTE los procedimientos, manuales de calidad
    y diagramas de flujo de Apex Industrial Manufacturing (aplicando la limpieza previa de
    membretes repetitivos de la Mejora 8 y el control de vigencia de la Mejora Extra A),
    reutilizando instantáneamente los 41,267 vectores pre-calculados de las normas
    estáticas (ASME BPVC, NBIC, API Q1, API 5L, ISO 9001) en un índice HNSW limpio
    y desfragmentado.
=============================================================================
"""

import os
import sys
import struct
import pickle
import shutil
import sqlite3
import datetime
from pathlib import Path
from typing import List, Dict, Any, Tuple

import numpy as np
import chromadb
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings

# Asegurar salida UTF-8 limpia en consola de Windows
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# Reutilizar las funciones y constantes oficiales del proyecto
from ingesta import (
    DIRECTORIO_BD_VECTORIAL,
    MODELO_EMBEDDINGS_LOCAL,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    obtener_archivos_pdf,
    limpiar_membretes_texto,
    resolver_sistema_por_archivo,
)
from reparar_metadatos_sqlite import (
    clasificar_documento_por_nombre,
    determinar_archivos_vigentes,
)

# =============================================================================
# === CONFIGURACIÓN DEL USUARIO ===
# =============================================================================
RUTA_SQLITE_ORIGINAL = "./bd_vectorial/chroma.sqlite3"
RUTA_RESPALDO_SQLITE = "./bd_vectorial/respaldos_sqlite/chroma_pre_revec_20261029_111331.sqlite3"
DIRECTORIO_BD_TEMPORAL = "./bd_vectorial_reconstruida"
CARPETA_RESPALDOS = "./bd_vectorial/respaldos_sqlite"
REPORTE_SALIDA_TXT = "./reporte_revectorizacion_procedimientos.txt"

LOTE_INSERCION_CHROMA = 2000

CARPETAS_PROCEDIMIENTOS = [
    {
        "nombre": "Manuales de Calidad (Raíz)",
        "ruta": "procedimientos",
        "sistema": "API",
        "tipo": "manual_calidad",
        "recursivo": False,
        "excluir": ["WPS", "wps", "SISTEMA API", "SISTEMA ASME", "FLUJO DE PROCESOS"],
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
        "nombre": "Documentos Vivos",
        "ruta": "documentos_vivos",
        "sistema": "AUTO",
        "tipo": "documento_vivo",
        "recursivo": True,
        "excluir": [],
    },
]
# =============================================================================


def localizar_segmento_hnsw(directorio_bd: str) -> str:
    """Encuentra la subcarpeta UUID del segmento HNSW dentro de bd_vectorial."""
    for nombre in os.listdir(directorio_bd):
        ruta = os.path.join(directorio_bd, nombre)
        if os.path.isdir(ruta) and os.path.exists(os.path.join(ruta, "data_level0.bin")):
            return ruta
    raise FileNotFoundError(f"No se encontró segmento HNSW dentro de '{directorio_bd}'.")


def validar_entorno_previo() -> Tuple[str, str]:
    """Regla 5: Validación previa antes de procesar nada."""
    if not os.path.exists(DIRECTORIO_BD_VECTORIAL):
        print(f"Error: No encontré la carpeta '{DIRECTORIO_BD_VECTORIAL}'.")
        sys.exit(1)

    if not os.path.exists("procedimientos"):
        print("Error: No encontré la carpeta 'procedimientos' en tu directorio de trabajo.")
        sys.exit(1)

    ruta_sqlite_fuente = (
        RUTA_RESPALDO_SQLITE if os.path.exists(RUTA_RESPALDO_SQLITE) else RUTA_SQLITE_ORIGINAL
    )
    if not os.path.exists(ruta_sqlite_fuente):
        print(f"Error: No encontré el archivo SQLite fuente en '{ruta_sqlite_fuente}'.")
        sys.exit(1)

    ruta_hnsw = localizar_segmento_hnsw(DIRECTORIO_BD_VECTORIAL)
    return ruta_sqlite_fuente, ruta_hnsw


def extraer_normas_precalculadas(ruta_sqlite: str, ruta_hnsw: str) -> Tuple[List[str], List[List[float]], List[str], List[Dict[str, Any]]]:
    """
    Lee en memoria los 41,267 vectores de 'norma' y 'soporte_normativo' directamente
    desde el índice binario HNSW y sus metadatos desde SQLite, sin recalcular embeddings.
    """
    ruta_pickle = os.path.join(ruta_hnsw, "index_metadata.pickle")
    ruta_data = os.path.join(ruta_hnsw, "data_level0.bin")

    with open(ruta_pickle, "rb") as fp:
        meta_hnsw = pickle.load(fp)
    label_to_id: Dict[int, str] = meta_hnsw["label_to_id"]

    tam_archivo = os.path.getsize(ruta_data)
    num_slots = tam_archivo // 1676

    vec_por_emb_id: Dict[str, List[float]] = {}
    with open(ruta_data, "rb") as fd:
        for _ in range(num_slots):
            bloque = fd.read(1676)
            if len(bloque) < 1676:
                break
            lbl = struct.unpack("<Q", bloque[1668:1676])[0]
            emb_id = label_to_id.get(lbl)
            if emb_id:
                vec = np.frombuffer(bloque[132:1668], dtype=np.float32).tolist()
                vec_por_emb_id[emb_id] = vec

    conn = sqlite3.connect(ruta_sqlite)
    cur = conn.cursor()

    # Obtener todos los IDs internos que son 'norma' o 'soporte_normativo'
    cur.execute(
        """
        SELECT e.id, e.embedding_id
        FROM embeddings e
        JOIN embedding_metadata em ON e.id = em.id
        WHERE em.key = 'tipo' AND em.string_value IN ('norma', 'soporte_normativo')
        """
    )
    pares_normas = cur.fetchall()
    mapa_id_a_uuid = {r[0]: r[1] for r in pares_normas if r[1] in vec_por_emb_id}

    # Cargar todos los metadatos de esos IDs en una sola pasada
    cur.execute(
        """
        SELECT id, key, string_value, int_value, float_value, bool_value
        FROM embedding_metadata
        """
    )
    meta_por_id: Dict[int, Dict[str, Any]] = {}
    doc_por_id: Dict[int, str] = {}

    for row_id, key, s_val, i_val, f_val, b_val in cur:
        if row_id not in mapa_id_a_uuid:
            continue
        if key == "chroma:document":
            doc_por_id[row_id] = s_val or ""
        else:
            if row_id not in meta_por_id:
                meta_por_id[row_id] = {}
            if s_val is not None:
                meta_por_id[row_id][key] = s_val
            elif i_val is not None:
                meta_por_id[row_id][key] = int(i_val)
            elif f_val is not None:
                meta_por_id[row_id][key] = float(f_val)
            elif b_val is not None:
                meta_por_id[row_id][key] = bool(b_val)

    conn.close()

    ids_out: List[str] = []
    vecs_out: List[List[float]] = []
    docs_out: List[str] = []
    metas_out: List[Dict[str, Any]] = []

    for row_id, emb_uuid in mapa_id_a_uuid.items():
        texto = doc_por_id.get(row_id, "")
        if not texto:
            continue
        ids_out.append(emb_uuid)
        vecs_out.append(vec_por_emb_id[emb_uuid])
        docs_out.append(texto)
        metas_out.append(meta_por_id.get(row_id, {"tipo": "norma"}))

    return ids_out, vecs_out, docs_out, metas_out


def ejecutar_revectorizacion_procedimientos() -> None:
    """Ejecuta la reconstrucción limpia de procedimientos, manuales y flujos conservando las normas intactas."""
    print("=" * 78, flush=True)
    print("RE-VECTORIZACIÓN LIMPIA DE PROCEDIMIENTOS Y MANUALES - APEX INDUSTRIAL MANUFACTURING", flush=True)
    print("=" * 78, flush=True)

    # [1/4] Validación y recuperación instantánea de vectores de normas
    print("\n[1/4] Validando entorno y recuperando los 41,267 vectores de normas estáticas...", flush=True)
    ruta_sqlite_fuente, ruta_hnsw = validar_entorno_previo()
    ids_normas, vecs_normas, docs_normas, metas_normas = extraer_normas_precalculadas(
        ruta_sqlite_fuente, ruta_hnsw
    )
    print(
        f" -> {len(ids_normas):,} fragmentos de normas/soporte recuperados instantáneamente de HNSW (0s de recálculo).",
        flush=True,
    )

    # [2/4] Lectura, limpieza de membretes y vectorización de los procedimientos, manuales y flujos
    print("\n[2/4] Limpiando membretes y vectorizando procedimientos, manuales y flujos...", flush=True)
    items_archivos: List[Dict[str, Any]] = []
    for conf in CARPETAS_PROCEDIMIENTOS:
        pdfs = obtener_archivos_pdf(conf)
        print(f" -> [{conf['nombre']}]: {len(pdfs)} archivo(s) detectado(s)", flush=True)
        for p in pdfs:
            items_archivos.append({
                "path": p,
                "sistema": resolver_sistema_por_archivo(p, conf["sistema"]),
                "tipo": clasificar_documento_por_nombre(p.name, conf["tipo"]),
            })

    lista_nombres = [it["path"].name for it in items_archivos]
    mapa_vigencia = determinar_archivos_vigentes(lista_nombres)

    separador = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", " ", ""],
    )

    docs_proc_textos: List[str] = []
    docs_proc_metas: List[Dict[str, Any]] = []
    docs_proc_ids: List[str] = []
    resumen_por_archivo = []

    for idx, item in enumerate(items_archivos, start=1):
        ruta: Path = item["path"]
        nombre_pdf = ruta.name
        sistema_doc = item["sistema"]
        tipo_doc = item["tipo"]
        vigencia_doc = mapa_vigencia.get(nombre_pdf, "vigente")

        try:
            cargador = PyPDFLoader(str(ruta))
            paginas = cargador.load()

            chunks_pdf = []
            for doc in paginas:
                if not doc.page_content or not doc.page_content.strip():
                    continue
                texto_limpio = limpiar_membretes_texto(doc.page_content)
                if not texto_limpio:
                    continue

                doc.page_content = texto_limpio
                doc.metadata["source"] = nombre_pdf
                doc.metadata["ruta_completa"] = str(ruta)
                doc.metadata["sistema"] = sistema_doc
                doc.metadata["tipo"] = tipo_doc
                doc.metadata["vigencia"] = vigencia_doc
                doc.metadata["revectorizado"] = "si"
                if "page" in doc.metadata:
                    doc.metadata["pagina"] = int(doc.metadata["page"]) + 1

                chunks_pdf.extend(separador.split_documents([doc]))

            if chunks_pdf:
                for c_idx, chunk in enumerate(chunks_pdf):
                    # Limpiar metadatos para asegurar tipos compatibles con ChromaDB
                    meta_limpia = {}
                    for k, v in chunk.metadata.items():
                        if isinstance(v, (str, int, float, bool)):
                            meta_limpia[k] = v
                    docs_proc_ids.append(f"proc_{idx}_{c_idx}")
                    docs_proc_textos.append(chunk.page_content)
                    docs_proc_metas.append(meta_limpia)

                resumen_por_archivo.append(
                    (nombre_pdf, sistema_doc, tipo_doc, vigencia_doc, len(chunks_pdf))
                )
        except Exception as e:
            print(f"    [Aviso] Error al leer '{nombre_pdf}': {e}", flush=True)

    print(
        f" -> Calculando embeddings limpios para {len(docs_proc_textos):,} fragmentos de {len(resumen_por_archivo)} archivos...",
        flush=True,
    )
    modelo_emb = HuggingFaceEmbeddings(model_name=MODELO_EMBEDDINGS_LOCAL)
    vecs_proc = modelo_emb.embed_documents(docs_proc_textos)
    # Liberar modelo PyTorch antes de construir el índice HNSW
    del modelo_emb
    print(f" -> ¡Embeddings de procedimientos calculados exitosamente ({len(vecs_proc):,} vectores)!", flush=True)

    # [3/4] Construcción atómica de la base vectorial limpia y desfragmentada
    print("\n[3/4] Construyendo índice HNSW limpio y desfragmentado...", flush=True)
    if os.path.exists(DIRECTORIO_BD_TEMPORAL):
        shutil.rmtree(DIRECTORIO_BD_TEMPORAL)

    cliente_nuevo = chromadb.PersistentClient(path=DIRECTORIO_BD_TEMPORAL)
    col_nueva = cliente_nuevo.get_or_create_collection(name="langchain")

    # Insertar primero las normas pre-calculadas en lotes
    total_normas = len(ids_normas)
    for inicio in range(0, total_normas, LOTE_INSERCION_CHROMA):
        fin = min(inicio + LOTE_INSERCION_CHROMA, total_normas)
        col_nueva.add(
            ids=ids_normas[inicio:fin],
            embeddings=vecs_normas[inicio:fin],
            documents=docs_normas[inicio:fin],
            metadatas=metas_normas[inicio:fin],
        )
        print(f"    -> Normas transferidas al nuevo índice: {fin:,} / {total_normas:,}", flush=True)

    # Insertar los procedimientos, manuales y flujos recién vectorizados
    total_proc = len(docs_proc_ids)
    for inicio in range(0, total_proc, LOTE_INSERCION_CHROMA):
        fin = min(inicio + LOTE_INSERCION_CHROMA, total_proc)
        col_nueva.add(
            ids=docs_proc_ids[inicio:fin],
            embeddings=vecs_proc[inicio:fin],
            documents=docs_proc_textos[inicio:fin],
            metadatas=docs_proc_metas[inicio:fin],
        )
        print(f"    -> Procedimientos limpios insertados:   {fin:,} / {total_proc:,}", flush=True)

    conteo_final = col_nueva.count()
    del col_nueva
    del cliente_nuevo

    # Conservar la carpeta de respaldos dentro de la nueva base vectorial y hacer el reemplazo seguro
    if os.path.exists(CARPETA_RESPALDOS):
        destino_respaldos = os.path.join(DIRECTORIO_BD_TEMPORAL, "respaldos_sqlite")
        shutil.move(CARPETA_RESPALDOS, destino_respaldos)

    shutil.rmtree(DIRECTORIO_BD_VECTORIAL)
    shutil.copytree(DIRECTORIO_BD_TEMPORAL, DIRECTORIO_BD_VECTORIAL, dirs_exist_ok=True)
    shutil.rmtree(DIRECTORIO_BD_TEMPORAL, ignore_errors=True)

    # [4/4] Reporte final y verificación
    lineas_rep = [
        "=" * 80,
        "REPORTE DE RE-VECTORIZACIÓN LIMPIA DE PROCEDIMIENTOS - APEX INDUSTRIAL MANUFACTURING",
        f"Fecha: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        "=" * 80,
        f"Fragmentos de normas estáticas preservados:     {total_normas:,}",
        f"Archivos de procedimientos/manuales procesados: {len(resumen_por_archivo)}",
        f"Fragmentos limpios de procedimientos creados:   {total_proc:,}",
        f"Total global en ChromaDB (índice desfragmentado): {conteo_final:,}",
        "",
        "DETALLE POR ARCHIVO RE-VECTORIZADO:",
    ]
    for nom, sis, tip, vig, cant in sorted(resumen_por_archivo):
        lineas_rep.append(f"  [{sis:<4} | {tip:<14} | {vig:<8}] {cant:>4} chunks | {nom}")

    with open(REPORTE_SALIDA_TXT, "w", encoding="utf-8") as f:
        f.write("\n".join(lineas_rep) + "\n")

    print("\n[4/4] ¡Éxito! Re-vectorización limpia y desfragmentación completadas:", flush=True)
    print(f" -> Normas y soporte preservados intactos:      {total_normas:,}", flush=True)
    print(f" -> Archivos de procedimientos re-vectorizados: {len(resumen_por_archivo)}", flush=True)
    print(f" -> Fragmentos limpios de procedimientos:       {total_proc:,}", flush=True)
    print(f" -> Total final en ChromaDB:                    {conteo_final:,}", flush=True)
    print(f" -> Reporte guardado en: {os.path.abspath(REPORTE_SALIDA_TXT)}", flush=True)
    print("=" * 78, flush=True)


if __name__ == "__main__":
    ejecutar_revectorizacion_procedimientos()
