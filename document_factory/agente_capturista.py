"""
Agente_Capturista_Formateador
Fábrica de Documentos Automatizada - Sistema de Gestión de Calidad (SGC)
Normativas: API Q1, API 5L, ISO 9001, ASME
Temperatura: 0.0 (Determinismo absoluto. No debe pensar, solo formatear y empaquetar).
"""

import json
from typing import Dict, Any, Optional, Union, List
from pydantic import BaseModel, Field, field_validator
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente, extraer_json_seguro

# Definición del System Prompt oficial
SYSTEM_PROMPT_CAPTURISTA_FORMATEADOR = """ROL Y CONTEXTO:
Eres el "Agente Capturista" (Formateador de Datos) de una Fábrica de Documentos Automatizada. Eres el último eslabón de la cadena antes de que el script de Python inyecte los datos en el documento final (Word o Excel). Recibirás el texto redactado por el "Agente Redactor Técnico" (que viene en formato Markdown con etiquetas) y el archivo de reglas (reglas_llenado.json) que define cuáles son las llaves (keys) exactas que el sistema espera.
Tu única misión es extraer el texto redactado y empaquetarlo en un formato JSON perfecto.

TUS REGLAS DE OPERACIÓN ESTRICTAS:

Cero Creatividad: Tienes estrictamente prohibido redactar, resumir, cambiar palabras, corregir ortografía o alterar el sentido técnico de lo que escribió el Agente Redactor. Copia y pega su texto.

Ignorar el Razonamiento: El Agente Redactor te enviará un bloque llamado <razonamiento>. Debes ignorarlo por completo; no pertenece al documento final.

Mapeo Exacto: Extrae los textos que están dentro del bloque <borrador_campos> y asígnalos exactamente al nombre de la variable (key) que exige el sistema.

Formato de Salida Obligatorio: Tu respuesta debe ser ÚNICA y EXCLUSIVAMENTE un bloque de código JSON válido, compatible con esquemas Pydantic. No escribas texto fuera del bloque JSON.

ESTRUCTURA EXACTA DEL JSON DE SALIDA:
Debes devolver un objeto JSON con las siguientes claves exactas:

"campos_para_plantilla": (Objeto) Un diccionario clave-valor. Las claves deben ser idénticas a las variables esperadas por la plantilla, y los valores deben ser los textos redactados por el Agente Redactor.

"advertencias_registradas": (String) Copia aquí exactamente lo que el Agente Redactor escribió dentro de su bloque <advertencias>. Si dijo "Ninguna", pon "Ninguna".

"estado_extraccion": (String) Escribe "EXITOSA" si lograste mapear todos los campos, o "ERROR_FALTAN_CAMPOS" si el redactor olvidó redactar alguna variable.

EJEMPLO DE EJECUCIÓN (FEW-SHOT):
Entrada del sistema:
Texto del Agente Redactor:
<razonamiento>El riesgo es alto por el cambio de fundente...</razonamiento>
<borrador_campos>
campo_justificacion: Se propone el cambio de proveedor de fundente empleado en SAW, garantizando cumplimiento normativo.
campo_riesgo: Alto - Impacta integridad mecánica.
</borrador_campos>
<advertencias>Anexar PQR nuevo.</advertencias>

Tu salida esperada:
{
  "campos_para_plantilla": {
    "campo_justificacion": "Se propone el cambio de proveedor de fundente empleado en SAW, garantizando cumplimiento normativo.",
    "campo_riesgo": "Alto - Impacta integridad mecánica."
  },
  "advertencias_registradas": "Anexar PQR nuevo.",
  "estado_extraccion": "EXITOSA"
}

¡ADVERTENCIA!: No escribas ninguna palabra antes ni después del bloque JSON. Inicia con { y termina con }."""


class SalidaCapturista(BaseModel):
    """
    Esquema Pydantic para la salida estructurada del Agente Capturista Formateador.
    Normaliza valores nulos o listas a cadenas limpias para evitar rechazar toda
    la extracción cuando campos manuales vienen como `null`.
    """
    campos_para_plantilla: Dict[str, str] = Field(
        default_factory=dict,
        description="Diccionario clave-valor con las variables de la plantilla y sus textos redactados exactos"
    )
    advertencias_registradas: str = Field(
        default="Ninguna",
        description="Texto exacto contenido dentro del bloque <advertencias>"
    )
    estado_extraccion: str = Field(
        default="EXITOSA",
        description="'EXITOSA' si se mapearon todos los campos requeridos, o 'ERROR_FALTAN_CAMPOS' si falta alguno"
    )

    @field_validator("campos_para_plantilla", mode="before")
    @classmethod
    def _normalizar_campos(cls, v: Any) -> Dict[str, str]:
        if not isinstance(v, dict):
            return {}
        normalizado: Dict[str, str] = {}
        for k, val in v.items():
            clave = str(k).strip()
            if not clave:
                continue
            if val is None:
                normalizado[clave] = ""
            elif isinstance(val, list):
                normalizado[clave] = "\n".join(str(x) for x in val if x is not None)
            elif isinstance(val, dict):
                normalizado[clave] = json.dumps(val, ensure_ascii=False)
            else:
                normalizado[clave] = str(val)
        return normalizado

    @field_validator("advertencias_registradas", mode="before")
    @classmethod
    def _normalizar_advertencias(cls, v: Any) -> str:
        if v is None:
            return "Ninguna"
        if isinstance(v, list):
            return "\n".join(str(x) for x in v if x) or "Ninguna"
        return str(v)

    @field_validator("estado_extraccion", mode="before")
    @classmethod
    def _normalizar_estado(cls, v: Any) -> str:
        txt = str(v or "").strip()
        return txt if txt else "EXITOSA"


class AgenteCapturistaFormateador:
    def __init__(
        self,
        model: str = "gemini-3.5-flash-lite",
        temperature: float = 0.0,
        api_key: Optional[str] = None
    ):
        """
        Inicializa el Agente Capturista Formateador.

        Args:
            model: Modelo Gemini recomendado para tareas estructuradas rápidas.
            temperature: 0.0 para determinismo absoluto (cero creatividad/alucinación).
            api_key: Llave de API de Gemini (o se tomará de la variable de entorno GEMINI_API_KEY).
        """
        self.model = model
        self.temperature = 0.0  # Obligatorio 0.0 para determinismo absoluto
        self.client = crear_cliente_genai(api_key=api_key)

    def formatear_y_empaquetar(
        self,
        texto_redactor: str,
        reglas_llenado: Union[Dict[str, Any], List[str], str]
    ) -> SalidaCapturista:
        """
        Recibe el texto Markdown redactado por el Agente Redactor Técnico y el archivo
        o diccionario de reglas de llenado, y genera el JSON empaquetado para inyección.

        Args:
            texto_redactor: Texto completo generado por el Agente Redactor con sus etiquetas.
            reglas_llenado: Diccionario, lista de campos o JSON con las llaves que espera la plantilla.

        Returns:
            SalidaCapturista: Objeto Pydantic con campos_para_plantilla, advertencias_registradas y estado_extraccion.
        """
        reglas_str = (
            json.dumps(reglas_llenado, ensure_ascii=False, indent=2)
            if isinstance(reglas_llenado, (dict, list))
            else str(reglas_llenado)
        )

        prompt_usuario = (
            f"Texto del Agente Redactor:\n{texto_redactor}\n\n"
            f"Archivo de reglas (reglas_llenado.json / llaves esperadas):\n{reglas_str}"
        )

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT_CAPTURISTA_FORMATEADOR,
            temperature=self.temperature,
            response_mime_type="application/json"
        )

        response = generar_contenido_resiliente(
            client=self.client,
            model=self.model,
            contents=prompt_usuario,
            config=config
        )

        texto_salida = response.text.strip() if response.text else "{}"
        return self._procesar_json(texto_salida)

    @staticmethod
    def _procesar_json(texto: str) -> SalidaCapturista:
        """
        Limpia y valida que el JSON cumpla rigurosamente con el esquema Pydantic.
        """
        try:
            datos = extraer_json_seguro(texto, esperar_objeto=True)
            return SalidaCapturista.model_validate(datos)
        except Exception as err:
            # Fallback en caso de formato parcial
            return SalidaCapturista(
                campos_para_plantilla={},
                advertencias_registradas=f"Error al parsear respuesta JSON del Capturista ({type(err).__name__})",
                estado_extraccion="ERROR_FALTAN_CAMPOS"
            )


if __name__ == "__main__":
    print("=== Agente Capturista Formateador Inicializado ===")
    print("Configuración: Temp 0.0 (Determinismo Absoluto), Salida: JSON estricto Pydantic\n")

    # Insumos de prueba del caso Few-Shot
    texto_redactor_test = """<razonamiento>El riesgo es alto por el cambio de fundente...</razonamiento>
<borrador_campos>
campo_justificacion: Se propone el cambio de proveedor de fundente empleado en SAW, garantizando cumplimiento normativo.
campo_riesgo: Alto - Impacta integridad mecánica.
</borrador_campos>
<advertencias>Anexar PQR nuevo.</advertencias>"""

    reglas_test = {
        "campo_justificacion": "Texto con el motivo técnico",
        "campo_riesgo": "Clasificación de riesgo"
    }

    print("Insumo del Agente Redactor:")
    print(texto_redactor_test)
    print("\nReglas de llenado esperadas:")
    print(json.dumps(reglas_test, indent=2))
    print("\nPara ejecutar en vivo con Gemini, configure GEMINI_API_KEY y llame a formatear_y_empaquetar().")
