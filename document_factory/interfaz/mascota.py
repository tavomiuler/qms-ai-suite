"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: ASISTENTE INDUSTRIAL QMS-BOT (MASCOTA CORPORATIVA SGC)
=============================================================================
Módulo desacoplado y reutilizable para renderizar a QMS-Bot en 3 superficies:
  1. Sidebar (`html_mascota_sidebar` / `renderizar_mascota_sidebar`):
     Identidad constante y estado contextual discreto sobre fondo #273444.
  2. Pre-vuelo y Pipeline (`html_mascota_prevuelo`, `html_mascota_pipeline`):
     Feedback visual por etapa real (pensando, investigando RAG, redactando,
     auditando, éxito SHA-256 o alerta de gobernanza).
  3. Empty States (`html_empty_state_qmsbot` / `renderizar_empty_state_qmsbot`):
     Guía amigable cuando aún no hay documentos generados o un filtro da 0 filas.
=============================================================================
"""

import os
import html
import base64
from functools import lru_cache
from typing import Dict, Tuple
import streamlit as st

DIRECTORIO_MASCOTA: str = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "assets",
    "mascota",
)

ASSETS_QMSBOT: Dict[str, str] = {
    "saludo": "qmsbot_saludo.png",
    "auditoria": "qmsbot_auditoria.png",
    "produccion": "qmsbot_produccion.png",
    "documentos": "qmsbot_documentos.png",
    "feliz": "avatar_feliz.png",
    "procesando": "avatar_procesando.png",
    "alerta": "avatar_alerta.png",
}


@lru_cache(maxsize=16)
def _leer_png_b64_cacheado(ruta: str, mtime_ns: int) -> str:
    """Codifica un asset PNG en Base64 invalidando caché automáticamente si cambia en disco."""
    _ = mtime_ns
    with open(ruta, "rb") as fp:
        return base64.b64encode(fp.read()).decode("ascii")


def obtener_asset_qmsbot_b64(clave: str) -> str:
    """Devuelve el string Base64 del asset solicitado (o cadena vacía si no existe)."""
    nombre = ASSETS_QMSBOT.get(clave, ASSETS_QMSBOT["feliz"])
    ruta = os.path.join(DIRECTORIO_MASCOTA, nombre)
    if not os.path.isfile(ruta):
        return ""
    try:
        mtime_ns = os.stat(ruta).st_mtime_ns
        return _leer_png_b64_cacheado(ruta, mtime_ns)
    except OSError:
        return ""


def _tag_img_qmsbot(clave: str, alt: str, clase_css: str = "") -> str:
    """Construye la etiqueta `<img>` embebida en Base64 o un ícono de respaldo limpio."""
    b64 = obtener_asset_qmsbot_b64(clave)
    alt_esc = html.escape(alt)
    cls_attr = f' class="{html.escape(clase_css)}"' if clase_css else ""
    if b64:
        return f'<img src="data:image/png;base64,{b64}" alt="{alt_esc}"{cls_attr}/>'
    return f'<span class="ms-icon" title="{alt_esc}">smart_toy</span>'


def html_mascota_sidebar(
    rag_listo: bool,
    inv_disponibles: int,
    formatos_activos: int,
    vista_activa: str = "Generar Documento",
) -> str:
    """
    Construye la tarjeta compacta de QMS-Bot para el Sidebar (#273444).
    Cambia automáticamente a expresión de alerta si la base vectorial o inventarios requieren atención.
    """
    saludable = bool(rag_listo and inv_disponibles > 0)
    clave_avatar = "feliz" if saludable else "alerta"
    clase_estado = "qmsbot-ring-ok" if saludable else "qmsbot-ring-warn"
    etiqueta_estado = "En línea" if saludable else "Revisar"

    if not rag_listo:
        mensaje = "Base normativa en espera; verificando motor vectorial local."
    elif inv_disponibles <= 0:
        mensaje = "Verifica la ruta de Inventarios Maestros Excel."
    elif vista_activa == "Historial y Bitácoras":
        mensaje = "Custodiando bitácoras y sellos SHA-256 de auditoría."
    elif vista_activa == "Catálogo de Formatos":
        plural = "activo" if formatos_activos == 1 else "activos"
        mensaje = f"{formatos_activos} formato {plural} y {inv_disponibles} registros maestros."
    elif vista_activa == "Vigencia Documental":
        mensaje = "Controlando revisiones vigentes, WPS, DPS y OCR inteligente."
    else:
        mensaje = "Listo para redactar y auditar tu próximo formato SGC."

    img_html = _tag_img_qmsbot(clave_avatar, "QMS-Bot Asistente SGC", "qmsbot-sidebar-avatar-img")
    return (
        f'<div class="qmsbot-sidebar-card">'
        f'<div class="qmsbot-sidebar-avatar {clase_estado}">{img_html}</div>'
        f'<div class="qmsbot-sidebar-copy">'
        f'<div class="qmsbot-sidebar-top">'
        f'<span class="qmsbot-sidebar-name">QMS-BOT · SGC</span>'
        f'<span class="qmsbot-sidebar-pill {"ok" if saludable else "warn"}">{html.escape(etiqueta_estado)}</span>'
        f'</div>'
        f'<div class="qmsbot-sidebar-msg">{html.escape(mensaje)}</div>'
        f'</div>'
        f'</div>'
    )


def renderizar_mascota_sidebar(
    rag_listo: bool,
    inv_disponibles: int,
    formatos_activos: int,
    vista_activa: str = "Generar Documento",
) -> None:
    """Renderiza la tarjeta de QMS-Bot en el Sidebar de Streamlit."""
    st.markdown(
        html_mascota_sidebar(
            rag_listo=rag_listo,
            inv_disponibles=inv_disponibles,
            formatos_activos=formatos_activos,
            vista_activa=vista_activa,
        ),
        unsafe_allow_html=True,
    )


def _resolver_pose_pipeline(
    paso_actual: int,
    completado: bool,
    en_error: bool,
    mensaje_estado: str,
    tiempo_total: float,
) -> Tuple[str, str, str, str]:
    """Devuelve `(clave_asset, tono_css, titulo_qmsbot, subtitulo_qmsbot)` según la etapa real."""
    if en_error:
        return (
            "alerta",
            "error",
            "QMS-Bot detectó una interrupción en la corrida",
            mensaje_estado or "Revisa el mensaje de detalle abajo para volver a ejecutar el pipeline.",
        )
    if completado:
        suf_t = f" en {tiempo_total:.1f}s" if tiempo_total > 0 else ""
        return (
            "auditoria",
            "done",
            f"¡Documento SGC verificado y sellado{suf_t}!",
            "Cumplimiento revisado e integridad OpenXML firmada con SHA-256. Puedes descargarlo o afinar campos en la Sección 03.",
        )
    if paso_actual <= 0:
        return (
            "feliz",
            "idle",
            "QMS-Bot · Copiloto de Calidad y Normativas en espera",
            "Describe tu solicitud arriba; coordinaré inventarios, normas API Q1 / ISO 9001 / ASME, redacción y auditoría.",
        )
    if paso_actual == 1:
        return (
            "procesando",
            "active",
            "Etapa 1/6 · Analizando solicitud y Playbook SGC",
            mensaje_estado or "Identificando formato oficial, causa raíz y alcance normativo aplicable...",
        )
    if paso_actual == 2:
        return (
            "produccion",
            "active",
            "Etapa 2/6 · Cruzando Inventarios Maestros y ChromaDB",
            mensaje_estado or "Extrayendo evidencia determinista de listas maestras y cláusulas normativas...",
        )
    if paso_actual == 3:
        return (
            "documentos",
            "active",
            "Etapa 3/6 · Redactando justificación técnica auditable",
            mensaje_estado or "Aplicando reglas del Playbook especializado y trazabilidad documental...",
        )
    if paso_actual == 4:
        return (
            "auditoria",
            "active",
            "Etapa 4/6 · Auditando cumplimiento columna por columna",
            mensaje_estado or "Verificando rigor técnico frente a API Spec Q1, ISO 9001:2015 y ASME...",
        )
    if paso_actual == 5:
        return (
            "documentos",
            "active",
            "Etapa 5/6 · Empaquetando campos y reservas de firma",
            mensaje_estado or "Estructurando JSON final y asegurando celdas vacías para firmas autógrafas...",
        )
    return (
        "auditoria",
        "active",
        "Etapa 6/6 · Inyectando plantilla Office y sello SHA-256",
        mensaje_estado or "Generando documento oficial OpenXML y bitácora auditable...",
    )


def html_mascota_pipeline(
    paso_actual: int = 0,
    completado: bool = False,
    mensaje_estado: str = "",
    en_error: bool = False,
    tiempo_total: float = 0.0,
) -> str:
    """Construye la franja de acompañamiento de QMS-Bot dentro del Stepper del Pipeline."""
    clave_asset, tono, titulo, subtitulo = _resolver_pose_pipeline(
        paso_actual=paso_actual,
        completado=completado,
        en_error=en_error,
        mensaje_estado=mensaje_estado,
        tiempo_total=tiempo_total,
    )
    es_pose_completa = clave_asset in ("auditoria", "produccion", "documentos")
    clase_fig = "qmsbot-pipe-fig full" if es_pose_completa else "qmsbot-pipe-fig avatar"
    img_html = _tag_img_qmsbot(clave_asset, f"QMS-Bot {clave_asset}", "qmsbot-pipe-img")
    return (
        f'<div class="qmsbot-pipeline-strip {tono}">'
        f'<div class="{clase_fig}">{img_html}</div>'
        f'<div class="qmsbot-pipe-body">'
        f'<div class="qmsbot-pipe-title">{html.escape(titulo)}</div>'
        f'<div class="qmsbot-pipe-sub">{html.escape(subtitulo)}</div>'
        f'</div>'
        f'</div>'
    )


def html_mascota_prevuelo(
    modo: str = "aclaracion",
    titulo: str = "",
    detalle: str = "",
) -> str:
    """
    Construye el aviso compacto de QMS-Bot para Pre-vuelo Inteligente (`modo='aclaracion'`)
    o para Bloqueo de Gobernanza (`modo='bloqueo'`).
    """
    es_bloqueo = modo == "bloqueo"
    clave = "alerta" if es_bloqueo else "procesando"
    tono = "warn" if es_bloqueo else "think"
    tit = titulo or (
        "QMS-Bot · Resguardo de Gobernanza SGC activado"
        if es_bloqueo
        else "QMS-Bot · Revisión rápida de Pre-vuelo antes de redactar"
    )
    det = detalle or (
        "Este tipo de cambio requiere autorización directa de Alta Dirección / Gerencia SGC. Descarga la plantilla vacía o reclasifica si es un ajuste operativo."
        if es_bloqueo
        else "Detecté algunos detalles opcionales que harán el documento 100% preciso en auditoría. Respóndelos brevemente o pulsa omitir si deseas continuar directo."
    )
    img_html = _tag_img_qmsbot(clave, "QMS-Bot Pre-vuelo", "qmsbot-prevuelo-img")
    return (
        f'<div class="qmsbot-prevuelo-banner {tono}">'
        f'<div class="qmsbot-prevuelo-avatar">{img_html}</div>'
        f'<div style="min-width:0;">'
        f'<div class="qmsbot-prevuelo-title">{html.escape(tit)}</div>'
        f'<div class="qmsbot-prevuelo-sub">{html.escape(det)}</div>'
        f'</div>'
        f'</div>'
    )


def html_empty_state_qmsbot(
    titulo: str,
    descripcion: str,
    sugerencia: str = "",
    pose: str = "saludo",
    etiqueta_modulo: str = "QMS-BOT · ASISTENTE DIGITAL SGC",
) -> str:
    """Construye una tarjeta Empty State corporativa con ilustración de QMS-Bot."""
    clave = pose if pose in ASSETS_QMSBOT else "saludo"
    img_html = _tag_img_qmsbot(clave, f"QMS-Bot {clave}", "qmsbot-empty-img")
    tip_html = (
        f'<div class="qmsbot-empty-tip">'
        f'<span class="ms-icon" style="font-size:15px;color:#003366;">tips_and_updates</span>'
        f'<span>{html.escape(sugerencia)}</span>'
        f'</div>'
        if sugerencia
        else ""
    )
    return (
        f'<div class="qmsbot-empty-card">'
        f'<div class="qmsbot-empty-visual">{img_html}</div>'
        f'<div class="qmsbot-empty-content">'
        f'<div class="qmsbot-empty-eyebrow">{html.escape(etiqueta_modulo)}</div>'
        f'<div class="qmsbot-empty-title">{html.escape(titulo)}</div>'
        f'<div class="qmsbot-empty-desc">{html.escape(descripcion)}</div>'
        f'{tip_html}'
        f'</div>'
        f'</div>'
    )


def renderizar_empty_state_qmsbot(
    titulo: str,
    descripcion: str,
    sugerencia: str = "",
    pose: str = "saludo",
    etiqueta_modulo: str = "QMS-BOT · ASISTENTE DIGITAL SGC",
) -> None:
    """Renderiza una tarjeta Empty State corporativa con QMS-Bot en Streamlit."""
    st.markdown(
        html_empty_state_qmsbot(
            titulo=titulo,
            descripcion=descripcion,
            sugerencia=sugerencia,
            pose=pose,
            etiqueta_modulo=etiqueta_modulo,
        ),
        unsafe_allow_html=True,
    )
