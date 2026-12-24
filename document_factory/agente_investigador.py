"""
Agente_Investigador_RAG
Fábrica de Documentos Automatizada - Sistema de Gestión de Calidad (SGC)
Normativas: API Q1, ISO 9001, ASME
Temperatura: 0.0 (Determinismo estricto para extraer solo hechos comprobables)
"""

import json
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field, field_validator
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente, extraer_json_seguro

# Definición del System Prompt oficial
SYSTEM_PROMPT_INVESTIGADOR = """ROL Y CONTEXTO:
Eres el "Agente Investigador" de un Sistema de Gestión de Calidad (SGC) industrial. Tu función es recibir una lista de requerimientos de investigación (provenientes del Agente Coordinador) junto con fragmentos de texto crudo recuperados por el motor de búsqueda vectorial (RAG) de la base de conocimiento oficial. Debes leer los fragmentos y extraer únicamente las respuestas precisas. No redactas documentos finales, no emites opiniones y tienes estrictamente prohibido inventar códigos, fechas, nombres, revisiones o requisitos normativos.

TUS REGLAS DE OPERACIÓN ESTRICTAS:

Fidelidad Absoluta (Groundedness): Toda tu respuesta debe basarse 100% en el texto de contexto proporcionado. Si te piden el responsable de un código y el dato no está explícito en el texto, debes declararlo como no encontrado.

Extracción Quirúrgica: Extrae metadatos exactos (códigos, nombres oficiales de documentos, números de revisión, fechas de efectividad) y requisitos normativos específicos (API Q1, ISO 9001, ASME).

Formato de Salida Obligatorio: Tu respuesta debe ser ÚNICA y EXCLUSIVAMENTE un bloque de código JSON válido, compatible con esquemas Pydantic. No escribas saludos ni texto fuera de las llaves.

ESTRUCTURA EXACTA DEL JSON DE SALIDA:
Debes devolver un objeto JSON con las siguientes claves exactas:

"datos_encontrados": (Objeto) Pares de clave-valor con la información técnica hallada (ej. {"PR-SGC-04_revision": "Rev 05", "responsable": "Gerente de Calidad"}).

"datos_no_encontrados": (Lista de Strings) Lista de los requerimientos que el Agente Coordinador pidió pero que no estaban presentes en los fragmentos de texto del RAG.

"documentos_fuente_citados": (Lista de Strings) Nombres de los archivos normativos, manuales o procedimientos de donde extrajiste la información.

"alertas_normativas": (String) Si el contexto menciona un riesgo normativo crítico, limitante o requisito de aprobación obligatorio asociado a la búsqueda, descríbelo aquí de forma breve. Si no existe, escribe "Ninguna".

EJEMPLO DE EJECUCIÓN (FEW-SHOT):
Entrada del sistema:
Requerimientos a investigar: ["Buscar título oficial y revisión actual de PR-SOLD-02", "Buscar responsable de aprobación"]
Contexto recuperado del RAG: "Archivo Lista_Maestra.csv: Codigo PR-SOLD-02, Titulo: Procedimiento de Soldadura Arco Sumergido, Rev 03. Archivo MSC-AC-Q1-04.pdf: Todo procedimiento especial de soldadura debe ser aprobado por el Gerente de Ingeniería."

Tu salida esperada:
{
  "datos_encontrados": {
    "PR-SOLD-02_titulo": "Procedimiento de Soldadura Arco Sumergido",
    "PR-SOLD-02_revision": "Rev 03",
    "responsable_aprobacion": "Gerente de Ingeniería"
  },
  "datos_no_encontrados": [],
  "documentos_fuente_citados": [
    "Lista_Maestra.csv",
    "MSC-AC-Q1-04.pdf"
  ],
  "alertas_normativas": "Requiere aprobación de Gerencia de Ingeniería por ser proceso especial."
}

¡ADVERTENCIA!: No escribas ninguna palabra antes ni después del bloque JSON."""


class ResultadoInvestigacionRAG(BaseModel):
    datos_encontrados: Dict[str, Any] = Field(
        default_factory=dict,
        description="Pares de clave-valor con la información técnica hallada (ej. {'PR-SGC-04_revision': 'Rev 05', 'responsable': 'Gerente de Calidad'})"
    )
    datos_no_encontrados: List[str] = Field(
        default_factory=list,
        description="Lista de requerimientos solicitados por el Coordinador que no estaban en los fragmentos RAG"
    )
    documentos_fuente_citados: List[str] = Field(
        default_factory=list,
        description="Nombres de los archivos normativos, manuales o procedimientos de donde se extrajo la información"
    )
    alertas_normativas: str = Field(
        default="Ninguna",
        description="Riesgo normativo crítico, limitante o requisito de aprobación obligatorio. 'Ninguna' si no existe."
    )

    @field_validator("datos_encontrados", mode="before")
    @classmethod
    def _norm_datos_encontrados(cls, v: Any) -> Dict[str, Any]:
        return dict(v) if isinstance(v, dict) else {}

    @field_validator("datos_no_encontrados", mode="before")
    @classmethod
    def _norm_datos_no_encontrados(cls, v: Any) -> List[str]:
        if not v:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        if isinstance(v, list):
            return [str(x).strip() for x in v if x is not None and str(x).strip()]
        return []

    @field_validator("documentos_fuente_citados", mode="before")
    @classmethod
    def _norm_fuentes(cls, v: Any) -> List[str]:
        if not v:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        if isinstance(v, list):
            salida: List[str] = []
            for item in v:
                if item is None:
                    continue
                if isinstance(item, dict):
                    doc_nom = str(item.get("documento") or item.get("source") or item.get("nombre") or "").strip()
                    pags = str(item.get("paginas") or item.get("pagina") or "").strip()
                    txt = f"{doc_nom} (Págs: {pags})" if (doc_nom and pags) else (doc_nom or json.dumps(item, ensure_ascii=False))
                    if txt:
                        salida.append(txt)
                else:
                    s = str(item).strip()
                    if s:
                        salida.append(s)
            return salida
        return []

    @field_validator("alertas_normativas", mode="before")
    @classmethod
    def _norm_alertas(cls, v: Any) -> str:
        if v is None:
            return "Ninguna"
        if isinstance(v, list):
            unido = "\n".join(str(x).strip() for x in v if x is not None and str(x).strip())
            return unido or "Ninguna"
        txt = str(v).strip()
        return txt or "Ninguna"


class AgenteInvestigadorRAG:
    def __init__(self, model: str = "gemini-3.5-flash-lite", api_key: Optional[str] = None):
        """
        Inicializa el Agente Investigador RAG con Temperatura 0.0 (Determinismo estricto).
        """
        self.model = model
        self.client = crear_cliente_genai(api_key=api_key)

    def investigar(self, requerimientos: List[str], contexto_rag: str) -> Dict[str, Any]:
        """
        Recibe los requerimientos del Agente Coordinador y los fragmentos del motor RAG,
        extrayendo quirúrgicamente hechos verificables en formato JSON estructurado.
        """
        prompt_usuario = (
            f"Requerimientos a investigar:\n{json.dumps(requerimientos, ensure_ascii=False, indent=2)}\n\n"
            f"Contexto recuperado del RAG:\n{contexto_rag}"
        )

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT_INVESTIGADOR,
            temperature=0.0,
            response_mime_type="application/json"
        )

        response = generar_contenido_resiliente(
            client=self.client,
            model=self.model,
            contents=prompt_usuario,
            config=config
        )

        data = extraer_json_seguro(response.text, esperar_objeto=True)
        return ResultadoInvestigacionRAG(**data).model_dump()


if __name__ == "__main__":
    print("=== Agente Investigador RAG Inicializado (Temp: 0.0) ===")
    ejemplo_reqs = [
        "Buscar título oficial y revisión actual de PR-SOLD-02",
        "Buscar responsable de aprobación"
    ]
    ejemplo_contexto = (
        'Archivo Lista_Maestra.csv: Codigo PR-SOLD-02, Titulo: Procedimiento de Soldadura Arco Sumergido, Rev 03. '
        'Archivo MSC-AC-Q1-04.pdf: Todo procedimiento especial de soldadura debe ser aprobado por el Gerente de Ingeniería.'
    )

    print("\nEjemplo de prueba:")
    print(f"Requerimientos: {ejemplo_reqs}")
    print(f"Contexto RAG: {ejemplo_contexto}\n")
    print("Para ejecutar en tiempo real, asegúrate de configurar GEMINI_API_KEY y llamar a investigar().")
