"""Test the wired CarPlay and Android Auto build in temporary output directories.

Check the staged files and USB session hooks against the pinned inputs.
Verify that missing or modified inputs, existing edits, and symlink
destinations cannot cause the build to publish unexpected files.
"""

import configparser
import hashlib
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import wired

ROOT = Path(__file__).resolve().parent
SOURCES = Path(os.environ.get("NEMESIS_SOURCES", ROOT / "3rdparty")).resolve()
TBT = Path("projection.turn-by-turn/files/porter")
LIVEPATCH = Path("projection.turn-by-turn/bin/livepatch")
RECEIVER = LIVEPATCH.with_name("lp-lib")
GPM_OVERRIDES = ("3b5a30921de0bcb4", "40c2dc4dbca30271", "6637615de193f3a4", "84401f7cbaa1647c")
NAVI_OVERRIDES = ("6c8553cdf51d0424", "7c5f6998c147cd66", "e7cd7fc28c86d8db")
BASE = Path("projection.carplay-aa/files/porter")
APPS = ("HKMC_DiPO", "HKMC_GPM", "HKMC_Navi_ExSL", "Iap2ServerApp")


def git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                    *args], check=True, capture_output=True)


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
        expected.update(porter / f"overrides/HKMC_Navi_ExSL/{name}.smali" for name in NAVI_OVERRIDES)
        expected.update(porter / f"overrides/HKMC_GPM/{name}.smali" for name in GPM_OVERRIDES)
        for source in (LIVEPATCH, RECEIVER):
            tool = self.out / "bin" / source.name
            self.assertEqual(tool.read_bytes(), (SOURCES / source).read_bytes())
            self.assertTrue(os.access(tool, os.X_OK))
        self.assertEqual({p for p in self.out.rglob("*") if p.is_file()},
                         expected | {self.out / "NEMESIS.data", self.out / "scripts/pre.sh",
                                     self.out / "bin/livepatch", self.out / "bin/lp-lib"})
        self.assertEqual((self.out / "NEMESIS.data").read_bytes(), (ROOT / "NEMESIS.data.in").read_bytes())
        for path in expected:
            if path.suffix != ".delta" or path.stem == "Iap2ServerApp":
                self.assertEqual(path.read_bytes(), (SOURCES / TBT / path.relative_to(porter)).read_bytes())

        for app, digest in (
            ("HKMC_DiPO", "a956049cced089aabb38bcb03fc93b34245a0c355392a51355e7f8624526d507"),
            ("HKMC_GPM", "101c939d30856da357febd448e8d8b18e58208cb3dc5889cb50770b3281f41d3"),
            ("HKMC_Navi_ExSL", "30a7f3ebca227718ba2e8d34d01ed9b98d7d563ab4180d248331c1ff77d06f10"),
        ):
            delta = (porter / f"delta/{app}.delta").read_bytes()
            self.assertEqual(hashlib.sha256(delta).hexdigest(), digest, app)

        dipo = (porter / "delta/HKMC_DiPO.delta").read_bytes()
        refs = dipo.splitlines()
        self.assertIn(b"D Lcom/daudio/app/dipo/e/m;", refs)
        self.assertIn(b"D Lcom/daudio/app/dipo/e/a;", refs)
        self.assertIn(b"R Lcom/daudio/app/dipo/e/m; onSessionFinalized("
                      b"Lcom/daudio/app/dipo/telechips/CarPlayTransportType;)V", refs)
        self.assertIn(b"R Lcom/daudio/app/dipo/e/a; disconnected(I)V", refs)
        field = b"F mSess:Z 1\n.field private volatile mSess:Z\n"
        self.assertIn(field, dipo.split(b"C Lcom/daudio/app/dipo/e/u;\n")[1].split(b"\nE\n")[0] + b"\n")
        self.assertEqual(dipo.count(b"->sessOn()V"), 1)
        self.assertIn(b"->Wired:", dipo)
        self.assertIn(b"->disconnected()V", dipo.split(b"K onSessionFailed")[1].split(b"K onSessionStarted")[0])
        self.assertIn(b"->mSess:Z", dipo.split(b"K disconnected()V")[1].split(b"A repush")[0])
        for unwanted in (b"->Wireless:", b"nemAa", b"nemNowPlaying", b"/data/nemesis/epp"):
            self.assertNotIn(unwanted, dipo)
        navi = (porter / "delta/HKMC_Navi_ExSL.delta").read_text()
        self.assertIn("R Lcom/mnsoft/navi/b/i; cV()Z", navi)
        self.assertIn("R Lcom/mnsoft/navi/b/i; cT()Z", navi)
        count, body = navi.split("A projectionRoute()Z ")[1].split("\n", 1)
        method = body.split(".end method\n", 1)[0] + ".end method"
        self.assertEqual(len(method.splitlines()), int(count))
        self.assertLess(method.index("->cV()Z"), method.index("->cT()Z"))
        self.assertEqual(method.count("if-nez v0, :owns"), 2)
        self.assertIn("->sProjGuiding:Z", method)
        self.assertIn("->sOwnRoute:Z", method)

    def test_clear_route_sends_end_of_guidance(self):
        self.build()
        send = "invoke-virtual/range {v0 .. v9}, Lcom/hkmc/cluster/NavigationCluster;->updateTBTInfo(IIFFIIIII)V"
        frame = (8, 0, 0, 0, -1, 0, 0, 0, -1)
        for app, method in (("HKMC_DiPO", "clearRoute"), ("HKMC_GPM", "releaseGuidance")):
            with self.subTest(app=app):
                path = f"delta/{app}.delta"
                header = f".method private {method}()V\n"
                upstream = (SOURCES / TBT / path).read_text().split(header)[1].split(".end method")[0]
                delta = (self.out / "files/porter" / path).read_text()
                clear = delta.split(header)[1].split(".end method")[0]
                self.assertEqual(clear.count(send), 1)
                args = clear.split(send)[0].strip().split("\n\n")[-9:]
                self.assertEqual([line.strip().split(" ", 1)[1] for line in args],
                                 [f"v{i}, {value:#x}" for i, value in enumerate(frame, 1)])
                self.assertEqual(clear.count("const/16 v1, 0x8"), 1)
                self.assertEqual(clear.replace("const/16 v1, 0x8", "const/4 v1, 0x0"), upstream)

    def test_android_auto_callbacks_and_roundabouts(self):
        self.build()
        porter = self.out / "files/porter"
        delta = (porter / "delta/HKMC_GPM.delta").read_text()
        self.assertNotIn("/data/nemesis/epp", delta)
        self.assertIn("N Lepp/Nav; epp/Nav.smali", delta)
        self.assertIn("InstrumentClusterType;->ENUM:", delta)
        self.assertIn("Lepp/Gate;->units(I)I", delta)
        with zipfile.ZipFile(porter / "fp/HKMC_GPM.zip") as stock:
            listener = stock.read("com/google/android/projection/service/GalConnectionSession$4.smali").decode()
        self.assertIn("Lepp/ArHud;->update(", delta)
        self.assertIn("->releaseGuidance()V", delta.split("K onStatus(I)V")[-1].split("K stop()V")[0])
        for name, callback, target in (
            ("6637615de193f3a4", "onNextTurn(Ljava/lang/String;II[BII)V", "onNextTurn(Ljava/lang/String;IIII)V"),
            ("3b5a30921de0bcb4", "onNextTurnDistance(IIII)V", "onNextTurnDistance(III)V"),
            ("84401f7cbaa1647c", "onStatus(I)V", "onStatus(I)V"),
        ):
            with self.subTest(callback=callback):
                override = (porter / f"overrides/HKMC_GPM/{name}.smali").read_text()
                stock_method = listener.split(f".method public {callback}\n")[1].split(".end method")[0]
                self.assertIn("GpmNaviTBTManager;->" + target, stock_method)
                self.assertIn("GpmNaviTBTManager;->" + target, override)
                hook = delta.split(f"K {callback}\n", 1)[1].split("\nK ", 1)[0]
                for body in (hook, override):
                    self.assertIn("Lepp/Gate;->tbt()Z", body)
        turn = delta.split("K setRoundAboutDisplayType(III)V")[1].split("\nK ")[0]
        self.assertIn("->isAU()Z\nmove-result v0", turn)
        self.assertIn("{v0, p2, p3, v2}, Lepp/Gate;->cw(ZIII)Z", turn)
        gate = delta.split("N Lepp/Gate; epp/Gate.smali ")[1].split("N Lepp/Nav;")[0]
        count, body = gate.split("\n", 1)
        self.assertEqual(int(count), len(body.splitlines()))
        self.assertIn("units(I)I\n    .registers 1\n    return p0", body)
        self.assertIn(".method public static cw(ZIII)Z\n    .registers 4\n    return p0\n.end method", body)
        self.assertNotIn("Landroid/util/Log;", body)

    def test_receiver_checks_input_and_output(self):
        self.build()
        config = configparser.ConfigParser(interpolation=None)
        config.read(self.out / "NEMESIS.data")
        patch = config["patch.5"]
        livepatch = self.out / "bin/livepatch"
        livepatch.write_text("""#!/bin/sh
echo "$@" >> calls
case "$*" in
    "check in recv") exit "$BEFORE" ;;
    "apply in out recv") exit "$APPLY" ;;
    "check out recv") exit "$AFTER" ;;
    *) exit 99 ;;
esac
""")
        calls = self.out / "calls"
        steps = ["check in recv", "apply in out recv", "check out recv"]
        for before, apply, after, status, count in (
            (0, 0, 10, 0, 3), (10, 0, 10, 10, 1), (2, 0, 10, 1, 1),
            (0, 2, 10, 1, 2), (0, 0, 0, 1, 3),
        ):
            with self.subTest(before=before, apply=apply, after=after):
                calls.write_text("")
                result = subprocess.run(["/bin/sh", patch["tool"], patch["args"], "in", "out"],
                                        cwd=self.out, capture_output=True, text=True,
                                        env={"BEFORE": str(before), "APPLY": str(apply), "AFTER": str(after)})
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertEqual(calls.read_text().splitlines(), steps[:count])

    def test_disconnect_must_be_in_each_stock_callback(self):
        data = (SOURCES / TBT / "delta/HKMC_DiPO.delta").read_bytes()
        donor = (SOURCES / BASE / "delta/HKMC_DiPO.delta").read_bytes()
        call = b"    Lcom/daudio/app/dipo/e/u;->disconnected()V\n"
        with zipfile.ZipFile(SOURCES / TBT / "fp/HKMC_DiPO.zip") as stock:
            for changed in ("a", "m"):
                with self.subTest(changed=changed):
                    fp = BytesIO()
                    with zipfile.ZipFile(fp, "w") as archive:
                        for cls in ("a", "m"):
                            path = f"com/daudio/app/dipo/e/{cls}.smali"
                            smali = stock.read(path)
                            if cls == changed:
                                smali = smali.replace(call, b"") + b".method public other()V\n" + call + b".end method\n"
                            archive.writestr(path, smali)
                    with self.assertRaisesRegex(ValueError, f"/e/{changed};"):
                        wired.session(data, donor, fp.getvalue())

    def test_guidance_fingerprints(self):
        self.build()
        porter = self.out / "files/porter"
        for app, cls, signature, feature in (
            ("Iap2ServerApp", "com/tcc/iap2server/Iap2InitInformationMsg",
             "checkSupportsFeatures()V", "->iAP2UsedRouteGuidance:I"),
            ("HKMC_Navi_ExSL", "com/mnsoft/navi/b/i", "cV()Z",
             "Lcom/hkmc/gpm/GpmManager;->isGpmNaviGuidance()Z"),
            ("HKMC_Navi_ExSL", "com/mnsoft/navi/b/i", "cT()Z",
             "Landroid/dipo/DiPOManager;->isDiPOTurnByTurnMode()Z"),
        ):
            with self.subTest(app=app), zipfile.ZipFile(porter / f"fp/{app}.zip") as stock:
                delta = (porter / f"delta/{app}.delta").read_text().splitlines()
                self.assertIn(f"K {signature}" if app == "Iap2ServerApp" else f"R L{cls}; {signature}", delta)
                smali = stock.read(f"{cls}.smali").decode()
                method = smali.split(f" {signature}\n")[1].split(".end method")[0]
                self.assertIn(feature, method)

    def test_navi_overrides(self):
        self.build()
        porter = self.out / "files/porter"
        signature = "postMessage(IIILjava/lang/String;)V"
        self.assertIn(f"K {signature}", (porter / "delta/HKMC_Navi_ExSL.delta").read_text().splitlines())
        for name in NAVI_OVERRIDES:
            with self.subTest(name=name):
                override = (porter / f"overrides/HKMC_Navi_ExSL/{name}.smali").read_text()
                method = override.split(f".method public static {signature}\n")[1].split(".end method")[0]
                self.assertNotIn("->cV()Z", method)
                self.assertEqual(method.count("->sOwnRoute:Z"), 2)
                for flag in (0, 1):
                    self.assertIn(f"const/4 v2, 0x{flag}\nsput-boolean v2, Lcom/mnsoft/navi/b/i;->sOwnRoute:Z", method)

    def clone_project(self):
        git(self.tmp, "clone", "--local", "--no-checkout", ROOT, ".")
        for name in ("build.py", "build.sh", "wired.py", "NEMESIS.data.in"):
            shutil.copy(ROOT / name, self.tmp)
        shutil.copytree(ROOT / "scripts", self.tmp / "scripts")
        tools = self.tmp / "3rdparty"
        for name in ("projection-tools", "hmg_nemesis"):
            git(self.tmp, "clone", "--local", ROOT / "3rdparty" / name, tools / name)

    def release(self):
        return subprocess.run([self.tmp / "build.sh"], capture_output=True, text=True,
                              env=dict(os.environ, GITHUB_OUTPUT="", NEMESIS_SOURCES=str(SOURCES)))

    def test_usb_release_ignores_edited_stage(self):
        self.clone_project()
        self.build()
        note = self.tmp / "build/package/notes.txt"
        note.parent.mkdir(parents=True)
        note.write_text("private")
        release = self.tmp / "build/release"
        for _ in range(2):
            result = self.release()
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
            for name in ("bin/livepatch", "bin/lp-lib", "scripts/pre.sh"):
                self.assertTrue((package.getinfo(name).external_attr >> 16) & 0o111)

    def test_dirty_tools_never_run(self):
        self.clone_project()
        tools = self.tmp / "3rdparty"
        projection = tools / "projection-tools"
        builder = projection / "ci/build.sh"
        builder.write_text("touch ran-builder\n")
        result = self.release()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("projection-tools", result.stderr)
        self.assertFalse((self.tmp / "ran-builder").exists())
        git(projection, "restore", "ci/build.sh")
        helper = tools / "hmg_nemesis/NEMESIS Source/tools/helper.py"
        helper.touch()
        result = self.release()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("hmg_nemesis", result.stderr)
        self.assertFalse((self.tmp / "build/release").exists())

    def test_missing_submodules(self):
        (self.tmp / TBT).mkdir(parents=True)
        result = self.build(self.tmp, success=False)
        self.assertIn(str(self.tmp.resolve() / TBT.parts[0]), result.stderr)
        self.assertIn("git submodule update --init --recursive", result.stderr)
        self.assertFalse(self.out.exists())

    def clone_donors(self):
        for name in (TBT.parts[0], BASE.parts[0]):
            git(self.tmp, "clone", "--local", SOURCES / name, name)

    def test_modified_inputs_never_publish(self):
        self.clone_donors()
        for key in (TBT / "fp/Iap2ServerApp.zip", BASE / "delta/HKMC_DiPO.delta", LIVEPATCH,
                    TBT / f"overrides/HKMC_GPM/{GPM_OVERRIDES[0]}.smali",
                    TBT / f"overrides/HKMC_Navi_ExSL/{NAVI_OVERRIDES[0]}.smali"):
            with self.subTest(key=key):
                path = self.tmp / key
                path.write_bytes(path.read_bytes() + b"!")
                repo = self.tmp / key.parts[0]
                if key == LIVEPATCH:
                    git(repo, "add", "bin/livepatch")
                self.assertIn(repo.name, self.build(self.tmp, success=False).stderr)
                self.assertFalse(self.out.exists())
                git(repo, "restore", "--staged", "--worktree", key.relative_to(repo.name))
        self.build(self.tmp)

    def test_input_hash_checked_even_when_git_status_is_clean(self):
        self.clone_donors()
        repo = self.tmp / LIVEPATCH.parts[0]
        for path in (LIVEPATCH, RECEIVER, TBT / "delta/HKMC_GPM.delta"):
            with self.subTest(path=path):
                git(repo, "update-index", "--assume-unchanged", path.relative_to(repo.name))
                (self.tmp / path).write_bytes(b"edited")
                self.assertIn("SHA-256 mismatch", self.build(self.tmp, success=False).stderr)
                self.assertFalse(self.out.exists())
                shutil.copy(SOURCES / path, self.tmp / path)

    def test_clean_checkout_at_wrong_commit(self):
        self.clone_donors()
        repo = self.tmp / TBT.parts[0]
        git(repo, "commit", "--no-gpg-sign", "--allow-empty", "-m", "Different commit, same inputs")
        self.assertIn(repo.name, self.build(self.tmp, success=False).stderr)
        self.assertFalse(self.out.exists())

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
