"""Unit tests for dependency-free Excel export."""
import importlib.util
from pathlib import Path
from unittest import TestCase
from zipfile import ZipFile
from io import BytesIO
from xml.etree import ElementTree as ET

MODULE_PATH = Path(__file__).parents[1] / "custom_components" / "ha_energy_manager" / "xlsx_export.py"
SPEC = importlib.util.spec_from_file_location("ha_energy_manager_xlsx_export", MODULE_PATH)
EXPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXPORT)


class XlsxExportTests(TestCase):
    def test_creates_valid_workbook_with_expected_sheets(self):
        data = {
            "schema_version": 1,
            "daily_totals": {"2026-12-21": {"netzbezug_kwh": 8.4}},
            "tariff_history": [{"valid_from": "2026-12-01", "price": 0.28}],
            "meter_baselines": {"pv_energy_entity": {"value": 123.4, "timestamp": "2026-12-22T10:00:00+01:00"}},
            "feed_in_history": [],
            "invoices": [{"period": "2026-11", "total": 123.45}],
        }
        payload = EXPORT.build_energy_export(data)
        with ZipFile(BytesIO(payload)) as archive:
            self.assertTrue(archive.testzip() is None)
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            names = [item.attrib["name"] for item in workbook.findall(".//{*}sheet")]
            self.assertEqual(names, [
                "Exportinfo", "Tageswerte", "Messpunkt-Baselines", "Tarifverlauf",
                "Einspeiseverguetung", "Rechnungen", "Anlagen", "Messquellen",
                "Energieintervalle", "Energiebewertungen", "Tarifversionen",
                "Tagesenergie", "Tagesfinanzen", "E-Autos", "Ladepunkte", "Verbraucher",
                "Energiezuordnungen", "Laufende Energieintervalle",
                "History-Deduplizierung", "Abrechnungsperioden",
                "Legacy-Kostenintervalle", "Legacy-Tageskosten", "Speicherschutz",
            ])
            baseline = ET.fromstring(archive.read("xl/worksheets/sheet3.xml"))
            baseline_values = [node.text for node in baseline.findall(".//{*}t")]
            self.assertIn("pv_energy_entity", baseline_values)
            daily = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
            values = [node.text for node in daily.findall(".//{*}t")]
            self.assertIn("2026-12-21", values)
            self.assertIn("netzbezug_kwh", values)

    def test_empty_sections_are_explained(self):
        payload = EXPORT.build_energy_export({})
        with ZipFile(BytesIO(payload)) as archive:
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet2.xml"))
            values = [node.text for node in sheet.findall(".//{*}t")]
            self.assertIn("Noch keine Tageswerte gespeichert", values)
