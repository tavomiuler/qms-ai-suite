"""
=============================================================================
SISTEMA DE GESTIÓN DE CALIDAD (SGC) - APEX INDUSTRIAL MANUFACTURING
MÓDULO 1: PIPELINE DE INGESTA INCREMENTAL DE DOCUMENTOS
=============================================================================
Nota de Arquitectura:
    Puente de retrocompatibilidad hacia logica/servicio_ingesta.py.
=============================================================================
"""

from logica.servicio_ingesta import ejecutar_ingesta_incremental

__all__ = ["ejecutar_ingesta_incremental", "ejecutar_pipeline"]


def ejecutar_pipeline():
    """Ejecuta el pipeline de ingesta incremental."""
    print("=" * 75)
    print("PIPELINE DE INGESTA INTEGRAL E INCREMENTAL - APEX INDUSTRIAL MANUFACTURING")
    print("=" * 75)
    res = ejecutar_ingesta_incremental()
    print(f"\n{res['mensaje']}")


if __name__ == "__main__":
    ejecutar_pipeline()
