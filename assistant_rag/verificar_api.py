"""
=============================================================================
DIAGNÓSTICO Y PRUEBA DE CONEXIÓN A LA API DE GOOGLE GEMINI
=============================================================================
Instrucciones de instalación:
    pip install -U google-genai python-dotenv

Instrucciones de ejecución:
    python verificar_api.py

Propósito:
    Comprobar paso a paso que tu archivo .env, tu clave de autorización de
    Google AI Studio (prefijo AQ.) y el SDK oficial `google-genai` funcionen
    correctamente con el modelo `gemini-3.8-flash`.
=============================================================================
"""

import os
import sys

# Asegurar codificación utf-8 en consola Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

from dotenv import load_dotenv

# =============================================================================
# === CONFIGURACIÓN DEL USUARIO ===
# =============================================================================
ARCHIVO_ENV = ".env"
MODELO_PRUEBA = "gemini-3.8-flash"
TEMPERATURA_PRUEBA = 0.1
MENSAJE_PRUEBA = "Responde únicamente con la frase: 'Conexión exitosa con el Auditor SGC de Apex Industrial Manufacturing'."
# =============================================================================


def ejecutar_diagnostico():
    print("=" * 70)
    print("DIAGNÓSTICO DE API KEY DE GOOGLE AI STUDIO - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 70)

    # [1/4] Verificar existencia de archivo .env y clave
    print("\n[1/4] Leyendo el archivo .env y verificando la clave configurada...")
    if not os.path.exists(ARCHIVO_ENV):
        print(f" ❌ Error: No encontré el archivo '{ARCHIVO_ENV}' en tu carpeta.")
        sys.exit(1)

    load_dotenv(ARCHIVO_ENV, override=True)
    api_key = os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")

    if not api_key:
        print(" ❌ Error: No encontré la variable 'GOOGLE_API_KEY' en tu archivo .env.")
        sys.exit(1)

    api_key = api_key.strip()
    prefijo = api_key[:6] + "..." + api_key[-4:] if len(api_key) > 12 else "Clave corta"
    print(f" -> Clave detectada: {prefijo} (Longitud: {len(api_key)} caracteres)")

    if api_key.startswith("AQ."):
        print(" -> Tipo de clave: Clave de Autorización moderna de Google AI Studio (prefijo 'AQ.') ✅")
    elif api_key.startswith("AIza"):
        print(" -> Tipo de clave: Clave Estándar de Google Cloud/AI Studio (prefijo 'AIza') ✅")
    else:
        print(" -> [Aviso] El formato de la clave no empieza con 'AQ.' ni 'AIza'. Verifica que esté completa.")

    # [2/4] Verificar librería oficial google-genai
    print("\n[2/4] Comprobando instalación de la librería oficial 'google-genai'...")
    try:
        from google import genai
        version_sdk = getattr(genai, "__version__", "instalada")
        print(f" -> Librería 'google-genai' detectada correctamente (versión: {version_sdk}).")
    except ImportError:
        print(" ❌ Error: No tienes instalada la librería moderna 'google-genai'.")
        print(" 👉 Solución: Ejecuta en tu terminal:")
        print("    pip install -U google-genai")
        sys.exit(1)

    # [3/4] Enviar petición de prueba a Gemini con client.models.generate_content
    print(f"\n[3/4] Enviando consulta de prueba al modelo '{MODELO_PRUEBA}' (temperature={TEMPERATURA_PRUEBA})...")
    try:
        from google.genai import types
        client = genai.Client(api_key=api_key)
        respuesta_llm = client.models.generate_content(
            model=MODELO_PRUEBA,
            contents=MENSAJE_PRUEBA,
            config=types.GenerateContentConfig(
                temperature=TEMPERATURA_PRUEBA
            )
        )
        respuesta = respuesta_llm.text
    except Exception as e:
        print(f"\n ❌ Error al conectar con la API de Google Gemini:\n    {e}")
        print("\n--- POSIBLES CAUSAS Y SOLUCIONES ---")
        print("1. Versión antigua del SDK: Ejecuta 'pip install -U google-genai' (debe ser >= 2.30.1).")
        print("2. Proyecto sin permisos o clave inactiva en AI Studio:")
        print("   - Entra a https://aistudio.google.com/apikey")
        print("   - Haz clic en 'Create API key' y copia la clave completa.")
        print("   - Pégala en el archivo .env en GOOGLE_API_KEY=\"tu_clave\"")
        sys.exit(1)

    # [4/4] Mostrar resultado exitoso
    print("\n[4/4] ¡Éxito! Respuesta recibida desde Google Gemini:")
    print("-" * 70)
    print(f"🤖 Gemini ({MODELO_PRUEBA}): {respuesta}")
    print("-" * 70)
    print("\n✅ Tu API Key y tu código están 100% listos. Ya puedes usar 'streamlit run app.py'.")


if __name__ == "__main__":
    ejecutar_diagnostico()
