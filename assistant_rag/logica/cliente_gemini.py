"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE LÓGICA: CLIENTE GOOGLE GEMINI (SDK OFICIAL google-genai)
=============================================================================
Propósito:
    Gestionar la comunicación con la API de Google Gemini (gemini-3.5-flash
    y gemini-3.5-flash-lite), reintentos con respaldo exponencial, streaming
    token a token y sanitización de mensajes técnicos.
=============================================================================
"""

import os
import re
import time
from typing import Any, Optional, Generator
from dotenv import load_dotenv
from google import genai
from google.genai import types, errors

from datos.configuracion import (
    MODELO_LLM,
    MODELO_FALLBACK,
    MAX_REINTENTOS_API,
    TIEMPO_BASE_ESPERA_SEG,
)

# Cargar variables de entorno locales
load_dotenv()


def obtener_api_key() -> str:
    """
    Obtiene y valida la existencia de la clave de autorización en el archivo .env.
    Soporta GOOGLE_API_KEY o GEMINI_API_KEY (compatible con prefijos AQ. y AIza).

    Retorna:
        Cadena con la clave de API activa.
    """
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ValueError(
            "Error: No se encontró la clave de acceso al motor de consulta en el archivo .env. "
            "Asegúrate de definir la variable GOOGLE_API_KEY."
        )
    return api_key.strip()


def crear_cliente_gemini(api_key: Optional[str] = None) -> genai.Client:
    """
    Inicializa el cliente oficial del SDK google-genai.

    Parámetros:
        api_key: Clave opcional; si no se provee, se obtiene del .env.

    Retorna:
        Instancia de genai.Client configurada.
    """
    clave = api_key or obtener_api_key()
    return genai.Client(api_key=clave)


def sanitizar_texto_usuario(texto: str) -> str:
    """
    Remueve referencias directas a proveedores externos de IA en los textos
    mostrados al usuario en pantalla, preservando la confidencialidad corporativa.

    Parámetros:
        texto: Texto crudo devuelto por el modelo.

    Retorna:
        Texto limpio adaptado a la identidad corporativa de Apex Industrial.
    """
    if not texto:
        return ""
    t = texto
    t = re.sub(
        r"\b(?:Google\s+Gemini|Gemini\s+3\.8\s+Flash|Gemini\s+3\.5\s+Flash|Gemini\s+Flash|Gemini|Google\s+AI\s+Studio)\b",
        "Auditor SGC",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(
        r"\bservidores de Google(?:\s+Gemini)?\b",
        "servidores de procesamiento",
        t,
        flags=re.IGNORECASE,
    )
    t = re.sub(r"\bGoogle\b", "Sistema SGC", t, flags=re.IGNORECASE)
    return t


def sanitizar_mensaje_error(texto_error: str) -> str:
    """
    Convierte errores técnicos de red o cuota en mensajes comprensibles y amigables.

    Parámetros:
        texto_error: Mensaje de excepción capturado.

    Retorna:
        Mensaje amigable para el operador de planta o auditor.
    """
    t = str(texto_error)
    if any(k in t.upper() for k in ["503", "UNAVAILABLE", "HIGH DEMAND", "ALTA DEMANDA", "OVERLOADED"]):
        return (
            "El servidor de consulta se encuentra temporalmente ocupado debido a alta demanda. "
            "Por favor, reintenta tu pregunta en unos segundos."
        )
    if any(k in t.upper() for k in ["429", "RESOURCE_EXHAUSTED", "QUOTA"]):
        return "Límite de solicitudes momentáneo. Por favor espera un momento y vuelve a preguntar."
    if any(k in t.upper() for k in ["TIMEOUT", "CONNECTION", "CONNECT", "11001"]):
        return "Interrupción momentánea de conexión con el servicio de procesamiento. Verifica tu red y reintenta."

    for termino in ["google", "gemini", "ai studio", "googleapis", "genai", "gemini-3.8-flash", "gemini-3.5-flash"]:
        t = re.sub(termino, "Servidor SGC", t, flags=re.IGNORECASE)
    return t


def invocar_gemini_con_reintentos(
    client: genai.Client,
    model: str = MODELO_LLM,
    contents: Any = "",
    config: Optional[types.GenerateContentConfig] = None,
    max_reintentos: int = MAX_REINTENTOS_API,
    tiempo_base: float = TIEMPO_BASE_ESPERA_SEG,
    modelo_fallback: Optional[str] = MODELO_FALLBACK,
) -> Any:
    """
    Invoca client.models.generate_content con reintentos y conmutación automática
    al modelo de respaldo (gemini-3.5-flash-lite) ante saturación o error 503/429.

    Retorna:
        Objeto respuesta de Gemini.
    """
    ultimo_error = None
    modelos_a_probar = [model]
    if modelo_fallback and modelo_fallback != model:
        modelos_a_probar.append(modelo_fallback)

    for mod_actual in modelos_a_probar:
        for intento in range(1, max_reintentos + 1):
            try:
                return client.models.generate_content(
                    model=mod_actual,
                    contents=contents,
                    config=config,
                )
            except errors.APIError as e:
                ultimo_error = e
                codigo = getattr(e, "code", None)
                mensaje = str(e)
                es_reintentable = (
                    codigo in (503, 429, 500, 502, 504)
                    or "503" in mensaje
                    or "429" in mensaje
                    or "UNAVAILABLE" in mensaje
                    or "RESOURCE_EXHAUSTED" in mensaje
                )
                if not es_reintentable:
                    raise e

                # Si el modelo principal está saturado, conmutar inmediatamente al modelo ligero
                if mod_actual == model and modelo_fallback and modelo_fallback != model:
                    break

                if intento == max_reintentos:
                    break

                time.sleep(tiempo_base)
            except Exception as ex:
                ultimo_error = ex
                if mod_actual == model and modelo_fallback and modelo_fallback != model:
                    break
                if intento == max_reintentos:
                    break
                time.sleep(tiempo_base)

    if ultimo_error:
        raise ultimo_error


def invocar_gemini_stream(
    client: genai.Client,
    model: str = MODELO_LLM,
    contents: Any = "",
    config: Optional[types.GenerateContentConfig] = None,
    modelo_fallback: Optional[str] = MODELO_FALLBACK,
) -> Generator[str, None, None]:
    """
    Genera la respuesta token a token en streaming para que aparezca fluidamente en pantalla.

    Produce:
        Fragmentos de texto conforme los genera el modelo.
    """
    try:
        for chunk in client.models.generate_content_stream(
            model=model,
            contents=contents,
            config=config,
        ):
            if chunk.text:
                yield chunk.text
    except Exception as e:
        # Conmutación inmediata en streaming ante saturación
        if modelo_fallback and modelo_fallback != model:
            for chunk in client.models.generate_content_stream(
                model=modelo_fallback,
                contents=contents,
                config=config,
            ):
                if chunk.text:
                    yield chunk.text
        else:
            raise e
