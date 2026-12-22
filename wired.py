"""Adapt upstream patch data for wired CarPlay and Android Auto.

The build calls standalone() to enable guidance with the car's distance
units. It calls session() to track wired starts and clear session state
on failure or disconnect. Both functions return modified patch bytes.
"""

from io import BytesIO
from zipfile import BadZipFile, ZipFile

GATE = b""".class public final Lepp/Gate;
.super Ljava/lang/Object;

.method public static tbt()Z
    .registers 1
    const/4 v0, 0x1
    return v0
.end method

.method public static units(I)I
    .registers 1
    return p0
.end method
"""

ROUNDABOUT = b"""
.method public static cw(ZIII)Z
    .registers 4
    return p0
.end method
"""


def standalone(data, *, gpm=False):
    gate = GATE + ROUNDABOUT if gpm else GATE
    header = b"N Lepp/Gate; epp/Gate.smali "
    before, block = data.split(header)
    count, rest = block.split(b"\n", 1)
    after = rest.split(b"\n", int(count))[-1]
    result = before + header + str(gate.count(b"\n")).encode() + b"\n" + gate + after
    if gpm and result.count(b"Lepp/Gate;->cw(ZIII)Z") != 1:
        raise ValueError("Expected a GPM roundabout direction check")
    if b"/data/nemesis/epp" in result or (not gpm and b"->cw(" in result):
        raise ValueError("unresolved shared projection settings")
    return result


def disconnect_refs(fingerprints, transport):
    callbacks = ((b"Lcom/daudio/app/dipo/e/m;", b"onSessionFinalized(" + transport + b")V"),
                 (b"Lcom/daudio/app/dipo/e/a;", b"disconnected(I)V"))
    try:
        with ZipFile(BytesIO(fingerprints)) as archive:
            for cls, method in callbacks:
                stock = archive.read(cls[1:-1].decode() + ".smali")
                header = b"\n.method public final " + method + b"\n"
                body, end, _ = stock.partition(header)[2].partition(b"\n.end method")
                if not end or b"    Lcom/daudio/app/dipo/e/u;->disconnected()V" not in body.splitlines():
                    raise ValueError(f"Expected DiPO disconnect in {cls.decode()}->{method.decode()}")
                yield b"D " + cls
                yield b"R " + cls + b" " + method
    except (BadZipFile, KeyError) as error:
        raise ValueError(f"Invalid DiPO fingerprint archive: {error}") from error


def session(data, donor, fingerprints):
    callback = b"C Lcom/daudio/app/dipo/e/m;\n"
    source = donor.split(callback)[1].split(b"\nE\n")[0]
    transport = b"Lcom/daudio/app/dipo/telechips/CarPlayTransportType;"
    owner = b"Lcom/daudio/app/dipo/e/u;"
    read = (b"iget-object v0, p0, Lcom/daudio/app/dipo/e/m;->Q:Lcom/daudio/app/dipo/e/b;\n"
            b"invoke-static {v0}, Lcom/daudio/app/dipo/e/b;->m(Lcom/daudio/app/dipo/e/b;)Lcom/daudio/app/dipo/e/u;\n"
            b"move-result-object v0\nif-eqz v0, :wired_done\n")

    def hook(name, code):
        signature, method, hunk, _ = source.split(b"K " + name, 1)[1].split(b"\n", 3)
        anchor = hunk.rsplit(b" ", 1)[0]
        lines = code + b":wired_done\n"
        return (b"K " + name + signature + b"\n" + method + b"\n" + anchor + b" "
                + str(lines.count(b"\n")).encode() + b"\n" + lines)

    failed = hook(b"onSessionFailed(", read + b"invoke-virtual {v0}, " + owner + b"->disconnected()V\n")
    started = hook(b"onSessionStarted(",
                   b"sget-object v1, " + transport + b"->Wired:" + transport + b"\n"
                   b"if-ne p1, v1, :wired_done\n" + read +
                   b"invoke-virtual {v0}, " + owner + b"->sessOn()V\n")
    sess_on = donor.split(b"A sessOn()V ", 1)[1].split(b"A sessEnd()V ", 1)[0]
    marker = b"C " + owner + b"\n"
    left, right = data.split(marker)
    data = left + callback + failed + started + b"E\n" + marker + b"A sessOn()V " + sess_on + right
    data = data.replace(b".field private mSess:Z", b".field private volatile mSess:Z")
    old = b"H 2 2 0 4 fbe8545b32dcf240 4\n"
    if data.count(old) != 1:
        raise ValueError("missing DiPO disconnect cleanup")
    data = data.replace(old, b"H 2 2 0 4 fbe8545b32dcf240 8\nmonitor-enter p0\nconst/4 v0, 0x0\n"
                        b"iput-boolean v0, p0, Lcom/daudio/app/dipo/e/u;->mSess:Z\nmonitor-exit p0\n")
    before, refs = data.split(b"\nD ", 1)
    refs = set((b"D " + refs).strip().split(b"\n"))
    refs.update(disconnect_refs(fingerprints, transport))
    refs.update([b"D Lcom/daudio/app/dipo/e/b;",
                 b"D " + transport, b"R " + transport + b" Wired:" + transport,
                 b"R Lcom/daudio/app/dipo/e/m; Q:Lcom/daudio/app/dipo/e/b;",
                 b"R Lcom/daudio/app/dipo/e/b; m(Lcom/daudio/app/dipo/e/b;)" + owner,
                 b"R " + owner + b" disconnected()V", b"R " + owner + b" sessOn()V"])
    return before + b"\n" + b"\n".join(sorted(refs)) + b"\n"
