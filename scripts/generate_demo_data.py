"""
Synthetic Demo Data & White-Label Asset Generator for QMS AI Suite.

Generates 100% synthetic, company-agnostic datasets so anyone cloning this
repository can inspect, test, and run both the Hybrid RAG Assistant and the
Multi-Agent Document Factory without any proprietary corporate data:
  1. Synthetic Master Procedure & Form Inventories (.xlsx)
  2. Synthetic ISO 9001:2015 & API Spec Q1 Compliance Matrices (.xlsx)
  3. Generic Management of Change (MOC) Excel template (`plantilla_MOC.xlsx`)
  4. Sample synthetic QMS procedures (.docx) for RAG ingestion testing
  5. Brand-neutral RGBA logo, emblem, and QMS-Bot assistant avatars (.png / .ico)

Usage:
    python scripts/generate_demo_data.py
"""

from __future__ import annotations

import os
from datetime import datetime
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from PIL import Image, ImageDraw
from docx import Document

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSISTANT_DIR = os.path.join(ROOT_DIR, "assistant_rag")
FACTORY_DIR = os.path.join(ROOT_DIR, "document_factory")


def _style_header_row(ws, row_idx: int, col_count: int) -> None:
    fill = PatternFill("solid", fgColor="003366")
    font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for c in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=c)
        cell.fill = fill
        cell.font = font
        cell.alignment = align


def generate_inventories() -> None:
    # 1. Master Procedure Inventory
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Hoja1"
    headers = [
        "SISTEMA",
        "CLASIFICASION  ",
        "CODIGO",
        "NOM: PROCEDIMIENTO ",
        "REVISION ",
        "ALTA DEL FORMATO ",
        "ULTIMA REVISION ",
        "RESPONSABLE ",
        "DOCUMENTOS QUE REFERENCIAN ",
    ]
    ws.append(headers)
    _style_header_row(ws, 1, len(headers))

    rows = [
        ("API Q1\nISO 9001", "MANUAL", "MSC-QMS-01", "QUALITY MANAGEMENT SYSTEM MANUAL (SCOPE)", "4", datetime(2023, 2, 10), datetime(2026, 3, 15), "ADM-QMS-2/ASC", "PAC-02, PAC-30"),
        ("API Q1\nISO 9001", "PROCEDIMIENTO", "PAC-02", "CONTROL AND DISTRIBUTION OF DOCUMENTED INFORMATION", "5", datetime(2022, 5, 1), datetime(2026, 4, 20), "ADM-QMS-2/ASC", "PAC-02-04, PAC-11"),
        ("API Q1\nISO 9001", "PROCEDIMIENTO", "PAC-08", "INTERNAL AUDITS AND CORRECTIVE ACTIONS", "3", datetime(2022, 6, 12), datetime(2026, 2, 18), "MGR-QMS/GSC", "PAC-12, PAC-30"),
        ("API Q1\nISO 9001", "PROCEDIMIENTO", "PAC-11", "CONTROL OF QUALITY RECORDS", "4", datetime(2022, 5, 10), datetime(2026, 1, 25), "ADM-QMS-2/ASC", "PAC-11-01, PAC-02"),
        ("API Q1\nISO 9001\nASME", "PROCEDIMIENTO", "PAC-12", "CONTROL OF NONCONFORMING PRODUCT", "5", datetime(2022, 7, 1), datetime(2026, 5, 10), "LEAD-QC/JICC", "PAC-12-01, PAC-08, PAC-30"),
        ("API Q1\nISO 9001", "PROCEDIMIENTO", "PAC-30", "MANAGEMENT OF CHANGE (MOC)", "4", datetime(2023, 1, 15), datetime(2026, 6, 1), "MGR-QMS/GSC", "PAC-30-01, PAC-02, PAC-11"),
        ("API Q1\nASME", "PROCEDIMIENTO", "PCO-01", "CRITICAL PURCHASING AND SUPPLIER QUALIFICATION", "3", datetime(2022, 9, 5), datetime(2026, 3, 22), "SPEC-PUR/AJICC", "PCO-01-01, PIN-01"),
        ("ASME\nAPI Q1", "PROCEDIMIENTO", "PIN-01", "RECEIVING INSPECTION OF RAW MATERIALS", "4", datetime(2022, 8, 14), datetime(2026, 4, 5), "LEAD-QC/JICC", "PCO-01, PAC-12"),
        ("API Q1\nISO 9001", "PROCEDIMIENTO", "PRH-02", "TRAINING AND PERSONNEL COMPETENCY", "3", datetime(2022, 10, 1), datetime(2026, 2, 11), "LEAD-RH/JRC", "PRH-02-05, PRH-02-11"),
        ("ASME", "PROCEDIMIENTO", "PQC-05", "WELDING PROCEDURE QUALIFICATION AND NDT CONTROL", "6", datetime(2021, 11, 20), datetime(2026, 5, 30), "LEAD-ENG/JI", "PQC-05-01, ASME-02-01"),
    ]
    for r in rows:
        ws.append(list(r))
    wb.save(os.path.join(ASSISTANT_DIR, "INVENTARIO DE PROCEDIMIENTOS.xlsx"))

    # 2. Master Form Inventory
    wb_f = openpyxl.Workbook()
    ws_f = wb_f.active
    ws_f.title = "Hoja1"
    headers_f = [
        "SISTEMA",
        "CLASIFICASION  ",
        "CODIGO",
        "NOM: PROCEDIMIENTO ",
        "DESCRIPSION DEL DOCUMENTO ",
        "REVISION ",
        "ALTA DEL FORMATO ",
        "ULTIMA REVISION ",
        "RESPONSABLE ",
        "DOCUMENTOS QUE REFERENCIAN ",
    ]
    ws_f.append(headers_f)
    _style_header_row(ws_f, 1, len(headers_f))

    forms = [
        ("API Q1\nISO 9001", "FORMATO", "PAC-02-04", "MASTER LIST OF CONTROLLED DOCUMENTS", "Document revision control log", "04", datetime(2022, 5, 1), datetime(2026, 4, 20), "ADM-QMS-2/ASC", "PAC-02"),
        ("API Q1\nISO 9001", "FORMATO", "PAC-11-01", "MASTER LIST OF QUALITY RECORDS", "Retention schedule and archive log", "03", datetime(2022, 5, 10), datetime(2026, 1, 25), "ADM-QMS-2/ASC", "PAC-11"),
        ("API Q1\nISO 9001", "FORMATO", "PAC-12-01", "NONCONFORMANCE REPORT (NCR)", "Disposition and customer notification log", "05", datetime(2022, 7, 1), datetime(2026, 5, 10), "LEAD-QC/JICC", "PAC-12"),
        ("API Q1\nISO 9001", "FORMATO", "PAC-30-01", "POTENTIAL RISKS ASSOCIATED WITH THE CHANGE (MOC)", "Management of Change evaluation matrix", "04", datetime(2023, 1, 15), datetime(2026, 6, 1), "MGR-QMS/GSC", "PAC-30"),
        ("API Q1\nASME", "FORMATO", "PCO-01-01", "CRITICAL SUPPLIER EVALUATION CHECKLIST", "Initial supplier audit scorecard", "03", datetime(2022, 9, 5), datetime(2026, 3, 22), "SPEC-PUR/AJICC", "PCO-01"),
        ("API Q1\nISO 9001", "FORMATO", "PRH-02-05", "TRAINING NEEDS ASSESSMENT (DNC)", "Annual and ad-hoc training plan", "02", datetime(2022, 10, 1), datetime(2026, 2, 11), "ADM-QMS-1/ASC", "PRH-02"),
        ("API Q1\nISO 9001", "FORMATO", "PRH-02-11", "PERSONNEL COMPETENCY MATRIX", "Skills and certification tracking matrix", "03", datetime(2022, 10, 1), datetime(2026, 2, 11), "ADM-QMS-1/ASC", "PRH-02"),
        ("ASME", "FORMATO", "PQC-05-01", "WELD MAP AND NDT TRACEABILITY LOG", "Joint-level welder and NDE report log", "04", datetime(2021, 11, 20), datetime(2026, 5, 30), "LEAD-ENG/JI", "PQC-05"),
        ("ASME", "FORMATO", "ASME-02-01", "ASME MANUAL CONTROL LIST", "Controlled manual distribution register", "Ed. 4 Ver. 00", datetime(2025, 2, 24), datetime(2026, 2, 24), "ADM-QMS-2/ASC", "PQC-05"),
    ]
    for f in forms:
        ws_f.append(list(f))
    wb_f.save(os.path.join(ASSISTANT_DIR, "INVENTARIO DE FORMATOS.xlsx"))


def generate_compliance_matrices() -> None:
    # 1. ISO 9001:2015 Matrix
    wb_iso = openpyxl.Workbook()
    ws_iso = wb_iso.active
    ws_iso.title = "Hoja1"
    headers = [
        "CLAUSE / CLÁUSULA",
        "MANDATORY / OBLIGATORIO",
        "CODE / CÓDIGO",
        "DOCUMENT ESTABLISHED / DOCUMENTO ESTABLECIDO",
    ]
    ws_iso.append(headers)
    _style_header_row(ws_iso, 1, len(headers))
    iso_rows = [
        ("4.3.", "YES / SI", "MSC-QMS-01", "QUALITY MANAGEMENT SYSTEM MANUAL (SCOPE)"),
        ("6.3.", "YES / SI", "PAC-30", "MANAGEMENT OF CHANGE (MOC)"),
        ("7.2.", "YES / SI", "PRH-02", "TRAINING AND PERSONNEL COMPETENCY"),
        ("7.5.", "YES / SI", "PAC-02", "CONTROL AND DISTRIBUTION OF DOCUMENTED INFORMATION"),
        ("7.5.3.", "YES / SI", "PAC-11", "CONTROL OF QUALITY RECORDS"),
        ("8.4.", "YES / SI", "PCO-01", "CRITICAL PURCHASING AND SUPPLIER QUALIFICATION"),
        ("8.6.", "YES / SI", "PIN-01", "RECEIVING INSPECTION OF RAW MATERIALS"),
        ("8.7.", "YES / SI", "PAC-12", "CONTROL OF NONCONFORMING PRODUCT"),
        ("9.2.", "YES / SI", "PAC-08", "INTERNAL AUDITS AND CORRECTIVE ACTIONS"),
    ]
    for r in iso_rows:
        ws_iso.append(list(r))
    wb_iso.save(os.path.join(ASSISTANT_DIR, "MATRIS DE CUMPLIMIENTO ISO9001.xlsx"))

    # 2. API Spec Q1 Matrix
    wb_api = openpyxl.Workbook()
    ws_api = wb_api.active
    ws_api.title = "Hoja1"
    ws_api.append(["DOCUMENTOS DEL SISTEMA DE GESTIÓN REQUERIDOS (DEMO SINTÉTICA)", "", "", ""])
    ws_api.append(headers)
    _style_header_row(ws_api, 2, len(headers))
    api_rows = [
        ("4.1.1.", "YES / SI", "MSC-QMS-01", "QUALITY MANAGEMENT SYSTEM MANUAL (SCOPE)"),
        ("4.3.2.", "YES / SI", "PRH-02", "TRAINING AND PERSONNEL COMPETENCY"),
        ("4.4.", "YES / SI", "PAC-02", "CONTROL AND DISTRIBUTION OF DOCUMENTED INFORMATION"),
        ("4.5.", "YES / SI", "PAC-11", "CONTROL OF QUALITY RECORDS"),
        ("5.6.1.", "YES / SI", "PCO-01", "CRITICAL PURCHASING AND SUPPLIER QUALIFICATION"),
        ("5.10.", "YES / SI", "PAC-12", "CONTROL OF NONCONFORMING PRODUCT"),
        ("5.11.", "YES / SI", "PAC-30", "MANAGEMENT OF CHANGE (MOC)"),
        ("6.2.2.", "YES / SI", "PAC-08", "INTERNAL AUDITS AND CORRECTIVE ACTIONS"),
    ]
    for r in api_rows:
        ws_api.append(list(r))
    wb_api.save(os.path.join(ASSISTANT_DIR, "MATRIS DE CUMPLIMIENTO APIQ1-5L.xlsx"))


def generate_moc_template() -> None:
    tpl_dir = os.path.join(FACTORY_DIR, "Fabrica_Formatos", "Plantillas_Vacias")
    os.makedirs(tpl_dir, exist_ok=True)
    tpl_path = os.path.join(tpl_dir, "plantilla_MOC.xlsx")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Hoja"

    thin = Side(border_style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    header_fill = PatternFill("solid", fgColor="003366")
    sub_fill = PatternFill("solid", fgColor="E2E8F0")
    title_font = Font(name="Calibri", size=13, bold=True, color="001E40")
    header_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    bold_font = Font(name="Calibri", size=10, bold=True, color="0F172A")
    body_font = Font(name="Calibri", size=10, color="0F172A")

    ws.merge_cells("C1:J3")
    ws["C1"] = (
        "POTENTIAL RISKS ASSOCIATED WITH THE CHANGE\n"
        "RIESGOS POTENCIALES ASOCIADOS CON EL CAMBIO (MOC · PAC-30-01)"
    )
    ws["C1"].font = title_font
    ws["C1"].alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Exact canonical options in K1:K4
    ws["K1"] = "Changes in the Organizational Structure / Cambios en la Estructura Organizacional"
    ws["K2"] = "Changes in Key or Essential Personnel / Cambios en el Personal Clave ó Esencial"
    ws["K3"] = "Changes in Critica! Suppliers / Cambios en Proveedores Críticos"
    ws["K4"] = "Changes to the Management System Procedures / Cambios en los Procedimientos del Sistema de Gestión"

    col_headers = [
        "Proposal Change / Cambio Propuesto",
        "Date of the Change / Fecha del Cambio Propuesto",
        "Purpose of the Change / Propósito del Cambio",
        "Consequences (Potential Risk) / Consecuencias (Riesgo Potencial)",
        "Effect in Integrity of Management System / Efecto en la Integridad del SGC",
        "Activity to Do / Actividad a Realizar",
        "Resources Needed / Recursos Necesarios",
        "Responsibilities and Authorities / Responsabilidades y Autoridades",
        "Approval Change / Aprobación del Cambio",
        "Date of the Activity / Fecha de Realización de la Actividad",
    ]
    for idx, label in enumerate(col_headers, start=1):
        cell = ws.cell(row=4, column=idx, value=label)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    tokens = [
        '"cambio_propuesto"',
        '"fecha_cambio"',
        '"proposito_del_cambio"',
        '"riesgo_potencial"',
        '"efecto_integridad_sgc"',
        '"actividad_a_realizar"',
        '"recursos_necesarios"',
        '"responsabilidades_autoridades"',
        '"aprobacion_del_cambio"',
        '"fecha_actividad"',
    ]
    for idx, tok in enumerate(tokens, start=1):
        cell = ws.cell(row=5, column=idx, value=tok)
        cell.font = body_font
        cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        cell.border = border

    ws.row_dimensions[4].height = 36
    ws.row_dimensions[5].height = 120
    widths = [24, 15, 32, 30, 30, 38, 28, 34, 18, 16, 44]
    for col_i, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_i)].width = w

    # Generic role approval block (zero real employee initials)
    ws["A26"] = "Aprobación"
    ws["A26"].font = bold_font
    roles = [
        "DIR-GEN/GG",
        "MGR-QMS/GSC",
        "MGR-PRD/GP",
        "LEAD-ENG/JI",
        "LEAD-RH/JRC",
        "LEAD-QC/JICC",
        "SPEC-PUR/AJICC",
        "ADM-QMS-1/ASC",
        "ADM-QMS-2/ASC",
    ]
    for idx, role in enumerate(roles, start=1):
        c27 = ws.cell(row=27, column=idx, value=role)
        c27.fill = sub_fill
        c27.font = bold_font
        c27.alignment = Alignment(horizontal="center", vertical="center")
        c27.border = border
        col_let = openpyxl.utils.get_column_letter(idx)
        ws.cell(row=28, column=idx, value=f'=IF({col_let}27=0," ","Fecha:")').border = border
        ws.cell(row=30, column=idx, value=f'=IF({col_let}29=0," ","Fecha:")').border = border

    ws.cell(row=28, column=10, value='=IF(J27=0," ","Fecha:")').border = border
    ws.cell(row=30, column=10, value='=IF(J29=0," ","Fecha:")').border = border

    instructions = [
        "Indicar el Cambio Propuesto, seleccionado de acuerdo con las categorías oficiales (K1:K4).",
        "Anotar la Fecha en la que el Cambio Propuesto se somete a aprobación (DD/MM/AAAA).",
        "Describir el propósito técnico que tiene el Cambio Propuesto.",
        "Indicar el Riesgo Potencial identificado en caso de no implementar el cambio.",
        "Indicar el Efecto que el Riesgo Potencial podría tener sobre la integridad del SGC.",
        "Detallar la Actividad a Realizar para mitigar o eliminar el riesgo potencial.",
        "Indicar los Recursos Necesarios (humanos, técnicos y documentales).",
        "Indicar las Responsabilidades y Autoridades aplicables al cambio.",
        "Registrar la firma y fecha de aprobación de cada autoridad competente.",
        "Anotar la resolución final de aprobación del cambio.",
        "Registrar la fecha real de cierre e implementación de la actividad.",
    ]
    ws.cell(row=33, column=1, value=1)
    ws.cell(row=33, column=2, value=instructions[0])
    for offset, text in enumerate(instructions[1:], start=1):
        r = 33 + offset
        ws.cell(row=r, column=1, value=f"=A{r - 1}+1")
        ws.cell(row=r, column=2, value=text)

    # Instructions sheet mirror
    ws_inst = wb.create_sheet("Instr. Llenado")
    ws_inst["C1"] = ws["C1"].value
    ws_inst["K1"] = ws["K1"].value
    ws_inst["K2"] = ws["K2"].value
    ws_inst["K3"] = ws["K3"].value
    ws_inst["K4"] = ws["K4"].value
    for idx, label in enumerate(col_headers, start=1):
        ws_inst.cell(row=4, column=idx, value=label)
    for offset, text in enumerate(instructions, start=0):
        r = 30 + offset
        ws_inst.cell(row=r, column=1, value=1 if offset == 0 else f"=A{r - 1}+1")
        ws_inst.cell(row=r, column=2, value=text)

    wb.save(tpl_path)


def generate_sample_procedures() -> None:
    demo_dir = os.path.join(ASSISTANT_DIR, "demo_data")
    os.makedirs(demo_dir, exist_ok=True)

    docs = {
        "PAC-30 Ver 04 Management of Change.docx": (
            "PAC-30 · Management of Change (MOC) — Rev. 04",
            [
                "1. Purpose: Establish a controlled methodology for evaluating potential risks associated with changes in QMS procedures, critical suppliers, essential personnel, and organizational structure in compliance with ISO 9001:2015 § 6.3 and API Spec Q1 § 5.11.",
                "2. Scope: Applies to all operational, engineering, purchasing, and quality assurance changes at Apex Industrial Manufacturing.",
                "3. Procedure: Every change requires completing form PAC-30-01 before implementation, documenting technical purpose, potential risks, QMS integrity impact, mitigation activities, required resources, and assigned responsibilities.",
                "4. Governance: Changes affecting organizational structure require executive review by General Management (DIR-GEN/GG) and QMS Management (MGR-QMS/GSC).",
            ],
        ),
        "PAC-12 Ver 05 Control of Nonconforming Product.docx": (
            "PAC-12 · Control of Nonconforming Product — Rev. 05",
            [
                "1. Purpose: Define controls to identify, segregate, evaluate, and disposition nonconforming products in accordance with ISO 9001:2015 § 8.7 and API Spec Q1 § 5.10.",
                "2. Identification: Any nonconforming material or assembly shall be tagged and logged in Nonconformance Report PAC-12-01 by Quality Control (LEAD-QC/JICC).",
                "3. Post-Delivery Notification: If a nonconformity is detected after product delivery, formal written notification must be issued to the customer within 48 hours.",
                "4. Records: All closed NCRs are indexed in PAC-11-01 Master List of Quality Records.",
            ],
        ),
        "PCO-01 Ver 03 Critical Supplier Qualification.docx": (
            "PCO-01 · Critical Purchasing and Supplier Qualification — Rev. 03",
            [
                "1. Purpose: Ensure critical raw materials, welding consumables, and calibration services meet technical specifications under API Spec Q1 § 5.6.1 and ASME BPVC Section VIII/IX.",
                "2. Initial Qualification: Purchasing Assurance (SPEC-PUR/AJICC) evaluates candidate suppliers using checklist PCO-01-01 and verifies Material Test Reports (MTRs) with Engineering (LEAD-ENG/JI).",
                "3. Approval: Final supplier activation requires QMS Manager (MGR-QMS/GSC) authorization and MOC form PAC-30-01 when replacing an existing critical supplier.",
            ],
        ),
    }
    for filename, (heading, paragraphs) in docs.items():
        d = Document()
        d.add_heading(heading, level=1)
        for p in paragraphs:
            d.add_paragraph(p)
        d.save(os.path.join(demo_dir, filename))


def _draw_company_emblem(size: int = 256) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    pad = int(size * 0.06)
    draw.rounded_rectangle(
        (pad, pad, size - pad, size - pad),
        radius=int(size * 0.22),
        fill=(0, 30, 64, 255),
        outline=(59, 130, 246, 255),
        width=max(4, size // 32),
    )
    # Minimal geometric industrial "A" + quality shield motif
    cx, cy = size // 2, size // 2
    s = int(size * 0.28)
    shield = [
        (cx, cy - s - 8),
        (cx + s, cy - int(s * 0.45)),
        (cx + int(s * 0.82), cy + int(s * 0.55)),
        (cx, cy + s + 6),
        (cx - int(s * 0.82), cy + int(s * 0.55)),
        (cx - s, cy - int(s * 0.45)),
    ]
    draw.polygon(shield, fill=(37, 99, 235, 255), outline=(219, 234, 254, 255))
    # Quality checkmark inside shield
    draw.line(
        [
            (cx - int(s * 0.42), cy + int(s * 0.02)),
            (cx - int(s * 0.08), cy + int(s * 0.36)),
            (cx + int(s * 0.48), cy - int(s * 0.28)),
        ],
        fill=(255, 255, 255, 255),
        width=max(10, size // 16),
        joint="curve",
    )
    return im


def _draw_qmsbot_avatar(accent_rgb: tuple[int, int, int], mood: str, size: int = 256) -> Image.Image:
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    # Outer badge ring
    draw.ellipse((12, 12, size - 12, size - 12), fill=(15, 23, 42, 255), outline=accent_rgb + (255,), width=10)
    # Antenna
    draw.line([(128, 34), (128, 62)], fill=(148, 163, 184, 255), width=8)
    draw.ellipse((116, 22, 140, 46), fill=accent_rgb + (255,))
    # Robot head
    draw.rounded_rectangle((56, 62, 200, 178), radius=34, fill=(241, 245, 249, 255), outline=(148, 163, 184, 255), width=5)
    # Visor screen
    draw.rounded_rectangle((74, 82, 182, 154), radius=20, fill=(17, 31, 46, 255))
    # Eyes & expression
    eye_color = accent_rgb + (255,)
    if mood == "alert":
        draw.line([(92, 102), (112, 122)], fill=(248, 113, 113, 255), width=7)
        draw.line([(112, 102), (92, 122)], fill=(248, 113, 113, 255), width=7)
        draw.line([(144, 102), (164, 122)], fill=(248, 113, 113, 255), width=7)
        draw.line([(164, 102), (144, 122)], fill=(248, 113, 113, 255), width=7)
        draw.arc((108, 134, 148, 152), start=200, end=340, fill=(248, 113, 113, 255), width=6)
    elif mood == "processing":
        for x in (96, 128, 160):
            draw.ellipse((x - 9, 109, x + 9, 127), fill=eye_color)
    else:
        draw.ellipse((92, 100, 114, 122), fill=eye_color)
        draw.ellipse((142, 100, 164, 122), fill=eye_color)
        draw.arc((104, 120, 152, 146), start=15, end=165, fill=eye_color, width=6)
    # Minimal neutral torso collar (zero company logo)
    draw.rounded_rectangle((84, 184, 172, 224), radius=16, fill=(30, 58, 138, 255), outline=(147, 197, 253, 255), width=4)
    return im


def generate_neutral_assets() -> None:
    emblem = _draw_company_emblem(256)
    emblem.save(os.path.join(ASSISTANT_DIR, "logo_empresa.png"), format="PNG")
    emblem.save(
        os.path.join(ASSISTANT_DIR, "logo_empresa.ico"),
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (32, 32)],
    )

    assets_dir = os.path.join(FACTORY_DIR, "interfaz", "assets")
    mascota_dir = os.path.join(assets_dir, "mascota")
    os.makedirs(mascota_dir, exist_ok=True)
    emblem.save(os.path.join(assets_dir, "emblema_empresa.png"), format="PNG")

    specs = {
        "qmsbot_saludo.png": ((56, 189, 248), "happy"),
        "qmsbot_auditoria.png": ((99, 102, 241), "happy"),
        "qmsbot_produccion.png": ((16, 185, 129), "happy"),
        "qmsbot_documentos.png": ((59, 130, 246), "happy"),
        "avatar_feliz.png": ((34, 197, 94), "happy"),
        "avatar_procesando.png": ((250, 204, 21), "processing"),
        "avatar_alerta.png": ((239, 68, 68), "alert"),
    }
    for fname, (color, mood) in specs.items():
        _draw_qmsbot_avatar(color, mood, 256).save(os.path.join(mascota_dir, fname), format="PNG")


def main() -> None:
    generate_inventories()
    generate_compliance_matrices()
    generate_moc_template()
    generate_sample_procedures()
    generate_neutral_assets()
    print("Synthetic QMS demo data and brand-neutral assets generated successfully.")


if __name__ == "__main__":
    main()
