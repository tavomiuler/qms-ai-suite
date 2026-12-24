"""
=============================================================================
CREADOR DE ACCESO DIRECTO EN EL ESCRITORIO - ASISTENTE SGC APEX INDUSTRIAL
=============================================================================
Instrucciones de instalación:
    No requiere librerías externas (utiliza herramientas nativas de Windows y Pillow).
    Opcional para regenerar ícono: pip install pillow

Instrucciones de ejecución:
    python crear_acceso_directo.py

Propósito:
    Crear automáticamente en el Escritorio de Windows un acceso directo (.lnk)
    con el logotipo oficial de Apex Industrial Manufacturing para abrir el Asistente SGC
    con un simple doble clic.
=============================================================================
"""

import os
import sys
import subprocess
from pathlib import Path

# Asegurar salida UTF-8 en consola de Windows
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

# =============================================================================
# === CONFIGURACIÓN DEL USUARIO ===
# =============================================================================
NOMBRE_ACCESO_DIRECTO = "Asistente SGC - Apex Industrial Manufacturing.lnk"
ARCHIVO_LANZADOR_BAT = "start_assistant.bat"
ARCHIVO_PRINCIPAL_APP = "app.py"
ARCHIVO_LOGO_PNG = "logo_empresa.png"
ARCHIVO_ICONO_ICO = "logo_empresa.ico"
DESCRIPCION_ACCESO = "Abrir Sistema de Consulta Técnica y SGC - Apex Industrial Manufacturing"
# =============================================================================


def generar_icono_corporativo(ruta_png: Path, ruta_ico: Path):
    """Convierte el logo PNG de Apex Industrial en un archivo .ico de alta resolución para Windows."""
    if ruta_ico.exists():
        return True
    if not ruta_png.exists():
        return False

    try:
        from PIL import Image, ImageDraw

        im = Image.open(ruta_png).convert("RGBA")
        # Recortar el isotipo circular izquierdo del logo de Apex Industrial
        isotipo = im.crop((0, 0, min(100, im.width), im.height))

        size = 256
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            (8, 8, size - 8, size - 8),
            radius=48,
            fill=(255, 255, 255, 255),
            outline=(0, 51, 102, 255),
            width=6,
        )

        iso_resized = isotipo.resize((190, 200), Image.Resampling.LANCZOS)
        canvas.paste(iso_resized, ((size - 190) // 2, (size - 200) // 2), iso_resized)

        canvas.save(
            ruta_ico,
            format="ICO",
            sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32)],
        )
        return True
    except Exception as e:
        print(f"    [Aviso] No se pudo generar el archivo .ico personalizado: {e}")
        return False


def obtener_rutas_escritorio() -> list:
    """Detecta las posibles rutas del Escritorio del usuario (Local y OneDrive)."""
    home = Path.home()
    candidatos = [
        home / "Desktop",
        home / "Escritorio",
        home / "OneDrive" / "Desktop",
        home / "OneDrive" / "Escritorio",
    ]
    existentes = [c for c in candidatos if c.exists() and c.is_dir()]
    if not existentes:
        existentes = [home / "Desktop"]
    return existentes


def crear_acceso_directo():
    print("=" * 72)
    print("GENERADOR DE ACCESO DIRECTO CORPORATIVO - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 72)

    directorio_proyecto = Path(__file__).resolve().parent
    ruta_app = directorio_proyecto / ARCHIVO_PRINCIPAL_APP
    ruta_bat = directorio_proyecto / ARCHIVO_LANZADOR_BAT
    ruta_png = directorio_proyecto / ARCHIVO_LOGO_PNG
    ruta_ico = directorio_proyecto / ARCHIVO_ICONO_ICO

    # [1/4] Validación previa de archivos necesarios
    print("\n[1/4] Verificando los archivos de la aplicación en el proyecto...")
    if not ruta_app.exists():
        print(f"Error: No encontré el archivo '{ARCHIVO_PRINCIPAL_APP}' en {directorio_proyecto}")
        sys.exit(1)
    print(f" -> Aplicación verificada: {ruta_app}")

    # [2/4] Crear o verificar el script lanzador (.bat) y el ícono (.ico)
    print("\n[2/4] Preparando el lanzador automático (.bat) y el ícono de Apex Industrial (.ico)...")
    contenido_bat = f"""@echo off
chcp 65001 >nul
title Asistente SGC - Apex Industrial Manufacturing
color 1F

echo ===========================================================================
echo   SISTEMA DE CONSULTA TECNICA Y SGC - APEX INDUSTRIAL MANUFACTURING
echo   Iniciando servidor local e interfaz web...
echo   (No cierres esta ventana mientras estes usando el asistente)
echo ===========================================================================
echo.

cd /d "{directorio_proyecto}"

if exist ".venv\\Scripts\\python.exe" (
    ".venv\\Scripts\\python.exe" -m streamlit run "{ARCHIVO_PRINCIPAL_APP}"
) else if exist "venv\\Scripts\\python.exe" (
    "venv\\Scripts\\python.exe" -m streamlit run "{ARCHIVO_PRINCIPAL_APP}"
) else (
    python -m streamlit run "{ARCHIVO_PRINCIPAL_APP}"
)

pause
"""
    ruta_bat.write_text(contenido_bat, encoding="utf-8")
    icono_ok = generar_icono_corporativo(ruta_png, ruta_ico)
    print(f" -> Lanzador listo en: {ruta_bat.name}")
    if icono_ok:
        print(f" -> Ícono corporativo listo en: {ruta_ico.name}")

    # [3/4] Crear el acceso directo en el Escritorio de Windows
    print("\n[3/4] Creando el acceso directo en tu Escritorio de Windows...")
    rutas_escritorio = obtener_rutas_escritorio()
    accesos_creados = []

    for carpeta_dest in rutas_escritorio:
        ruta_lnk = carpeta_dest / NOMBRE_ACCESO_DIRECTO
        ps_script = f"""
        $ErrorActionPreference = 'Stop'
        $wsh = New-Object -ComObject WScript.Shell
        $shortcut = $wsh.CreateShortcut('{str(ruta_lnk)}')
        $shortcut.TargetPath = '{str(ruta_bat)}'
        $shortcut.WorkingDirectory = '{str(directorio_proyecto)}'
        $shortcut.Description = '{DESCRIPCION_ACCESO}'
        if (Test-Path '{str(ruta_ico)}') {{
            $shortcut.IconLocation = '{str(ruta_ico)}'
        }}
        $shortcut.Save()
        """
        res = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and ruta_lnk.exists():
            accesos_creados.append(str(ruta_lnk))

    if not accesos_creados:
        print("Error: No se pudo escribir en la carpeta del Escritorio.")
        sys.exit(1)

    # [4/4] Confirmación final
    print("\n[4/4] ¡Éxito! Acceso directo creado satisfactoriamente en:")
    for ac in accesos_creados:
        print(f" -> {ac}")
    print("=" * 72)
    print("Ya puedes ir a tu Escritorio y hacer doble clic sobre:")
    print(f"   🛡️ '{NOMBRE_ACCESO_DIRECTO.replace('.lnk', '')}'")
    print("=" * 72)


if __name__ == "__main__":
    crear_acceso_directo()
