import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location("goe_watchdog",Path(__file__).parents[1]/"tools/goe_watchdog.py")
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class WatchdogTests(unittest.TestCase):
    def test_test_mode_never_writes(self):
        calls=[]
        def get(url):
            calls.append(url)
            return {"sse":"123","frc":2,"alw":True}
        self.assertFalse(module.stop(get,"http://local","123",False))
        self.assertEqual(len(calls),1)
    def test_wrong_device_never_writes(self):
        with self.assertRaises(ValueError):
            module.stop(lambda _:{"sse":"456"},"http://local","123",True)
    def test_stop_and_confirm(self):
        calls=[]
        def get(url):
            calls.append(url)
            if "/set?" in url:return {"frc":True}
            return {"sse":"123","frc":1 if len(calls)>1 else 2,"alw":len(calls)==1}
        self.assertTrue(module.stop(get,"http://local","123",True))
        self.assertEqual([x for x in calls if "/set?" in x],["http://local/api/set?frc=1"])
