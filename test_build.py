"""Test the wired CarPlay build in temporary output directories.

Check the staged files and USB session hooks against the pinned inputs.
Verify that missing or modified inputs, existing edits, and symlink
destinations cannot cause the build to publish unexpected files.
"""

import configparser
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent
SOURCES = Path(os.environ.get("NEMESIS_SOURCES", ROOT / "3rdparty"))
TBT = Path("projection.turn-by-turn/files/porter")
LIVEPATCH = Path("projection.turn-by-turn/bin/livepatch")
OVERRIDES = ("6c8553cdf51d0424", "7c5f6998c147cd66", "e7cd7fc28c86d8db")
BASE = Path("projection.carplay-aa/files/porter")
APPS = ("HKMC_DiPO", "HKMC_Navi_ExSL", "Iap2ServerApp")


class BuildTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.out = self.tmp / "draft"

    def build(self, sources=None, *, success=True):
        args = [] if sources is None else ["--sources", sources]
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "build.py", *args, "--out", self.out],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if success else 2, result.stderr)
        return result

    def test_wired_package(self):
        self.out.mkdir()
        self.build()
        self.build()
        porter = self.out / "files/porter"
        expected = {porter / f"{folder}/{app}.{ext}" for app in APPS
                    for folder, ext in (("delta", "delta"), ("fp", "ids"), ("fp", "zip"), ("ref", "res"))}
        expected.update(porter / f"overrides/HKMC_Navi_ExSL/{name}.smali" for name in OVERRIDES)
        tool = self.out / "bin/livepatch"
        self.assertEqual({p for p in self.out.rglob("*") if p.is_file()},
                         expected | {self.out / "NEMESIS.data", self.out / "scripts/pre.sh", tool})
        self.assertEqual(tool.read_bytes(), (SOURCES / LIVEPATCH).read_bytes())
        self.assertTrue(os.access(tool, os.X_OK))
        self.assertEqual((self.out / "NEMESIS.data").read_bytes(), (ROOT / "NEMESIS.data.in").read_bytes())
        for path in expected:
            if path.suffix != ".delta" or path.stem == "Iap2ServerApp":
                self.assertEqual(path.read_bytes(), (SOURCES / TBT / path.relative_to(porter)).read_bytes())

        for app, digest in (
            ("HKMC_DiPO", "04b0d81703992d486af92965a5a5a9880198d4adbbef45dc68acd3466f8ce03b"),
            ("HKMC_Navi_ExSL", "337cae9142646cf8b82a0fdce7e564bd4cb8a2fd2a23ba27279ac0dc2bab8034"),
        ):
            delta = (porter / f"delta/{app}.delta").read_bytes()
            self.assertEqual(hashlib.sha256(delta).hexdigest(), digest, app)

        dipo = (porter / "delta/HKMC_DiPO.delta").read_bytes()
        field = b"F mSess:Z 1\n.field private volatile mSess:Z\n"
        self.assertIn(field, dipo.split(b"C Lcom/daudio/app/dipo/e/u;\n")[1].split(b"\nE\n")[0] + b"\n")
        self.assertEqual(dipo.count(b"->sessOn()V"), 1)
        self.assertIn(b"->Wired:", dipo)
        self.assertIn(b"->disconnected()V", dipo.split(b"K onSessionFailed")[1].split(b"K onSessionStarted")[0])
        self.assertIn(b"->mSess:Z", dipo.split(b"K disconnected()V")[1].split(b"A repush")[0])
        for unwanted in (b"->Wireless:", b"nemAa", b"nemNowPlaying", b"/data/nemesis/epp"):
            self.assertNotIn(unwanted, dipo)
        navi = (porter / "delta/HKMC_Navi_ExSL.delta").read_text()
        self.assertNotIn("cV()Z", navi)
        self.assertIn("R Lcom/mnsoft/navi/b/i; cT()Z", navi)
        count, body = navi.split("A projectionRoute()Z ")[1].split("\n", 1)
        method = body.split(".end method\n", 1)[0] + ".end method"
        self.assertEqual(len(method.splitlines()), int(count))
        self.assertIn("->cT()Z", method)
        self.assertIn("->sProjGuiding:Z", method)
        self.assertIn("->sOwnRoute:Z", method)

    def test_usb_release_ignores_edited_stage(self):
        self.build()
        for name in ("build.py", "build.sh", "wired.py", "NEMESIS.data.in"):
            shutil.copy(ROOT / name, self.tmp)
        shutil.copytree(ROOT / "scripts", self.tmp / "scripts")
        (self.tmp / "3rdparty").symlink_to(ROOT / "3rdparty", target_is_directory=True)
        note = self.tmp / "build/package/notes.txt"
        note.parent.mkdir(parents=True)
        note.write_text("private")
        release = self.tmp / "build/release"
        for _ in range(2):
            result = subprocess.run([self.tmp / "build.sh"], capture_output=True, text=True,
                                    env=dict(os.environ, GITHUB_OUTPUT=""))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(note.read_text(), "private")
        config = configparser.ConfigParser(interpolation=None)
        config.read(ROOT / "NEMESIS.data.in")
        pkg = config["nemesis"]
        archive = release / f"{pkg['id']}-{pkg['package-version']}.zip"
        stick = release / "NEMESIS.data"
        sums = release / "sha256sums.txt"
        self.assertEqual(set(release.iterdir()), {archive, stick, sums})
        config.clear()
        config.read(stick)
        self.assertEqual(config["nemesis"]["type"], "install")
        self.assertEqual(config["nemesis"]["path"], archive.name)
        self.assertCountEqual(sums.read_text().splitlines(), [
            f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}" for p in (archive, stick)])
        with zipfile.ZipFile(archive) as package:
            files = {p.relative_to(self.out).as_posix(): p.read_bytes()
                     for p in self.out.rglob("*") if p.is_file()}
            self.assertCountEqual(package.namelist(), files.keys())
            for name, data in files.items():
                self.assertEqual(package.read(name), data, name)
            for name in ("bin/livepatch", "scripts/pre.sh"):
                self.assertTrue((package.getinfo(name).external_attr >> 16) & 0o111)

    def test_missing_submodules(self):
        for name in ("build.py", "wired.py"):
            shutil.copy(ROOT / name, self.tmp)
        env = os.environ.copy()
        env.pop("NEMESIS_SOURCES", None)
        result = subprocess.run(
            [sys.executable, "-B", self.tmp / "build.py", "--out", self.out],
            env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(str(self.tmp / "3rdparty" / TBT), result.stderr)
        self.assertIn("git submodule update --init --recursive", result.stderr)
        self.assertFalse(self.out.exists())

    def test_modified_inputs_never_publish(self):
        for path in (TBT, BASE):
            shutil.copytree(SOURCES / path, self.tmp / path)
        (self.tmp / LIVEPATCH).parent.mkdir()
        shutil.copy(SOURCES / LIVEPATCH, self.tmp / LIVEPATCH)
        for key in (TBT / "fp/Iap2ServerApp.zip", BASE / "delta/HKMC_DiPO.delta", LIVEPATCH,
                    TBT / f"overrides/HKMC_Navi_ExSL/{OVERRIDES[0]}.smali"):
            path = self.tmp / key
            data = path.read_bytes()
            path.write_bytes(data + b"!")
            self.assertIn("SHA-256 mismatch", self.build(self.tmp, success=False).stderr)
            self.assertFalse(self.out.exists())
            path.write_bytes(data)

    def test_preserve_existing_output(self):
        self.build()
        note = self.out / "NEMESIS.data"
        note.write_text("keep my notes")
        self.build(success=False)
        self.assertEqual(note.read_text(), "keep my notes")

    def test_reject_output_symlink(self):
        folder = self.tmp / "original"
        folder.mkdir()
        self.out.symlink_to(folder, target_is_directory=True)
        self.build(success=False)
        self.assertTrue(self.out.is_symlink())
        self.assertEqual(list(folder.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
