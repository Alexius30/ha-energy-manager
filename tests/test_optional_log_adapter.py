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
