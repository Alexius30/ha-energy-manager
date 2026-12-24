"""Dependency-free XLSX export helpers for stored energy data."""
from __future__ import annotations

from datetime import date, datetime, timezone
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile


_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
ET.register_namespace("", _MAIN)
ET.register_namespace("r", _REL_DOC)


def _records(value) -> list[dict]:
    """Convert stored mapping/list structures into rows without losing keys."""
    if isinstance(value, list):
        return [item if isinstance(item, dict) else {"Wert": item} for item in value]
    if isinstance(value, dict):
        rows = []
        for key, item in value.items():
            row = {"Datum/Schlüssel": key}
            if isinstance(item, dict):
                row.update(item)
            else:
                row["Wert"] = item
            rows.append(row)
        return rows
    return []


def _column_name(index: int) -> str:
    result = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        result = chr(65 + remainder) + result
    return result


def _cell(parent, reference: str, value) -> None:
    cell = ET.SubElement(parent, f"{{{_MAIN}}}c", {"r": reference})
    if value is None:
        return
    if isinstance(value, bool):
        cell.set("t", "b")
        ET.SubElement(cell, f"{{{_MAIN}}}v").text = "1" if value else "0"
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        ET.SubElement(cell, f"{{{_MAIN}}}v").text = str(value)
    else:
        cell.set("t", "inlineStr")
        inline = ET.SubElement(cell, f"{{{_MAIN}}}is")
        ET.SubElement(inline, f"{{{_MAIN}}}t").text = str(value)


def _worksheet(rows: list[dict], empty_message: str) -> bytes:
    headers = list(dict.fromkeys(key for row in rows for key in row)) or ["Information"]
    if not rows:
        rows = [{"Information": empty_message}]
        headers = ["Information"]
    root = ET.Element(f"{{{_MAIN}}}worksheet")
    sheet_data = ET.SubElement(root, f"{{{_MAIN}}}sheetData")
    for row_index, values in enumerate([dict(zip(headers, headers)), *rows], start=1):
        row_node = ET.SubElement(sheet_data, f"{{{_MAIN}}}row", {"r": str(row_index)})
        for col_index, header in enumerate(headers, start=1):
            value = header if row_index == 1 else values.get(header)
            _cell(row_node, f"{_column_name(col_index)}{row_index}", value)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def build_energy_export(data: dict, exported_at: datetime | None = None) -> bytes:
    """Build a multi-sheet Excel workbook from the integration's stored data."""
    exported_at = exported_at or datetime.now(timezone.utc)
    sheets = [
        ("Exportinfo", [{"Exportiert am": exported_at.isoformat(), "Format": "HA Energy Manager XLSX", "Schema": data.get("schema_version", 1)}], "Export-Metadaten"),
        ("Tageswerte", _records(data.get("daily_totals")), "Noch keine Tageswerte gespeichert"),
        ("Messpunkt-Baselines", _records(data.get("meter_baselines")), "Noch keine Messpunkt-Baselines gespeichert"),
        ("Tarifverlauf", _records(data.get("tariff_history")), "Noch keine Tarifhistorie gespeichert"),
        ("Einspeiseverguetung", _records(data.get("feed_in_history")), "Noch keine Einspeisevergütung gespeichert"),
        ("Rechnungen", _records(data.get("invoices")), "Noch keine Rechnungen gespeichert"),
        ("Anlagen", _records(data.get("energy_assets")), "Noch keine Energieanlagen gespeichert"),
        ("Messquellen", _records(data.get("energy_sources")), "Noch keine Messquellen gespeichert"),
        ("Energieintervalle", _records(data.get("energy_intervals")), "Noch keine Energieintervalle gespeichert"),
        ("Energiebewertungen", _records(data.get("energy_valuations")), "Noch keine Energiebewertungen gespeichert"),
        ("Tarifversionen", _records(data.get("tariff_versions")), "Noch keine Tarifversionen gespeichert"),
        ("Tagesenergie", _records(data.get("daily_energy")), "Noch keine kanonischen Tagesenergiewerte gespeichert"),
        ("Tagesfinanzen", _records(data.get("daily_financials")), "Noch keine kanonischen Tagesfinanzen gespeichert"),
        ("E-Autos", _records(data.get("app_config", {}).get("ev", {}).get("vehicles")), "Keine Fahrzeuge eingerichtet"),
        ("Ladepunkte", _records(data.get("app_config", {}).get("ev", {}).get("charge_points")), "Keine Ladepunkte eingerichtet"),
        ("Verbraucher", _records(data.get("energy_consumers")), "Noch keine Verbraucher registriert"),
        ("Energiezuordnungen", _records(data.get("energy_allocations")), "Noch keine Energiezuordnungen gespeichert"),
        ("Laufende Energieintervalle", _records(data.get("energy_interval_buffers")), "Keine offenen Fünf-Minuten-Intervalle vorhanden"),
        ("History-Deduplizierung", _records(data.get("energy_processed_interval_ids")), "Keine Eingangs-IDs gespeichert"),
        ("Abrechnungsperioden", _records(data.get("billing_periods")), "Noch keine Abrechnungsperioden gespeichert"),
        ("Legacy-Kostenintervalle", _records(data.get("cost_intervals")), "Keine alten Kostenintervalle vorhanden"),
        ("Legacy-Tageskosten", _records(data.get("daily_costs")), "Keine alten Tageskosten vorhanden"),
        ("Speicherschutz", [data["app_config"]["ev"]["storage_protection"]] if data.get("app_config", {}).get("ev", {}).get("storage_protection") else [], "Keine individuellen Speicherschutz-Einstellungen gespeichert"),
    ]
    content_types = ET.Element("{http://schemas.openxmlformats.org/package/2006/content-types}Types")
    ET.SubElement(content_types, "{http://schemas.openxmlformats.org/package/2006/content-types}Default", {"Extension": "rels", "ContentType": "application/vnd.openxmlformats-package.relationships+xml"})
    ET.SubElement(content_types, "{http://schemas.openxmlformats.org/package/2006/content-types}Default", {"Extension": "xml", "ContentType": "application/xml"})
    ET.SubElement(content_types, "{http://schemas.openxmlformats.org/package/2006/content-types}Override", {"PartName": "/xl/workbook.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"})
    for index in range(1, len(sheets) + 1):
        ET.SubElement(content_types, "{http://schemas.openxmlformats.org/package/2006/content-types}Override", {"PartName": f"/xl/worksheets/sheet{index}.xml", "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"})

    workbook = ET.Element(f"{{{_MAIN}}}workbook")
    sheet_list = ET.SubElement(workbook, f"{{{_MAIN}}}sheets")
    for index, (name, _, _) in enumerate(sheets, start=1):
        ET.SubElement(sheet_list, f"{{{_MAIN}}}sheet", {"name": name, "sheetId": str(index), f"{{{_REL_DOC}}}id": f"rId{index}"})
    relationships = ET.Element(f"{{{_REL_PKG}}}Relationships")
    for index in range(1, len(sheets) + 1):
        ET.SubElement(relationships, f"{{{_REL_PKG}}}Relationship", {"Id": f"rId{index}", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet", "Target": f"worksheets/sheet{index}.xml"})

    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", ET.tostring(content_types, encoding="utf-8", xml_declaration=True))
        archive.writestr("_rels/.rels", b'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", ET.tostring(workbook, encoding="utf-8", xml_declaration=True))
        archive.writestr("xl/_rels/workbook.xml.rels", ET.tostring(relationships, encoding="utf-8", xml_declaration=True))
        for index, (_, rows, message) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _worksheet(rows, message))
    return output.getvalue()
