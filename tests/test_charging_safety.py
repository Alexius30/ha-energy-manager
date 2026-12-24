import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).parents[1]/"custom_components"/"ha_energy_manager"))
from charging_limits import point_capabilities, require_setpoint
from charging_simulation import simulate
from rule_conditions import nominal_pv_options

class ChargingSafetyTests(unittest.TestCase):
    def test_strict_power_and_current_limits(self):
        point={"id":"p","phases":"1,3","installation_max_current_a":16,"installation_max_power_kw":11,
               "auto_phase":True,"bindings":{"set_current":{"entity_id":"number.amp"},"set_phase":{"mapping":{"three_phase":"3","single_phase":"1","automatic":"Auto"}}}}
        state=SimpleNamespace(attributes={"min":6,"max":32,"step":1})
        caps=point_capabilities(point,None,lambda _:state)
        self.assertEqual(max(caps["modes"]["single_phase"]["currents"]),16)
        self.assertEqual(max(caps["modes"]["three_phase"]["currents"]),16)
        self.assertEqual(max(caps["modes"]["automatic"]["currents"]),16)
        require_setpoint({"charge_point_id":"p","phase":"three_phase","current_a":16},{"p":caps})
        with self.assertRaises(ValueError):
            require_setpoint({"charge_point_id":"p","phase":"three_phase","current_a":17},{"p":caps})
        lower=point_capabilities({**point,"installation_max_power_kw":10.99},None,lambda _:state)
        self.assertEqual(max(lower["modes"]["three_phase"]["currents"]),15)
        lower=point_capabilities(point,{"max_current_a":13},lambda _:state)
        self.assertEqual(max(lower["modes"]["three_phase"]["currents"]),13)
        no_current_limit=point_capabilities({**point,"installation_max_current_a":32},None,lambda _:state)
        self.assertEqual(max(no_current_limit["modes"]["three_phase"]["currents"]),16)
        require_setpoint({"charge_point_id":"p","phase":"single_phase","current_a":16},{"p":caps})
    def test_nominal_rating_does_not_increase_pv_budget(self):
        point={"phases":"1,3","installation_max_current_a":16,"installation_max_power_kw":11}
        bounds={"min":6,"max":32,"step":1,"choices":[]}
        rule={"phase":"three_phase","current_a":16}
        self.assertEqual(nominal_pv_options(point,None,rule,11040,bounds),[{"phases":3,"current_a":16,"power_kw":11.04}])
        self.assertEqual(nominal_pv_options(point,None,rule,11000,bounds),[{"phases":3,"current_a":15,"power_kw":10.35}])
    def test_simulation_blocked_and_estimated(self):
        rule={"name":"Test","phase":"three_phase","current_a":10,"conditions":{"soc":80},"pv":{"enabled":False}}
        w=[{"start":"2026-12-24T18:00:00+00:00","end":"2026-12-25T18:00:00+00:00","status":"eligible","reason":""}]
        soc={"quality":"valid","value":70}
        model=simulate(rule,{},{"capacity_kwh":52},{"connected":True},[],("eligible","OK"),w,6.9,soc)
        self.assertTrue(model["permitted"])
        self.assertEqual(model["estimate"]["energy_kwh"],5.78)
        self.assertIsNotNone(model["estimate"]["finish"])
        blocked=simulate(rule,{},{"capacity_kwh":52},{"connected":False},[],("eligible","OK"),w,6.9,soc)
        self.assertFalse(blocked["permitted"])
        self.assertIsNone(blocked["estimate"])
