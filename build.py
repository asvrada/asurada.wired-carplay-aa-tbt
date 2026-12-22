"""Stage the wired CarPlay and Android Auto LivePatch package for NEMESIS.

Verify clean checkouts at the commits pinned by this repository and
adapt the navigation patches for USB projection. Run ./build.sh
to build a USB release in build/release/.
"""

import argparse
import hashlib
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import wired

ROOT = Path(__file__).resolve().parent
TBT = Path("projection.turn-by-turn")
BASE = Path("projection.carplay-aa")
PORTER = Path("files/porter")
DIPO = "delta/HKMC_DiPO.delta"
NAVI = "delta/HKMC_Navi_ExSL.delta"
GPM = "delta/HKMC_GPM.delta"
TOOLS = ("bin/livepatch", "bin/lp-lib")
EXECUTABLES = ("scripts/pre.sh", *TOOLS)
OVERRIDES = {
    "HKMC_DiPO": (),
    "Iap2ServerApp": (),
    "HKMC_GPM": ("3b5a30921de0bcb4", "40c2dc4dbca30271", "6637615de193f3a4", "84401f7cbaa1647c"),
    "HKMC_Navi_ExSL": ("6c8553cdf51d0424", "7c5f6998c147cd66", "e7cd7fc28c86d8db"),
}


def git(repo, *args):
    result = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(f"Git check failed for {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def check_checkout(repo):
    if repo.is_symlink() or not (repo / ".git").exists():
        raise ValueError(f"Missing checkout at {repo}. Run git submodule update --init --recursive")
    entry = git(ROOT, "ls-tree", "HEAD:3rdparty", repo.name).split()
    if entry[:2] != ["160000", "commit"]:
        raise ValueError(f"No submodule pin for {repo.name} in HEAD")
    if git(repo, "rev-parse", "HEAD") != entry[2]:
        raise ValueError(f"Expected {repo} at {entry[2]}. Run git submodule update --init --recursive")
    changes = git(repo, "status", "--porcelain", "--untracked-files=all")
    if changes:
        raise ValueError(f"Uncommitted changes in {repo}\n{changes}")


def read_source(repo, relative):
    path = repo / relative
    if path.resolve() != path or not path.is_file():
        raise ValueError(f"Expected a regular source file without symlinks at {path}")
    data = path.read_bytes()
    pinned = subprocess.run(["git", "-C", repo, "cat-file", "blob", f"HEAD:{relative}"],
                            capture_output=True)
    if pinned.returncode or hashlib.sha256(data).digest() != hashlib.sha256(pinned.stdout).digest():
        raise ValueError(f"SHA-256 mismatch or missing pinned source for {path}")
    return data


def replace_once(data, old, new):
    if data.count(old) != 1:
        raise ValueError(f"Expected one porter record matching {old!r}")
    return data.replace(old, new)


def end_guidance(data, method):
    # The LX2 PE cluster uses TBT type 8 to end guidance.
    header = b".method private " + method + b"()V\n"
    _, rest = data.split(header)
    body, _ = rest.split(b".end method", 1)
    call = (b"    invoke-virtual/range {v0 .. v9}, "
            b"Lcom/hkmc/cluster/NavigationCluster;->updateTBTInfo(IIFFIIIII)V")
    frame = b"".join(f"    const/4 v{i}, {value:#x}\n\n".encode()
                     for i, value in enumerate((0, 0, 0, 0, -1, 0, 0, 0, -1), 1))
    if method == b"releaseGuidance":
        frame = b"->mDestName:Ljava/lang/String;\n\n" + frame
    if body.count(call) != 1 or frame + call not in body:
        raise ValueError(f"Unexpected updateTBTInfo frame in {method.decode()}")
    changed = frame.replace(b"const/4 v1, 0x0", b"const/16 v1, 0x8")
    return replace_once(data, body, body.replace(frame + call, changed + call))


def prepare(sources):
    keys = [f"{folder}/{app}.{ext}" for app in OVERRIDES
            for folder, ext in (("delta", "delta"), ("fp", "ids"), ("fp", "zip"), ("ref", "res"))]
    keys.extend(f"overrides/{app}/{name}.smali" for app, names in OVERRIDES.items() for name in names)
    files = {key: read_source(sources / TBT, PORTER / key) for key in keys}
    donor = read_source(sources / BASE, PORTER / DIPO)
    owner = donor.split(b"C Lcom/daudio/app/dipo/e/u;\n", 1)[1].split(b"\nE\n", 1)[0]
    field = owner.rsplit(b".end method\n", 1)[-1]
    if field != b"F mSess:Z 1\n.field private mSess:Z":
        raise ValueError("Unexpected DiPO session field")
    end = b".field private mNavOn:Z\n"
    files[DIPO] = replace_once(files[DIPO], end + b"E\n", end + field + b"\nE\n")

    files[DIPO] = end_guidance(files[DIPO], b"clearRoute")
    files[DIPO] = wired.standalone(wired.session(files[DIPO], donor, files["fp/HKMC_DiPO.zip"]))
    files[GPM] = wired.standalone(end_guidance(files[GPM], b"releaseGuidance"), gpm=True)
    files[NAVI] = wired.standalone(files[NAVI])
    result = {PORTER / key: value for key, value in files.items()}
    result.update({Path(path): read_source(sources / TBT, path) for path in TOOLS})
    result[Path("NEMESIS.data")] = (ROOT / "NEMESIS.data.in").read_bytes()
    result[Path("scripts/pre.sh")] = (ROOT / "scripts/pre.sh").read_bytes()
    return result


def stage(sources, out):
    sources = sources.resolve()
    target = out.resolve()
    tools = (ROOT / "3rdparty").resolve()
    repos = (sources / TBT, sources / BASE, tools / "projection-tools", tools / "hmg_nemesis")
    if out.is_symlink() or any(repo == target or repo in target.parents for repo in repos):
        raise ValueError(f"Unsafe output path {out}")
    for repo in repos:
        check_checkout(repo)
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
    print(f"Staged wired CarPlay and Android Auto package at {args.out}")
