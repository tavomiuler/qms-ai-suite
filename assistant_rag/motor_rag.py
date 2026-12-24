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

from datos.configuracion import (
    DIRECTORIO_BD_VECTORIAL,
    ENTORNO_ASME,
    ENTORNO_API_ISO,
    TOP_K_DEFAULT,
    ETIQUETA_ENTORNO_ASME,
    ETIQUETA_ENTORNO_API_ISO,
)
from datos.base_vectorial import obtener_vectorstore
from logica.motor_rag import consultar_sgc

__all__ = [
    "consultar_sgc",
    "obtener_vectorstore",
    "DIRECTORIO_BD_VECTORIAL",
    "ENTORNO_ASME",
    "ENTORNO_API_ISO",
    "TOP_K_DEFAULT",
]

if __name__ == "__main__":
    print("=" * 65)
    print("PRUEBA INTERACTIVA DEL MOTOR RAG - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 65)
    print("Selecciona obligatoriamente el entorno normativo de consulta:")
    print("  [1] 🔴 ASME y Procedimientos de Fabricación")
    print("  [2] 🔵 API Q1, ISO 9001 y Procedimientos Operativos")
    opcion_entorno = input("Opción (1 o 2) [Por defecto 2]: ").strip()

    if opcion_entorno == "1":
        filtro = ENTORNO_ASME
        nombre_entorno = ETIQUETA_ENTORNO_ASME
    else:
        filtro = ENTORNO_API_ISO
        nombre_entorno = ETIQUETA_ENTORNO_API_ISO

    print(f"\n[1/2] Entorno activo fijado en: {nombre_entorno}")
    pregunta_prueba = input("[2/2] Escribe tu pregunta de auditoría: ")

    print(f"\nConsultando '{pregunta_prueba}' en '{nombre_entorno}'...")
    try:
        salida = consultar_sgc(pregunta_prueba, filtro_sistema=filtro)
        if salida.get("codigos_detectados"):
            print(f" -> [Detector Léxico]: Códigos detectados: {salida['codigos_detectados']}")
            print(f" -> [Pre-filtro Directo]: {len(salida['archivos_prefiltrados'])} archivo(s) coincidente(s)")
        print("\n--- RESPUESTA DEL AUDITOR ---")
        print(salida["respuesta"])
        print("\n--- DOCUMENTOS OFICIALES CONSULTADOS ---")
        for f in salida["fuentes"]:
            print(f"- {f['documento']} (Págs: {f['paginas']}) [Sistema: {f['sistema']}]")
    except Exception as err:
        print(f"\n[Error durante la consulta]: {err}")
