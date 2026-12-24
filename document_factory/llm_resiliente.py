"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO TRANSVERSAL: CLIENTE LLM RESILIENTE (REINTENTOS Y FALLBACK)
=============================================================================
Centraliza la resiliencia ante errores transitorios de la API de Google Gemini:
  - HTTP 503 UNAVAILABLE / 500 / 504 (picos de demanda del servidor)
  - HTTP 429 RESOURCE_EXHAUSTED (límite temporal de velocidad)
  - HTTP 404 NOT_FOUND (modelo retirado -> salta automáticamente al respaldo)

Provee además:
  - `generar_contenido_resiliente(...)` para los 5 agentes de la fábrica.
  - `con_resiliencia_genai(...)` context manager para proteger llamadas internas
    del Motor RAG (Mis_Herramientas) sin modificar su código fuente.
  - `limpiar_json_llm(...)` para depurar bloques ```json ... ``` antes de parsear.
=============================================================================
"""

import os
import re
import json
import time
import random
import threading
from contextlib import contextmanager
from typing import Dict, List, Optional, Any, Callable
import httpx
from google import genai
from google.genai.models import Models
from google.genai.errors import ServerError, ClientError

# Cadena oficial de modelos de respaldo (ordenados de más ligero/rápido a más capaz)
MODELOS_FALLBACK_DEFAULT: List[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-flash-lite-latest",
]

# Parámetros del Circuit Breaker (enfriamiento automático por modelo)
UMBRAL_FALLOS_CIRCUITO: int = 2
SEGUNDOS_ENFRIAMIENTO: float = 300.0  # 5 minutos

_LOCK_CIRCUITO = threading.Lock()
_FALLOS_CONSECUTIVOS: Dict[str, int] = {}
_ENFRIAMIENTO_HASTA: Dict[str, float] = {}
_MODELOS_NO_DISPONIBLES: set = set()

# Referencia al método original sin parches para evitar reintentos duplicados
_ORIG_GENERATE_CONTENT = Models.generate_content

# Control thread-safe con conteo de referencias para el parcheo temporal en con_resiliencia_genai
_LOCK_PATCH = threading.RLock()
_PATCH_REFCOUNT: int = 0
_TLS_RESILIENCIA = threading.local()


def reiniciar_circuito() -> None:
    """Reinicia el estado del circuit breaker (útil para mantenimiento o pruebas)."""
    with _LOCK_CIRCUITO:
        _FALLOS_CONSECUTIVOS.clear()
        _ENFRIAMIENTO_HASTA.clear()
        _MODELOS_NO_DISPONIBLES.clear()


def obtener_estado_circuito() -> Dict[str, Any]:
    """Devuelve el estado actual de enfriamiento y fallos consecutivos por modelo."""
    ahora = time.monotonic()
    with _LOCK_CIRCUITO:
        en_pausa = {
            m: round(max(0.0, hasta - ahora), 1)
            for m, hasta in _ENFRIAMIENTO_HASTA.items()
            if hasta > ahora
        }
        return {
            "fallos_consecutivos": dict(_FALLOS_CONSECUTIVOS),
            "en_enfriamiento_seg": en_pausa,
            "no_disponibles_404": sorted(_MODELOS_NO_DISPONIBLES),
        }


def _registrar_exito_modelo(modelo: str) -> None:
    with _LOCK_CIRCUITO:
        _FALLOS_CONSECUTIVOS[modelo] = 0
        _ENFRIAMIENTO_HASTA.pop(modelo, None)


def _registrar_fallo_transitorio(modelo: str) -> bool:
    """Incrementa fallos consecutivos; devuelve True si activó el enfriamiento."""
    ahora = time.monotonic()
    with _LOCK_CIRCUITO:
        conteo = _FALLOS_CONSECUTIVOS.get(modelo, 0) + 1
        _FALLOS_CONSECUTIVOS[modelo] = conteo
        if conteo >= UMBRAL_FALLOS_CIRCUITO:
            _ENFRIAMIENTO_HASTA[modelo] = ahora + SEGUNDOS_ENFRIAMIENTO
            return True
        return False


def _registrar_modelo_no_disponible(modelo: str) -> None:
    with _LOCK_CIRCUITO:
        _MODELOS_NO_DISPONIBLES.add(modelo)
        _ENFRIAMIENTO_HASTA.pop(modelo, None)


def _filtrar_candidatos_saludables(candidatos: List[str]) -> List[str]:
    """
    Excluye modelos 404 y pospone modelos en enfriamiento activo.
    Si todos los modelos válidos estuvieran en enfriamiento, intenta los de menor
    tiempo restante como último recurso antes de rendirse.
    """
    ahora = time.monotonic()
    with _LOCK_CIRCUITO:
        validos = [m for m in candidatos if m not in _MODELOS_NO_DISPONIBLES]
        saludables = [m for m in validos if _ENFRIAMIENTO_HASTA.get(m, 0.0) <= ahora]
        if saludables:
            return saludables
        # Último recurso: si todos están en enfriamiento, ordenar por el más próximo a liberarse
        return sorted(validos, key=lambda m: _ENFRIAMIENTO_HASTA.get(m, 0.0))


def crear_cliente_genai(api_key: Optional[str] = None) -> genai.Client:
    """
    Crea el cliente oficial google-genai tomando la clave explícita o de entorno.
    Carga `.env` bajo demanda si las variables de clave aún no están presentes.
    """
    clave = (api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not clave:
        try:
            from dotenv import load_dotenv
            ruta_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
            if os.path.isfile(ruta_env):
                load_dotenv(dotenv_path=ruta_env, override=False)
            clave = (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
        except Exception:
            pass
    if not clave:
        raise ValueError(
            "No se encontró GEMINI_API_KEY ni GOOGLE_API_KEY en el entorno ni en .env."
        )
    return genai.Client(api_key=clave)


def construir_cadena_modelos(
    modelo_principal: Optional[str],
    fallback_models: Optional[List[str]] = None,
) -> List[str]:
    """
    Construye una lista deduplicada de modelos iniciando por el solicitado
    y continuando con los modelos de respaldo configurados.
    """
    candidatos: List[str] = []
    if modelo_principal:
        candidatos.append(modelo_principal)

    # Permitir sobreescribir o anteponer modelos desde variables de entorno si existen
    for env_var in ("MODELO_LLM", "MODELO_FALLBACK"):
        val = os.environ.get(env_var, "").strip()
        if val and val not in candidatos:
            candidatos.append(val)

    for m in (fallback_models or MODELOS_FALLBACK_DEFAULT):
        if m and m not in candidatos:
            candidatos.append(m)

    return candidatos


def _es_error_transitorio(err: Exception) -> bool:
    if isinstance(
        err,
        (
            ServerError,
            TimeoutError,
            ConnectionError,
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
        ),
    ):
        return True
    if isinstance(err, ClientError):
        code = getattr(err, "code", None)
        if code is not None:
            return code == 429
        msg = str(err)
        if re.search(r"\b429\b", msg) or "RESOURCE_EXHAUSTED" in msg:
            return True
    return False


def _es_modelo_no_encontrado(err: Exception) -> bool:
    if isinstance(err, ClientError):
        code = getattr(err, "code", None)
        if code is not None:
            return code == 404
        msg = str(err)
        if re.search(r"\b404\b", msg) or "NOT_FOUND" in msg:
            return True
    return False


def _ejecutar_con_resiliencia(
    invocar_modelo: Callable[[str], Any],
    modelo_principal: Optional[str],
    fallback_models: Optional[List[str]] = None,
    max_rondas: int = 3,
    espera_base: float = 1.5,
    etiqueta_log: str = "LLM",
) -> Any:
    """
    Núcleo único de reintentos con Circuit Breaker y failover inmediato entre modelos.
    Reutilizado tanto por `generar_contenido_resiliente` como por `con_resiliencia_genai`.
    """
    candidatos_base = construir_cadena_modelos(modelo_principal, fallback_models)
    ultimo_error: Optional[Exception] = None
    rondas_totales = max(1, int(max_rondas))

    for ronda in range(rondas_totales):
        candidatos = _filtrar_candidatos_saludables(candidatos_base)
        if not candidatos:
            break
        hubo_transitorio_en_ronda = False
        for modelo_actual in candidatos:
            try:
                respuesta = invocar_modelo(modelo_actual)
                _registrar_exito_modelo(modelo_actual)
                return respuesta
            except Exception as err:
                ultimo_error = err
                if _es_modelo_no_encontrado(err):
                    _registrar_modelo_no_disponible(modelo_actual)
                    print(
                        f"  [{etiqueta_log} Fallback] Modelo '{modelo_actual}' no disponible (404). Excluido de la sesión.",
                        flush=True,
                    )
                    continue
                if _es_error_transitorio(err):
                    hubo_transitorio_en_ronda = True
                    pausado = _registrar_fallo_transitorio(modelo_actual)
                    if pausado:
                        print(
                            f"  [{etiqueta_log} Circuit Breaker] '{modelo_actual}' alcanzó {UMBRAL_FALLOS_CIRCUITO} fallos seguidos. "
                            f"En pausa por {int(SEGUNDOS_ENFRIAMIENTO // 60)} min; saltando al siguiente modelo...",
                            flush=True,
                        )
                    else:
                        print(
                            f"  [{etiqueta_log} Retry] '{modelo_actual}' saturado ({type(err).__name__}). "
                            "Probando siguiente respaldo...",
                            flush=True,
                        )
                    continue
                # Otros errores de cliente (400 Bad Request, 401/403 Auth) no se reintentan
                raise

        if hubo_transitorio_en_ronda and ronda < rondas_totales - 1 and espera_base > 0:
            espera = espera_base * (ronda + 1) + random.uniform(0.2, 0.8)
            print(
                f"  [{etiqueta_log} Backoff] Ronda {ronda + 1}/{rondas_totales} agotada; reintentando en {espera:.1f}s...",
                flush=True,
            )
            time.sleep(espera)

    if ultimo_error is not None:
        raise ultimo_error
    raise RuntimeError("No hay modelos disponibles para ejecutar generate_content.")


def generar_contenido_resiliente(
    client: genai.Client,
    model: str,
    contents: Any,
    config: Optional[Any] = None,
    fallback_models: Optional[List[str]] = None,
    max_rondas: int = 3,
    espera_base: float = 1.5,
) -> Any:
    """
    Ejecuta `client.models.generate_content` con reintentos exponenciales
    y rotación automática de modelos ante 503/429/404 y fallos transitorios de red.
    """
    def _invocar(modelo_actual: str) -> Any:
        kwargs: Dict[str, Any] = {"model": modelo_actual, "contents": contents}
        if config is not None:
            kwargs["config"] = config
        return _ORIG_GENERATE_CONTENT(client.models, **kwargs)

    return _ejecutar_con_resiliencia(
        invocar_modelo=_invocar,
        modelo_principal=model,
        fallback_models=fallback_models,
        max_rondas=max_rondas,
        espera_base=espera_base,
        etiqueta_log="LLM",
    )


def _wrapped_generate_content(self_models, *args, **kwargs):
    """Wrapper único instalado durante `con_resiliencia_genai`; lee la configuración del hilo actual."""
    pila = getattr(_TLS_RESILIENCIA, "stack", None)
    if not pila:
        return _ORIG_GENERATE_CONTENT(self_models, *args, **kwargs)

    fallback_models, max_rondas = pila[-1]
    modelo_solicitado = kwargs.get("model")
    if modelo_solicitado is None and len(args) >= 1:
        modelo_solicitado = args[0]

    def _invocar(modelo_actual: str) -> Any:
        call_kwargs = dict(kwargs)
        call_args = list(args)
        if "model" in call_kwargs or len(call_args) == 0:
            call_kwargs["model"] = modelo_actual
        else:
            call_args[0] = modelo_actual
        return _ORIG_GENERATE_CONTENT(self_models, *call_args, **call_kwargs)

    return _ejecutar_con_resiliencia(
        invocar_modelo=_invocar,
        modelo_principal=modelo_solicitado,
        fallback_models=fallback_models,
        max_rondas=max_rondas,
        espera_base=1.5,
        etiqueta_log="RAG",
    )


@contextmanager
def con_resiliencia_genai(
    fallback_models: Optional[List[str]] = None,
    max_rondas: int = 3,
):
    """
    Context manager thread-safe (con conteo de referencias y pila thread-local) para
    proteger llamadas indirectas a google.genai contra 503/429/404 compartiendo el
    mismo Circuit Breaker global con los 5 agentes.
    """
    global _PATCH_REFCOUNT
    pila = getattr(_TLS_RESILIENCIA, "stack", None)
    if pila is None:
        pila = []
        _TLS_RESILIENCIA.stack = pila

    pila.append((fallback_models, max_rondas))
    with _LOCK_PATCH:
        if _PATCH_REFCOUNT == 0:
            Models.generate_content = _wrapped_generate_content  # type: ignore[method-assign, assignment]
        _PATCH_REFCOUNT += 1
    try:
        yield
    finally:
        pila.pop()
        with _LOCK_PATCH:
            _PATCH_REFCOUNT = max(0, _PATCH_REFCOUNT - 1)
            if _PATCH_REFCOUNT == 0:
                Models.generate_content = _ORIG_GENERATE_CONTENT  # type: ignore[method-assign]


def _extraer_candidato_raw_decode(texto: str, preferir_objeto: bool = True) -> Optional[tuple]:
    """
    Escanea el texto usando `json.JSONDecoder().raw_decode` para localizar el primer
    payload JSON válido tolerando prosa previa/posterior, corchetes literales y
    triples backticks internos dentro de cadenas JSON.
    Devuelve `(objeto_decodificado, subcadena_json)` o `None`.
    """
    decoder = json.JSONDecoder()
    primer_no_objeto: Optional[tuple] = None

    for idx, ch in enumerate(texto):
        if ch not in ("{", "["):
            continue
        try:
            obj, fin = decoder.raw_decode(texto, idx)
        except json.JSONDecodeError:
            continue
        sub = texto[idx:fin].strip()
        es_obj_valido = isinstance(obj, dict) or (
            isinstance(obj, list) and len(obj) == 1 and isinstance(obj[0], dict)
        )
        if not preferir_objeto or es_obj_valido:
            return obj, sub
        if primer_no_objeto is None:
            primer_no_objeto = (obj, sub)

    return primer_no_objeto


def limpiar_json_llm(texto: Optional[str]) -> str:
    """
    Extrae y limpia el bloque JSON de la salida de un LLM, tolerando bloques
    Markdown ```json ... ```, triples backticks internos y prosa antes o después del JSON.
    """
    limpio = (texto or "").strip()
    if not limpio:
        return ""

    encontrado = _extraer_candidato_raw_decode(limpio, preferir_objeto=True)
    if encontrado is not None:
        return encontrado[1]

    # Respaldo para entradas malformadas: quitar solo cercas externas para preservar JSONDecodeError claro
    if limpio.startswith("```"):
        limpio = re.sub(r"^```(?:json)?\s*", "", limpio, count=1, flags=re.IGNORECASE)
        limpio = re.sub(r"\s*```$", "", limpio, count=1).strip()

    return limpio


def extraer_json_seguro(texto: Optional[str], esperar_objeto: bool = True) -> Any:
    """
    Parsea JSON devuelto por un LLM limpiando cercas Markdown y prosa accidental.
    Si `esperar_objeto=True` y el LLM devolvió una lista de un único dict `[ {...} ]`,
    desenvuelve automáticamente el dict.
    """
    limpio = (texto or "").strip()
    if not limpio:
        raise ValueError("El modelo LLM devolvió una respuesta vacía cuando se esperaba JSON.")

    encontrado = _extraer_candidato_raw_decode(limpio, preferir_objeto=esperar_objeto)
    if encontrado is not None:
        datos = encontrado[0]
    else:
        datos = json.loads(limpiar_json_llm(limpio))

    if esperar_objeto and isinstance(datos, list) and len(datos) == 1 and isinstance(datos[0], dict):
        return datos[0]
    if esperar_objeto and not isinstance(datos, dict):
        raise ValueError(f"Se esperaba un objeto JSON (dict), pero se recibió {type(datos).__name__}.")
    return datos
