"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 4: SCRIPT DE ACTUALIZACIÓN RÁPIDA (UPSERTING) PARA DOCUMENTOS VIVOS
=============================================================================
Nota de Arquitectura:
    Puente de retrocompatibilidad hacia logica/servicio_upsert.py.
=============================================================================
"""

from logica.servicio_upsert import ejecutar_upsert_documentos_vivos

__all__ = ["ejecutar_upsert_documentos_vivos", "ejecutar_upsert"]


def ejecutar_upsert():
    """Ejecuta el ciclo de actualización e imprime resultados por consola."""
    print("=" * 70)
    print("ACTUALIZADOR DE DOCUMENTOS VIVOS (LOCAL) - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 70)
    resultado = ejecutar_upsert_documentos_vivos()
    print(f"\n{resultado['mensaje']}")
    for det in resultado.get("detalle_archivos", []):
        print(f"  • {det['archivo']} ({det['sistema']}): {det.get('nuevos_fragmentos', 0)} fragmentos insertados.")


if __name__ == "__main__":
    ejecutar_upsert()
