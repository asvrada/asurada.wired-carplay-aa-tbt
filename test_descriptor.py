"""Test how NEMESIS checks the wired projection targets.

Verify package conflicts and run the preinstall hook with a mock
LivePatch tool. Simulate missing ODEX files and legacy backups.
"""

import configparser
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
APPS = (
    ("HKMC_DiPO", "com.daudio.app.dipo"),
    ("Iap2ServerApp", "com.tcc.iap2server"),
    ("HKMC_GPM", None),
    ("HKMC_Navi_ExSL", "com.mnsoft.navi"),
)


class DescriptorTest(unittest.TestCase):
    def setUp(self):
        self.config = configparser.ConfigParser(interpolation=None)
        self.config.read(ROOT / "NEMESIS.data.in", encoding="utf-8")
        self.package = self.config["nemesis"]

    def test_scope(self):
        self.assertEqual(self.package["id"], "asurada.wired-carplay-aa-tbt")
        self.assertEqual(self.package["os"], "any")
        self.assertEqual(self.package["models"], "any")
        self.assertCountEqual(self.package["depends"].split(","), [
            "usb-handler@>=1.17.4",
            "!projection.carplay-aa", "!projection.turn-by-turn",
            "!enhanced.projection", "!enhanced.projection.universal", "!carplay.session",
            "!projection.tbt", "!wireless.carplay.aa",
        ])

    def test_dex_and_receiver_targets(self):
        self.assertCountEqual(self.config.sections(), ["nemesis", "patch.1", "patch.2",
                                                        "patch.3", "patch.4", "patch.5"])
        for index, (app, stop) in enumerate(APPS, 1):
            expected = {"target": f"/system/app/{app}.odex", "engine": "dex",
                        "app": app, "pack": "files/porter"}
            if stop:
                expected["stop"] = stop
            self.assertEqual(dict(self.config[f"patch.{index}"]), expected)
        self.assertEqual(dict(self.config["patch.5"]), {
            "target": "/system/lib/libautoreceiver_infobank.so", "engine": "exec",
            "tool": "bin/lp-lib", "args": "recv", "stop": "com.daudio.app.dipo",
        })

    def test_preinstall_checks_only_wired_targets(self):
        hook = ROOT / self.package["preinstall"]
        with tempfile.TemporaryDirectory() as tmp:
            livepatch = Path(tmp) / "bin/livepatch"
            livepatch.parent.mkdir()
            livepatch.write_text("""#!/bin/sh
echo "$@" >> calls
[ "$2" != "$FAIL" ] || exit 1
case "$2" in
    */HKMC_DiPO.odex) printf '%040d\\n' 1 ;;
    */Iap2ServerApp.odex) printf '%040d\\n' 2 ;;
    */HKMC_GPM.odex) printf '%040d\\n' 3 ;;
    */HKMC_Navi_ExSL.odex) printf '%040d\\n' 4 ;;
esac
""")
            livepatch.chmod(0o755)
            calls = Path(tmp) / "calls"
            targets = [f"/system/app/{app}.odex" for app, _ in APPS]
            result = subprocess.run(["/bin/sh", hook], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertCountEqual(calls.read_text().splitlines(), [f"dexsig {t}" for t in targets])
            self.assertCountEqual(result.stdout.splitlines(),
                                  [f"{app}.odex dexsig={i:040d}" for i, (app, _) in enumerate(APPS, 1)])
            for target in targets:
                with self.subTest(target=target):
                    result = subprocess.run(["/bin/sh", hook], cwd=tmp, env={"FAIL": target},
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                    self.assertIn(Path(target).name, result.stdout)

    def test_legacy_backup_refused_before_livepatch(self):
        hook = (ROOT / self.package["preinstall"]).read_text()
        script = hook.replace("/data/nemesis/backup/", "./backup/")
        for name in ("carplay.session", "projection.tbt", "enhanced.projection",
                     "enhanced.projection.universal"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "backup" / name).mkdir(parents=True)
                result = subprocess.run(["/bin/sh"], cwd=tmp, input=script,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn(name, result.stdout)


if __name__ == "__main__":
    unittest.main()
