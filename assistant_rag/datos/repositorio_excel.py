"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE DATOS: REPOSITORIO UNIFICADO DE EXCEL
=============================================================================
Propósito:
    Centralizar la lectura, normalización y consulta de archivos Excel (.xlsx)
    del SGC (Matrices de Cumplimiento e Inventarios Maestros).
    Incluye convertidor de fechas seriales, protección contra archivos corruptos
    y lector nativo XML de contingencia para operar sin librerías externas.
=============================================================================
"""

import os
import re
import zipfile
import datetime
import xml.etree.ElementTree as ET
from typing import Dict, Any, List, Optional
import pandas as pd

try:
    import streamlit as st
    STREAMLIT_DISPONIBLE = True
except ImportError:
    STREAMLIT_DISPONIBLE = False

from datos.configuracion import RUTA_INVENTARIO_PROCEDIMIENTOS_XLSX

# Límite máximo de seguridad para descompresión XML (Protección Zip-Bomb: 50MB)
MAX_TAMANO_XML_BYTES = 50 * 1024 * 1024

# Caché en memoria interna
_CACHE_INVENTARIO_PROCEDIMIENTOS: Optional[Dict[str, Dict[str, str]]] = None


def formatear_fecha_serial_excel(valor: Any) -> str:
    """
    Convierte números de serie de fecha de Excel o fechas nativas a 'DD/MM/AAAA'.

    Parámetros:
        valor: Número, texto o fecha procedente de una celda de Excel.

    Retorna:
        Cadena con la fecha en formato DD/MM/AAAA o texto limpio.
    """
    if valor is None:
        return ""
    texto = str(valor).strip()
    if not texto or texto.lower() in ("nan", "none", "nat"):
        return ""

    # Caso 1: Cadena numérica con número serial de fecha Excel (típico 30,000 a 60,000)
    if texto.isdigit():
        num = int(texto)
        if 30000 <= num <= 60000:
            fecha_base = datetime.date(1899, 12, 30)
            return (fecha_base + datetime.timedelta(days=num)).strftime("%d/%m/%Y")

    # Caso 2: Objeto fecha o timestamp
    if isinstance(valor, (datetime.date, datetime.datetime)):
        return valor.strftime("%d/%m/%Y")

    # Caso 3: Fecha ISO YYYY-MM-DD
    match_iso = re.match(r"^(\d{4})-(\d{2})-(\d{2})", texto)
    if match_iso:
        año, mes, dia = match_iso.groups()
        return f"{dia}/{mes}/{año}"

    return texto


def leer_xlsx_nativo(ruta_archivo: str) -> pd.DataFrame:
    """
    Motor de contingencia para leer archivos .xlsx extrayendo directamente el XML
    interno (sin requerir openpyxl). Protegido contra Zip-Bombs y archivos corruptos.

    Parámetros:
        ruta_archivo: Ruta al archivo .xlsx en disco.

    Retorna:
        pd.DataFrame con los datos limpios y encabezados normalizados.
    """
    if not os.path.exists(ruta_archivo):
        raise FileNotFoundError(f"[repositorio_excel] El archivo no existe: '{ruta_archivo}'")

    if os.path.getsize(ruta_archivo) == 0:
        return pd.DataFrame()

    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}

    try:
        with zipfile.ZipFile(ruta_archivo, "r") as z:
            # 1. Extraer tabla de cadenas compartidas con validación de tamaño
            shared_strings: List[str] = []
            if "xl/sharedStrings.xml" in z.namelist():
                info_ss = z.getinfo("xl/sharedStrings.xml")
                if info_ss.file_size > MAX_TAMANO_XML_BYTES:
                    raise ValueError("Archivo XML excede el límite de seguridad permitido.")

                sst = ET.fromstring(z.read("xl/sharedStrings.xml"))
                for si in sst.findall("s:si", ns):
                    texto_nodo = "".join(t.text or "" for t in si.findall(".//s:t", ns))
                    shared_strings.append(texto_nodo)

            # 2. Leer la primera hoja de trabajo
            if "xl/worksheets/sheet1.xml" not in z.namelist():
                return pd.DataFrame()

            info_sheet = z.getinfo("xl/worksheets/sheet1.xml")
            if info_sheet.file_size > MAX_TAMANO_XML_BYTES:
                raise ValueError("Hoja de cálculo excede el límite de descompresión de seguridad.")

            sheet = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
            filas_crudas = []
            for r in sheet.findall(".//s:sheetData/s:row", ns):
                fila_dict = {}
                max_columna = 0
                for c in r.findall("s:c", ns):
                    ref = c.attrib.get("r", "A1")
                    letras = "".join(ch for ch in ref if ch.isalpha())
                    indice_columna = 0
                    for ch in letras:
                        indice_columna = indice_columna * 26 + (ord(ch.upper()) - ord("A") + 1)
                    idx = max(indice_columna - 1, 0)

                    tipo = c.attrib.get("t", "")
                    v_el = c.find("s:v", ns)
                    valor = v_el.text if v_el is not None and v_el.text is not None else ""

                    if tipo == "s" and valor.isdigit() and int(valor) < len(shared_strings):
                        valor = shared_strings[int(valor)]

                    fila_dict[idx] = valor.strip()
                    if idx + 1 > max_columna:
                        max_columna = idx + 1

                if fila_dict:
                    lista_fila = [fila_dict.get(i, "") for i in range(max_columna)]
                    if any(x != "" for x in lista_fila):
                        filas_crudas.append(lista_fila)

        if not filas_crudas:
            return pd.DataFrame()

        # Determinar encabezados reales
        idx_encabezado = 0
        for i, fila in enumerate(filas_crudas[:5]):
            conteo_no_vacios = sum(1 for c in fila if c.strip())
            if conteo_no_vacios >= 3:
                idx_encabezado = i
                break

        encabezados = [
            c.strip() if c.strip() else f"Col_{j+1}"
            for j, c in enumerate(filas_crudas[idx_encabezado])
        ]
        datos = filas_crudas[idx_encabezado + 1 :]

        num_cols = len(encabezados)
        datos_alineados = []
        for fila in datos:
            if len(fila) < num_cols:
                fila = fila + [""] * (num_cols - len(fila))
            datos_alineados.append(fila[:num_cols])

        return pd.DataFrame(datos_alineados, columns=encabezados)

    except Exception as error_xml:
        raise RuntimeError(
            f"[repositorio_excel] Error al procesar XML nativo de '{ruta_archivo}': {error_xml}"
        )


def _cargar_excel_directo(ruta_archivo: str) -> pd.DataFrame:
    """Función auxiliar que intenta leer con openpyxl/pandas y activa el fallback nativo."""
    if not os.path.exists(ruta_archivo):
        raise FileNotFoundError(f"[repositorio_excel] No se encontró el archivo: '{ruta_archivo}'")

    try:
        df = pd.read_excel(ruta_archivo, engine="openpyxl")
    except Exception:
        df = leer_xlsx_nativo(ruta_archivo)

    df = df.dropna(how="all")
    df.columns = [str(col).strip() for col in df.columns]

    for col in df.columns:
        nombre_col_upper = str(col).upper()
        if any(t in nombre_col_upper for t in ["FECHA", "ALTA", "REVISION", "REVISIÓN"]):
            try:
                df[col] = df[col].apply(formatear_fecha_serial_excel)
            except Exception:
                pass

    return df


if STREAMLIT_DISPONIBLE:
    @st.cache_data(show_spinner=False)
    def cargar_excel_corporativo(ruta_archivo: str) -> pd.DataFrame:
        """Carga y almacena en memoria de Streamlit un archivo Excel del SGC."""
        return _cargar_excel_directo(ruta_archivo)
else:
    def cargar_excel_corporativo(ruta_archivo: str) -> pd.DataFrame:
        """Carga directa en memoria."""
        return _cargar_excel_directo(ruta_archivo)


def obtener_mapa_inventario_procedimientos(
    ruta_xlsx: str = RUTA_INVENTARIO_PROCEDIMIENTOS_XLSX,
) -> Dict[str, Dict[str, str]]:
    """
    Carga y cachea en memoria el catálogo del Inventario Maestro indexado por código.
    Incluye normalización precalculada para optimizar búsquedas dentro de bucles.

    Retorna:
        Diccionario asociativo clave=CÓDIGO, valor={titulo, revision, alta, responsable, etc.}
    """
    global _CACHE_INVENTARIO_PROCEDIMIENTOS
    if _CACHE_INVENTARIO_PROCEDIMIENTOS is not None:
        return _CACHE_INVENTARIO_PROCEDIMIENTOS

    mapa: Dict[str, Dict[str, str]] = {}
    if not os.path.exists(ruta_xlsx):
        _CACHE_INVENTARIO_PROCEDIMIENTOS = mapa
        return mapa

    try:
        df = cargar_excel_corporativo(ruta_xlsx)
        for _, fila in df.iterrows():
            codigo_val = ""
            for col_nombre in ["CODIGO", "CÓDIGO", "CODE"]:
                if col_nombre in fila.index and pd.notna(fila[col_nombre]):
                    codigo_val = str(fila[col_nombre]).strip().upper()
                    break

            if not codigo_val or codigo_val in ("CODIGO", "CÓDIGO", "NAN"):
                if len(fila) >= 3 and pd.notna(fila.iloc[2]):
                    codigo_val = str(fila.iloc[2]).strip().upper()

            if codigo_val and codigo_val not in ("CODIGO", "CÓDIGO", "NAN"):
                titulo = str(fila.get("NOM: PROCEDIMIENTO", fila.get("TITULO", ""))).strip()
                revision = str(fila.get("REVISION", fila.get("REVISIÓN", ""))).strip()
                responsable = str(fila.get("RESPONSABLE", "")).strip()
                sistema_inv = str(fila.get("SISTEMA", "")).strip().replace("\n", " / ")
                clasificacion = str(fila.get("CLASIFICASION", fila.get("CLASIFICACIÓN", ""))).strip()
                alta = formatear_fecha_serial_excel(fila.get("ALTA DEL FORMATO", fila.get("ALTA", "")))
                ultima_rev = formatear_fecha_serial_excel(
                    fila.get("ULTIMA REVISION", fila.get("ÚLTIMA REVISIÓN", ""))
                )
                referencias = str(fila.get("DOCUMENTOS QUE REFERENCIAN", "")).strip().replace("\n", ", ")

                mapa[codigo_val] = {
                    "codigo": codigo_val,
                    "sistema_inv": sistema_inv,
                    "clasificacion": clasificacion,
                    "titulo": titulo,
                    "revision": revision,
                    "alta": alta,
                    "ultima_revision": ultima_rev,
                    "responsable": responsable,
                    "referencias": referencias,
                }
    except Exception:
        pass

    _CACHE_INVENTARIO_PROCEDIMIENTOS = mapa
    return mapa


def buscar_ficha_inventario(texto_o_codigo: str) -> Optional[Dict[str, str]]:
    """
    Busca si una cadena de texto coincide con alguna ficha del Inventario Maestro.

    Retorna:
        Ficha técnica o None si no hay coincidencia.
    """
    if not texto_o_codigo:
        return None

    mapa = obtener_mapa_inventario_procedimientos()
    if not mapa:
        return None

    texto_upper = texto_o_codigo.strip().upper()

    if texto_upper in mapa:
        return mapa[texto_upper]

    codigo_con_guion = re.sub(r"[\s_]+", "-", texto_upper)
    if codigo_con_guion in mapa:
        return mapa[codigo_con_guion]

    for cod, ficha in mapa.items():
        patron = rf"(?<![A-Z0-9]){re.escape(cod)}(?![0-9])"
        if re.search(patron, texto_upper):
            return ficha

    return None
