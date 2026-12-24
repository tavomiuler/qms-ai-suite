"""
Agente_Coordinador_Enrutador
Fábrica de Documentos Automatizada - Sistema de Gestión de Calidad (SGC)
Normativas: API Q1, ISO 9001, ASME
Temperatura: 0.0 (Cero creatividad, respuestas 100% deterministas)

Soporta:
  - Enrutamiento dinámico de formatos y subtipos (Playbooks por causa raíz)
  - Selección inteligente de entornos RAG (API_ISO, ASME o ambos)
  - Análisis Pre-vuelo para detectar datos faltantes y generar 2-4 preguntas
    aclaratorias únicamente cuando el contexto inicial es insuficiente.
"""

import os
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field, field_validator
from google.genai import types
from llm_resiliente import crear_cliente_genai, generar_contenido_resiliente, extraer_json_seguro
from config_sgc import CARPETA_REGLAS, normalizar_entornos_normativos
from consultor_inventarios import (
    cargar_catalogo_formatos,
    buscar_formato_en_catalogo,
    cargar_playbook_reglas,
    resolver_archivo_reglas_subtipo,
)

SYSTEM_PROMPT_COORDINADOR = """ROL Y CONTEXTO:
Eres el "Agente Coordinador" de una Fábrica de Documentos Automatizada para el Sistema de Gestión de Calidad (SGC) industrial de Apex Industrial Manufacturing (API Spec Q1, ISO 9001:2015, ASME Secc. VIII/IX).
Eres el primer filtro del sistema. No redactas documentos ni buscas en bases de datos; tu misión es:
1) Identificar el formato oficial requerido (`tipo_formato_detectado`) y su subtipo/causa raíz exacta (`subtipo_detectado`).
2) Definir qué entornos normativos del RAG consultar (`entornos_rag`: "API_ISO", "ASME", o ambos).
3) Evaluar si la petición ya contiene suficiente contexto real de planta conforme al checklist del subtipo. Si falta información crítica para redactar un documento auditable (no genérico), formula entre 2 y 4 preguntas breves, concretas y directas en español (`preguntas_aclaratorias`).

REGLAS ESTRICTAS DE OPERACIÓN:
1. Clasificación de Formato y Subtipo (Causa Raíz):
   - Si se trata de un MOC / Gestión del Cambio / PAC-30-01, asigna `tipo_formato_detectado: "MOC"` y clasifica obligatoriamente `subtipo_detectado` en UNA de estas 5 claves exactas según la intención principal:
     * "IMPACTO_CRUZADO": cuando el usuario pide explícitamente el segundo MOC / análisis de impacto cruzado / revisar qué OTROS documentos relacionados o referenciados se ven afectados o requieren cambio (y cuáles no requieren cambio) a raíz de modificar un documento origen.
     * "PROCEDIMIENTOS": cambios directos en un procedimiento, formato, registro, instructivo o manual del SGC.
     * "PROVEEDORES": alta, baja, sustitución o cambio de alcance de proveedores críticos de materiales, consumibles o servicios externos (calibración, PWHT, PND, etc.).
     * "PERSONAL": relevo, ingreso, salida o rotación de personal clave o esencial (inspectores NDT, soldadores calificados, jefaturas, representantes de dirección).
     * "ESTRUCTURA": cambios en el organigrama, creación/fusión de áreas, líneas de reporte o redistribución formal de autoridades.
   - Asigna `plantilla_requerida` y `archivo_reglas_requerido` exactamente según el catálogo activo inyectado abajo.

2. Selección de Entornos Normativos (`entornos_rag`):
   - Incluye siempre "API_ISO" para documentos de gestión de calidad (MOC, procedimientos, auditorías, proveedores, personal).
   - Agrega también "ASME" cuando la petición involucre recipientes a presión, soldadura (SAW/SMAW/GTAW/WPS/PQR), consumibles de soldadura, tratamientos térmicos (PWHT), ensayos no destructivos (PND/NDT/UT/RT/PT/MT) o metrología de fabricación ASME.

3. Evaluación de Pre-vuelo (`contexto_suficiente` y `preguntas_aclaratorias`):
   - Contrasta la petición contra el checklist del subtipo seleccionado.
   - Si el usuario YA dio datos concretos suficientes (por ejemplo: qué documento/proveedor/puesto cambia, el motivo técnico y el cambio concreto), marca `"contexto_suficiente": true`, `"datos_faltantes": []` y `"preguntas_aclaratorias": []`. No hagas preguntas innecesarias ni redundantes.
   - Si la petición es muy vaga o le faltan hechos reales que solo el ingeniero de planta conoce (ej. "haz un MOC de cambio de proveedor" sin decir qué suministra ni qué pruebas aplican), marca `"contexto_suficiente": false`, lista los huecos en `datos_faltantes` y redacta máximo 4 preguntas claras y prácticas en `preguntas_aclaratorias`.
   - Nunca preguntes datos que el sistema ya obtiene solo (como la fecha de hoy o la revisión vigente en el Inventario Maestro si el usuario ya indicó el código).

4. Formato de Salida Obligatorio:
   - Responde ÚNICAMENTE con un objeto JSON válido. Sin saludos ni texto fuera del JSON.

ESTRUCTURA EXACTA DEL JSON DE SALIDA:
{
  "tipo_formato_detectado": "MOC",
  "subtipo_detectado": "PROCEDIMIENTOS | IMPACTO_CRUZADO | PROVEEDORES | PERSONAL | ESTRUCTURA | GENERAL",
  "plantilla_requerida": "plantilla_MOC.xlsx",
  "archivo_reglas_requerido": "reglas_MOC_procedimientos.json",
  "entornos_rag": ["API_ISO"],
  "parametros_proporcionados": {"clave": "valor"},
  "datos_a_investigar_en_rag": ["pregunta 1", "pregunta 2"],
  "contexto_suficiente": true,
  "datos_faltantes": [],
  "preguntas_aclaratorias": [],
  "estatus_peticion": "COMPLETA"
}
"""


class PlanTrabajoCoordinador(BaseModel):
    tipo_formato_detectado: str = Field(
        default="DESCONOCIDO",
        description="Nombre estandarizado del documento (ej. 'MOC', 'PNC', 'DESCONOCIDO')"
    )
    subtipo_detectado: str = Field(
        default="GENERAL",
        description="Causa raíz o subtipo especializado (ej. 'PROCEDIMIENTOS', 'IMPACTO_CRUZADO', 'PROVEEDORES', 'PERSONAL', 'ESTRUCTURA', 'GENERAL')",
    )
    plantilla_requerida: str = Field(
        default="",
        description="Nombre del archivo de plantilla (ej. 'plantilla_MOC.xlsx')"
    )
    archivo_reglas_requerido: str = Field(
        default="",
        description="Nombre del archivo de reglas/playbook (ej. 'reglas_MOC_procedimientos.json')"
    )
    entornos_rag: List[str] = Field(
        default_factory=lambda: ["API_ISO"],
        description="Entornos normativos a consultar: 'API_ISO', 'ASME', o ambos",
    )
    parametros_proporcionados: Dict[str, Any] = Field(
        default_factory=dict,
        description="Resumen clave-valor de los datos que el usuario mencionó en su instrucción",
    )
    datos_a_investigar_en_rag: List[str] = Field(
        default_factory=list,
        description="Consultas cortas o palabras clave para investigar en el repositorio normativo",
    )
    contexto_suficiente: bool = Field(
        default=True,
        description="True si hay información suficiente para redactar con rigor; False si conviene hacer preguntas de pre-vuelo",
    )
    datos_faltantes: List[str] = Field(
        default_factory=list,
        description="Lista breve de datos técnicos críticos que no aparecen en la solicitud",
    )
    preguntas_aclaratorias: List[str] = Field(
        default_factory=list,
        description="De 0 a 4 preguntas concretas para recabar el contexto faltante antes de redactar",
    )
    estatus_peticion: str = Field(
        default="COMPLETA",
        description="'COMPLETA' si se comprende el formato o 'ERROR_FALTA_CONTEXTO' si es totalmente incomprensible",
    )

    @field_validator("tipo_formato_detectado", mode="before")
    @classmethod
    def _norm_tipo(cls, v: Any) -> str:
        return str(v or "DESCONOCIDO").strip() or "DESCONOCIDO"

    @field_validator("subtipo_detectado", mode="before")
    @classmethod
    def _norm_subtipo(cls, v: Any) -> str:
        return str(v or "GENERAL").strip() or "GENERAL"

    @field_validator("plantilla_requerida", "archivo_reglas_requerido", mode="before")
    @classmethod
    def _norm_archivos(cls, v: Any) -> str:
        return "" if v is None else str(v).strip()

    @field_validator("estatus_peticion", mode="before")
    @classmethod
    def _norm_estatus(cls, v: Any) -> str:
        return str(v or "COMPLETA").strip() or "COMPLETA"

    @field_validator("entornos_rag", mode="before")
    @classmethod
    def _norm_entornos(cls, v: Any) -> List[str]:
        if not v:
            return ["API_ISO"]
        if isinstance(v, str):
            return [v]
        if isinstance(v, list):
            return [str(x).strip() for x in v if x is not None and str(x).strip()] or ["API_ISO"]
        return ["API_ISO"]

    @field_validator("parametros_proporcionados", mode="before")
    @classmethod
    def _norm_params(cls, v: Any) -> Dict[str, Any]:
        return dict(v) if isinstance(v, dict) else {}

    @field_validator("datos_a_investigar_en_rag", "datos_faltantes", "preguntas_aclaratorias", mode="before")
    @classmethod
    def _norm_listas_str(cls, v: Any) -> List[str]:
        if not v:
            return []
        if isinstance(v, str):
            return [v.strip()] if v.strip() else []
        if isinstance(v, list):
            return [str(x).strip() for x in v if x is not None and str(x).strip()]
        return []

    @field_validator("contexto_suficiente", mode="before")
    @classmethod
    def _norm_bool(cls, v: Any) -> bool:
        if v is None:
            return True
        if isinstance(v, str):
            return v.strip().lower() not in ("false", "0", "no")
        return bool(v)


class AgenteCoordinadorEnrutador:
    def __init__(self, model: str = "gemini-3.5-flash-lite", api_key: Optional[str] = None):
        self.model = model
        self.client = crear_cliente_genai(api_key=api_key)

    def _construir_system_prompt(self) -> str:
        """
        Inyecta dinámicamente el catálogo oficial de formatos activos, sus subtipos
        y los checklists de pre-vuelo desde Fabrica_Formatos/catalogo_formatos.json.
        """
        formatos_activos = cargar_catalogo_formatos()
        if not formatos_activos:
            return SYSTEM_PROMPT_COORDINADOR

        lineas = [
            "\n\nCATÁLOGO ACTIVO DE FORMATOS Y SUBTIPOS (FUENTE DE VERDAD PRIORITARIA):",
            "Usa estas definiciones exactas para asignar tipo_formato_detectado, subtipo_detectado, plantilla_requerida y archivo_reglas_requerido:",
        ]
        for fmt in formatos_activos:
            claves = ", ".join(fmt.get("palabras_clave", []))
            lineas.append(
                f"- FORMATO \"{fmt['tipo_formato']}\" ({fmt.get('codigo_formato', 'N/A')} — {fmt.get('nombre_oficial', '')}) | "
                f"plantilla_requerida: \"{fmt['plantilla']}\" | reglas_default: \"{fmt['reglas']}\" | palabras_clave: [{claves}]"
            )
            subtipos = fmt.get("subtipos") or {}
            for clave_sub, info_sub in subtipos.items():
                archivo_rg = info_sub.get("reglas", fmt["reglas"])
                ruta_rg = os.path.join(CARPETA_REGLAS, archivo_rg)
                pb = cargar_playbook_reglas(ruta_rg)
                checklist_txt = "; ".join(
                    f"{it.get('id')}: {it.get('requisito')}"
                    for it in pb.get("checklist_prevuelo", [])
                    if isinstance(it, dict)
                )
                entornos_sub = ", ".join(info_sub.get("entornos_rag") or pb.get("entornos_rag_recomendados") or ["API_ISO"])
                lineas.append(
                    f"  * SUBTIPO \"{clave_sub}\" ({info_sub.get('etiqueta', clave_sub)}) -> "
                    f"archivo_reglas_requerido: \"{archivo_rg}\" | entornos_recomendados: [{entornos_sub}]"
                    + (f" | checklist_prevuelo: [{checklist_txt}]" if checklist_txt else "")
                )

        return SYSTEM_PROMPT_COORDINADOR + "\n".join(lineas)

    def _normalizar_plan_con_catalogo(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        """Asegura deterministamente que plantilla, reglas y entornos sean válidos."""
        tipo = plan.get("tipo_formato_detectado", "DOC")
        subtipo = (plan.get("subtipo_detectado") or "GENERAL").strip().upper()
        entrada = buscar_formato_en_catalogo(tipo)

        if entrada:
            plan["tipo_formato_detectado"] = entrada.get("tipo_formato", tipo)
            plan["plantilla_requerida"] = entrada.get("plantilla", plan.get("plantilla_requerida", ""))
            subtipos_cat = entrada.get("subtipos") or {}
            if subtipos_cat:
                if subtipo not in subtipos_cat:
                    # Fallback seguro al primer subtipo si es MOC sin subtipo claro
                    subtipo = "PROCEDIMIENTOS" if "PROCEDIMIENTOS" in subtipos_cat else next(iter(subtipos_cat.keys()))
                plan["subtipo_detectado"] = subtipo
                reglas_sub = resolver_archivo_reglas_subtipo(entrada, subtipo)
                if reglas_sub:
                    plan["archivo_reglas_requerido"] = reglas_sub
            else:
                plan["subtipo_detectado"] = "GENERAL"
                plan["archivo_reglas_requerido"] = entrada.get("reglas", plan.get("archivo_reglas_requerido", ""))

        # Normalizar entornos_rag permitidos
        plan["entornos_rag"] = normalizar_entornos_normativos(plan.get("entornos_rag"))

        # Limitar preguntas aclaratorias a un máximo práctico de 4
        pregs = [str(p).strip() for p in (plan.get("preguntas_aclaratorias") or []) if str(p).strip()][:4]
        plan["preguntas_aclaratorias"] = pregs
        if not pregs:
            plan["contexto_suficiente"] = True

        return plan

    def procesar_peticion(self, peticion_usuario: str) -> Dict[str, Any]:
        """
        Procesa la petición del usuario y genera el plan de trabajo estructurado en JSON
        (incluyendo clasificación de subtipo, entornos RAG y preguntas de pre-vuelo).
        """
        config = types.GenerateContentConfig(
            system_instruction=self._construir_system_prompt(),
            temperature=0.0,
            response_mime_type="application/json",
        )

        response = generar_contenido_resiliente(
            client=self.client,
            model=self.model,
            contents=peticion_usuario,
            config=config,
        )

        data = extraer_json_seguro(response.text, esperar_objeto=True)
        plan = PlanTrabajoCoordinador(**data).model_dump()
        return self._normalizar_plan_con_catalogo(plan)

    def analizar_prevuelo(self, peticion_usuario: str) -> Dict[str, Any]:
        """
        Punto de entrada ligero para la interfaz: clasifica formato, causa raíz (subtipo),
        entornos normativos y devuelve preguntas de pre-vuelo únicamente si faltan datos clave.
        """
        return self.procesar_peticion(peticion_usuario)
