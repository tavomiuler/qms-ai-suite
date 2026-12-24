"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
CAPA DE INTERFAZ: VISTA DEL CONSULTOR TÉCNICO IA (CHAT RAG)
=============================================================================
Propósito:
    Controlar la pantalla interactiva del Consultor SGC:
      - Validación estricta de consultas de usuario (evita mensajes vacíos/DoS).
      - Asistente de formulación R-C-T-O (Rol, Contexto, Tarea, Entregable).
      - Consultas rápidas sugeridas segmentadas por entorno.
      - Transmisión en streaming token a token con avatar corporativo.
      - Desplegable de auditoría con citas y números de página oficiales.
=============================================================================
"""

import html
from typing import Optional
import streamlit as st

from datos.configuracion import (
    ETIQUETA_ENTORNO_ASME,
    ETIQUETA_ENTORNO_API_ISO,
    ENTORNO_ASME,
    ENTORNO_API_ISO,
    CONSULTAS_SUGERIDAS_POR_ENTORNO,
    LOGO_PATH,
    MAX_LONGITUD_CONSULTA,
)
from interfaz.componentes import renderizar_expander_fuentes
from logica.cliente_gemini import (
    sanitizar_texto_usuario,
    sanitizar_mensaje_error,
)
from logica.motor_rag import consultar_sgc


def procesar_y_responder_consulta(
    pregunta_texto: str,
    sistema_seleccionado: str,
    top_k: int,
    logo_b64: Optional[str] = None,
):
    """
    Registra la consulta del usuario, invoca el motor RAG en modo streaming
    y guarda la respuesta junto con sus fuentes en el estado de sesión.
    Protegido contra entradas vacías o que excedan la longitud permitida.
    """
    if not pregunta_texto or not pregunta_texto.strip():
        st.warning("⚠️ La consulta no puede estar vacía.")
        return

    pregunta_limpia = pregunta_texto.strip()
    if len(pregunta_limpia) > MAX_LONGITUD_CONSULTA:
        st.warning(f"⚠️ La consulta excede el límite máximo de {MAX_LONGITUD_CONSULTA} caracteres.")
        pregunta_limpia = pregunta_limpia[:MAX_LONGITUD_CONSULTA]

    historial_previo = list(st.session_state.get("messages", []))
    st.session_state.messages.append({"role": "user", "content": pregunta_limpia})

    with st.chat_message("user", avatar="👷"):
        st.markdown(html.escape(pregunta_limpia))

    avatar_asistente = LOGO_PATH if logo_b64 else "⚙️"
    with st.chat_message("assistant", avatar=avatar_asistente):
        contenedor_carga = st.empty()
        logo_spinner_html = (
            f'<img src="data:image/png;base64,{logo_b64}" alt="Apex Industrial">'
            if logo_b64
            else '<span style="font-size:1.5rem;">⚙️</span>'
        )
        contenedor_carga.markdown(
            f"""
            <div class="qms_suite-loading-box">
                {logo_spinner_html}
                <div class="qms_suite-loading-text">
                    Analizando normativa y procedimientos de Apex Industrial Manufacturing...
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.spinner("Consultando procedimientos y normas oficiales en el SGC..."):
            try:
                resultado = consultar_sgc(
                    pregunta=pregunta_limpia,
                    filtro_sistema=sistema_seleccionado,
                    k=top_k,
                    historial_chat=historial_previo,
                    stream=True,
                )
                fuentes_ia = resultado.get("fuentes", [])
                codigos_ia = resultado.get("codigos_detectados", [])
                archivos_ia = resultado.get("archivos_prefiltrados", [])
                consulta_reescrita_ia = resultado.get("consulta_reescrita", "")
                formato_ia = resultado.get("formato_detectado")
                stream_ia = resultado.get("stream")

                consulta_fue_reescrita = bool(
                    consulta_reescrita_ia
                    and consulta_reescrita_ia.strip().lower() != pregunta_limpia.lower()
                )

                contenedor_carga.empty()
                if consulta_fue_reescrita:
                    st.caption(f"🧠 **Memoria de Seguimiento:** `{html.escape(consulta_reescrita_ia)}`")
                if codigos_ia and archivos_ia:
                    codigos_esc = html.escape(", ".join(codigos_ia))
                    st.caption(
                        f"🎯 **Búsqueda Léxica Directa Activada:** Código(s) `{codigos_esc}` "
                        f"→ Filtrado directo sobre `{len(archivos_ia)}` archivo(s) oficial(es)."
                    )
                if formato_ia:
                    st.caption(
                        f"📑 **Entregable Estructurado:** Formato `{html.escape(formato_ia)}` aplicado al reporte de auditoría."
                    )

                if stream_ia:
                    def generador_sanitizado():
                        for fragmento in stream_ia:
                            yield sanitizar_texto_usuario(fragmento)

                    respuesta_ia = st.write_stream(generador_sanitizado())
                else:
                    respuesta_ia = sanitizar_texto_usuario(resultado.get("respuesta", "No se obtuvo respuesta."))
                    st.markdown(respuesta_ia)

                renderizar_expander_fuentes(fuentes_ia)

                st.session_state.messages.append({
                    "role": "assistant",
                    "content": respuesta_ia,
                    "fuentes": fuentes_ia,
                    "codigos_detectados": codigos_ia,
                    "archivos_prefiltrados": archivos_ia,
                    "consulta_reescrita": consulta_reescrita_ia if consulta_fue_reescrita else "",
                    "formato_detectado": formato_ia or "",
                })

            except Exception as err:
                contenedor_carga.empty()
                error_limpio = sanitizar_mensaje_error(str(err))
                mensaje_error = f"❌ **Error al procesar la consulta técnica:** {error_limpio}"
                st.error(mensaje_error)
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": mensaje_error,
                    "fuentes": [],
                })


def renderizar_vista_consultor(
    sistema_seleccionado: str,
    etiqueta_filtro: str,
    top_k: int,
    logo_b64: Optional[str] = None,
):
    """Renderiza la vista principal del chat interactivo del Consultor SGC."""
    if "messages" not in st.session_state:
        st.session_state.messages = []

    # Barra de estado superior del chat
    col_info_ent, col_btn_cambiar = st.columns([3.5, 1.2])
    with col_info_ent:
        color_borde = "#D9534F" if sistema_seleccionado == ENTORNO_ASME else "#003366"
        etiqueta_segura = html.escape(str(etiqueta_filtro))
        st.markdown(
            f"""
            <div style="background-color:#F4F6F9; border:1px solid #CBD5E1; border-left:5px solid {color_borde}; border-radius:8px; padding:10px 16px; margin-bottom:12px; font-weight:700; color:#0A2540;">
                Entorno Activo: {etiqueta_segura}
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_btn_cambiar:
        if st.button("🔀 Alternar Entorno", key="btn_switch_chat", use_container_width=True):
            nuevo_ent = (
                ETIQUETA_ENTORNO_ASME
                if etiqueta_filtro == ETIQUETA_ENTORNO_API_ISO
                else ETIQUETA_ENTORNO_API_ISO
            )
            st.session_state.entorno_normativo_etiqueta = nuevo_ent
            st.rerun()

    # Asistente R-C-T-O
    with st.expander("📋 Asistente de Consulta de Auditoría (Marco R-C-T-O: Rol, Contexto, Tarea, Entregable)", expanded=False):
        st.markdown(
            "<div style='font-size:0.85rem; color:#475569; margin-bottom:10px;'>"
            "Estructura una consulta técnica de alto nivel contrastando el proceso de planta con la normativa y seleccionando el formato deseado."
            "</div>",
            unsafe_allow_html=True,
        )
        col_r1, col_r2 = st.columns(2)
        with col_r1:
            rcto_proceso = st.text_input(
                "1. Contexto / Proceso Interno de Planta:",
                placeholder="Ej. Control de producto no conforme, Calibración de verniers, Inspección de soldadura...",
                key="rcto_proceso_inp",
            )
        with col_r2:
            normas_sug = (
                ["API Spec Q1 Ed. 10 / ISO 9001:2015", "API Spec Q1 Ed. 10", "ISO 9001:2015", "API 5L", "Todas las normas aplicables"]
                if sistema_seleccionado == ENTORNO_API_ISO
                else ["Código ASME Sección VIII Div. 1", "Código ASME Sección IX (Soldadura)", "ASME B16.5", "Todas las normas aplicables"]
            )
            rcto_norma = st.selectbox("2. Norma o Estándar de Contraste:", normas_sug, key="rcto_norma_sel")

        rcto_pregunta = st.text_area(
            "3. Tarea / Pregunta a Auditar:",
            placeholder="Ej. ¿Cuáles son los criterios de aceptación, los pasos obligatorios en taller y qué formato o registro debe firmarse?",
            key="rcto_pregunta_tx",
            height=80,
        )

        col_rf, col_rb = st.columns([2.5, 1.2])
        with col_rf:
            rcto_formato = st.selectbox(
                "4. Formato del Entregable:",
                [
                    "📊 Matriz / Tabla Comparativa (Formato Tabla)",
                    "📋 Protocolo Operativo Paso a Paso (Formato Pasos)",
                    "📜 Respaldo con Citas Textuales y Páginas (Formato Citas)",
                    "General (Estructura estándar de 4 secciones SGC)",
                ],
                key="rcto_formato_sel",
            )
        with col_rb:
            st.write("")
            st.write("")
            btn_rcto_enviar = st.button("🚀 Enviar Consulta", key="btn_enviar_rcto", use_container_width=True)

        if btn_rcto_enviar:
            if not rcto_pregunta.strip():
                st.warning("⚠️ Por favor escribe la pregunta o criterio a auditar en el campo 3.")
            else:
                tag_fmt = ""
                if "Tabla" in rcto_formato:
                    tag_fmt = "\n[📊 Formato Tabla]"
                elif "Paso a Paso" in rcto_formato:
                    tag_fmt = "\n[📋 Paso a Paso]"
                elif "Citas" in rcto_formato:
                    tag_fmt = "\n[📜 Citas y Páginas]"

                consulta_rcto = (
                    f"Contexto del Proceso: {rcto_proceso.strip() or 'Operación SGC'}\n"
                    f"Norma de Contraste: {rcto_norma}\n"
                    f"Pregunta Técnica: {rcto_pregunta.strip()}"
                    f"{tag_fmt}"
                )
                procesar_y_responder_consulta(consulta_rcto, sistema_seleccionado, top_k, logo_b64)
                st.rerun()

    # Si el chat está vacío, mostrar preguntas sugeridas del entorno
    if len(st.session_state.messages) == 0:
        avatar_asistente = LOGO_PATH if logo_b64 else "⚙️"
        with st.chat_message("assistant", avatar=avatar_asistente):
            st.markdown(
                "**Bienvenido al Sistema de Consulta Técnica y Auditoría SGC de Apex Industrial Manufacturing.**\n\n"
                f"Entorno normativo activo: **{html.escape(etiqueta_filtro)}**.\n"
                "El espacio vectorial ha sido particionado estrictamente para evitar contaminación cruzada. "
                "Selecciona una consulta rápida, usa el asistente R-C-T-O o escribe tu pregunta técnica abajo:"
            )

        sugerencias = CONSULTAS_SUGERIDAS_POR_ENTORNO.get(sistema_seleccionado, [])
        st.markdown('<div class="suggestion-section-title">⚡ Consultas Rápidas Sugeridas para este Entorno:</div>', unsafe_allow_html=True)
        columnas_sug = st.columns(2)
        disparada = None
        for idx, texto_sug in enumerate(sugerencias):
            col_actual = columnas_sug[idx % 2]
            with col_actual:
                if st.button(f"🔎 {texto_sug}", key=f"btn_sug_{idx}", use_container_width=True):
                    disparada = texto_sug
        if disparada:
            procesar_y_responder_consulta(disparada, sistema_seleccionado, top_k, logo_b64)
            st.rerun()

    else:
        # Renderizar historial existente
        avatar_asistente = LOGO_PATH if logo_b64 else "⚙️"
        for msg in st.session_state.messages:
            avatar = "👷" if msg["role"] == "user" else avatar_asistente
            with st.chat_message(msg["role"], avatar=avatar):
                st.markdown(msg["content"])
                if msg["role"] == "assistant" and msg.get("fuentes"):
                    renderizar_expander_fuentes(msg["fuentes"])

    # Entrada de texto en el chat
    pregunta_usuario = st.chat_input("Escribe tu duda técnica sobre normas o procedimientos de Apex Industrial...")
    if pregunta_usuario and pregunta_usuario.strip():
        procesar_y_responder_consulta(pregunta_usuario, sistema_seleccionado, top_k, logo_b64)
        st.rerun()
