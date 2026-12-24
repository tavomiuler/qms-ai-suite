"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 2: MOTOR RAG (RETRIEVAL-AUGMENTED GENERATION HÍBRIDO)
=============================================================================
Nota de Arquitectura:
    Puente de retrocompatibilidad directa hacia la Capa de Lógica
    (logica/motor_rag.py) y Capa de Datos (datos/).
=============================================================================
"""

import os
import sys
import time
import math
import hashlib
import threading
from contextlib import contextmanager
from typing import Dict, Any, List, Optional

_DIRECTORIO_ACTUAL = os.path.dirname(os.path.abspath(__file__))


def _resolver_ruta_mis_herramientas() -> str:
    candidatos = [
        os.environ.get("RUTA_MIS_HERRAMIENTAS", "").strip().strip('"'),
        os.path.join(os.path.dirname(_DIRECTORIO_ACTUAL), "assistant_rag"),
        os.path.abspath(os.path.join(_DIRECTORIO_ACTUAL, "..", "assistant_rag")),
    ]
    for ruta in candidatos:
        if ruta and os.path.isdir(ruta):
            return ruta
    return candidatos[1]


RUTA_MIS_HERRAMIENTAS = _resolver_ruta_mis_herramientas()
if _DIRECTORIO_ACTUAL not in sys.path:
    sys.path.insert(0, _DIRECTORIO_ACTUAL)
# Importante: usar append (nunca insert(0)) para que `assistant_rag/interfaz`
# no oculte el paquete local `document_factory/interfaz`.
if RUTA_MIS_HERRAMIENTAS not in sys.path:
    sys.path.append(RUTA_MIS_HERRAMIENTAS)

_LOCK_CWD = threading.RLock()

from datos.configuracion import (
    DIRECTORIO_BD_VECTORIAL,
    ENTORNO_ASME,
    ENTORNO_API_ISO,
    TOP_K_DEFAULT,
    MODELO_EMBEDDINGS_LOCAL,
    FILTROS_ENTORNO_CHROMA,
)
from datos.base_vectorial import (
    obtener_vectorstore as _obtener_vectorstore_raw,
    obtener_embeddings_locales,
)
from logica.motor_rag import consultar_sgc
from llm_resiliente import con_resiliencia_genai
from config_sgc import normalizar_entornos_normativos

__all__ = [
    "consultar_sgc",
    "obtener_vectorstore",
    "buscar_en_rag_para_pipeline",
    "buscar_en_rag_con_trazabilidad",
    "recuperar_chunks_reales_chroma",
    "RUTA_MIS_HERRAMIENTAS",
    "DIRECTORIO_BD_VECTORIAL",
    "ENTORNO_ASME",
    "ENTORNO_API_ISO",
    "TOP_K_DEFAULT",
    "MODELO_EMBEDDINGS_LOCAL",
]


@contextmanager
def _en_dir_mis_herramientas():
    """
    Aísla el cambio temporal de directorio de trabajo (`os.chdir`) con un RLock
    para evitar condiciones de carrera entre sesiones concurrentes de Streamlit.
    """
    with _LOCK_CWD:
        old_cwd = os.getcwd()
        try:
            if os.path.isdir(RUTA_MIS_HERRAMIENTAS):
                os.chdir(RUTA_MIS_HERRAMIENTAS)
            yield
        finally:
            os.chdir(old_cwd)


def _similitud_coseno(vec_a: List[float], vec_b: List[float]) -> float:
    """Calcula la similitud coseno exacta entre dos vectores de embeddings."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (norm_a * norm_b)))


def obtener_vectorstore(*args, **kwargs):
    """
    Wrapper thread-safe que asegura el directorio de trabajo en Mis_Herramientas
    para que la ruta relativa './bd_vectorial' funcione desde cualquier ubicación.
    """
    with _en_dir_mis_herramientas():
        return _obtener_vectorstore_raw(*args, **kwargs)


def _construir_filtros_chroma(entornos: Optional[List[str]]) -> List[Dict[str, Any]]:
    """
    Construye los filtros ChromaDB activos garantizando siempre exclusión de documentos
    obsoletos y aislamiento estricto por entorno normativo cuando se especifique.
    """
    if entornos:
        entornos_norm = _resolver_entornos_rag(ENTORNO_API_ISO, entornos)
        filtros = [
            FILTROS_ENTORNO_CHROMA[e]
            for e in entornos_norm
            if e in FILTROS_ENTORNO_CHROMA
        ]
        if filtros:
            return filtros
    return [{"vigencia": {"$ne": "obsoleto"}}]


def _buscar_chunks_nativos_chroma(
    vs: Any,
    emb: Any,
    consulta: str,
    vec_q: List[float],
    filtros_activos: List[Dict[str, Any]],
    k_por_q: int,
) -> List[tuple]:
    """
    Recupera tuplas `(texto, metadata, raw_dist, vec_doc)` priorizando la consulta nativa
    de ChromaDB con `include=['documents', 'metadatas', 'distances', 'embeddings']` para
    evitar re-embedding en CPU. Si el vectorstore es un mock o no expone `_collection.query`,
    cae automáticamente al flujo compatible con LangChain.
    """
    col = getattr(vs, "_collection", None)
    if col is not None and callable(getattr(col, "query", None)):
        resultados_nativos: List[tuple] = []
        for flt in filtros_activos:
            qres = col.query(
                query_embeddings=[vec_q],
                n_results=k_por_q,
                where=flt,
                include=["documents", "metadatas", "distances", "embeddings"],
            )
            docs = (qres.get("documents") or [[]])[0] or []
            metas = (qres.get("metadatas") or [[]])[0] or []
            dists = (qres.get("distances") or [[]])[0] or []
            embs_raw = qres.get("embeddings")
            embs = embs_raw[0] if (embs_raw is not None and len(embs_raw) > 0) else None
            for i, texto_doc in enumerate(docs):
                meta = metas[i] if i < len(metas) and isinstance(metas[i], dict) else {}
                raw_dist = dists[i] if i < len(dists) else None
                vec_d = (
                    [float(x) for x in embs[i]]
                    if (embs is not None and i < len(embs) and embs[i] is not None)
                    else None
                )
                resultados_nativos.append((texto_doc, meta, raw_dist, vec_d))
        return resultados_nativos

    # Respaldo compatible con mocks o vectorstores sin `_collection.query`
    docs_scores = []
    for flt in filtros_activos:
        try:
            docs_scores.extend(vs.similarity_search_with_score(consulta, k=k_por_q, filter=flt))
        except TypeError:
            docs_scores.extend(vs.similarity_search_with_score(consulta, k=k_por_q))
    if not docs_scores:
        return []
    textos_docs = [doc.page_content for doc, _ in docs_scores]
    vecs_docs = emb.embed_documents(textos_docs)
    return [
        (doc.page_content, doc.metadata or {}, raw_dist, vec_d)
        for (doc, raw_dist), vec_d in zip(docs_scores, vecs_docs, strict=True)
    ]


def recuperar_chunks_reales_chroma(
    consultas: List[str],
    max_chunks: int = 6,
    entornos: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Recupera directamente desde ChromaDB los fragmentos normativos más relevantes
    junto con su similitud coseno real, distancia vectorial, página y documento fuente,
    filtrando documentos obsoletos y respetando los entornos normativos solicitados.
    """
    t0 = time.perf_counter()
    consultas_limpias = [q.strip() for q in (consultas or []) if q and q.strip()]
    if not consultas_limpias or int(max_chunks or 0) <= 0:
        return {
            "chunks": [],
            "puntaje_max": 0.0,
            "tiempo_rag_seg": 0.0,
            "modelo_embeddings": MODELO_EMBEDDINGS_LOCAL.split("/")[-1],
            "motor_vectorial": "ChromaDB SGC Local",
            "hash_rag": "",
            "tokens_estimados": 0,
        }

    chunks_unicos: Dict[str, Dict[str, Any]] = {}
    filtros_activos = _construir_filtros_chroma(entornos)
    try:
        with _en_dir_mis_herramientas():
            vs = _obtener_vectorstore_raw()
            emb = obtener_embeddings_locales()

            k_por_q = max(2, min(6, max_chunks))
            for q in consultas_limpias[:4]:
                vec_q = emb.embed_query(q)
                filas_chroma = _buscar_chunks_nativos_chroma(
                    vs=vs,
                    emb=emb,
                    consulta=q,
                    vec_q=vec_q,
                    filtros_activos=filtros_activos,
                    k_por_q=k_por_q,
                )
                if not filas_chroma:
                    continue

                for texto_raw, meta, raw_dist, vec_d in filas_chroma:
                    meta = meta or {}
                    source = str(meta.get("source", "Documento SGC"))
                    pagina = meta.get("pagina", "N/A")
                    sistema = str(meta.get("sistema", "SGC"))
                    texto = (texto_raw or "").strip()
                    if not texto:
                        continue

                    cos_sim = _similitud_coseno(vec_q, vec_d) if vec_d else 0.0
                    if cos_sim <= 0.0 and raw_dist is not None:
                        cos_sim = 1.0 / (1.0 + max(0.0, float(raw_dist)))
                    dist_cos = round(max(0.0, 1.0 - cos_sim), 3)

                    clave = f"{source}::{pagina}::{texto[:120]}"
                    existente = chunks_unicos.get(clave)
                    if existente is None or cos_sim > existente["similitud"]:
                        chunks_unicos[clave] = {
                            "documento": source,
                            "pagina": pagina,
                            "sistema": sistema,
                            "tipo": str(meta.get("tipo", "normativo")),
                            "consulta_origen": q,
                            "texto": texto,
                            "similitud": round(cos_sim, 4),
                            "similitud_pct": round(cos_sim * 100.0, 1),
                            "distancia": dist_cos,
                        }
    except Exception as err:
        print(f"[motor_rag] Aviso al recuperar chunks directos de ChromaDB: {err}")

    lista_ordenada = sorted(
        chunks_unicos.values(),
        key=lambda x: x["similitud"],
        reverse=True,
    )[:max_chunks]

    for idx, item in enumerate(lista_ordenada, start=1):
        item["numero"] = idx

    concat_texto = "\n".join(
        f"{c['documento']}|p.{c['pagina']}|{c['texto']}" for c in lista_ordenada
    )
    hash_rag = hashlib.sha256(concat_texto.encode("utf-8")).hexdigest() if concat_texto else ""
    tokens_est = max(0, int(sum(len(c["texto"]) for c in lista_ordenada) / 3.8))
    duracion = round(time.perf_counter() - t0, 2)
    puntaje_max = lista_ordenada[0]["similitud"] if lista_ordenada else 0.0

    return {
        "chunks": lista_ordenada,
        "puntaje_max": puntaje_max,
        "tiempo_rag_seg": duracion,
        "modelo_embeddings": MODELO_EMBEDDINGS_LOCAL.split("/")[-1],
        "motor_vectorial": "ChromaDB SGC Local",
        "hash_rag": hash_rag,
        "tokens_estimados": tokens_est,
    }


def _resolver_entornos_rag(filtro: str, entornos: Optional[List[str]]) -> List[str]:
    """Traduce ['API_ISO', 'ASME'] a las constantes oficiales de filtro de ChromaDB."""
    if not entornos:
        return [filtro]
    canonicos = normalizar_entornos_normativos(entornos, default="")
    mapa = {"ASME": ENTORNO_ASME, "API_ISO": ENTORNO_API_ISO}
    res = [mapa[c] for c in canonicos if c in mapa]
    return res or [filtro]


def buscar_en_rag_con_trazabilidad(
    lista_de_preguntas: List[str],
    filtro: str = ENTORNO_API_ISO,
    max_chunks: int = 6,
    entornos: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Ejecuta la búsqueda RAG para el pipeline multi-agente soportando uno o múltiples
    entornos normativos (API/ISO y/o ASME) y devolviendo el contexto textual junto con
    los fragmentos vectoriales reales y su similitud coseno.
    """
    t0 = time.perf_counter()
    contexto_acumulado = ""
    fuentes_consolidadas: List[Dict[str, Any]] = []
    entornos_activos = _resolver_entornos_rag(filtro, entornos)

    preguntas_validas = [str(p).strip() for p in (lista_de_preguntas or []) if str(p or "").strip()]
    with con_resiliencia_genai():
        for entorno_actual in entornos_activos:
            etiqueta_ent = "ASME" if entorno_actual == ENTORNO_ASME else "API/ISO"
            for pregunta in preguntas_validas:
                print(f"RAG [{etiqueta_ent}] buscando: {pregunta}...")
                try:
                    with _en_dir_mis_herramientas():
                        salida = consultar_sgc(pregunta, filtro_sistema=entorno_actual)

                    salida_dict = salida if isinstance(salida, dict) else {}
                    respuesta_texto = salida_dict.get("respuesta", "Dato no encontrado.")
                    contexto_acumulado += (
                        f"--- Resultados [{etiqueta_ent}] para '{pregunta}' ---\n"
                        f"Respuesta: {respuesta_texto}\nFuentes citadas:\n"
                    )

                    fuentes_res = salida_dict.get("fuentes") or []
                    if fuentes_res:
                        for f in fuentes_res:
                            if isinstance(f, dict):
                                doc_nom = f.get("documento", "Documento SGC")
                                pags = f.get("paginas", "N/A")
                                contexto_acumulado += f"- {doc_nom} (Págs: {pags})\n"
                                fuentes_consolidadas.append(f)
                            else:
                                contexto_acumulado += f"- {f}\n"
                                fuentes_consolidadas.append({"documento": str(f), "paginas": "N/A"})
                    else:
                        contexto_acumulado += "- Ninguna fuente detectada.\n"

                    contexto_acumulado += "\n"
                except Exception as err:
                    print(f"Error al buscar '{pregunta}' en {etiqueta_ent}: {err}")
                    contexto_acumulado += f"--- Resultados [{etiqueta_ent}] para '{pregunta}' ---\nError en búsqueda: {err}\n\n"

    detalle_vectorial = recuperar_chunks_reales_chroma(
        lista_de_preguntas,
        max_chunks=max_chunks,
        entornos=entornos_activos,
    )
    tiempo_total_rag = round(time.perf_counter() - t0, 2)
    tokens_totales = max(
        detalle_vectorial.get("tokens_estimados", 0),
        int(len(contexto_acumulado) / 3.8),
    )
    if not detalle_vectorial.get("hash_rag") and contexto_acumulado:
        detalle_vectorial["hash_rag"] = hashlib.sha256(contexto_acumulado.encode("utf-8")).hexdigest()

    detalle_vectorial["tiempo_pipeline_rag_seg"] = tiempo_total_rag
    detalle_vectorial["tokens_estimados"] = tokens_totales
    detalle_vectorial["fuentes_consultor"] = fuentes_consolidadas
    detalle_vectorial["entornos_consultados"] = [
        "ASME" if e == ENTORNO_ASME else "API/ISO" for e in entornos_activos
    ]

    return {
        "contexto_acumulado": contexto_acumulado,
        "trazabilidad_rag": detalle_vectorial,
    }


def buscar_en_rag_para_pipeline(lista_de_preguntas, filtro=ENTORNO_API_ISO):
    """
    Función puente compatible hacia atrás que devuelve el contexto acumulado en texto.
    """
    res = buscar_en_rag_con_trazabilidad(lista_de_preguntas, filtro=filtro)
    return res["contexto_acumulado"]


if __name__ == "__main__":
    print("=" * 65)
    print("PRUEBA INTERACTIVA DEL MOTOR RAG - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 65)
    salida = buscar_en_rag_para_pipeline(["PAC-12 No Conformancia en Campo"])
    print(salida[:500])
