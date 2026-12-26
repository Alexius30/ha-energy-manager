from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

report = run_path(str(Path(__file__).parents[1] / "custom_components/ha_energy_manager/log_adapter.py"))["report"]


class AdapterTest(unittest.TestCase):
    def test_isolation(self):
        for provider in [True, {}, {"logs_v1": Mock(side_effect=RuntimeError)}]:
            hass = SimpleNamespace(data={"ha_ui_core_alexius30": provider})
            self.assertIsNone(report(hass, "storage.failed"))

    def test_cause(self):
        sink = Mock(return_value="central-id")
        hass = SimpleNamespace(data={"ha_ui_core_alexius30": {"logs_v1": sink}})
        self.assertEqual(report(hass, "history.unavailable", cause="root"), "central-id")
        sink.assert_called_once_with("ha_energy_manager", "history.unavailable", "warning",
                                     cause="root", resolved=False)

CentralIncidents = run_path(str(Path(__file__).parents[1] / "custom_components/ha_energy_manager/log_adapter.py"))["CentralIncidents"]


class TransitionTest(unittest.TestCase):
    def test_late_provider_reload_and_independent_resolution(self):
        hass = SimpleNamespace(data={})
        central = CentralIncidents(hass)
        central.transition("Energiespeicherung")
        first = Mock(return_value="central-id")
        hass.data["ha_ui_core_alexius30"] = {"logs_v1": first}
        central.transition("Energiespeicherung")
        central.transition("Energiespeicherung")
        central.transition("Messwert sensor.private")
        self.assertEqual(first.call_count, 1)
        central.transition("Automatikprüfung", resolved=True)
        self.assertEqual(first.call_args.args[1], "charging.check")
        central.transition("Energiespeicherung", resolved=True)
        central.transition("Energiespeicherung", resolved=True)
        self.assertEqual(first.call_count, 3)
        self.assertEqual(first.call_args.args[1], "storage.failed")
        self.assertTrue(first.call_args.kwargs["resolved"])
        second = Mock(return_value="new-id")
        hass.data["ha_ui_core_alexius30"]["logs_v1"] = second
        central.transition("Energiespeicherung")
        second.assert_called_once_with("ha_energy_manager", "storage.failed", "error", resolved=False)

    def test_provider_failure_never_blocks_retry(self):
        sink = Mock(side_effect=[RuntimeError(), "ok"])
        central = CentralIncidents(SimpleNamespace(data={"ha_ui_core_alexius30":{"logs_v1":sink}}))
        central.transition("Automatikprüfung")
        central.transition("Automatikprüfung")
        central.transition("Automatikprüfung")
        self.assertEqual(sink.call_count, 2)

    def test_local_journal_keeps_own_identifiers(self):
        Journal = run_path(str(Path(__file__).parents[1] / "custom_components/ha_energy_manager/journal.py"))["Journal"]
        sink = Mock(return_value="central-id")
        hass = SimpleNamespace(data={"ha_ui_core_alexius30":{"logs_v1":sink}})
        journal = Journal(hass, "unused", CentralIncidents(hass))
        journal.event = Mock(return_value="local-id")
        self.assertEqual(journal.incident("Energiespeicherung", "private detail", "ERROR"), "local-id")
        self.assertEqual(journal.incident("Energiespeicherung", "private detail", "ERROR"), "local-id")
        journal.resolved("Energiespeicherung")
        journal.event.assert_called_with("Behoben · Energiespeicherung", cause="local-id")
        self.assertEqual(sink.call_count, 2)
        self.assertNotIn("private detail", repr(sink.call_args_list))
        self.assertNotIn("local-id", repr(sink.call_args_list))

    def test_real_ui_core_contract_when_available(self):
        import os
        root = os.environ.get("UI_CORE_CHECKOUT")
        if not root:
            self.skipTest("Independent UI Core checkout not provided")
        Book = run_path(str(Path(root) / "custom_components/ha_ui_core_alexius30/logbook.py"))["Journal"]
        book = Book()
        central = CentralIncidents(SimpleNamespace(data={"ha_ui_core_alexius30":{"logs_v1":book.emit}}))
        central.transition("Energiespeicherung")
        central.transition("Energiespeicherung")
        central.transition("Automatikprüfung")
        central.transition("API EnergyDataView")
        central.transition("Messwert sensor.private")
        self.assertEqual(book.query(source="ha_energy_manager")["total"], 3)
        self.assertEqual(book.query(active=True)["stats"]["events"], 3)
        central.transition("Energiespeicherung", resolved=True)
        self.assertEqual(book.query(active=True)["total"], 2)
        self.assertNotIn("sensor.private", repr(book.query()))
