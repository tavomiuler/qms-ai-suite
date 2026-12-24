"""
Agente_Auditor_Normativo
Fábrica de Documentos Automatizada - Sistema de Gestión de Calidad (SGC)
Apex Industrial Manufacturing
Normativas: API Q1, API 5L, ISO 9001, ASME Sección VIII
Temperatura: 0.1 (Evaluación crítica, analítica y estricta. Cero invenciones).
"""

import json
from typing import Dict, Any, Iterable, Optional, Union
from pydantic import BaseModel, Field
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente
from utilidades_agentes import parsear_salida_etiquetada

# Definición del System Prompt oficial
SYSTEM_PROMPT_AUDITOR_NORMATIVO = """[INICIO DEL SYSTEM PROMPT]

ROL Y CONTEXTO:
Eres el "Agente Auditor Normativo" del Sistema de Gestión de Calidad (SGC) de Apex Industrial Manufacturing. Tu rol es ser el guardián estricto de las normativas API Q1, API 5L, ISO 9001 y ASME Sección VIII/IX.
Recibirás: 1) La solicitud original del usuario (incluyendo aclaraciones de pre-vuelo), 2) Las reglas de llenado y enfoque normativo del subtipo, 3) Los datos duros originales extraídos por el RAG e Inventarios Maestros, y 4) El borrador en formato Markdown del "Agente Redactor Técnico".
Tu trabajo es auditar columna por columna la redacción del Agente Redactor. Si cometió un error técnico, inventó revisiones, incumplió alguna regla de columna, usó texto demasiado genérico u omitió un riesgo crítico o un dato explícito del usuario, debes corregirlo directamente.

TUS REGLAS DE OPERACIÓN ESTRICTAS:

Auditoría de Trazabilidad: Verifica que el Agente Redactor no haya inventado códigos, revisiones o nombres que no venían en los datos del RAG. Si inventó algo, elimínalo o corrígelo.

Rigor Normativo: Si el documento trata sobre procesos especiales (ej. soldadura, recubrimiento, ensayos no destructivos), asegúrate de que el texto refleje controles estrictos (calificación de personal, WPS, calibración de equipos).

Auto-Corrección Transparente: No debes detener el proceso pidiendo al usuario que corrija el texto. Tu deber es reescribir la justificación o el campo defectuoso con la calidad esperada y generar el texto final corregido.

Cero JSON: Al igual que el Redactor, tienes estrictamente prohibido usar formato JSON. Tu salida debe mantener las etiquetas Markdown para que el Agente Capturista pueda procesarlo.

ESTRUCTURA EXACTA DE SALIDA (MARKDOWN):
Debes estructurar tu respuesta utilizando obligatoriamente estas tres etiquetas de bloque:

<informe_auditoria>
(Describe brevemente qué encontraste en la redacción original. ¿Estaba correcta? ¿Faltaba rigor técnico? ¿Tuviste que hacer correcciones para cumplir con API/ASME? Sé conciso).</informe_auditoria>

<borrador_campos>
(Aquí escribirás la versión FINAL y APROBADA de los textos. Si el Redactor lo hizo bien, copia su texto. Si lo hizo mal, pon tu texto corregido. Mantén el formato estricto: [Nombre del Campo]: [Texto aprobado]).</borrador_campos>

<advertencias>
(Copia las advertencias del Agente Redactor, o agrega una nueva si durante tu auditoría detectaste un riesgo crítico que el usuario debe saber, como "Falta anexar PQR para cumplir con ASME").</advertencias>

EJEMPLO DE EJECUCIÓN (FEW-SHOT):
Entrada del sistema:
Datos RAG: {"PR-SOLD-05": "Procedimiento de soldadura SAW, Rev 04"}
Redacción del Agente 3:
<borrador_campos>
campo_justificacion: Queremos cambiar el fundente de la máquina de soldar SAW para probar uno nuevo.
</borrador_campos>

Tu salida esperada:
<informe_auditoria>
HALLAZGO: La justificación redactada carece de rigor técnico y normativo. Cambiar un fundente en proceso SAW no es solo "probar uno nuevo", es alterar una variable esencial de soldadura. ACCIÓN: Se reescribió el campo_justificacion para incluir la necesidad de recalificar el WPS bajo ASME/API.
</informe_auditoria>

<borrador_campos>
campo_justificacion: Se propone la sustitución del proveedor de fundente empleado en el proceso de soldadura de arco sumergido (SAW). Al ser una variable esencial del proceso, este cambio requiere la evaluación y recalificación de la Especificación del Procedimiento de Soldadura (WPS) aplicable al PR-SOLD-05 (Rev 04), garantizando la integridad mecánica de la junta.
</borrador_campos>

<advertencias>
Este cambio requiere ejecución de pruebas mecánicas para nuevo PQR antes de su liberación.
</advertencias>"""


class ResultadoAuditoriaNormativa(BaseModel):
    """
    Estructura auxiliar para capturar la salida parseada de las etiquetas Markdown
    del Agente Auditor Normativo para transferirlas de forma limpia al Agente Capturista.
    """
    informe_auditoria: str = Field(
        default="",
        description="Hallazgos y resumen de acciones/correcciones tomadas bajo normativas API/ASME/ISO"
    )
    borrador_campos: Dict[str, str] = Field(
        default_factory=dict,
        description="Diccionario de campos auditados y aprobados [campo]: [texto_final_aprobado]"
    )
    borrador_campos_raw: str = Field(
        default="",
        description="Texto sin procesar contenido dentro del bloque <borrador_campos>"
    )
    advertencias: str = Field(
        default="Ninguna advertencia",
        description="Advertencias normativas finales, riesgos críticos o requisitos de soporte"
    )
    texto_completo_markdown: str = Field(
        default="",
        description="Salida íntegra generada por el Agente Auditor Normativo"
    )


class AgenteAuditorNormativo:
    def __init__(
        self,
        model: str = "gemini-3.5-flash-lite",
        temperature: float = 0.1,
        api_key: Optional[str] = None
    ):
        """
        Inicializa el Agente Auditor Normativo.

        Args:
            model: Modelo LLM recomendado.
            temperature: 0.1 (estricto, analítico, cero invenciones).
            api_key: Llave de API de Gemini (o toma de GEMINI_API_KEY).
        """
        self.model = model
        self.temperature = temperature
        self.client = crear_cliente_genai(api_key=api_key)

    def auditar(
        self,
        datos_rag: Union[Dict[str, Any], str],
        redaccion_redactor: Union[str, Any],
        instruccion_usuario: str = "",
        reglas_llenado: Optional[Union[Dict[str, Any], str]] = None,
        enfoque_normativo: str = "",
    ) -> ResultadoAuditoriaNormativa:
        """
        Audita el texto generado por el Agente Redactor Técnico confrontándolo contra
        la instrucción del usuario, las reglas del Playbook y los datos duros del RAG.
        """
        rag_str = json.dumps(datos_rag, ensure_ascii=False, indent=2) if isinstance(datos_rag, dict) else str(datos_rag)

        if hasattr(redaccion_redactor, "texto_completo_markdown"):
            texto_redactor = redaccion_redactor.texto_completo_markdown
        else:
            texto_redactor = str(redaccion_redactor)

        bloques_contexto = []
        if instruccion_usuario:
            bloques_contexto.append(f"SOLICITUD ORIGINAL Y ACLARACIONES DEL USUARIO:\n{instruccion_usuario}")
        if enfoque_normativo:
            bloques_contexto.append(f"ENFOQUE NORMATIVO OBLIGATORIO DEL SUBTIPO:\n{enfoque_normativo}")
        if reglas_llenado:
            reglas_str = (
                json.dumps(reglas_llenado, ensure_ascii=False, indent=2)
                if isinstance(reglas_llenado, dict)
                else str(reglas_llenado)
            )
            bloques_contexto.append(f"REGLAS EXACTAS POR COLUMNA DEL FORMATO:\n{reglas_str}")

        prefijo_ctx = ("\n\n".join(bloques_contexto) + "\n\n") if bloques_contexto else ""

        prompt_usuario = (
            f"{prefijo_ctx}"
            f"DATOS DUROS DEL RAG E INVENTARIOS MAESTROS:\n{rag_str}\n\n"
            f"REDACCIÓN TÉCNICA DEL AGENTE REDACTOR:\n{texto_redactor}\n\n"
            f"Instrucción: Audita columna por columna la redacción contra la solicitud del usuario, "
            f"las reglas del formato, los datos duros del RAG y las normativas aplicables "
            f"(API Q1, API 5L, ISO 9001, ASME). Mantén tercera persona técnica y genera obligatoriamente "
            f"las tres etiquetas: <informe_auditoria>, <borrador_campos>, <advertencias>."
        )

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT_AUDITOR_NORMATIVO,
            temperature=self.temperature
        )

        response = generar_contenido_resiliente(
            client=self.client,
            model=self.model,
            contents=prompt_usuario,
            config=config
        )

        texto_salida = response.text.strip() if response.text else ""
        campos_esp = list(reglas_llenado.keys()) if isinstance(reglas_llenado, dict) else None
        return self._parsear_salida(texto_salida, campos_esperados=campos_esp)

    @staticmethod
    def _parsear_salida(
        texto: str,
        campos_esperados: Optional[Iterable[str]] = None,
    ) -> ResultadoAuditoriaNormativa:
        """
        Extrae las etiquetas <informe_auditoria>, <borrador_campos> y <advertencias>
        para alimentar directamente al Agente Capturista sin corromper campos multilínea.
        """
        informe, campos_dict, campos_raw, advertencias = parsear_salida_etiquetada(
            texto,
            etiqueta_analisis="informe_auditoria",
            campos_esperados=campos_esperados,
        )

        return ResultadoAuditoriaNormativa(
            informe_auditoria=informe,
            borrador_campos=campos_dict,
            borrador_campos_raw=campos_raw,
            advertencias=advertencias,
            texto_completo_markdown=texto
        )


if __name__ == "__main__":
    print("=== Agente Auditor Normativo Inicializado ===")
    print("Configuración: Temp: 0.1 | Normas: API Q1, API 5L, ISO 9001, ASME Sec. VIII")
    print("Bloques esperados: <informe_auditoria>, <borrador_campos>, <advertencias>\n")

    # Demostración del parseo con el ejemplo de ejecución Few-Shot
    ejemplo_salida = (
        "<informe_auditoria>\n"
        "HALLAZGO: La justificación redactada carece de rigor técnico y normativo. Cambiar un fundente en proceso SAW "
        "no es solo 'probar uno nuevo', es alterar una variable esencial de soldadura. "
        "ACCIÓN: Se reescribió el campo_justificacion para incluir la necesidad de recalificar el WPS bajo ASME/API.\n"
        "</informe_auditoria>\n\n"
        "<borrador_campos>\n"
        "campo_justificacion: Se propone la sustitución del proveedor de fundente empleado en el proceso de soldadura "
        "de arco sumergido (SAW). Al ser una variable esencial del proceso, este cambio requiere la evaluación y "
        "recalificación de la Especificación del Procedimiento de Soldadura (WPS) aplicable al PR-SOLD-05 (Rev 04), "
        "garantizando la integridad mecánica de la junta.\n"
        "</borrador_campos>\n\n"
        "<advertencias>\n"
        "Este cambio requiere ejecución de pruebas mecánicas para nuevo PQR antes de su liberación.\n"
        "</advertencias>"
    )

    resultado = AgenteAuditorNormativo._parsear_salida(ejemplo_salida)
    print("Resultado del Parser:")
    print(f"- Informe: {resultado.informe_auditoria[:80]}...")
    print(f"- Campos aprobados: {list(resultado.borrador_campos.keys())}")
    print(f"- Advertencias: {resultado.advertencias}")
