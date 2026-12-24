"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO COMPARTIDO: PARSER DETERMINISTA DE BLOQUES MARKDOWN DE AGENTES
=============================================================================
Centraliza la extracción de etiquetas (<razonamiento>, <informe_auditoria>,
<borrador_campos>, <advertencias>) usada por el Agente Redactor Técnico y el
Agente Auditor Normativo, evitando corromper campos multilínea que contienen
dos puntos (ej. "2) Calificación del proveedor: aplicar PCO-01", "ISO 9001:2015",
"Responsabilidades:", "Autoridades:").
=============================================================================
"""

import re
from typing import Dict, Iterable, Optional, Set, Tuple

# Coincide con un encabezado de campo tipo:
#   cambio_propuesto: valor
#   **cambio_propuesto**: valor
#   **cambio_propuesto:** valor
#   - [cambio_propuesto]: valor
_PATRON_LINEA_CAMPO = re.compile(
    r"^\s*(?:[-*•]\s*)?(\*\*|__)?\[?([A-Za-z][A-Za-z0-9_-]{1,64})\]?(\*\*|__)?\s*:(.*)$"
)

_ETIQUETAS_BLOQUE_CONOCIDAS = (
    "razonamiento",
    "informe_auditoria",
    "borrador_campos",
    "advertencias",
)

# Palabras en español que pueden aparecer seguidas de ":" dentro de un valor multilínea
_PALABRAS_PROSA_NO_CAMPO: Set[str] = {
    "responsabilidades",
    "autoridades",
    "nota",
    "notas",
    "ejemplo",
    "ejemplos",
    "observacion",
    "observaciones",
    "accion",
    "acciones",
    "resultado",
    "hallazgo",
    "advertencia",
    "advertencias",
    "referencia",
    "referencias",
    "conclusion",
    "dictamen",
}


def extraer_etiqueta_bloque(texto: str, etiqueta: str, default: str = "") -> str:
    """
    Extrae el contenido interno de `<etiqueta>...</etiqueta>` sin distinguir mayúsculas.
    Si el LLM truncó la respuesta y omitió la etiqueta de cierre `</etiqueta>`,
    recupera el contenido hasta el siguiente bloque conocido o el final del texto.
    """
    if not texto:
        return default
    etq_esc = re.escape(etiqueta)
    patron = rf"<{etq_esc}>(.*?)</{etq_esc}>"
    m = re.search(patron, texto, re.DOTALL | re.IGNORECASE)
    if m:
        return m.group(1).strip()

    otras = "|".join(re.escape(t) for t in _ETIQUETAS_BLOQUE_CONOCIDAS if t.lower() != etiqueta.lower())
    patron_truncado = rf"<{etq_esc}>(.*?)(?=<(?:{otras})\b|$)"
    m_trunc = re.search(patron_truncado, texto, re.DOTALL | re.IGNORECASE)
    return m_trunc.group(1).strip() if m_trunc else default


def _es_clave_campo_valida(
    candidato: str,
    claves_esperadas_norm: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    """
    Valida si `candidato` representa una clave real de campo y devuelve su nombre normalizado.
    Si se proporcionan `claves_esperadas_norm`, restringe estrictamente a dichas claves.
    """
    limpio = candidato.strip()
    if not limpio:
        return None
    norm = re.sub(r'[\s"\'_-]', "", limpio.lower())

    if claves_esperadas_norm is not None:
        return claves_esperadas_norm.get(norm)

    if limpio.lower() in _PALABRAS_PROSA_NO_CAMPO:
        return None

    # Identificador con guion bajo (snake_case o similar): siempre es variable técnica
    if "_" in limpio:
        return limpio.lower()

    # Identificador de una sola palabra en minúsculas (ej. "folio", "fecha")
    if limpio.islower() and limpio.replace("-", "").isalnum():
        return limpio

    return None


def parsear_borrador_campos(
    campos_raw: str,
    campos_esperados: Optional[Iterable[str]] = None,
) -> Dict[str, str]:
    """
    Convierte el contenido del bloque `<borrador_campos>` en un diccionario `{campo: valor}`
    preservando líneas multilínea, listas numeradas con `:` y citas como `ISO 9001:2015`.
    """
    if not campos_raw:
        return {}

    claves_norm: Optional[Dict[str, str]] = None
    if campos_esperados is not None:
        lista_esp = [str(c).strip() for c in campos_esperados if str(c).strip()]
        if lista_esp:
            claves_norm = {re.sub(r'[\s"\'_-]', "", c.lower()): c for c in lista_esp}

    campos_dict: Dict[str, str] = {}
    clave_actual: Optional[str] = None

    for linea_orig in campos_raw.splitlines():
        linea = linea_orig.strip()
        if not linea:
            continue

        m = _PATRON_LINEA_CAMPO.match(linea)
        clave_detectada = _es_clave_campo_valida(m.group(2), claves_norm) if m else None

        if clave_detectada is not None and m is not None:
            clave_actual = clave_detectada
            valor_ini = m.group(4)
            abre_bold, cierra_bold = m.group(1), m.group(3)
            if abre_bold and not cierra_bold and valor_ini.startswith(abre_bold):
                valor_ini = valor_ini[len(abre_bold):]
            campos_dict[clave_actual] = valor_ini.strip()
        elif clave_actual is not None:
            previo = campos_dict[clave_actual]
            campos_dict[clave_actual] = f"{previo}\n{linea}" if previo else linea

    return campos_dict


def parsear_salida_etiquetada(
    texto: str,
    etiqueta_analisis: str,
    campos_esperados: Optional[Iterable[str]] = None,
) -> Tuple[str, Dict[str, str], str, str]:
    """
    Extrae `(analisis, campos_dict, campos_raw, advertencias)` de la salida Markdown
    del Redactor (`razonamiento`) o del Auditor (`informe_auditoria`).
    """
    analisis = extraer_etiqueta_bloque(texto, etiqueta_analisis, default="")
    campos_raw = extraer_etiqueta_bloque(texto, "borrador_campos", default="")
    advertencias = extraer_etiqueta_bloque(texto, "advertencias", default="Ninguna advertencia")
    campos_dict = parsear_borrador_campos(campos_raw, campos_esperados=campos_esperados)
    return analisis, campos_dict, campos_raw, advertencias
