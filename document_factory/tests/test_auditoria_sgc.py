"""
Suite de Pruebas Unitarias e Integración — Auditoría SGC Apex Industrial Manufacturing.
Cubre las 4 capas del sistema sin depender de llamadas de red a Gemini ni modificar
archivos productivos de `Fabrica_Formatos/`.

Ejecución:
    python -m unittest discover -s tests -v
"""

import os
import sys
import json
import shutil
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch
import openpyxl
import httpx

DIRECTORIO_PROYECTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DIRECTORIO_PROYECTO not in sys.path:
    sys.path.insert(0, DIRECTORIO_PROYECTO)

import llm_resiliente
import consultor_inventarios as ci
from agente_redactor import AgenteRedactorTecnico
from agente_auditor import AgenteAuditorNormativo
from agente_capturista import AgenteCapturistaFormateador
from google.genai.models import Models
from google.genai.errors import ClientError


class TestCapa1LLMResiliente(unittest.TestCase):
    def setUp(self):
        llm_resiliente.reiniciar_circuito()

    def tearDown(self):
        llm_resiliente.reiniciar_circuito()

    def test_limpiar_y_extraer_json_con_prosa_y_fences(self):
        crudo = 'Aquí tienes el JSON solicitado:\n```json\n{"a": 1, "b": "texto con ``` internos"}\n```\nSaludos.'
        parsed = llm_resiliente.extraer_json_seguro(crudo)
        self.assertEqual(parsed["a"], 1)
        self.assertIn("```", parsed["b"])

    def test_extraer_json_desenvuelve_lista_de_un_objeto(self):
        parsed = llm_resiliente.extraer_json_seguro('[{"tipo_formato_detectado": "MOC"}]')
        self.assertEqual(parsed, {"tipo_formato_detectado": "MOC"})

    def test_extraer_json_rechaza_vacio_y_no_dict(self):
        with self.assertRaises(ValueError):
            llm_resiliente.extraer_json_seguro("")
        with self.assertRaises(ValueError):
            llm_resiliente.extraer_json_seguro("[1, 2, 3]", esperar_objeto=True)

    def test_failover_404_y_timeout_transitorio(self):
        llamadas = []

        def fake_generate(self_models, **kwargs):
            m = kwargs["model"]
            llamadas.append(m)
            if m == "modelo-404":
                raise ClientError(404, {"error": {"message": "NOT_FOUND"}}, None)
            if m == "modelo-timeout":
                raise httpx.ReadTimeout("timeout simulado")
            resp = MagicMock()
            resp.text = '{"ok": true}'
            return resp

        fake_client = MagicMock()
        with patch.object(llm_resiliente, "_ORIG_GENERATE_CONTENT", side_effect=fake_generate):
            resp = llm_resiliente.generar_contenido_resiliente(
                client=fake_client,
                model="modelo-404",
                contents="ping",
                fallback_models=["modelo-timeout", "modelo-ok"],
                max_rondas=2,
                espera_base=0.0,
            )

        self.assertEqual(resp.text, '{"ok": true}')
        self.assertEqual(llamadas, ["modelo-404", "modelo-timeout", "modelo-ok"])
        estado = llm_resiliente.obtener_estado_circuito()
        self.assertIn("modelo-404", estado["no_disponibles_404"])

    def test_error_cliente_400_no_reintenta(self):
        llamadas = []

        def fake_generate(self_models, **kwargs):
            llamadas.append(kwargs["model"])
            raise ClientError(400, {"error": {"message": "INVALID_ARGUMENT"}}, None)

        fake_client = MagicMock()
        with patch.object(llm_resiliente, "_ORIG_GENERATE_CONTENT", side_effect=fake_generate):
            with self.assertRaises(ClientError):
                llm_resiliente.generar_contenido_resiliente(
                    client=fake_client,
                    model="modelo-a",
                    contents="ping",
                    fallback_models=["modelo-b"],
                    max_rondas=2,
                    espera_base=0.0,
                )
        self.assertEqual(llamadas, ["modelo-a"])

    def test_con_resiliencia_genai_thread_safe_y_anidado(self):
        orig = Models.generate_content
        errores = []

        def worker():
            try:
                with llm_resiliente.con_resiliencia_genai(fallback_models=["m1"], max_rondas=1):
                    with llm_resiliente.con_resiliencia_genai(fallback_models=["m2"], max_rondas=1):
                        self.assertIs(Models.generate_content, llm_resiliente._wrapped_generate_content)
            except Exception as exc:
                errores.append(exc)

        hilos = [threading.Thread(target=worker) for _ in range(8)]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

        self.assertEqual(errores, [])
        self.assertEqual(llm_resiliente._PATCH_REFCOUNT, 0)
        self.assertIs(Models.generate_content, orig)

    def test_extraer_json_con_prosa_posterior_y_corchetes_previos(self):
        self.assertEqual(
            llm_resiliente.extraer_json_seguro('{"a": 1}\n\nNota: verificado.'),
            {"a": 1},
        )
        self.assertEqual(
            llm_resiliente.extraer_json_seguro('[Sistema SGC] Resultado: {"ok": true}'),
            {"ok": True},
        )

    def test_client_error_400_con_404_o_429_en_mensaje_no_se_reclasifica(self):
        e400_404 = ClientError(400, {"error": {"message": "Invalid field id 40412"}}, None)
        e400_429 = ClientError(400, {"error": {"message": "Quota ref 42912 invalid arg"}}, None)
        self.assertFalse(llm_resiliente._es_modelo_no_encontrado(e400_404))
        self.assertFalse(llm_resiliente._es_error_transitorio(e400_429))


class TestCapa2InventariosYEsquemas(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="sgc_test_inv_")
        ci.limpiar_cache_inventarios()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)
        ci.limpiar_cache_inventarios()

    def test_catalogo_y_todos_los_playbooks_mapean_100_en_plantilla_real(self):
        cat = ci.cargar_catalogo_formatos()
        self.assertGreaterEqual(len(cat), 1)
        pl = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias", "plantilla_MOC.xlsx")
        self.assertTrue(os.path.isfile(pl))

        # Verificar DataValidation real en plantilla_MOC.xlsx conserva el literal Critica!
        wb = openpyxl.load_workbook(pl, data_only=False)
        try:
            ws = wb["Hoja"]
            valores_lista = {ws["K1"].value, ws["K2"].value, ws["K3"].value, ws["K4"].value}
        finally:
            wb.close()

        for fmt in cat:
            rg_base = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado", fmt["reglas"])
            mapeo_base = ci.inspeccionar_mapeo_plantilla(pl, rg_base, fmt.get("campos_manuales_vacios"))
            sin_coord = [m["campo"] for m in mapeo_base if m["celda"] == "Mapeo JSON"]
            self.assertEqual(sin_coord, [], f"Campos sin coordenada en base: {sin_coord}")

            for sub_k, sub_v in (fmt.get("subtipos") or {}).items():
                rg_sub = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado", sub_v["reglas"])
                pb = ci.cargar_playbook_reglas(rg_sub)
                self.assertTrue(pb["es_playbook"], f"{sub_k} debe ser playbook")
                self.assertIn("es_impacto_cruzado", pb)
                self.assertIn(pb["valor_exacto_cambio_propuesto"], valores_lista, f"Valor exacto de {sub_k} no coincide con lista Excel")
                mapeo_sub = ci.inspeccionar_mapeo_plantilla(pl, rg_sub, fmt.get("campos_manuales_vacios"))
                sin_c_sub = [m["campo"] for m in mapeo_sub if m["celda"] == "Mapeo JSON"]
                self.assertEqual(sin_c_sub, [], f"Campos sin coordenada en {sub_k}: {sin_c_sub}")

    def test_buscar_formato_por_tipo_y_por_codigo(self):
        self.assertIsNotNone(ci.buscar_formato_en_catalogo("MOC"))
        self.assertIsNotNone(ci.buscar_formato_en_catalogo("moc"))
        self.assertIsNotNone(ci.buscar_formato_en_catalogo("PAC-30-01"))
        self.assertIsNone(ci.buscar_formato_en_catalogo("INEXISTENTE-999"))

    def test_cargar_playbook_corrupto_y_ausente_no_fallan_y_mantienen_esquema(self):
        ruta_bad = os.path.join(self.tmp_dir, "corrupto.json")
        with open(ruta_bad, "w", encoding="utf-8") as f:
            f.write("{json roto")
        pb_bad = ci.cargar_playbook_reglas(ruta_bad)
        pb_miss = ci.cargar_playbook_reglas(os.path.join(self.tmp_dir, "no_existe.json"))
        for pb in (pb_bad, pb_miss):
            self.assertFalse(pb["es_playbook"])
            self.assertFalse(pb["es_impacto_cruzado"])
            self.assertEqual(pb["campos"], {})

    def test_columna_ultima_revision_antes_de_revision_no_confunde_indices(self):
        ruta_xl = os.path.join(self.tmp_dir, "inv_orden_invertido.xlsx")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["SISTEMA", "CLASIFICASION", "CODIGO", "NOM: PROCEDIMIENTO", "ULTIMA REVISION", "REVISION", "RESPONSABLE"])
        ws.append(["API Q1", "PROCEDIMIENTO", "PAC-99", "Prueba Orden", "01/01/2026", "07", "ADM-QMS-2/ASC"])
        wb.save(ruta_xl)
        wb.close()

        res = ci._buscar_en_excel_inventario(ruta_xl, ["PAC-99"], "TEST.xlsx")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["revision_vigente"], "07")
        self.assertEqual(res[0]["ultima_revision"], "01/01/2026")

    def test_inspeccionar_mapeo_con_plantilla_none_no_lanza_attribute_error(self):
        rg = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado", "reglas_MOC.json")
        mapeo = ci.inspeccionar_mapeo_plantilla(None, rg, ["aprobacion_del_cambio"])
        self.assertGreater(len(mapeo), 0)
        self.assertTrue(all(m["celda"] == "Mapeo JSON" for m in mapeo))


class TestCapa3AgentesYOrquestador(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="sgc_test_orq_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_parser_multilinea_no_corrompe_listas_con_dos_puntos(self):
        salida_llm = """<razonamiento>
Análisis técnico bajo ISO 9001:2015 y API Spec Q1.
</razonamiento>

<borrador_campos>
**cambio_propuesto**: Changes in Critica! Suppliers / Cambios en Proveedores Críticos
proposito_del_cambio: Evaluar proveedor bajo ISO 9001:2015.
Resultado del análisis: SÍ REQUIERE CAMBIO en PCO-01.
actividad_a_realizar:
1) Verificar que el material suministrado cumpla especificaciones
2) Calificación del proveedor: aplicar la evaluación inicial según PCO-01
3) Confirmar lista cerrada de marcas
responsabilidades_autoridades:
Responsabilidades:
1) LEAD-ENG/JI, establecer declaración
2) SPEC-PUR/AJICC, evaluar conforme a PCO-01
Autoridades:
1) MGR-QMS/GSC, aprobar proveedor
</borrador_campos>

<advertencias>
Ninguna advertencia
</advertencias>"""
        res_red = AgenteRedactorTecnico._parsear_salida(salida_llm)
        res_aud = AgenteAuditorNormativo._parsear_salida(
            salida_llm.replace("razonamiento", "informe_auditoria")
        )
        for res in (res_red, res_aud):
            self.assertEqual(
                set(res.borrador_campos.keys()),
                {"cambio_propuesto", "proposito_del_cambio", "actividad_a_realizar", "responsabilidades_autoridades"},
            )
            self.assertIn("2) Calificación del proveedor: aplicar", res.borrador_campos["actividad_a_realizar"])
            self.assertIn("Resultado del análisis: SÍ REQUIERE CAMBIO", res.borrador_campos["proposito_del_cambio"])
            self.assertIn("Autoridades:", res.borrador_campos["responsabilidades_autoridades"])

    def test_capturista_tolera_null_y_listas_sin_perder_campos(self):
        payload = json.dumps({
            "campos_para_plantilla": {
                "cambio_propuesto": "Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión",
                "actividad_a_realizar": ["1) Paso uno", "2) Paso dos"],
                "aprobacion_del_cambio": None,
                "fecha_actividad": None,
            },
            "advertencias_registradas": None,
            "estado_extraccion": "EXITOSA",
        })
        salida = AgenteCapturistaFormateador._procesar_json(payload)
        self.assertEqual(salida.estado_extraccion, "EXITOSA")
        self.assertEqual(salida.campos_para_plantilla["aprobacion_del_cambio"], "")
        self.assertEqual(salida.campos_para_plantilla["fecha_actividad"], "")
        self.assertEqual(salida.campos_para_plantilla["actividad_a_realizar"], "1) Paso uno\n2) Paso dos")
        self.assertEqual(salida.advertencias_registradas, "Ninguna")

    def test_orquestador_fecha_oficial_ignora_iso_2015_y_respeta_fecha_real(self):
        import orquestador_formatos as of

        campos = {"fecha_cambio": "01/01/2023"}
        of._asegurar_fecha_oficial(
            campos,
            "Actualizar PAC-12 cumpliendo con ISO 9001:2015 y API Spec Q1",
            "01/12/2026",
            reglas_dict={"fecha_cambio": "Fecha DD/MM/AAAA"},
        )
        self.assertEqual(campos["fecha_cambio"], "01/12/2026")

        campos_explicita = {"fecha_cambio": "15/11/2026"}
        of._asegurar_fecha_oficial(
            campos_explicita,
            "Actualizar PAC-12 con fecha 15/11/2026 bajo ISO 9001:2015",
            "01/12/2026",
        )
        self.assertEqual(campos_explicita["fecha_cambio"], "15/11/2026")

        # Backfill si Capturista omitió fecha_cambio
        campos_sin_fecha = {}
        of._asegurar_fecha_oficial(
            campos_sin_fecha,
            "Actualizar PAC-12 bajo ISO 9001:2015",
            "01/12/2026",
            reglas_dict={"fecha_cambio": "Fecha DD/MM/AAAA"},
        )
        self.assertEqual(campos_sin_fecha["fecha_cambio"], "01/12/2026")

    def test_extraer_revision_transicion_y_parametros(self):
        import orquestador_formatos as of

        self.assertEqual(of._extraer_revision("de la versión 5 a la versión 6", {}), "Rev06")
        self.assertEqual(
            of._extraer_revision("sin numero", {"parametros_proporcionados": {"revision": "de Rev 05 a Rev 06"}}),
            "Rev06",
        )

    def test_respaldo_determinista_cuando_capturista_falla(self):
        import orquestador_formatos as of

        aud_mock = MagicMock()
        aud_mock.borrador_campos = {
            "proposito_del_cambio": "Texto auditado oficial",
            "riesgo_potencial": "Riesgo auditado",
        }
        red_mock = MagicMock()
        red_mock.borrador_campos = {
            "efecto_integridad_sgc": "Efecto desde redactor",
        }
        reglas = {
            "proposito_del_cambio": "",
            "riesgo_potencial": "",
            "efecto_integridad_sgc": "",
            "aprobacion_del_cambio": "",
        }
        completados = of._completar_campos_desde_borradores({}, reglas, aud_mock, red_mock)
        self.assertEqual(completados["proposito_del_cambio"], "Texto auditado oficial")
        self.assertEqual(completados["riesgo_potencial"], "Riesgo auditado")
        self.assertEqual(completados["efecto_integridad_sgc"], "Efecto desde redactor")

    def test_inyeccion_excel_anexo_sanitizacion_y_sha256_identico(self):
        import orquestador_formatos as of

        pl = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias", "plantilla_MOC.xlsx")
        ruta_ts = os.path.join(self.tmp_dir, "MOC_PAC-12_Rev06_20261201_100000.xlsx")
        ruta_can = os.path.join(self.tmp_dir, "MOC_PAC-12_Rev06.xlsx")

        campos = {
            "cambio_propuesto": "Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión",
            "fecha_cambio": "01/12/2026",
            "proposito_del_cambio": "Actualizar PAC-12 para notificación post-entrega.",
            "riesgo_potencial": "=CMD_PELIGROSO() si no se sanitiza",
            "efecto_integridad_sgc": "Incumplimiento API Spec Q1.",
            "actividad_a_realizar": "1) Acordar redacción\n2) Revisar documentos",
            "recursos_necesarios": "Horas-hombre ADM-QMS-2/ASC",
            "responsabilidades_autoridades": "Responsabilidades\n1) LEAD-ENG/JI",
            "aprobacion_del_cambio": "",
            "fecha_actividad": "",
        }
        dictamen = [
            {
                "codigo": "PAC-12-01",
                "clasificacion": "FORMATO",
                "nombre_oficial": "Reporte de Producto No Conforme",
                "revision_vigente": "03",
                "relacion": "Formato hijo de PAC-12",
                "requiere_cambio": True,
                "justificacion": "Agregar campo de notificación al cliente.",
                "accion_sugerida": "Actualizar PAC-12-01 a Rev 04",
            }
        ]

        of._escribir_y_duplicar_documento(
            ruta_plantilla=pl,
            campos=campos,
            ruta_salida=ruta_ts,
            ruta_canonica=ruta_can,
            dictamen_impacto_cruzado=dictamen,
            codigo_origen="PAC-12",
        )

        # SHA-256 debe ser idéntico byte a byte entre corrida fechada y copia canónica
        self.assertEqual(of.calcular_sha256_archivo(ruta_ts), of.calcular_sha256_archivo(ruta_can))

        wb = openpyxl.load_workbook(ruta_ts, data_only=False)
        try:
            self.assertIn("Anexo_Impacto_Cruzado", wb.sheetnames)
            ws = wb["Hoja"]
            self.assertEqual(ws["B5"].value, "01/12/2026")
            self.assertEqual(ws["I5"].value, None)  # openpyxl lee "" guardado o vacío; validar no placeholder
            self.assertNotEqual(ws["I5"].value, '"aprobacion_del_cambio"')
            self.assertNotEqual(ws["J5"].value, '"fecha_actividad"')
            # Fórmula inyectada desde LLM debe quedar neutralizada como texto literal
            self.assertTrue(str(ws["D5"].value).startswith("'="))
            # Fórmulas institucionales de firmas deben permanecer intactas
            self.assertEqual(ws["A28"].value, '=IF(A27=0," ","Fecha:")')
        finally:
            wb.close()

    def test_motor_rag_filtros_chroma_aislan_entornos_y_excluyen_obsoletos(self):
        import motor_rag

        f_api = motor_rag._construir_filtros_chroma(["API_ISO"])
        self.assertEqual(len(f_api), 1)
        self.assertIn({"aplica_api": True}, f_api[0]["$and"])
        self.assertIn({"vigencia": {"$ne": "obsoleto"}}, f_api[0]["$and"])

        f_ambos = motor_rag._construir_filtros_chroma(["API_ISO", "ASME"])
        self.assertEqual(len(f_ambos), 2)
        self.assertIn({"aplica_asme": True}, f_ambos[1]["$and"])

        f_default = motor_rag._construir_filtros_chroma(None)
        self.assertEqual(f_default, [{"vigencia": {"$ne": "obsoleto"}}])

    def test_fabricar_documento_bloqueo_gobernanza_estructura(self):
        import orquestador_formatos as of

        plan_est = {
            "tipo_formato_detectado": "MOC",
            "subtipo_detectado": "ESTRUCTURA",
            "plantilla_requerida": "plantilla_MOC.xlsx",
            "archivo_reglas_requerido": "reglas_MOC_estructura.json",
            "entornos_rag": ["API_ISO"],
            "estatus_peticion": "COMPLETA",
        }
        with self.assertRaises(PermissionError):
            of.fabricar_documento(
                "Cambio de estructura organizacional en gerencias",
                plan_prevuelo=plan_est,
            )

    def test_fabricar_documento_e2e_6_etapas_en_sandbox(self):
        import orquestador_formatos as of
        import motor_rag

        # Construir sandbox aislado copiando solo Plantillas_Vacias y Reglas_Llenado
        fab_tmp = os.path.join(self.tmp_dir, "Fabrica_Formatos")
        shutil.copytree(
            os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias"),
            os.path.join(fab_tmp, "Plantillas_Vacias"),
        )
        shutil.copytree(
            os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado"),
            os.path.join(fab_tmp, "Reglas_Llenado"),
        )

        plan_pv = {
            "tipo_formato_detectado": "MOC",
            "subtipo_detectado": "PROCEDIMIENTOS",
            "plantilla_requerida": "plantilla_MOC.xlsx",
            "archivo_reglas_requerido": "reglas_MOC_procedimientos.json",
            "entornos_rag": ["API_ISO"],
            "datos_a_investigar_en_rag": ["PAC-12 producto no conforme"],
            "estatus_peticion": "COMPLETA",
        }
        paquete_rag_fake = {
            "contexto_acumulado": "--- Resultados [API/ISO] ---\nPAC-12 Rev 05 requiere control PNC.",
            "trazabilidad_rag": {
                "chunks": [{"numero": 1, "documento": "PAC-12.pdf", "pagina": 3, "sistema": "API", "texto": "PNC", "similitud": 0.91, "similitud_pct": 91.0, "distancia": 0.09}],
                "puntaje_max": 0.91,
                "tiempo_rag_seg": 0.1,
                "hash_rag": "abc123",
                "tokens_estimados": 50,
            },
        }
        resp_inv = {
            "datos_encontrados": {"PAC-12_revision": "05"},
            "datos_no_encontrados": [],
            "documentos_fuente_citados": ["PAC-12.pdf"],
            "alertas_normativas": "Ninguna",
        }
        md_auditado = (
            "<informe_auditoria>Cumplimiento verificado con API Spec Q1 e ISO 9001:2015.</informe_auditoria>\n"
            "<borrador_campos>\n"
            "cambio_propuesto: Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión\n"
            "fecha_cambio: 01/01/2020\n"
            "proposito_del_cambio: Actualizar PAC-12 de Rev 05 a Rev 06 para notificación al cliente bajo ISO 9001:2015.\n"
            "riesgo_potencial: Omisión de notificación al cliente ante producto no conforme post-entrega.\n"
            "efecto_integridad_sgc: Incumplimiento API Spec Q1 e ISO 9001:2015.\n"
            "actividad_a_realizar:\n1) Acordar redacción\n2) Revisar documentos afectados\n"
            "recursos_necesarios: Horas-hombre ADM-QMS-2/ASC e intranet.\n"
            "responsabilidades_autoridades:\nResponsabilidades\n1) LEAD-ENG/JI, declarar cambio\nAutoridades\n1) MGR-QMS/GSC, aprobar\n"
            "</borrador_campos>\n"
            "<advertencias>Recabar firmas autógrafas al calce.</advertencias>"
        )
        res_red_obj = AgenteRedactorTecnico._parsear_salida(
            md_auditado.replace("informe_auditoria", "razonamiento")
        )
        res_aud_obj = AgenteAuditorNormativo._parsear_salida(md_auditado)
        # Simular Capturista devolviendo null en campos manuales y omitiendo `recursos_necesarios`
        # para comprobar que el respaldo determinista completa el campo faltante!
        res_cap_obj = AgenteCapturistaFormateador._procesar_json(json.dumps({
            "campos_para_plantilla": {
                "cambio_propuesto": "texto errado que debe sobreescribirse",
                "fecha_cambio": "01/01/2020",
                "proposito_del_cambio": res_aud_obj.borrador_campos["proposito_del_cambio"],
                "riesgo_potencial": res_aud_obj.borrador_campos["riesgo_potencial"],
                "efecto_integridad_sgc": res_aud_obj.borrador_campos["efecto_integridad_sgc"],
                "actividad_a_realizar": res_aud_obj.borrador_campos["actividad_a_realizar"],
                "responsabilidades_autoridades": res_aud_obj.borrador_campos["responsabilidades_autoridades"],
                "aprobacion_del_cambio": None,
                "fecha_actividad": None,
            },
            "advertencias_registradas": "Recabar firmas autógrafas al calce.",
            "estado_extraccion": "EXITOSA",
        }))

        progresos = []
        with patch.object(of, "DIRECTORIO_ACTUAL", self.tmp_dir), \
             patch.object(motor_rag, "buscar_en_rag_con_trazabilidad", return_value=paquete_rag_fake), \
             patch.object(of, "AgenteInvestigadorRAG") as mock_inv_cls, \
             patch.object(of, "AgenteRedactorTecnico") as mock_red_cls, \
             patch.object(of, "AgenteAuditorNormativo") as mock_aud_cls, \
             patch.object(of, "AgenteCapturistaFormateador") as mock_cap_cls:
            mock_inv_cls.return_value.investigar.return_value = resp_inv
            mock_red_cls.return_value.redactar.return_value = res_red_obj
            mock_aud_cls.return_value.auditar.return_value = res_aud_obj
            mock_cap_cls.return_value.formatear_y_empaquetar.return_value = res_cap_obj

            res = of.fabricar_documento(
                instruccion_usuario="Actualizar PAC-12 de versión 5 a versión 6 conforme a ISO 9001:2015",
                plan_prevuelo=plan_pv,
                on_progress=lambda p, t, m: progresos.append(p),
            )

        self.assertEqual(progresos, [1, 2, 3, 4, 5, 6])
        self.assertTrue(os.path.isfile(res["ruta_archivo"]))
        self.assertTrue(os.path.isfile(res["ruta_canonica"]))
        self.assertTrue(os.path.isfile(res["ruta_bitacora"]))
        self.assertEqual(
            of.calcular_sha256_archivo(res["ruta_archivo"]),
            of.calcular_sha256_archivo(res["ruta_canonica"]),
        )
        # Verificar respaldo determinista de campo omitido, valor fijo de cambio_propuesto, fecha hoy y manuales vacíos
        self.assertEqual(res["campos_inyectados"]["recursos_necesarios"], "Horas-hombre ADM-QMS-2/ASC e intranet.")
        self.assertEqual(
            res["campos_inyectados"]["cambio_propuesto"],
            "Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión",
        )
        self.assertNotEqual(res["campos_inyectados"]["fecha_cambio"], "01/01/2020")
        self.assertEqual(res["campos_inyectados"]["aprobacion_del_cambio"], "")
        self.assertEqual(res["campos_inyectados"]["fecha_actividad"], "")

    def test_coordinador_e_investigador_toleran_nulls_y_normalizan_codigo_formato(self):
        from agente_coordinador import PlanTrabajoCoordinador, AgenteCoordinadorEnrutador
        from agente_investigador import ResultadoInvestigacionRAG

        plan = PlanTrabajoCoordinador(
            tipo_formato_detectado="PAC-30-01",
            subtipo_detectado=None,
            plantilla_requerida=None,
            archivo_reglas_requerido=None,
            entornos_rag="API_ISO",
            parametros_proporcionados=None,
            datos_a_investigar_en_rag=None,
            preguntas_aclaratorias=None,
            contexto_suficiente=None,
        ).model_dump()
        coord = object.__new__(AgenteCoordinadorEnrutador)
        norm = coord._normalizar_plan_con_catalogo(plan)
        self.assertEqual(norm["tipo_formato_detectado"], "MOC")
        self.assertEqual(norm["plantilla_requerida"], "plantilla_MOC.xlsx")
        self.assertEqual(norm["entornos_rag"], ["API_ISO"])

        inv = ResultadoInvestigacionRAG(
            datos_encontrados=None,
            datos_no_encontrados=None,
            documentos_fuente_citados=[{"documento": "PAC-12.pdf", "paginas": "3"}],
            alertas_normativas=None,
        ).model_dump()
        self.assertEqual(inv["datos_encontrados"], {})
        self.assertEqual(inv["documentos_fuente_citados"], ["PAC-12.pdf (Págs: 3)"])
        self.assertEqual(inv["alertas_normativas"], "Ninguna")

    def test_parser_agentes_negrita_con_dos_puntos_y_bloque_truncado(self):
        import utilidades_agentes as ua

        txt_bold = "<borrador_campos>\n**proposito_del_cambio:** Valor limpio\n</borrador_campos>"
        _, c_bold, _, _ = ua.parsear_salida_etiquetada(txt_bold, "razonamiento", ["proposito_del_cambio"])
        self.assertEqual(c_bold["proposito_del_cambio"], "Valor limpio")

        txt_trunc = "<razonamiento>Ok</razonamiento>\n<borrador_campos>\nproposito_del_cambio: Texto truncado\nriesgo_potencial: Alto"
        _, c_trunc, _, _ = ua.parsear_salida_etiquetada(txt_trunc, "razonamiento", ["proposito_del_cambio", "riesgo_potencial"])
        self.assertEqual(c_trunc["proposito_del_cambio"], "Texto truncado")
        self.assertEqual(c_trunc["riesgo_potencial"], "Alto")

    def test_inyeccion_word_docxtpl_y_fallback_python_docx_preserva_formato_y_no_corrompe(self):
        import orquestador_formatos as of
        from docx import Document

        tpl_docx = os.path.join(self.tmp_dir, "plantilla_PNC.docx")
        out_tpl = os.path.join(self.tmp_dir, "out_docxtpl.docx")
        out_fb = os.path.join(self.tmp_dir, "out_fallback.docx")

        doc = Document()
        doc.add_paragraph("Fecha del cambio: {{ fecha_cambio }} | Código: [codigo_doc]")
        p2 = doc.add_paragraph()
        r_bold = p2.add_run("Encabezado fijo en negrita")
        r_bold.bold = True
        tbl = doc.add_table(rows=1, cols=2)
        tbl.cell(0, 0).text = "descripcion"
        tbl.cell(0, 1).text = "{{ detalle_tecnico }}"
        doc.sections[0].header.paragraphs[0].text = "Membrete {{ codigo_doc }}"
        doc.save(tpl_docx)

        campos = {
            "fecha": "99/99/9999",
            "fecha_cambio": "01/12/2026",
            "codigo_doc": "PAC-08-01",
            "descripcion": "PNC en soldadura",
            "detalle_tecnico": "Defecto lineal detectado por UT",
        }

        # 1) Probar fallback python-docx directamente
        of._inyectar_datos_word_python_docx(tpl_docx, campos, out_fb)
        doc_fb = Document(out_fb)
        self.assertEqual(doc_fb.paragraphs[0].text, "Fecha del cambio: 01/12/2026 | Código: PAC-08-01")
        self.assertTrue(doc_fb.paragraphs[1].runs[0].bold)
        self.assertEqual(doc_fb.tables[0].cell(0, 0).text, "PNC en soldadura")
        self.assertEqual(doc_fb.tables[0].cell(0, 1).text, "Defecto lineal detectado por UT")
        self.assertEqual(doc_fb.sections[0].header.paragraphs[0].text, "Membrete PAC-08-01")

        # 2) Probar ruta oficial _inyectar_documento (usa docxtpl si está instalado)
        of._inyectar_documento(tpl_docx, campos, out_tpl)
        self.assertTrue(os.path.isfile(out_tpl))

        # 3) Probar inspección de marcadores Word en consultor_inventarios
        rg_w = os.path.join(self.tmp_dir, "reglas_w.json")
        with open(rg_w, "w", encoding="utf-8") as fw:
            json.dump({"fecha_cambio": "Fecha", "codigo_doc": "Código", "inexistente": "Falta"}, fw)
        mapeo_w = ci.inspeccionar_mapeo_plantilla(tpl_docx, rg_w)
        mapa_w = {m["campo"]: m["celda"] for m in mapeo_w}
        self.assertIn("Word", mapa_w["fecha_cambio"])
        self.assertIn("Word", mapa_w["codigo_doc"])
        self.assertEqual(mapa_w["inexistente"], "Mapeo JSON")

    def test_fecha_oficial_corrige_fecha_alucinada_mismo_anio_y_extrae_codigos_sgc(self):
        import orquestador_formatos as of

        c_fecha = {"fecha_cambio": "01/01/2026"}
        of._asegurar_fecha_oficial(c_fecha, "Actualizar PAC-12 bajo ISO 9001:2015", "01/12/2026")
        self.assertEqual(c_fecha["fecha_cambio"], "01/12/2026")

        self.assertEqual(of._extraer_codigo_afectado("Actualizar MRH-01 Rev 02", {}), "MRH-01")
        self.assertEqual(of._extraer_codigo_afectado("Actualizar ASME-02-01 Rev 02", {}), "ASME-02-01")
        self.assertEqual(of._extraer_codigo_afectado("Actualizar PC-AC-01 Rev 02", {}), "PC-AC-01")

    def test_anexo_impacto_sanitiza_formulas_y_reinyeccion_sincroniza_md_y_json(self):
        import orquestador_formatos as of

        fab_tmp = os.path.join(self.tmp_dir, "Fabrica_Formatos")
        os.makedirs(os.path.join(fab_tmp, "Bitacoras_Auditoria"), exist_ok=True)
        os.makedirs(os.path.join(fab_tmp, "Documentos_Generados"), exist_ok=True)
        pl = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias", "plantilla_MOC.xlsx")

        ruta_ts = os.path.join(fab_tmp, "Documentos_Generados", "MOC_PAC-12_Rev06_20261201_100000.xlsx")
        ruta_can = os.path.join(fab_tmp, "Documentos_Generados", "MOC_PAC-12_Rev06.xlsx")

        campos_ini = {
            "cambio_propuesto": "Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión",
            "fecha_cambio": "01/12/2026",
            "proposito_del_cambio": "Versión inicial",
            "aprobacion_del_cambio": "",
            "fecha_actividad": "",
        }
        dictamen = [{
            "codigo": "PAC-12-01",
            "clasificacion": "FORMATO",
            "nombre_oficial": "Reporte PNC",
            "revision_vigente": "03",
            "relacion": "Hijo",
            "requiere_cambio": True,
            "justificacion": "=CMD_MALICIOSO()",
            "accion_sugerida": "Actualizar",
        }]
        of._escribir_y_duplicar_documento(pl, campos_ini, ruta_ts, ruta_can, dictamen, "PAC-12")
        wb_an = openpyxl.load_workbook(ruta_ts, data_only=False)
        try:
            self.assertTrue(str(wb_an["Anexo_Impacto_Cruzado"]["G3"].value).startswith("'="))
        finally:
            wb_an.close()

        sha_ini = of.calcular_sha256_archivo(ruta_ts)
        aud_mock = MagicMock()
        aud_mock.informe_auditoria = "Ok"
        with patch.object(of, "DIRECTORIO_ACTUAL", self.tmp_dir):
            ruta_md = of._guardar_bitacora_auditoria(
                base_nombre="MOC_PAC-12_Rev06",
                timestamp="20261201_100000",
                fecha_hoy="01/12/2026",
                instruccion_usuario="Prueba",
                tipo_formato="MOC",
                ruta_documento=ruta_ts,
                datos_inventarios={"formatos_oficiales": [], "procedimientos_oficiales": []},
                datos_investigador={"documentos_fuente_citados": []},
                borrador_auditado=aud_mock,
                advertencias="Ninguna",
                campos_finales=campos_ini,
                sha256_doc=sha_ini,
            )
            campos_edit = dict(campos_ini, proposito_del_cambio="Versión editada manualmente | con barra")
            of.reinyectar_documento(
                ruta_plantilla=pl,
                campos_editados=campos_edit,
                ruta_salida=ruta_ts,
                ruta_canonica=ruta_can,
                dictamen_impacto_cruzado=dictamen,
                codigo_origen="PAC-12",
            )

        sha_nuevo = of.calcular_sha256_archivo(ruta_ts)
        self.assertNotEqual(sha_ini, sha_nuevo)
        self.assertEqual(sha_nuevo, of.calcular_sha256_archivo(ruta_can))

        with open(ruta_md, "r", encoding="utf-8") as fm:
            md_txt = fm.read()
        self.assertIn(sha_nuevo, md_txt)
        self.assertIn("Versión editada manualmente \\| con barra", md_txt)

        ruta_tel = os.path.join(fab_tmp, "Bitacoras_Auditoria", "MOC_PAC-12_Rev06_20261201_100000_telemetria.json")
        with open(ruta_tel, "r", encoding="utf-8") as fj:
            tel = json.load(fj)
        self.assertEqual(tel["sha256_documento"], sha_nuevo)
        self.assertEqual(tel["campos_inyectados"]["proposito_del_cambio"], "Versión editada manualmente | con barra")

    def test_concurrencia_fabricar_documento_no_colisiona_archivos(self):
        import orquestador_formatos as of
        import motor_rag

        fab_tmp = os.path.join(self.tmp_dir, "Fabrica_Formatos")
        shutil.copytree(
            os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias"),
            os.path.join(fab_tmp, "Plantillas_Vacias"),
        )
        shutil.copytree(
            os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado"),
            os.path.join(fab_tmp, "Reglas_Llenado"),
        )

        plan_pv = {
            "tipo_formato_detectado": "PAC-30-01",
            "subtipo_detectado": "PROCEDIMIENTOS",
            "plantilla_requerida": "plantilla_MOC.xlsx",
            "archivo_reglas_requerido": "reglas_MOC_procedimientos.json",
            "entornos_rag": ["API_ISO"],
            "datos_a_investigar_en_rag": ["PAC-12"],
            "estatus_peticion": "COMPLETA",
        }
        paquete_rag_fake = {
            "contexto_acumulado": "PAC-12 Rev 05",
            "trazabilidad_rag": {"chunks": [], "puntaje_max": 0.0, "tiempo_rag_seg": 0.0, "hash_rag": "h", "tokens_estimados": 10},
        }
        resp_inv = {"datos_encontrados": {}, "datos_no_encontrados": [], "documentos_fuente_citados": [], "alertas_normativas": "Ninguna"}
        md = "<informe_auditoria>Ok</informe_auditoria><borrador_campos>proposito_del_cambio: Cambio concurrente</borrador_campos><advertencias>Ninguna</advertencias>"
        res_red_obj = AgenteRedactorTecnico._parsear_salida(md.replace("informe_auditoria", "razonamiento"))
        res_aud_obj = AgenteAuditorNormativo._parsear_salida(md)
        res_cap_obj = AgenteCapturistaFormateador._procesar_json(json.dumps({
            "campos_para_plantilla": {"proposito_del_cambio": "Cambio concurrente"},
            "advertencias_registradas": "Ninguna",
            "estado_extraccion": "EXITOSA",
        }))

        resultados = []
        errores = []

        def _worker():
            try:
                r = of.fabricar_documento(
                    instruccion_usuario="Actualizar PAC-12 de versión 5 a versión 6",
                    plan_prevuelo=plan_pv,
                )
                resultados.append(r)
            except Exception as exc:
                errores.append(exc)

        with patch.object(of, "DIRECTORIO_ACTUAL", self.tmp_dir), \
             patch.object(motor_rag, "buscar_en_rag_con_trazabilidad", return_value=paquete_rag_fake), \
             patch.object(of, "AgenteInvestigadorRAG") as mock_inv_cls, \
             patch.object(of, "AgenteRedactorTecnico") as mock_red_cls, \
             patch.object(of, "AgenteAuditorNormativo") as mock_aud_cls, \
             patch.object(of, "AgenteCapturistaFormateador") as mock_cap_cls:
            mock_inv_cls.return_value.investigar.return_value = resp_inv
            mock_red_cls.return_value.redactar.return_value = res_red_obj
            mock_aud_cls.return_value.auditar.return_value = res_aud_obj
            mock_cap_cls.return_value.formatear_y_empaquetar.return_value = res_cap_obj

            hilos = [threading.Thread(target=_worker) for _ in range(2)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join()

        self.assertEqual(errores, [])
        self.assertEqual(len(resultados), 2)
        rutas_salida = {r["ruta_archivo"] for r in resultados}
        self.assertEqual(len(rutas_salida), 2, "Corridas concurrentes en el mismo segundo deben generar archivos distintos")
        for r in resultados:
            self.assertTrue(os.path.basename(r["ruta_archivo"]).startswith("MOC_PAC-12_Rev06_"))
            self.assertTrue(os.path.isfile(r["ruta_archivo"]))


class TestCapa4InterfazSeguridadYHistorial(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.mkdtemp(prefix="sgc_test_ui_")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_es_ruta_segura_bloquea_path_traversal(self):
        from interfaz.tab_generador import es_ruta_segura

        arch_ok = os.path.join(self.tmp_dir, "ok.xlsx")
        with open(arch_ok, "wb") as f:
            f.write(b"123")
        self.assertTrue(es_ruta_segura(arch_ok, self.tmp_dir))
        self.assertFalse(es_ruta_segura(os.path.join(self.tmp_dir, "..", ".env"), self.tmp_dir))
        self.assertFalse(es_ruta_segura("", self.tmp_dir))

    def test_verificar_integridad_hashes_disco_sin_falsos_positivos_en_datos_reales(self):
        import interfaz.tab_historial as th

        regs = th.cargar_ejecuciones_historial()
        verif = th._verificar_integridad_hashes_disco(regs)
        self.assertEqual(verif["alterados"], [], f"Falsos positivos SHA-256 detectados: {verif['alterados']}")

    def test_verificar_integridad_detecta_alteracion_real_y_no_confunde_corridas(self):
        import interfaz.tab_historial as th
        import orquestador_formatos as of

        docs_tmp = os.path.join(self.tmp_dir, "docs")
        bit_tmp = os.path.join(self.tmp_dir, "bit")
        os.makedirs(docs_tmp)
        os.makedirs(bit_tmp)

        doc_old = os.path.join(docs_tmp, "MOC_PAC-12_Rev05_20261124_111154.xlsx")
        doc_new = os.path.join(docs_tmp, "MOC_PAC-12_Rev05_20261130_175951.xlsx")
        with open(doc_old, "wb") as f:
            f.write(b"contenido-antiguo")
        with open(doc_new, "wb") as f:
            f.write(b"contenido-nuevo")

        sha_new = of.calcular_sha256_archivo(doc_new)
        # Telemetría canónica apunta a la corrida nueva, NO a la antigua
        with open(os.path.join(bit_tmp, "MOC_PAC-12_Rev05_telemetria.json"), "w", encoding="utf-8") as fj:
            json.dump({"archivo_generado": os.path.basename(doc_new), "sha256_documento": sha_new}, fj)
        with open(os.path.join(bit_tmp, "MOC_PAC-12_Rev05_20261130_175951_telemetria.json"), "w", encoding="utf-8") as fj:
            json.dump({"archivo_generado": os.path.basename(doc_new), "sha256_documento": sha_new}, fj)

        regs_fake = [
            {"id_unico": "MOC_PAC-12_Rev05_20261124_111154", "base_nombre": "MOC_PAC-12_Rev05", "nombre_archivo": os.path.basename(doc_old), "ruta_doc": doc_old},
            {"id_unico": "MOC_PAC-12_Rev05_20261130_175951", "base_nombre": "MOC_PAC-12_Rev05", "nombre_archivo": os.path.basename(doc_new), "ruta_doc": doc_new},
        ]

        with patch.object(th, "CARPETA_BITACORAS", bit_tmp):
            res_ok = th._verificar_integridad_hashes_disco(regs_fake)
            self.assertEqual(res_ok["alterados"], [])
            self.assertEqual(res_ok["integros_sellados"], 1)
            self.assertEqual(res_ok["verificados_sin_json"], 1)

            # Ahora alteramos el archivo sellado real y verificamos detección
            with open(doc_new, "wb") as f:
                f.write(b"contenido-ALTERADO")
            res_bad = th._verificar_integridad_hashes_disco(regs_fake)
            self.assertEqual(res_bad["alterados"], [os.path.basename(doc_new)])

    def test_visor_excel_formulas_no_muestran_fecha_por_error(self):
        import interfaz.visor_excel as vx

        ruta_xl = os.path.join(self.tmp_dir, "formulas.xlsx")
        wb = openpyxl.Workbook()
        ws = wb.active
        ws["A1"] = "=A33+1"
        ws["A2"] = '=IF(A27=0," ","Fecha:")'
        wb.save(ruta_xl)
        wb.close()

        grid = vx._leer_cuadricula_openpyxl(ruta_xl)
        celdas = {c["coord"]: c["valor"] for f in grid["filas"] for c in f["celdas"]}
        self.assertEqual(celdas["A1"], "=A33+1")
        self.assertEqual(celdas["A2"], "Fecha:")

    def test_visor_excel_no_corta_entidades_html_al_recortar(self):
        import interfaz.visor_excel as vx

        capturado = {}
        with patch.object(vx.components, "html", side_effect=lambda h, **kw: capturado.setdefault("html", h)):
            vx.renderizar_visor_excel_interactivo(
                ruta_archivo="",
                campos_actuales={
                    "proposito_del_cambio": ("A" * 108) + "&<script>alert(1)</script>",
                    "responsabilidades_autoridades": ("B" * 40) + "&<>\"",
                },
            )
        rendered = capturado["html"]
        self.assertNotIn("<script>alert(1)</script>", rendered)
        self.assertIn("&amp;&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        # Verificar que el recorte a 110 y 42 chars no dejó entidades HTML partidas a la mitad
        self.assertIn("AAAA&amp;&lt;\")", rendered)
        self.assertIn("BBBB&amp;&lt;</div>", rendered)

    def test_visor_excel_sin_doble_escape_y_soporte_formato_no_moc(self):
        import interfaz.visor_excel as vx

        capturado = {}
        with patch.object(vx.components, "html", side_effect=lambda h, **kw: capturado.setdefault("html", h)):
            vx.renderizar_visor_excel_interactivo(
                ruta_archivo="",
                campos_actuales={"fecha_solicitud": "A & B"},
                tipo_formato="MOC",
            )
        self.assertNotIn("&amp;amp;", capturado["html"])
        self.assertIn("A &amp; B", capturado["html"])

        capturado_pnc = {}
        with patch.object(vx.components, "html", side_effect=lambda h, **kw: capturado_pnc.setdefault("html", h)):
            vx.renderizar_visor_excel_interactivo(
                ruta_archivo="",
                campos_actuales={"folio_pnc": "PNC-2026-01", "defecto": "Porosidad en cordón"},
                tipo_formato="PNC",
                codigo_formato="PAC-08-01",
            )
        self.assertIn("FORMATO CONTROLADO SGC (PNC)", capturado_pnc["html"])
        self.assertIn("PNC-2026-01", capturado_pnc["html"])
        self.assertIn("Porosidad en cordón", capturado_pnc["html"])

    def test_historial_parsea_pipes_escapados_y_sanitiza_formulas_excel(self):
        import io
        import interfaz.tab_historial as th

        ruta_md = os.path.join(self.tmp_dir, "bit_pipe.md")
        with open(ruta_md, "w", encoding="utf-8") as f:
            f.write(
                "# Bitácora\n- **Tipo de formato:** `MOC`\n- **Instrucción original:** Prueba\n---\n"
                "## 5. Campos Inyectados al Documento\n| Campo | Valor inyectado |\n| :--- | :--- |\n"
                "| `proposito_del_cambio` | Texto con \\| barra vertical dentro |\n"
            )
        parsed = th._parsear_bitacora_markdown(ruta_md)
        self.assertEqual(parsed["campos"]["proposito_del_cambio"], "Texto con | barra vertical dentro")

        xlsx_bytes = th._exportar_registro_maestro_xlsx([{
            "folio": "MOC-1",
            "nombre_archivo": "a.xlsx",
            "tipo_formato": "MOC",
            "fecha_str": "01/12/2026",
            "hora_str": "10:00",
            "normas": ["API Q1"],
            "estado": "Conforme",
            "tiempo_total_seg": 1.2,
            "kb": 10.0,
            "sha256": "abc",
            "instruccion": '=HYPERLINK("http://evil","click")',
        }])
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
        try:
            self.assertTrue(str(wb.active["K2"].value).startswith("'="))
        finally:
            wb.close()

    def test_catalogo_valida_bytes_plantilla_openxml(self):
        import io
        import interfaz.tab_catalogo as tc
        from docx import Document

        self.assertIsNotNone(tc._validar_bytes_plantilla_openxml(b"esto no es excel", ".xlsx"))
        self.assertIsNotNone(tc._validar_bytes_plantilla_openxml(b"esto no es word", ".docx"))
        self.assertIsNotNone(tc._validar_bytes_plantilla_openxml(b"abc", ".exe"))

        pl_real = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias", "plantilla_MOC.xlsx")
        with open(pl_real, "rb") as fx:
            self.assertIsNone(tc._validar_bytes_plantilla_openxml(fx.read(), ".xlsx"))

        buf_w = io.BytesIO()
        d = Document()
        d.add_paragraph("Hola {{ campo }}")
        d.save(buf_w)
        self.assertIsNone(tc._validar_bytes_plantilla_openxml(buf_w.getvalue(), ".docx"))

    def test_visor_excel_usa_asset_externo_y_no_expande_tokens_en_datos(self):
        import interfaz.visor_excel as vx

        self.assertTrue(os.path.isfile(vx._RUTA_PLANTILLA_VISOR_HTML))
        capturado = {}
        with patch.object(vx.components, "html", side_effect=lambda h, **kw: capturado.setdefault("html", h)):
            vx.renderizar_visor_excel_interactivo(
                ruta_archivo="",
                campos_actuales={
                    "proposito_del_cambio": "Texto literal con {{NOMBRE_HOJA}} y {{TOTAL_CELDAS_CON_VALOR}}",
                },
                tipo_formato="MOC",
                codigo_formato="PAC-30-01",
            )
        rendered = capturado["html"]
        self.assertIn("Texto literal con {{NOMBRE_HOJA}} y {{TOTAL_CELDAS_CON_VALOR}}", rendered)
        self.assertIn("function selCell(td)", rendered)
        self.assertIn("function toggleExpand()", rendered)

    def test_motor_rag_usa_embeddings_almacenados_sin_reembedding_cpu(self):
        import motor_rag

        class FakeCollection:
            def __init__(self):
                self.calls = 0

            def query(self, query_embeddings, n_results, where, include):
                self.calls += 1
                self.last_include = include
                return {
                    "documents": [["Cláusula 5.11 Gestión del Cambio API Q1"]],
                    "metadatas": [[{"source": "API_Q1.pdf", "pagina": 42, "sistema": "API"}]],
                    "distances": [[0.2]],
                    "embeddings": [[[1.0, 0.0, 0.0]]],
                }

        class FakeVS:
            def __init__(self):
                self._collection = FakeCollection()

        class FakeEmb:
            def __init__(self):
                self.embed_docs_calls = 0

            def embed_query(self, q):
                return [1.0, 0.0, 0.0]

            def embed_documents(self, docs):
                self.embed_docs_calls += 1
                raise AssertionError("No debe invocar embed_documents cuando Chroma devuelve embeddings.")

        fake_vs = FakeVS()
        fake_emb = FakeEmb()
        with patch.object(motor_rag, "_obtener_vectorstore_raw", return_value=fake_vs), \
             patch.object(motor_rag, "obtener_embeddings_locales", return_value=fake_emb):
            res = motor_rag.recuperar_chunks_reales_chroma(["gestión del cambio"], max_chunks=3, entornos=["API_ISO"])

        self.assertEqual(fake_vs._collection.calls, 1)
        self.assertEqual(fake_emb.embed_docs_calls, 0)
        self.assertIn("embeddings", fake_vs._collection.last_include)
        self.assertEqual(len(res["chunks"]), 1)
        self.assertAlmostEqual(res["chunks"][0]["similitud"], 1.0, places=3)

    def test_auditar_plantillas_catalogo_valida_marcadores_docx(self):
        import interfaz.tab_catalogo as tc
        from docx import Document

        dir_pl = os.path.join(self.tmp_dir, "pl_docx")
        dir_rg = os.path.join(self.tmp_dir, "rg_docx")
        os.makedirs(dir_pl, exist_ok=True)
        os.makedirs(dir_rg, exist_ok=True)

        ruta_docx_ok = os.path.join(dir_pl, "ok.docx")
        d1 = Document()
        d1.add_paragraph("Folio: {{ folio }} | Motivo: {{ motivo }}")
        d1.save(ruta_docx_ok)

        ruta_docx_mal = os.path.join(dir_pl, "incompleto.docx")
        d2 = Document()
        d2.add_paragraph("Solo folio: {{ folio }}")
        d2.save(ruta_docx_mal)

        ruta_rg = os.path.join(dir_rg, "reglas_demo.json")
        with open(ruta_rg, "w", encoding="utf-8") as fr:
            json.dump({"folio": "Folio", "motivo": "Motivo"}, fr)

        catalogo_mock = [
            {"tipo_formato": "DOC_OK", "codigo_formato": "DOC-01", "plantilla": "ok.docx", "reglas": "reglas_demo.json"},
            {"tipo_formato": "DOC_MAL", "codigo_formato": "DOC-02", "plantilla": "incompleto.docx", "reglas": "reglas_demo.json"},
        ]

        with patch.object(tc, "CARPETA_PLANTILLAS", dir_pl), \
             patch.object(tc, "CARPETA_REGLAS", dir_rg), \
             patch.object(tc, "cargar_catalogo_formatos", return_value=catalogo_mock), \
             patch.object(tc, "obtener_inventario_formatos_cacheado", return_value=[]):
            res = tc._auditar_plantillas_catalogo()

        self.assertEqual(res["activos_ok"], 1)
        self.assertEqual(res["total_activos"], 2)
        self.assertTrue(any("DOC-02" in p and "Word" in p and "motivo" in p for p in res["problemas"]))

    def test_consistencia_texto_oficial_proveedores_pac_30_01(self):
        ruta_pl = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Plantillas_Vacias", "plantilla_MOC.xlsx")
        ruta_cat = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "catalogo_formatos.json")
        ruta_pb = os.path.join(DIRECTORIO_PROYECTO, "Fabrica_Formatos", "Reglas_Llenado", "reglas_MOC_proveedores.json")

        with open(ruta_cat, "r", encoding="utf-8") as fc:
            cat = json.load(fc)
        with open(ruta_pb, "r", encoding="utf-8") as fp:
            pb = json.load(fp)

        val_cat = cat["formatos"][0]["subtipos"]["PROVEEDORES"]["valor_columna_base"]
        val_pb = pb["valor_exacto_cambio_propuesto"]
        self.assertEqual(val_cat, val_pb)

        wb = openpyxl.load_workbook(ruta_pl, data_only=False)
        try:
            textos_pl = {
                str(v)
                for ws in wb.worksheets
                for row in ws.iter_rows(values_only=True)
                for v in row
                if isinstance(v, str)
            }
        finally:
            wb.close()
        self.assertIn(val_cat, textos_pl)

    def test_mascota_qmsbot_assets_y_estados_ui(self):
        from PIL import Image
        import interfaz.mascota as masc
        from interfaz.estilos_fabrica import renderizar_stepper_pipeline

        # 1. Los 7 assets PNG transparentes deben existir, ser RGBA y cargar en Base64
        self.assertEqual(len(masc.ASSETS_QMSBOT), 7)
        for clave, nombre_png in masc.ASSETS_QMSBOT.items():
            ruta = os.path.join(masc.DIRECTORIO_MASCOTA, nombre_png)
            self.assertTrue(os.path.isfile(ruta), f"Falta asset de QMS-Bot: {nombre_png}")
            with Image.open(ruta) as im:
                self.assertEqual(im.mode, "RGBA")
                self.assertGreater(im.width, 60)
                self.assertGreater(im.height, 60)
            self.assertTrue(len(masc.obtener_asset_qmsbot_b64(clave)) > 100)

        # 2. Sidebar cambia de anillo ok a warn según salud del sistema
        html_ok = masc.html_mascota_sidebar(rag_listo=True, inv_disponibles=179, formatos_activos=1)
        self.assertIn("qmsbot-ring-ok", html_ok)
        self.assertIn("En línea", html_ok)

        html_warn = masc.html_mascota_sidebar(rag_listo=False, inv_disponibles=179, formatos_activos=1)
        self.assertIn("qmsbot-ring-warn", html_warn)
        self.assertIn("Revisar", html_warn)

        # 3. Stepper del pipeline integra la franja de QMS-Bot en reposo, las 6 etapas, éxito y error
        self.assertIn("qmsbot-pipeline-strip idle", renderizar_stepper_pipeline(paso_actual=0))
        for paso in range(1, 7):
            h_paso = renderizar_stepper_pipeline(paso_actual=paso, mensaje_estado=f"Paso {paso}")
            self.assertIn("qmsbot-pipeline-strip active", h_paso)
        self.assertIn("qmsbot-pipeline-strip done", renderizar_stepper_pipeline(paso_actual=6, completado=True, tiempo_total=4.2))
        self.assertIn("qmsbot-pipeline-strip error", renderizar_stepper_pipeline(paso_actual=3, en_error=True))

        # 4. Pre-vuelo y Empty State escapan HTML malicioso
        h_pv = masc.html_mascota_prevuelo(modo="aclaracion", detalle="<script>alert(1)</script>")
        self.assertNotIn("<script>", h_pv)
        self.assertIn("&lt;script&gt;", h_pv)

        h_gob = masc.html_mascota_prevuelo(modo="bloqueo")
        self.assertIn("qmsbot-prevuelo-banner warn", h_gob)

        h_empty = masc.html_empty_state_qmsbot(
            titulo="Título <b>seguro</b>",
            descripcion="Descripción",
            sugerencia="Tip & guía",
            pose="saludo",
        )
        self.assertNotIn("<b>seguro</b>", h_empty)
        self.assertIn("&lt;b&gt;seguro&lt;/b&gt;", h_empty)
        self.assertIn("Tip &amp; guía", h_empty)

    def test_gestor_vigencia_ciclo_completo_y_jubilacion_automatica(self):
        import io
        from docx import Document as DocxDoc
        import gestor_vigencia as gv

        repo_tmp = os.path.join(self.tmp_dir, "repo_sgc")
        os.makedirs(repo_tmp, exist_ok=True)
        bd_tmp = os.path.join(repo_tmp, "sgc_maestro.db")

        class FakeChromaCol:
            def __init__(self):
                self.items = {}
                self.seq = 0

            def get(self, where=None, include=None):
                ids = []
                for doc_id, (_txt, meta) in self.items.items():
                    if where and all(meta.get(k) == v for k, v in where.items()):
                        ids.append(doc_id)
                return {"ids": ids}

            def delete(self, ids):
                for i in ids:
                    self.items.pop(i, None)

        class FakeVS:
            def __init__(self):
                self._collection = FakeChromaCol()

            def add_documents(self, docs):
                for d in docs:
                    self._collection.seq += 1
                    self._collection.items[f"id_{self._collection.seq}"] = (d.page_content, dict(d.metadata))

        vs_fake = FakeVS()

        def _crear_docx_bytes(texto: str) -> bytes:
            buf = io.BytesIO()
            d = DocxDoc()
            d.add_paragraph(texto)
            d.add_paragraph(texto)  # Duplicado intencional para probar deduplicación
            d.save(buf)
            return buf.getvalue()

        # 1. Inferencia de DPS y WPS
        m_dps = gv.inferir_metadatos_documento("DPS-AC-01 Ver 02 Ingeniero de Calidad.docx")
        self.assertEqual(m_dps["tipo_doc"], "dps")
        self.assertTrue(m_dps["aplica_api"] and m_dps["aplica_iso"] and m_dps["aplica_asme"])

        m_wps = gv.inferir_metadatos_documento("WPS-05-09 Ver 00.pdf")
        self.assertEqual(m_wps["tipo_doc"], "wps")
        self.assertTrue(m_wps["aplica_asme"] and not m_wps["aplica_api"])

        # 2. Alta inicial de PAC-12 Ver 05 (con párrafo duplicado -> debe deduplicar a 1)
        b_v5 = _crear_docx_bytes("Procedimiento PAC-12 versión 05 para control de no conformidades en campo.")
        res_v5 = gv.publicar_documento_vigente(
            nombre_archivo="PAC-12 Ver 05 No Conformancia.docx",
            contenido_bytes=b_v5,
            codigo_doc="PAC-12",
            tipo_doc="procedimiento",
            revision="Ver 05",
            revision_num=5,
            aplica_api=True,
            aplica_iso=True,
            aplica_asme=True,
            ruta_repo=repo_tmp,
            ruta_bd=bd_tmp,
            vectorstore=vs_fake,
        )
        self.assertEqual(res_v5["accion"], "ALTA")
        self.assertEqual(res_v5["fragmentos_insertados"], 1)
        self.assertEqual(len(vs_fake._collection.items), 1)

        # 3. Pre-análisis de Ver 04 debe disparar alerta_downgrade
        b_v4 = _crear_docx_bytes("Procedimiento PAC-12 versión 04 antiguo.")
        an_down = gv.analizar_carga_propuesta("PAC-12 Ver 04 Antiguo.docx", b_v4, ruta_repo=repo_tmp, ruta_bd=bd_tmp)
        self.assertTrue(an_down["alerta_downgrade"])

        # 4. Publicar Ver 06 debe jubilar Ver 05 automáticamente, archivar archivo viejo y dejar solo Ver 06 en Chroma
        b_v6 = _crear_docx_bytes("Procedimiento PAC-12 versión 06 actualizado con notificación al cliente post-entrega.")
        res_v6 = gv.publicar_documento_vigente(
            nombre_archivo="PAC-12 Ver 06 No Conformancia.docx",
            contenido_bytes=b_v6,
            codigo_doc="PAC-12",
            tipo_doc="procedimiento",
            revision="Ver 06",
            revision_num=6,
            aplica_api=True,
            aplica_iso=True,
            aplica_asme=True,
            ruta_repo=repo_tmp,
            ruta_bd=bd_tmp,
            vectorstore=vs_fake,
        )
        self.assertEqual(res_v6["accion"], "ACTUALIZACION")
        self.assertIn("PAC-12 Ver 05 No Conformancia.docx", res_v6["versiones_jubiladas"])
        self.assertEqual(res_v6["fragmentos_eliminados"], 1)
        self.assertEqual(len(vs_fake._collection.items), 1)
        # El PDF/DOCX antiguo fue archivado en historico_obsoletos/
        self.assertTrue(os.path.isfile(os.path.join(repo_tmp, "historico_obsoletos", "PAC-12 Ver 05 No Conformancia.docx")))

        salud = gv.diagnosticar_salud_bd(ruta_repo=repo_tmp, ruta_bd=bd_tmp)
        self.assertEqual(salud["total_vigentes"], 1)
        self.assertEqual(salud["total_obsoletos"], 1)
        self.assertEqual(salud["total_multinorma"], 1)

    def test_gestor_vigencia_sin_colisiones_normas_y_rollback_no_destructivo(self):
        import io
        from docx import Document as DocxDoc
        import gestor_vigencia as gv

        # 1. Normas largas / erratas / adendas NO deben colisionar en codigo_doc
        c_main = gv.inferir_metadatos_documento(
            "API Q1 Ed 10 - Quality Management System Requirements for Organizations [+Errata 1+Addendum 1].pdf"
        )["codigo_doc"]
        c_err1 = gv.inferir_metadatos_documento(
            "API Q1 Ed 10 - Quality Management System Requirements for Organizations [Errata 1].pdf"
        )["codigo_doc"]
        c_add1 = gv.inferir_metadatos_documento(
            "API Q1 Ed 10 - Quality Management System Requirements for Organizations [Addendum 1].pdf"
        )["codigo_doc"]
        self.assertEqual(len({c_main, c_err1, c_add1}), 3)

        c_s5 = gv.inferir_metadatos_documento("ASME BPVC 2025 Sec V.pdf")["codigo_doc"]
        c_s8 = gv.inferir_metadatos_documento("ASME BPVC 2025 Sec VIII Div 1.pdf")["codigo_doc"]
        self.assertNotEqual(c_s5, c_s8)

        # 2. Códigos SGC con guiones bajos y prosa posterior
        m_u = gv.inferir_metadatos_documento("PAC-12_Ver_06_Campo.pdf")
        self.assertEqual(m_u["codigo_doc"], "PAC-12")
        self.assertEqual(m_u["revision"], "Ver 06")
        self.assertEqual(gv.inferir_metadatos_documento("CA-AC-02 Mapa de Procesos.pdf")["codigo_doc"], "CA-AC-02")
        self.assertEqual(gv.inferir_metadatos_documento("WPS 130-25 PQR 130-25.pdf")["codigo_doc"], "WPS-130-25")

        # 3. Sanitización contra path traversal y caracteres ilegales de Windows
        self.assertEqual(gv._sanitizar_nombre_archivo("../../PAC-12:Ver*06?.docx"), "PAC-12_Ver_06_.docx")

        # 4. Orden no destructivo: si add_documents falla, la versión anterior sigue intacta en Chroma y SQLite
        repo_tmp = os.path.join(self.tmp_dir, "repo_rb")
        os.makedirs(repo_tmp, exist_ok=True)
        bd_tmp = os.path.join(repo_tmp, "sgc_maestro.db")

        class FlakyCol:
            def __init__(self):
                self.items = {}
                self.seq = 0

            def get(self, where=None, include=None):
                return {"ids": [i for i, (_t, m) in self.items.items() if where and all(m.get(k) == v for k, v in where.items())]}

            def delete(self, ids):
                for i in ids:
                    self.items.pop(i, None)

        class FlakyVS:
            def __init__(self):
                self._collection = FlakyCol()
                self.fail_next = False

            def add_documents(self, docs):
                if self.fail_next:
                    raise RuntimeError("Fallo simulado de disco en ChromaDB")
                for d in docs:
                    self._collection.seq += 1
                    self._collection.items[f"id_{self._collection.seq}"] = (d.page_content, dict(d.metadata))

        vs_flaky = FlakyVS()

        def _mk_docx(txt: str) -> bytes:
            buf = io.BytesIO()
            d = DocxDoc()
            d.add_paragraph(txt)
            d.save(buf)
            return buf.getvalue()

        gv.publicar_documento_vigente(
            nombre_archivo="PAC-12 Ver 05.docx",
            contenido_bytes=_mk_docx("Contenido oficial PAC-12 versión 05 vigente."),
            codigo_doc="PAC-12",
            tipo_doc="procedimiento",
            revision="Ver 05",
            revision_num=5,
            ruta_repo=repo_tmp,
            ruta_bd=bd_tmp,
            vectorstore=vs_flaky,
        )
        self.assertEqual(len(vs_flaky._collection.items), 1)

        vs_flaky.fail_next = True
        with self.assertRaises(RuntimeError):
            gv.publicar_documento_vigente(
                nombre_archivo="PAC-12 Ver 06.docx",
                contenido_bytes=_mk_docx("Contenido nuevo PAC-12 versión 06."),
                codigo_doc="PAC-12",
                tipo_doc="procedimiento",
                revision="Ver 06",
                revision_num=6,
                ruta_repo=repo_tmp,
                ruta_bd=bd_tmp,
                vectorstore=vs_flaky,
            )

        # Ver 05 NO fue borrado de ChromaDB ni de sgc_maestro.db
        self.assertEqual(len(vs_flaky._collection.items), 1)
        salud = gv.diagnosticar_salud_bd(ruta_repo=repo_tmp, ruta_bd=bd_tmp)
        self.assertEqual(salud["total_vigentes"], 1)
        self.assertEqual(salud["documentos_vigentes"][0]["nombre_archivo"], "PAC-12 Ver 05.docx")


if __name__ == "__main__":
    unittest.main(verbosity=2)
