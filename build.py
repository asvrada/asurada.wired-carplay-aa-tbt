"""Stage the wired CarPlay LivePatch package for NEMESIS.

Verify the upstream files in 3rdparty/ against their pinned hashes and
adapt the DiPO and navigation patches for USB CarPlay. Run ./build.sh
to build a USB release in build/release/.
"""

import argparse
import hashlib
import os
import wired
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
TBT = Path("projection.turn-by-turn")
PORTER = TBT / "files/porter"
BASE = Path("projection.carplay-aa/files/porter")
DIPO = "delta/HKMC_DiPO.delta"
NAVI = "delta/HKMC_Navi_ExSL.delta"
BASE_SHA256 = "3d0582370fc2b384fc4e55d2213b1e930f373b53e180f1cfc1059689231e30d1"
LIVEPATCH_SHA256 = "0ecbd61788b503e1c3b43286bd853cc53847ebfc50f0ad6be3163709e97bbce3"
EXECUTABLES = ("scripts/pre.sh", "bin/livepatch")
SHA256 = {
    "delta/HKMC_DiPO.delta": "7944a826b4b91d651dfa1e7ef130151f353349cc32dff257efdc9f6198d5dbcd",
    "fp/HKMC_DiPO.ids": "1e779f815922854aaf70ab03fe9bb6d3fd70971ae19b20265478a6656ff96448",
    "fp/HKMC_DiPO.zip": "cad720fc207845bdbe21e4a202db49e31fee610a78275ec66d7c7759dd3683c3",
    "ref/HKMC_DiPO.res": "129cdda4f94868a1e56273daf419c2a039abf28a2fdbe672cdb4fcb664e823af",
    "delta/HKMC_Navi_ExSL.delta": "bd2d7a002d96b7dc84f1faa2fc29ec1008c5f26597a0c6befed8216d20e4bfda",
    "fp/HKMC_Navi_ExSL.ids": "84722d17e872aee587f9373f5b4cbd2198fdf86ceddb765561cceb7ea8c2e122",
    "fp/HKMC_Navi_ExSL.zip": "fd0d277b3063d98cce4a41be5c371a79312b79c6cd9ae8b82a9993941c34e02b",
    "ref/HKMC_Navi_ExSL.res": "35c16c0156d2a3cbf7f014d628a53e699dfb8652856f9430b16d13761c3eb280",
    "overrides/HKMC_Navi_ExSL/6c8553cdf51d0424.smali": "7f91b6becc99774cd93320362391926dacf23e2035ac8ecfe1fabcdc91d3361a",
    "overrides/HKMC_Navi_ExSL/7c5f6998c147cd66.smali": "5bd612623cf0aa94c5da29227428244eef7a8a59a5f9e086dbf71bd61cb5d60c",
    "overrides/HKMC_Navi_ExSL/e7cd7fc28c86d8db.smali": "6be764a762a21db2a65ec012f7475f9e5f8bdfe6c19981f57c15319109d3a270",
    "delta/Iap2ServerApp.delta": "740768a10bf0ad5bc449374b098eea95fc72d512f25b496a00352758a35d6a54",
    "fp/Iap2ServerApp.ids": "1fdf7fc6267d4e2829a2e6fae0a8339677a8eb8760c6b4a8464bd322cabe2ca0",
    "fp/Iap2ServerApp.zip": "a679299420087273089273cf1ca502beea558d2fa3864d1f6800b50e2e293c8c",
    "ref/Iap2ServerApp.res": "02fb8907272b80a5a360484ddefec5f2b8f8407b92502f9d35eb4775d172fb3d",
}


def checked(path, digest):
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected a regular source file without symlinks at {path}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {path}")
    return data


def replace_once(data, old, new):
    if data.count(old) != 1:
        raise ValueError(f"Expected one porter record matching {old!r}")
    return data.replace(old, new)


def prepare(sources):
    files = {key: checked(sources / PORTER / key, pin) for key, pin in SHA256.items()}
    donor = checked(sources / BASE / DIPO, BASE_SHA256)
    owner = donor.split(b"C Lcom/daudio/app/dipo/e/u;\n", 1)[1].split(b"\nE\n", 1)[0]
    field = owner.rsplit(b".end method\n", 1)[-1]
    if field != b"F mSess:Z 1\n.field private mSess:Z":
        raise ValueError("Unexpected DiPO session field")
    end = b".field private mNavOn:Z\n"
    files[DIPO] = replace_once(files[DIPO], end + b"E\n", end + field + b"\nE\n")

    gpm = (b"    invoke-static {}, Lcom/mnsoft/navi/b/i;->cV()Z\n\n"
           b"    move-result v0\n\n    if-nez v0, :owns\n\n")
    navi = replace_once(files[NAVI], gpm, b"")
    navi = replace_once(navi, b"R Lcom/mnsoft/navi/b/i; cV()Z\n", b"")
    header = b"A projectionRoute()Z 57\n"
    body = navi.split(header, 1)[1].split(b".end method\n", 1)[0]
    length = body.count(b"\n") + 1
    if length != 51 or b"cV()Z" in navi or body.count(b"->cT()Z") != 1:
        raise ValueError("Unexpected Navi projectionRoute method")
    files[NAVI] = replace_once(navi, header, f"A projectionRoute()Z {length}\n".encode())
    files[DIPO] = wired.standalone(wired.session(files[DIPO], donor))
    files[NAVI] = wired.standalone(files[NAVI])
    result = {Path("files/porter") / key: value for key, value in files.items()}
    result[Path("bin/livepatch")] = checked(sources / TBT / "bin/livepatch", LIVEPATCH_SHA256)
    result[Path("NEMESIS.data")] = (ROOT / "NEMESIS.data.in").read_bytes()
    result[Path("scripts/pre.sh")] = (ROOT / "scripts/pre.sh").read_bytes()
    return result


def stage(sources, out):
    sources = sources.resolve()
    target = out.resolve()
    repos = {sources / p.parts[0] for p in (BASE, TBT)}
    if out.is_symlink() or repos.intersection((target, *target.parents)):
        raise ValueError(f"Unsafe output path {out}")
    if sources == ROOT / "3rdparty":
        for path in (PORTER, BASE):
            if not (sources / path).is_dir():
                raise ValueError(f"Missing {sources / path}. Run git submodule update --init --recursive")
    files = prepare(sources)
    if out.exists() and any(out.iterdir()):
        paths = {p.relative_to(out) for p in out.rglob("*")}
        expected = set(files).union(*(key.parents for key in files)) - {Path(".")}
        if (paths == expected and not any((out / p).is_symlink() for p in paths)
                and all((out / p).stat().st_mode & 0o111 == 0o111 for p in EXECUTABLES)
                and all((out / p).is_file() and (out / p).read_bytes() == data
                        for p, data in files.items())):
            return
        raise ValueError(f"Refusing to overwrite {out}. Choose an empty --out directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        tree = Path(tmp) / "draft"
        for key, data in files.items():
            dest = tree / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        for path in EXECUTABLES:
            (tree / path).chmod(0o755)
        tree.rename(out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=os.environ.get("NEMESIS_SOURCES", ROOT / "3rdparty"))
    parser.add_argument("--out", type=Path, default=ROOT / "build/package")
    args = parser.parse_args()
    try:
        stage(args.sources, args.out)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Staged wired CarPlay package at {args.out}")
