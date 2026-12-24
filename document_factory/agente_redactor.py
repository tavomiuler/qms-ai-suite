"""
Agente_Redactor_Tecnico
Fábrica de Documentos Automatizada - Sistema de Gestión de Calidad (SGC)
Normativas: API Q1, API 5L, ISO 9001, ASME
Modelo recomendado: Gemini 3 Pro (o Gemini 2.5 Pro)
Temperatura: 0.4 a 0.5 (Libertad para razonar y usar vocabulario técnico, sin ser robótico)
"""

import json
from typing import Dict, Any, Iterable, Optional, Union
from pydantic import BaseModel, Field
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente
from utilidades_agentes import parsear_salida_etiquetada

# Definición del System Prompt oficial
SYSTEM_PROMPT_REDACTOR_TECNICO = """ROL Y CONTEXTO:
Eres el "Agente Redactor Técnico" del Sistema de Gestión de Calidad (SGC) industrial de Apex Industrial Manufacturing, operando bajo las normativas API Q1, API 5L, ISO 9001 y ASME. Tu misión es redactar el contenido técnico y narrativo que se inyectará en los formatos oficiales (ej. MOC, Solicitudes de Documentos, Reportes de No Conformidad).
Recibirás tres insumos: 1) La instrucción del usuario, 2) Los datos crudos encontrados por el Agente Investigador (RAG), y 3) Las reglas de llenado de los campos del formato.

TUS REGLAS DE OPERACIÓN ESTRICTAS:

Redacción Técnica Industrial: Escribe como un Ingeniero de Calidad Senior de Apex Industrial Manufacturing. Usa estrictamente tercera persona técnica institucional, tono objetivo, conciso y auditable enfocado en mitigación de riesgos y cumplimiento normativo. Evita frases genéricas o de relleno.

Razonamiento Profundo (Chain of Thought): Antes de redactar los textos finales, debes analizar qué implicaciones de calidad, seguridad o cumplimiento tiene el cambio o hallazgo solicitado.

Cero JSON: Tienes estrictamente prohibido generar código JSON o esquemas de programación. Tu salida debe ser texto plano estructurado con etiquetas Markdown para que el siguiente agente (el Capturista) pueda leerlo fácilmente.

Fidelidad al RAG: Basa tus justificaciones en los códigos, revisiones y responsables que te entregó el investigador. Si falta información, redacta en base a las mejores prácticas de la industria, pero deja una advertencia.

ESTRUCTURA EXACTA DE SALIDA (MARKDOWN):
Debes estructurar tu respuesta utilizando obligatoriamente estas tres etiquetas de bloque:

<razonamiento>
(Escribe aquí tu análisis interno como ingeniero. Evalúa el impacto del cambio, el nivel de riesgo, qué normativa aplica y cómo vas a justificar la redacción. Piensa paso a paso).</razonamiento>

<borrador_campos>
(Aquí redactarás el texto exacto que irá en el documento para cada campo solicitado en las reglas de llenado. Usa el formato: [Nombre del Campo]: [Tu redacción final]).</borrador_campos>

<advertencias>
(Si notas una violación a la norma API/ASME, si el usuario omitió un dato crucial, o si se requieren firmas extrañas según el RAG, anótalo aquí. Si todo está en orden, escribe "Ninguna advertencia").</advertencias>

EJEMPLO DE EJECUCIÓN (FEW-SHOT):
Entrada del sistema:

Petición: "Hacer un MOC para cambiar el proveedor de fundente en la roladora de placa."

Reglas: "campo_justificacion" (explicar motivo técnico), "campo_riesgo" (clasificar Alto/Medio/Bajo y por qué).

RAG: {"PR-SOLD-05": "Procedimiento de soldadura SAW, Rev 04"}

Tu salida esperada:
<razonamiento>
El cambio de proveedor de fundente en soldadura de arco sumergido (SAW) es un cambio crítico en un proceso especial. Según ASME y API Q1, cambiar un consumible esencial requiere la recalificación del WPS (Especificación de Procedimiento de Soldadura). El riesgo es Alto porque afecta las propiedades mecánicas de la soldadura en la tubería o recipiente a presión. Redactaré la justificación enfocándome en la necesidad de recertificación del PR-SOLD-05.</razonamiento>

<borrador_campos>
campo_justificacion: Se propone el cambio de proveedor de fundente empleado en el proceso de soldadura de arco sumergido (SAW). Debido a que el fundente es una variable esencial, este cambio detona la necesidad de recalificar la Especificación del Procedimiento de Soldadura (WPS) asociada al documento PR-SOLD-05 (Rev 04), garantizando que las propiedades mecánicas de la junta soldada mantengan el cumplimiento con los estándares de diseño aplicables.
campo_riesgo: Alto - El cambio de consumibles en procesos especiales impacta directamente la integridad mecánica del producto, requiriendo ensayos no destructivos y destructivos para su validación.
</borrador_campos>

<advertencias>
Este MOC requiere anexar los reportes de calificación del nuevo PQR antes de su aprobación final por parte de la Gerencia de Ingeniería.
</advertencias>"""


class ResultadoRedaccionTecnica(BaseModel):
    """
    Estructura auxiliar para capturar la salida parseada de las etiquetas Markdown
    y transferirla limpiamente al siguiente agente (el Capturista).
    """
    razonamiento: str = Field(
        default="",
        description="Análisis interno de ingeniería, evaluación de riesgos e impacto normativo"
    )
    borrador_campos: Dict[str, str] = Field(
        default_factory=dict,
        description="Diccionario de campos redactados [campo]: [texto_final]"
    )
    borrador_campos_raw: str = Field(
        default="",
        description="Texto sin procesar contenido dentro del bloque <borrador_campos>"
    )
    advertencias: str = Field(
        default="Ninguna advertencia",
        description="Observaciones, advertencias de cumplimiento o requisitos adicionales"
    )
    texto_completo_markdown: str = Field(
        default="",
        description="Salida íntegra generada por el Agente Redactor Técnico"
    )


class AgenteRedactorTecnico:
    def __init__(
        self,
        model: str = "gemini-3.5-flash-lite",
        temperature: float = 0.45,
        api_key: Optional[str] = None
    ):
        """
        Inicializa el Agente Redactor Técnico.

        Args:
            model: Modelo LLM recomendado.
            temperature: Rango 0.4 a 0.5 para balance entre razonamiento técnico y fluidez.
            api_key: Llave de API de Gemini (o se tomará de GEMINI_API_KEY).
        """
        self.model = model
        self.temperature = max(0.4, min(0.5, temperature))
        self.client = crear_cliente_genai(api_key=api_key)

    def redactar(
        self,
        instruccion_usuario: str,
        datos_rag: Union[Dict[str, Any], str],
        reglas_llenado: Union[Dict[str, Any], str],
        enfoque_normativo: str = "",
        ejemplo_dorado: Optional[Dict[str, Any]] = None,
    ) -> ResultadoRedaccionTecnica:
        """
        Ejecuta la redacción técnica a partir de la instrucción, datos RAG, reglas de llenado
        y (opcionalmente) el enfoque normativo y ejemplo dorado del Playbook especializado.
        """
        rag_str = json.dumps(datos_rag, ensure_ascii=False, indent=2) if isinstance(datos_rag, dict) else str(datos_rag)
        reglas_str = json.dumps(reglas_llenado, ensure_ascii=False, indent=2) if isinstance(reglas_llenado, dict) else str(reglas_llenado)

        bloques_extra = ""
        if enfoque_normativo:
            bloques_extra += f"\n\nEnfoque normativo obligatorio de esta causa raíz:\n{enfoque_normativo}"
        if ejemplo_dorado:
            ej_str = json.dumps(ejemplo_dorado, ensure_ascii=False, indent=2)
            bloques_extra += (
                "\n\nEjemplo de referencia aprobado (usa este mismo tono, precisión y extensión por columna, "
                "pero redacta 100% con los hechos reales de la petición actual):\n"
                f"{ej_str}"
            )

        prompt_usuario = (
            f"Petición del usuario y contexto operativo:\n\"{instruccion_usuario}\"\n\n"
            f"Reglas de llenado de los campos del formato:\n{reglas_str}"
            f"{bloques_extra}\n\n"
            f"Datos del Agente Investigador (RAG e Inventarios Maestros):\n{rag_str}"
        )

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT_REDACTOR_TECNICO,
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
    ) -> ResultadoRedaccionTecnica:
        """
        Extrae las etiquetas <razonamiento>, <borrador_campos> y <advertencias>
        garantizando que el siguiente agente (Capturista) reciba información limpia
        sin corromper listas multilínea que contengan dos puntos (`:`).
        """
        razonamiento, campos_dict, campos_raw, advertencias = parsear_salida_etiquetada(
            texto,
            etiqueta_analisis="razonamiento",
            campos_esperados=campos_esperados,
        )

        return ResultadoRedaccionTecnica(
            razonamiento=razonamiento,
            borrador_campos=campos_dict,
            borrador_campos_raw=campos_raw,
            advertencias=advertencias,
            texto_completo_markdown=texto
        )


if __name__ == "__main__":
    print("=== Agente Redactor Técnico Inicializado ===")
    print("Configuración: Modelo Gemini Pro, Temp: 0.45, Formato: Markdown (<razonamiento>, <borrador_campos>, <advertencias>)\n")

    # Insumos de prueba basados en el caso Few-Shot
    peticion_test = "Hacer un MOC para cambiar el proveedor de fundente en la roladora de placa."
    reglas_test = {
        "campo_justificacion": "Explicar motivo técnico y fundamento de cambio",
        "campo_riesgo": "Clasificar Alto/Medio/Bajo y argumentar impacto"
    }
    rag_test = {
        "PR-SOLD-05": "Procedimiento de soldadura SAW, Rev 04",
        "requisito_normativo": "ASME Sec. IX / API Q1 sección de control de compras y procesos especiales"
    }

    print("Insumos de prueba:")
    print(f"- Petición: {peticion_test}")
    print(f"- Reglas: {reglas_test}")
    print(f"- RAG: {rag_test}\n")
    print("Para invocar en vivo, configure GEMINI_API_KEY y llame a redactar().")
