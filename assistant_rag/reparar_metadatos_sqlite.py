"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO DE MANTENIMIENTO INTEGRAL: REPARACIÓN DE METADATOS, VIGENCIA Y LIMPIEZA SQLITE
=============================================================================
Instrucciones de instalación:
    No requiere librerías adicionales a las del proyecto.

Instrucciones de ejecución:
    python reparar_metadatos_sqlite.py

Propósito (Mejora 7 + Mejora Extra A + Mejora Extra C):
    1. Mejora 7 (Reparación de 'tipo'): Estandariza los 45,419 fragmentos en SQLite
       para que ningún archivo tenga `tipo = NULL` (`norma`, `procedimiento`,
       `manual_calidad`, `flujo`, `soporte_normativo`).
    2. Mejora Extra A (Control de Vigencia): Detecta versiones antiguas (`PAC-09 Ver 08`,
       `PQC-03 Ver 07`, etc.) y duplicados `(firmado)` y etiqueta cada fragmento con
       `vigencia = "vigente"` o `vigencia = "obsoleto"`.
    3. Mejora Extra C (Limpieza Retroactiva de Membretes): Suprime los cuadros de firmas
       y control administrativo repetitivos (`SISTEMA DE GESTIÓN / APPROVED / REVIEWED...`)
       directamente dentro de los textos ya indexados en `chroma.sqlite3`.
=============================================================================
"""

import os
import re
import sys
import shutil
import sqlite3
import datetime
from pathlib import Path
from typing import Dict, Tuple, List
from ingesta import limpiar_membretes_texto, resolver_sistema_por_archivo

# Asegurar salida UTF-8 limpia en consola de Windows
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# =============================================================================
# === CONFIGURACIÓN DEL USUARIO ===
# =============================================================================
RUTA_SQLITE_ORIGINAL = "./bd_vectorial/chroma.sqlite3"
CARPETA_RESPALDOS = "./bd_vectorial/respaldos_sqlite"
REPORTE_SALIDA_TXT = "./reporte_reparacion_metadatos.txt"

# Reglas de clasificación de 'tipo' basadas en el nombre del archivo ('source')
REGLAS_CLASIFICACION_TIPO = [
    # 1. Manuales de Calidad (MSC-AC y MSC-ASME)
    ("manual_calidad", r"^MSC[\s\-_]*(?:AC|ASME)\b"),
    # 2. Diagramas de Flujo de Procesos (FP-AC, FP-CO, FP-IN, FP-OP, FP-RH)
    ("flujo", r"^FP[\s\-_]*(?:AC|CO|IN|OP|RH)\b"),
    # 3. Procedimientos Operativos, de Calidad y Administrativos (PQC, PAC, POP, PRH, PIN, PCO, PCE, etc.)
    (
        "procedimiento",
        r"^(?:PQC|PAC|POP|PRH|PIN|PCO|PCE|ATS|IN[\s\-_]*CE|MRH|MSEG|PC[\s\-_]*AC|Exhibit|National\s+Board)\b",
    ),
    # 4. Soporte Normativo y Ensayos No Destructivos (ISO 14001, ISO 45001, ISO 50001, SNT-TC-1A, SNT-CP-105)
    ("soporte_normativo", r"^(?:ISO[\s\-_]*(?:14001|45001|50001)|SNT[\s\-_]*(?:TC|CP))\b"),
    # 5. Normas y Códigos Principales (ASME, API Q1, API 5L, ISO 9001, 2025NBICPart1..4)
    ("norma", r"^(?:ASME\b|API\b|ISO[\s\-_]*9001\b|\d{4}\s*NBIC|NBIC)"),
]

# Archivos duplicados explícitos o versiones obsoletas que deben marcarse como vigencia = "obsoleto"
ARCHIVOS_OBSOLETOS_EXPLICITOS = {
    "PAC-09 Ver 08 Internal Audits - Auditorias Internas.pdf",
    "PQC-03 Ver 07 Postwel Heat  Treatment- Tratamiento Termico Post-Soldadura.pdf",
    "PQC-07 Ver 05 Hydrostatic Test - Prueba Hidrostatica.pdf",
    "PQC-01 Ver 03 Liquid Penetrant Examination (PT) - Examinacion por Liquidos Penetrantes (PT) 033.pdf",
    "PQC-02 Ver 07 Trainning of Personnel in Nondestructive Tests - Capacitacion del Personal en PND’s (firmado).pdf",
    "PQC-02 Ver 07 Trainning of Personnel in Nondestructive Tests - Capacitacion del Personal en PND's (firmado).pdf",
    "PQC-05 Ver 03 Repair of Defects in Weld - Reparacion de Defectos en Soldadura (firmado).pdf",
    "PQC-13 Ver 01 Pneumatic Testing of Reinforcing Plates - Prueba Neumatica a Placas de Refuerzo (firmado).pdf",
    "API 5L 46a Ed - Line Pipe (2018).pdf",
}
# =============================================================================


def clasificar_documento_por_nombre(nombre_archivo: str, tipo_actual: str = "") -> str:
    """
    Determina el valor exacto de 'tipo' para un archivo PDF según las reglas
    oficiales de Apex Industrial Manufacturing.
    """
    nombre_limpio = (nombre_archivo or "").strip()
    for tipo_objetivo, patron in REGLAS_CLASIFICACION_TIPO:
        if re.search(patron, nombre_limpio, flags=re.IGNORECASE):
            return tipo_objetivo

    if tipo_actual and tipo_actual.strip():
        return tipo_actual.strip()

    return "procedimiento"


def determinar_archivos_vigentes(lista_sources: List[str]) -> Dict[str, str]:
    """
    Mejora Extra A: Determina qué archivos son 'vigente' y cuáles son 'obsoleto'
    (versiones antiguas superadas por una Ver XX mayor o copias duplicadas '(firmado)').
    """
    max_version_por_codigo: Dict[str, int] = {}
    patron_ver = re.compile(
        r"^([A-Z]{2,5}[\s\-_]+\d{1,3}(?:[\s\-_]+[A-Z0-9]{1,3})?)\s+Ver\.?\s*(\d+)",
        flags=re.IGNORECASE,
    )

    for src in lista_sources:
        m = patron_ver.search(src.strip())
        if m:
            codigo_base = re.sub(r"[\s\-_]+", "-", m.group(1).upper())
            ver_num = int(m.group(2))
            if ver_num > max_version_por_codigo.get(codigo_base, -1):
                max_version_por_codigo[codigo_base] = ver_num

    conjunto_sources = set(lista_sources)
    mapa_vigencia: Dict[str, str] = {}

    for src in lista_sources:
        src_clean = src.strip()
        if src_clean in ARCHIVOS_OBSOLETOS_EXPLICITOS:
            mapa_vigencia[src] = "obsoleto"
            continue

        # Si es copia '(firmado)' y también existe el PDF limpio sin '(firmado)', marcar como obsoleto
        if "(firmado)" in src_clean.lower():
            candidato_sin_firmado = re.sub(r"\s*\(firmado\)", "", src_clean, flags=re.IGNORECASE)
            if candidato_sin_firmado in conjunto_sources:
                mapa_vigencia[src] = "obsoleto"
                continue

        # Comparar número de versión contra la versión máxima del mismo código
        m = patron_ver.search(src_clean)
        if m:
            codigo_base = re.sub(r"[\s\-_]+", "-", m.group(1).upper())
            ver_num = int(m.group(2))
            # PCE-01 Ver 12 corresponde al Sistema ASME y Ver 13 al Sistema API
            if codigo_base != "PCE-01" and ver_num < max_version_por_codigo.get(codigo_base, ver_num):
                mapa_vigencia[src] = "obsoleto"
                continue

        mapa_vigencia[src] = "vigente"

    return mapa_vigencia


def validar_base_sqlite(ruta_sqlite: str) -> None:
    """
    Regla 5: Validación previa antes de procesar nada.
    Verifica que el archivo SQLite exista y contenga la tabla 'embedding_metadata'
    con las columnas esperadas.
    """
    if not os.path.exists(ruta_sqlite):
        print(f"Error: No encontré el archivo '{ruta_sqlite}' en tu proyecto.")
        sys.exit(1)

    with sqlite3.connect(ruta_sqlite) as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='embedding_metadata'"
        )
        if not cur.fetchone():
            print("Error: No encontré la tabla 'embedding_metadata' en tu archivo SQLite.")
            sys.exit(1)

        cur.execute("PRAGMA table_info(embedding_metadata)")
        columnas = {fila[1] for fila in cur.fetchall()}
        for col_req in ("id", "key", "string_value"):
            if col_req not in columnas:
                print(f"Error: No encontré la columna '{col_req}' en tu archivo.")
                sys.exit(1)


def ejecutar_reparacion() -> Dict[str, int]:
    """Ejecuta el flujo paso a paso de respaldo, diagnóstico, reparación de metadatos/vigencia y limpieza de membretes."""
    print("=" * 75)
    print("MANTENIMIENTO INTEGRAL DE BASE VECTORIAL SQLITE - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 75)

    # [1/4] Validación previa y respaldo de seguridad
    print("\n[1/4] Validando la base de datos de origen y creando respaldo de seguridad...")
    validar_base_sqlite(RUTA_SQLITE_ORIGINAL)

    os.makedirs(CARPETA_RESPALDOS, exist_ok=True)
    marca_tiempo = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_respaldo = os.path.join(CARPETA_RESPALDOS, f"chroma_backup_{marca_tiempo}.sqlite3")
    shutil.copy2(RUTA_SQLITE_ORIGINAL, ruta_respaldo)
    print(f" -> Respaldo intacto guardado en: {ruta_respaldo}")

    # [2/4] Inspección de fragmentos huérfanos, versiones y catálogo actual
    print("\n[2/4] Analizando fragmentos, tipos documentales y vigencia de archivos...")
    with sqlite3.connect(RUTA_SQLITE_ORIGINAL) as conn:
        cur = conn.cursor()

        cur.execute("SELECT COUNT(1) FROM embedding_metadata WHERE key = 'source'")
        total_fragmentos = cur.fetchone()[0]

        cur.execute("SELECT COUNT(1) FROM embedding_metadata WHERE key = 'tipo'")
        total_con_tipo_antes = cur.fetchone()[0]
        huerfanos_antes = total_fragmentos - total_con_tipo_antes

        print(f" -> Total de fragmentos en bd_vectorial: {total_fragmentos:,}")
        print(f" -> Fragmentos huérfanos (tipo = NULL):  {huerfanos_antes:,}")

        cur.execute(
            """
            SELECT s.string_value AS source,
                   sis.string_value AS sistema,
                   t.string_value AS tipo_actual,
                   COUNT(1) AS cantidad
            FROM embedding_metadata s
            LEFT JOIN embedding_metadata sis ON s.id = sis.id AND sis.key = 'sistema'
            LEFT JOIN embedding_metadata t   ON s.id = t.id   AND t.key = 'tipo'
            WHERE s.key = 'source'
            GROUP BY s.string_value, sis.string_value, t.string_value
            ORDER BY s.string_value
            """
        )
        resumen_archivos = cur.fetchall()
        lista_todos_sources = [r[0] for r in resumen_archivos if r[0]]
        mapa_vigencia = determinar_archivos_vigentes(lista_todos_sources)

        # [3/4] Clasificación de 'sistema', 'tipo', etiquetado de 'vigencia' y limpieza de membretes
        print("\n[3/4] Separando estrictamente 'sistema' (API vs ASME), 'tipo', 'vigencia' y limpiando membretes...")
        mapa_nuevo_tipo_por_source: Dict[str, Tuple[str, str, str, str]] = {}
        for source, sistema, tipo_actual, cantidad in resumen_archivos:
            nuevo_tipo = clasificar_documento_por_nombre(source, tipo_actual or "")
            estado_vigencia = mapa_vigencia.get(source, "vigente")
            # Separar estrictamente 'Procedimientos' y 'Documentos Vivos' en 'API' o 'ASME' por prefijo
            sistema_estricto = (
                sistema
                if sistema in ("API", "ASME")
                else resolver_sistema_por_archivo(Path(source), "AUTO")
            )
            mapa_nuevo_tipo_por_source[source] = (
                sistema_estricto,
                tipo_actual or "NULL",
                nuevo_tipo,
                estado_vigencia,
            )

        fragmentos_insertados = 0
        fragmentos_actualizados = 0
        fragmentos_vigencia = 0
        fragmentos_sistema_reclasificados = 0

        for source, (sistema_estricto, tipo_ant, nuevo_tipo, estado_vigencia) in mapa_nuevo_tipo_por_source.items():
            # 0) Actualizar 'sistema' si estaba como 'Procedimientos' o 'Documentos Vivos'
            cur.execute(
                """
                UPDATE embedding_metadata
                SET string_value = ?
                WHERE key = 'sistema'
                  AND (string_value IS NULL OR string_value != ?)
                  AND id IN (
                      SELECT id FROM embedding_metadata
                      WHERE key = 'source' AND string_value = ?
                  )
                """,
                (sistema_estricto, sistema_estricto, source),
            )
            fragmentos_sistema_reclasificados += cur.rowcount

            # 1) Actualizar 'tipo'
            cur.execute(
                """
                UPDATE embedding_metadata
                SET string_value = ?
                WHERE key = 'tipo'
                  AND (string_value IS NULL OR string_value != ?)
                  AND id IN (
                      SELECT id FROM embedding_metadata
                      WHERE key = 'source' AND string_value = ?
                  )
                """,
                (nuevo_tipo, nuevo_tipo, source),
            )
            fragmentos_actualizados += cur.rowcount

            cur.execute(
                """
                INSERT INTO embedding_metadata (id, key, string_value, int_value, float_value, bool_value)
                SELECT s.id, 'tipo', ?, NULL, NULL, NULL
                FROM embedding_metadata s
                WHERE s.key = 'source'
                  AND s.string_value = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM embedding_metadata t
                      WHERE t.id = s.id AND t.key = 'tipo'
                  )
                """,
                (nuevo_tipo, source),
            )
            fragmentos_insertados += cur.rowcount

            # 2) Actualizar o insertar 'vigencia' ('vigente' vs 'obsoleto')
            cur.execute(
                """
                UPDATE embedding_metadata
                SET string_value = ?
                WHERE key = 'vigencia'
                  AND (string_value IS NULL OR string_value != ?)
                  AND id IN (
                      SELECT id FROM embedding_metadata
                      WHERE key = 'source' AND string_value = ?
                  )
                """,
                (estado_vigencia, estado_vigencia, source),
            )
            fragmentos_vigencia += cur.rowcount

            cur.execute(
                """
                INSERT INTO embedding_metadata (id, key, string_value, int_value, float_value, bool_value)
                SELECT s.id, 'vigencia', ?, NULL, NULL, NULL
                FROM embedding_metadata s
                WHERE s.key = 'source'
                  AND s.string_value = ?
                  AND NOT EXISTS (
                      SELECT 1 FROM embedding_metadata v
                      WHERE v.id = s.id AND v.key = 'vigencia'
                  )
                """,
                (estado_vigencia, source),
            )
            fragmentos_vigencia += cur.rowcount

        # 3) Limpieza retroactiva de membretes repetitivos en el texto de los fragmentos (Mejora Extra C)
        cur.execute(
            """
            SELECT d.id, d.string_value
            FROM embedding_metadata d
            JOIN embedding_metadata t ON d.id = t.id AND t.key = 'tipo'
            WHERE d.key = 'chroma:document'
              AND t.string_value IN ('procedimiento', 'manual_calidad', 'flujo')
            """
        )
        filas_documentos = cur.fetchall()
        actualizaciones_texto = []
        for doc_id, texto_original in filas_documentos:
            if not texto_original:
                continue
            texto_depurado = limpiar_membretes_texto(texto_original)
            if texto_depurado and texto_depurado != texto_original:
                actualizaciones_texto.append((texto_depurado, doc_id))

        if actualizaciones_texto:
            cur.executemany(
                "UPDATE embedding_metadata SET string_value = ? WHERE id = ? AND key = 'chroma:document'",
                actualizaciones_texto,
            )
            try:
                cur.executemany(
                    "UPDATE embedding_fulltext_search SET string_value = ? WHERE rowid = ?",
                    actualizaciones_texto,
                )
            except Exception:
                pass

        conn.commit()

        # Verificar conteos posteriores
        cur.execute("SELECT COUNT(1) FROM embedding_metadata WHERE key = 'tipo'")
        total_con_tipo_despues = cur.fetchone()[0]
        huerfanos_despues = total_fragmentos - total_con_tipo_despues

        cur.execute(
            """
            SELECT string_value, COUNT(1)
            FROM embedding_metadata
            WHERE key = 'tipo'
            GROUP BY string_value
            ORDER BY COUNT(1) DESC
            """
        )
        distribucion_tipos = cur.fetchall()

        cur.execute(
            """
            SELECT string_value, COUNT(1)
            FROM embedding_metadata
            WHERE key = 'vigencia'
            GROUP BY string_value
            ORDER BY COUNT(1) DESC
            """
        )
        distribucion_vigencia = cur.fetchall()

    # [4/4] Generación de reporte de auditoría y resumen final
    print("\n[4/4] ¡Éxito! Reparación y limpieza completadas. Generando reporte...")
    archivos_obsoletos_detectados = [
        src for src, (_, _, _, vig) in sorted(mapa_nuevo_tipo_por_source.items()) if vig == "obsoleto"
    ]

    lineas_reporte = [
        "=" * 80,
        "REPORTE DE MANTENIMIENTO INTEGRAL EN SQLITE (CHROMA DB) - APEX INDUSTRIAL MANUFACTURING",
        f"Fecha de ejecución: {datetime.datetime.now().strftime('%d/%m/%Y %H:%M:%S')}",
        f"Respaldo creado en: {ruta_respaldo}",
        "=" * 80,
        f"Total de fragmentos en BD:                     {total_fragmentos:,}",
        f"Fragmentos huérfanos ANTES (tipo=NULL):        {huerfanos_antes:,}",
        f"Fragmentos huérfanos DESPUÉS:                  {huerfanos_despues:,}",
        f"Textos limpiados de membretes repetitivos:     {len(actualizaciones_texto):,}",
        "",
        "DISTRIBUCIÓN FINAL POR 'tipo' EN CHROMA DB:",
    ]
    for t_val, c_val in distribucion_tipos:
        lineas_reporte.append(f"  - {t_val:<20}: {c_val:,} fragmentos")

    lineas_reporte.append("\nDISTRIBUCIÓN POR 'vigencia' (Mejora Extra A):")
    for v_val, c_val in distribucion_vigencia:
        lineas_reporte.append(f"  - {v_val:<20}: {c_val:,} fragmentos")

    lineas_reporte.append(f"\nARCHIVOS MARCADOS COMO OBSOLETOS / DUPLICADOS ({len(archivos_obsoletos_detectados)}):")
    for src_obs in archivos_obsoletos_detectados:
        lineas_reporte.append(f"  • {src_obs}")

    lineas_reporte.append("\nDETALLE COMPLETO DE ARCHIVOS VERIFICADOS:")
    for source, (sistema, tipo_ant, nuevo_tipo, vig) in sorted(mapa_nuevo_tipo_por_source.items()):
        lineas_reporte.append(
            f"  [{sistema:<14}] {nuevo_tipo:<18} | {vig:<9} | {source}"
        )

    with open(REPORTE_SALIDA_TXT, "w", encoding="utf-8") as f_rep:
        f_rep.write("\n".join(lineas_reporte) + "\n")

    print(f" -> Fragmentos sin 'tipo' restantes:               {huerfanos_despues:,}")
    print(f" -> Fragmentos limpiados de membretes repetitivos: {len(actualizaciones_texto):,}")
    print(f" -> Archivos obsoletos/duplicados aislados:        {len(archivos_obsoletos_detectados)}")
    for src_obs in archivos_obsoletos_detectados:
        print(f"      [Obsoleto/Duplicado]: {src_obs}")
    print(f"\n -> Reporte detallado guardado en: {os.path.abspath(REPORTE_SALIDA_TXT)}")
    print("=" * 75)

    return {
        "total_fragmentos": total_fragmentos,
        "huerfanos_restantes": huerfanos_despues,
        "textos_limpiados": len(actualizaciones_texto),
        "archivos_obsoletos": len(archivos_obsoletos_detectados),
    }


if __name__ == "__main__":
    ejecutar_reparacion()
