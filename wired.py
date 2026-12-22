"""Adapt upstream patch data to the CN7N23 wired CarPlay service.

The build calls standalone() to enable guidance with the car's distance
units. It calls session() to track wired starts and clear session state
on failure or disconnect. Both functions return modified patch bytes.
"""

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


def standalone(data):
    header = b"N Lepp/Gate; epp/Gate.smali "
    before, block = data.split(header)
    count, rest = block.split(b"\n", 1)
    after = rest.split(b"\n", int(count))[-1]
    result = before + header + str(GATE.count(b"\n")).encode() + b"\n" + GATE + after
    if b"/data/nemesis/epp" in result or b"->cw(" in result:
        raise ValueError("unresolved shared projection settings")
    return result


def session(data, donor):
    # Keep only stock method anchors from the base pack. Finalization and iAP2
    # disconnect already call e/u.disconnected() on this specific firmware.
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
    refs.update([b"D Lcom/daudio/app/dipo/e/m;", b"D Lcom/daudio/app/dipo/e/b;",
                 b"D " + transport, b"R " + transport + b" Wired:" + transport,
                 b"R Lcom/daudio/app/dipo/e/m; Q:Lcom/daudio/app/dipo/e/b;",
                 b"R Lcom/daudio/app/dipo/e/b; m(Lcom/daudio/app/dipo/e/b;)" + owner,
                 b"R " + owner + b" disconnected()V", b"R " + owner + b" sessOn()V"])
    return before + b"\n" + b"\n".join(sorted(refs)) + b"\n"
