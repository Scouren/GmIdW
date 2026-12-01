"""schemify/plugin.py as Schemify runs it: a child process on stdin and stdout. The handshake,
a function with its errors, the three lookups and the size tool, a long tool's reload flag, and
the kit files a failed characterization reports. The package ships `schemify.project` and
`tools.records`: they must agree with the plugin."""
import _src  # noqa: F401
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_library import project

PKG = Path(__file__).resolve().parent.parent / "schemify"


class Child:
    def __init__(self, root, pypath=""):
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": pypath}
        self.p = subprocess.Popen([sys.executable, str(PKG / "plugin.py")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, env=env, cwd=root)
        self.n = 0
        self.say({"abi": 1, "root": root, "op_dir": root})
        self.hello = json.loads(self.p.stdout.readline())

    def say(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def ask(self, **req):
        self.n += 1
        self.say({"id": self.n, **req})
        while True:
            msg = json.loads(self.p.stdout.readline())
            if "progress" not in msg:
                assert msg["id"] == self.n
                return msg

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)
        self.p.stdout.close()


class PluginCase(unittest.TestCase):
    def setUp(self):
        self.root = project()
        self.addCleanup(shutil.rmtree, self.root, True)
        # No `gmidw` on the path: the plugin finds the checkout's package by itself.
        self.child = Child(self.root)
        self.addCleanup(self.child.close)

    def test_handshake_agrees_with_the_package_files(self):
        h = self.child.hello
        self.assertEqual((h["abi"], h["prefix"]), (1, "gmid"))
        self.assertEqual(len(h["functions"]), 45)
        manifest = (PKG / "schemify.project").read_text()
        self.assertIn("path pyshim.wasm", manifest)
        self.assertIn("child python3 plugin.py", manifest)
        self.assertIn("prefix gmid", manifest)
        self.assertIn("skill skill.md", manifest)
        self.assertLessEqual(len((PKG / "skill.md").read_bytes()), 1024)  # Schemify's cap
        rows = re.findall(r"^tool (\S+)", (PKG / "tools.records").read_text(), re.M)
        self.assertEqual(sorted(rows), sorted(h["tools"]))
        self.assertEqual(sorted(h["tools"]), ["gmid.characterize", "gmid.lookup", "gmid.point",
                                               "gmid.size", "gmw.lookup", "idw.lookup"])
        self.assertNotIn("  ui ", (PKG / "tools.records").read_text())   # Schemify 0.1 refuses it

    def test_functions(self):
        w = self.child.ask(fn="w", args=["nfet_01v8", 15, 5e-7, 1e-5])
        self.assertAlmostEqual(w["ok"], 3.8814e-6, delta=1e-10)
        e = self.child.ask(fn="w", args=["nope", 15, 5e-7, 1e-5])["err"]
        self.assertEqual(e["code"], "X010")
        self.assertIn("no table for device", e["msg"])
        self.assertEqual(self.child.ask(fn="w", args=["nfet_01v8"])["err"]["code"], "X008")
        self.assertEqual(self.child.ask(fn="vgs", args=[1, 2, 3])["err"]["code"], "X003")

    def test_tools(self):
        for tool, args in (("gmid.lookup", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-7}),
                           ("idw.lookup", {"device": "nfet_01v8", "jd": 2.5, "l": 5e-7}),
                           ("gmw.lookup", {"device": "nfet_01v8", "gm_w": 40, "l": 5e-7, "vds": None}),
                           ("gmid.size", {"device": "nfet_01v8", "gm_id": 15, "l": 5e-7, "id": 1e-5}),
                           ("gmid.point", {"device": "nfet_01v8", "by": "gm_id", "at": ["15"],
                                           "l": ["0.5u"], "id": None, "vds": None})):
            r = self.child.ask(tool=tool, args=args)
            self.assertIn("vgs", json.dumps(r["result"]), tool)
            self.assertEqual(r["reads"], [])
            self.assertFalse(r["reload"])
        err = self.child.ask(tool="gmid.lookup", args={"device": "nch", "gm_id": 15, "l": 5e-7})["err"]
        self.assertIn("devices are nfet_01v8, pfet_01v8", err["msg"])

    def test_a_failed_characterization_reports_the_kit_files_it_read(self):
        kit = tempfile.mkdtemp(prefix="gmidw_stub_")
        self.addCleanup(shutil.rmtree, kit, True)
        Path(kit, "sprack").mkdir()
        Path(kit, "sprack/__init__.py").write_text(
            "class PDK:\n    def __init__(self, name):\n        self.devices = {'c': object()}\n"
            "    def sources(self, dialect=None):\n        return [('/kit/models/a.lib', 'x')]\n")
        Path(self.root, "gmid.chars").write_text("device d\n  pdk k\n  cell c\n")
        # the stub `sprack` has no Circuit: gmidw.characterize fails after the kit was opened
        child = Child(self.root, kit)
        self.addCleanup(child.close)
        r = child.ask(tool="gmid.characterize", args={})
        self.assertEqual(r["err"]["code"], "X010")
        self.assertEqual(r["reads"], ["/kit/models/a.lib"])


if __name__ == "__main__":
    unittest.main()
