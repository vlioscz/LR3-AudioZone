#!/usr/bin/env python3
"""Offline checks for srcport.py — telling a radio that rebooted from one that reconnected.

    python tools/tests/test_srcport.py

A LARA's source ports come from one counter that starts at 49153 at boot and only goes up,
so a port no higher than the last one seen means it rebooted. These cases are the ones the
field has (a unit back on 49153 after 29 min; the same port twice after two quick reboots;
a power cut that rebooted all three while the add-on kept running), the traps found in the
0.5.14 review (the two connections of one reconnect accepted out of order; a session drop
pinned on a CLI reconnect days later), the counter wrapping, a non-LARA client on the CLI
port, and the highest port surviving an add-on restart.
"""
import asyncio
import json
import logging
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "lr3_audiozone", "lr3ctl"))
import slimproto as sp  # noqa: E402
import srcport  # noqa: E402
from srcport import SourcePorts, _span  # noqa: E402

R = "10.9.9.4"     # a made-up LAN address


class Clock:
    def __init__(self): self.t = 1_800_000_000.0
    def __call__(self): return self.t


def new(path=None, t=None):
    c = Clock()
    if t is not None:
        c.t = t
    return SourcePorts(clock=c, path=path, mono=c), c


def slim(p, ip, port):
    """What slimproto.py does: judge at accept, and at the HELO a radio seen for the first
    time is confirmed (a known one already got its verdict at accept)."""
    return p.connected(ip, port, "SlimProto") or p.confirm(ip, port)


# 1) the field case: running radio, its session drops, it comes back 29 min later from 49153
p, c = new()
m = slim(p, R, 51290)
assert m == " — first connection from it seen so far; it has made at least 2138 connections " \
           "since it last booted", m
c.t += 3
m = p.connected(R, 51291, "CLI")
assert m == " — no reboot, 1 source port used since its SlimProto connection 3 s ago", m
c.t += 3600
p.dropped(R)
c.t += 1734
m = p.connected(R, 49153, "CLI")
assert "went back from 51291 to 49153: the radio REBOOTED" in m, m
assert "29 min after its audio-zone session dropped" in m, m
c.t += 3
m = slim(p, R, 49154)
assert "the same boot as the CLI connection from port 49153 3 s ago" in m, m
assert "after its audio-zone session dropped" in m and "REBOOTED" not in m and "no reboot" not in m, m
c.t += 600
p.dropped(R)
c.t += 20
m = slim(p, R, 49165)
assert m == (" — no reboot, only a new connection, 11 source ports used since its SlimProto "
             "connection 10 min ago, 20 s after its audio-zone session dropped"), m
p2, c2 = new()
slim(p2, R, 49153)
c2.t += 600
m = p2.connected(R, 49156, "CLI")         # 4 connections from a fresh boot: cannot tell
assert m == (" — no reboot seen, 3 source ports used since its SlimProto connection 10 min "
             "ago (it is so close to a fresh boot that one cannot be ruled out)"), m
print("1) reboot on 49153 after 29 min, the same boot on the other port, then a plain reconnect")

# 2) only the socket was reopened: the port carries on upwards
p, c = new()
slim(p, R, 51290)
c.t += 100
p.dropped(R)
c.t += 1736
m = slim(p, R, 51299)
assert m.startswith(" — no reboot, only a new connection, 9 source ports used since its "
                    "SlimProto connection 31 min ago"), m
assert "29 min after its audio-zone session dropped" in m, m
print("2) a reopened socket is 'no reboot', with the ports it used in between")

# 3) the same port twice is a reboot too (field, 10-24: 49153 at 15:37 and again at 15:39;
#    10-26: a power cut, two radios back on the 49153 they had had since their last boot)
p, c = new()
p.connected(R, 49153, "CLI")              # not known as a radio yet: baseline only
slim(p, R, 49154)
c.t += 144
p.dropped(R)
c.t += 3
m = p.connected(R, 49153, "CLI")
assert "went back from 49154 to 49153: the radio REBOOTED" in m, m
c.t += 2 * 86400
p.dropped(R)
c.t += 3
m = p.connected(R, 49153, "CLI")
assert "source port 49153 again, as on its CLI connection 2.0 days ago: the radio REBOOTED" in m, m
print("3) the same port again is a reboot, not '0 source ports used'")

# 4) the two connections of one reconnect accepted out of order: no false reboot ...
p, c = new()
slim(p, R, 51290)
c.t += 3600
m = p.connected(R, 51301, "CLI")
c.t += 0.2
m = slim(p, R, 51300)
assert m.startswith(" — no reboot: opened just before the CLI connection from port 51301"), m
assert "REBOOTED" not in m, m
c.t += 1
m = p.connected(R, 51302, "CLI")
assert m.startswith(" — no reboot, 1 source port used"), m
# ... and no second REBOOTED for one boot when the lower port is accepted second
p, c = new()
slim(p, R, 51290)
c.t += 3600
m = p.connected(R, 49154, "CLI")
assert "REBOOTED" in m, m
c.t += 0.3
m = slim(p, R, 49153)
assert m.startswith(" — the same boot as the CLI connection from port 49154"), m
# ... while a lower port long after (or far below) is still a reboot
c.t += 3600
m = slim(p, R, 49153)
assert "REBOOTED" in m, m
print("4) out-of-order accepts: no false reboot, no second reboot for one boot")

# 5) a SlimProto drop is not pinned on a CLI reconnect days after the zone came back
p, c = new()
slim(p, R, 51290)
p.connected(R, 51291, "CLI")
c.t += 600
p.dropped(R)
c.t += 30
m = slim(p, R, 51292)
assert "30 s after its audio-zone session dropped" in m, m
c.t += 2 * 86400
m = p.connected(R, 51300, "CLI")
assert "dropped" not in m and m.startswith(" — no reboot, 8 source ports used"), m
# ...but it is, when the CLI comes back with the zone (the same outage)
c.t += 100
p.dropped(R)
c.t += 1
slim(p, R, 51301)
c.t += 3
m = p.connected(R, 51302, "CLI")
assert "4 s after its audio-zone session dropped" in m, m
print("5) the 'after its session dropped' figure stays with that outage")

# 6) the counter wrapping at 65535 is not a proof of a reboot
p, c = new()
slim(p, R, 65400)
c.t += 3600
m = p.connected(R, 49200, "CLI")
assert "may just have wrapped at 65535" in m and "REBOOTED" not in m, m
p, c = new()
slim(p, R, 60000)
c.t += 3600
m = slim(p, R, 50000)
assert "went back from 60000 to 50000: the radio REBOOTED" in m, m
print("6) a wrap near 65535 is flagged as ambiguous; a drop from mid-range is a reboot")

# 7) a client that is not a LARA (random OS ports) is never judged
p, c = new()
for port in (55000, 41000, 60000, 33000):
    c.t += 60
    assert p.connected("10.9.9.5", port, "CLI") == ""
print("7) a non-LARA CLI client gets no verdict")

# 8) the highest port survives an add-on restart; a reboot while the add-on was down shows
d = tempfile.mkdtemp()
path = os.path.join(d, "source_ports.json")
p, c = new(path)
slim(p, R, 51290)
p.connected("10.9.9.5", 40000, "CLI")     # not a radio: not kept
saved = json.load(open(path))
assert saved == {"v": 1, "alive": c.t, "radios": {R: [51290, c.t, "SlimProto"]}}, saved
p2, c2 = new(path, c.t + 3 * 3600)
m = p2.connected(R, 51310, "CLI")         # the CLI is judged at once: the file says it is a radio
assert m == (" — no reboot, 20 source ports used since its SlimProto connection 3.0 h ago"), m
p2.close()                                # a clean stop is noted...
assert json.load(open(path))["alive"] == c2.t
p4, c4 = new(path, c2.t + 120)            # ...so a 2-minute restart is not "days unwatched"
m = slim(p4, R, 51312)
assert m == (" — no reboot, 2 source ports used since its CLI connection 2 min ago"), m
p5, c5 = new(path, c4.t + 30 * 86400)      # no sign of life for a month: a reboot could hide
m = slim(p5, R, 52000)
assert m.startswith(" — no reboot seen, 688 source ports used") and \
    "the add-on was not running for 30.0 days of that, enough for a reboot then to hide" in m, m
p3, c3 = new(path, c.t + 5 * 3600)
m = slim(p3, R, 49153)
assert "went back from 52000 to 49153: the radio REBOOTED" in m, m
assert json.load(open(path))["radios"][R][0] == 49153
print("8) the highest port is kept in /data across restarts; non-radios are not kept;")
print("   a clean stop is noted, so a short restart is not mistaken for a long blind spot")

# 9) a broken state file costs the comparison, never the add-on; nonsense in, nothing out
said = []


class Grab(logging.Handler):
    def emit(self, r): said.append(r.getMessage())


srcport.log.addHandler(Grab())
srcport.log.setLevel(logging.INFO)
for junk in ("{not json", '{"v": 1, "radios": {"10.9.9.4": "x"}}', '[1, 2]'):
    open(path, "w").write(junk)
    p, c = new(path)
    assert slim(p, R, 50000).startswith(" — first connection"), junk
assert sum("could not be read" in s for s in said) == 3, said
p, c = new(os.path.join(d, "no-such-dir", "x.json"))
slim(p, R, 50000)
p.connected(R, 50001, "CLI")
assert sum("could not keep" in s for s in said) == 1, said    # said once, not per connection
p, c = new()
assert p.connected("", 50000, "CLI") == "" and p.connected(R, 0, "CLI") == ""
assert p.connected(R, None, "CLI") == "" and p.connected(R, 70000, "CLI") == ""
p.dropped("")
p._max = None                                               # an internal error is swallowed
assert p.connected(R, 50000, "SlimProto") == ""
assert any("bookkeeping failed" in s for s in said)
print("9) a broken or unwritable state file is reported once; bad input is ignored")

# 10) durations read sensibly at every scale
assert (_span(5), _span(1734), _span(3 * 3600), _span(5 * 86400), _span(-3)) == \
    ("5 s", "29 min", "3.0 h", "5.0 days", "0 s")
print("10) spans: s / min / h / days, never negative")

# 12) review round 2: a clock that is behind after a power cut (HA Green has no RTC) must not
#     turn a reboot into "opened just before" — the reorder window is for ports seen by this
#     process only, and never into the past
path = os.path.join(d, "behind.json")
p, c = new(path)
slim(p, R, 51290)
c.t += 60
p.connected(R, 49154, "CLI")              # a reboot (top was 51290)
p2, c2 = new(path, c.t - 3600)            # restarted with the clock an hour behind
m = slim(p2, R, 49153)
assert "REBOOTED" in m and "opened just before" not in m, m
wall, mono = Clock(), Clock()             # a clock stepped within one run: monotonic is not
p = SourcePorts(clock=wall, mono=mono)
slim(p, R, 51290)
wall.t += 3600; mono.t += 3600
p.connected(R, 51300, "CLI")
wall.t -= 7200; mono.t += 0.5              # NTP steps the wall clock two hours back
m = slim(p, R, 51296)                      # ...and this is still the same reconnect
assert m.startswith(" — no reboot: opened just before the CLI connection from port 51300"), m
wall.t += 9 * 3600; mono.t += 0.5          # ...or forward
m = slim(p, R, 51297)
assert m.startswith(" — no reboot: opened just before"), m
print("12) a clock behind after a restart, or stepped during a run, changes no verdict")

# 13) the wrap is judged against how long the add-on was not watching
path = os.path.join(d, "wrap.json")
p, c = new(path)
slim(p, R, 63501)
p2, c2 = new(path, c.t + 3 * 86400)       # three days without the add-on: ~2 900 ports burnt
m = slim(p2, R, 49998)
assert "may just have wrapped at 65535 while the add-on was not running" in m, m
p3, c3 = new(path, c.t + 3 * 86400 + 60)
m = slim(p3, R, 49997)                    # 49998 is the top now, seen by the last run
assert "REBOOTED" in m, m
print("13) a long unwatched gap makes a lower port 'may have wrapped', not 'REBOOTED'")

# 15) review round 3: "unwatched" ends when this process starts, not now — a radio silent
#     for a day while the add-on runs, then power-cycled, is a reboot, not "may have wrapped"
path = os.path.join(d, "since-start.json")
p, c = new(path)
slim(p, R, 63000)
p.close()                                  # clean stop...
p2, c2 = new(path, c.t + 30)               # ...restart 30 s later
c2.t += 26 * 3600                          # the radio says nothing for 26 h, then reboots
m = slim(p2, R, 49153)
assert "went back from 63000 to 49153: the radio REBOOTED" in m, m
p, c = new(path)                           # ...and a crash an hour after the last touch()
slim(p, R, 58000)
for _ in range(96):                        # four days of running, touched every hour
    c.t += 3600
    p.touch()
p2, c2 = new(path, c.t + 1800)             # died, back half an hour later
m = slim(p2, R, 49153)
assert "the radio REBOOTED" in m, m        # 4 days * 100/h would have said "may have wrapped"
# ...and a clock that is behind at start-up (no RTC) and stepped by NTP before the radio
# dials in does not shrink the outage (review round 4)
path = os.path.join(d, "behind-at-start.json")
p, c = new(path)
slim(p, R, 49200)
p.close()                                  # alive = T
wall, mono = Clock(), Clock()
wall.t = c.t + 10 * 3600 - 10 * 3600 - 600 # the box comes back 10 h later, clock 10 h + 10 min behind
p2 = SourcePorts(clock=wall, path=path, mono=mono)
wall.t = c.t + 10 * 3600 + 60; mono.t += 60   # NTP put it right; a minute later the radio
m = slim(p2, R, 49553)                         # comes in, having rebooted and climbed past
assert "the add-on was not running for 10.0 h of that, enough for a reboot then to hide" in m, m
print("15) the unwatched time is the previous run's last sign of life to this start,")
print("    measured on corrected time")

# 14) only a HELO makes a radio: a port scanner touching :3483 is never judged
p, c = new()
assert p.connected("10.9.9.7", 51000, "SlimProto") == ""      # no HELO follows
for port in (61000, 40000, 51000):
    c.t += 60
    assert p.connected("10.9.9.7", port, "CLI") == ""
print("14) a connection to :3483 without HELO does not make a radio")


# 11) wired in: SlimProto judges at accept and logs ip:port with the HELO, the drop is
#     recorded, and the CLI server consults the same tracker
class Grab2(logging.Handler):
    def __init__(self): super().__init__(); self.lines = []
    def emit(self, r): self.lines.append(r.getMessage())


async def wired():
    g = Grab2()
    logging.getLogger("lr3.slim").addHandler(g)
    logging.getLogger("lr3.slim").setLevel(logging.INFO)
    srv = sp.SlimProtoServer("10.0.0.99")
    srv.src_ports = SourcePorts()            # no /data here
    srv._server = await asyncio.start_server(srv._handle, "127.0.0.1", 0)
    port = srv._server.sockets[0].getsockname()[1]
    helo = struct.pack("BB6s", 12, 0, bytes.fromhex("2c6a6f103ac6")) + b"\x00" * 26 + \
        b"CSModel=squeezeslave,ModelName=LARA,mp3,wma"
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(b"HELO" + struct.pack("!I", len(helo)) + helo); await w.drain()
    for _ in range(50):
        if srv.players:
            break
        await asyncio.sleep(0.05)
    line = [x for x in g.lines if x.startswith("LARA connected:")][-1]
    me = w.get_extra_info("sockname")
    assert f"from 127.0.0.1:{me[1]} — first connection from it seen so far" in line, line
    assert "127.0.0.1" in srv.src_ports._laras
    w.close()
    for _ in range(50):
        if not srv.players:
            break
        await asyncio.sleep(0.05)
    assert "127.0.0.1" in srv.src_ports._dropped, "the session drop was not recorded"
    for t in list(srv._tasks):
        t.cancel()

    import lmscli
    g2 = Grab2()
    logging.getLogger("lr3.cli").addHandler(g2)
    logging.getLogger("lr3.cli").setLevel(logging.INFO)
    cli = lmscli.LmsCliServer(srv, port=0)
    cli._server = await asyncio.start_server(cli._handle, "127.0.0.1", 0)
    cport = cli._server.sockets[0].getsockname()[1]
    r, w = await asyncio.open_connection("127.0.0.1", cport)
    w.write(b"version ?\n"); await w.drain()
    await asyncio.wait_for(r.readline(), 5)
    line = [x for x in g2.lines if x.startswith("CLI client connected:")][-1]
    assert line.startswith("CLI client connected: ('127.0.0.1', "), line   # format kept
    assert " — " in line, f"the CLI line got no verdict: {line}"            # same tracker
    w.close()

    # a known radio that hangs up before its HELO: the verdict is logged, not lost
    srv.src_ports._max["127.0.0.1"] = (65530, 0.0, "CLI")          # far above any port now
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.close()
    for _ in range(50):
        if any("before saying HELO" in x for x in g.lines):
            break
        await asyncio.sleep(0.05)
    line = [x for x in g.lines if "before saying HELO" in x][-1]
    assert line.startswith("LARA at 127.0.0.1:") and " — source port went back from 65530" in line, line
    cli._server.close()
    srv._server.close()


asyncio.run(wired())
print("11) SlimProto judges at accept and logs ip:port; the CLI shares the tracker; a "
      "radio that hangs up before HELO still gets its verdict logged")


# 12) 0.6.0: the CLI's boot sign (stop + its volume right after login). Site 5, 2026-12-11
# 04:19:39: Obývák came back with volume=50 while the port said "no reboot" — it had burnt
# ports against an unreachable HA and climbed past its old maximum. It was a reboot.
p, c = new()
counted = []
p.on_reboot = counted.append
slim(p, R, 51000)
c.t += 3600
m = slim(p, R, 51450)                       # higher: "no reboot" by the port
assert "no reboot" in m, m
c.t += 2                                    # the CLI logs in a moment after the HELO
p.boot_sign(R, 51451)
assert counted == [R], "the sign overrules the port, and is counted"
c.t += 30
m = p.connected(R, 51452, "SlimProto")
assert "the same boot as the CLI connection from port 51451" in m, m
assert counted == [R], "and the next connection is the same boot, not another one"
# a reboot the port already caught is only confirmed, not counted twice
c.t += 7200
m = slim(p, R, 49153)
assert "REBOOTED" in m and counted == [R, R], (m, counted)
c.t += 3
p.boot_sign(R, 49154)
assert counted == [R, R], counted
# ... but a sign long after that verdict is a new reboot
c.t += 3600
p.boot_sign(R, 49300)
assert counted == [R, R, R], counted
# an address never seen saying HELO is not a radio: nothing
p.boot_sign("10.9.9.77", 49153)
assert counted == [R, R, R], counted
print("12) the CLI boot sign confirms a reboot, overrules a 'no reboot' port verdict, and is "
      "counted once")

# 12b) review of 0.6.0: the window is monotonic — NTP steps HA Green's wall clock right when a
# power cut has rebooted the radios too — and a sign on the highest port keeps that connection's
# time, so a SlimProto connection from just below it reads as the same boot.
wall, mono = Clock(), Clock()
p = SourcePorts(clock=wall, path=None, mono=mono)
counted = []
p.on_reboot = counted.append
slim(p, R, 51000)
wall.t += 3600; mono.t += 3600
m = slim(p, R, 49153)
assert "REBOOTED" in m and counted == [R], (m, counted)
wall.t += 900; mono.t += 3                  # NTP steps the wall clock 15 min forward
p.boot_sign(R, 49154)
assert counted == [R], "a clock step must not make the same boot count twice"
wall.t -= 2000; mono.t += 2                 # ... or backward
p.boot_sign(R, 49155)
assert counted == [R], counted

wall, mono = Clock(), Clock()
p = SourcePorts(clock=wall, path=None, mono=mono)
counted = []
p.on_reboot = counted.append
slim(p, R, 51000)
wall.t += 7200; mono.t += 7200
m = p.connected(R, 51400, "CLI")            # CLI first, port climbed past the old maximum
assert "no reboot" in m, m
wall.t += 2; mono.t += 2
p.boot_sign(R, 51400)
assert counted == [R], counted
wall.t += 1; mono.t += 1
m = p.connected(R, 51399, "SlimProto")      # opened just before it, accepted after
assert "the same boot as the CLI connection from port 51400" in m, m
assert counted == [R], counted
print("12b) the boot sign survives a stepped wall clock, and a connection opened just before "
      "the CLI one is the same boot")

print("\nALL OK")
