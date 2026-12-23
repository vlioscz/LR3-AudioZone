#!/usr/bin/env python3
"""Offline checks for the 0.5.15 radio-health diagnostics. No device, no network.

    python tools/tests/test_radio_health.py

From the global site-5 analysis (2026-12-09): the liveness probe touches :80 only (in 40
probes :61695 never answered differently), the probe line and the 90 s reaper say what the
kernel knows about the TCP connection (does the radio still acknowledge?), and every radio's
sensor counts its session drops and reboots so Home Assistant keeps the history the log loses.
"""
import asyncio
import json
import logging
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "lr3_audiozone", "lr3ctl"))
import controller as C  # noqa: E402
import tcpinfo  # noqa: E402
from srcport import SourcePorts  # noqa: E402

said = []


class Grab(logging.Handler):
    def emit(self, r): said.append(r.getMessage())


logging.getLogger().addHandler(Grab())
logging.getLogger().setLevel(logging.INFO)


def raw(**kw):
    vals = dict.fromkeys(tcpinfo._FIELDS, 0)
    vals["state"] = tcpinfo.ESTABLISHED
    vals.update(kw)
    return struct.pack(tcpinfo._FMT, *(vals[f] for f in tcpinfo._FIELDS))


# 1) parsing and the three readings of TCP_INFO
ti = tcpinfo.parse(raw(last_ack_recv=95000, last_data_recv=95000, unacked=3, backoff=4,
                       total_retrans=9))
assert ti["unacked"] == 3 and ti["backoff"] == 4 and ti["last_ack_recv"] == 95000
d = tcpinfo.describe(ti)
assert "last ACK from it 95 s ago" in d and "3 segment(s) of ours unacknowledged" in d, d
assert "its network stack is not answering" in d, d
d = tcpinfo.describe(tcpinfo.parse(raw(last_ack_recv=4000, last_data_recv=92000)))
assert "still acknowledges, but the task behind this connection has gone quiet" in d, d
d = tcpinfo.describe(tcpinfo.parse(raw(last_ack_recv=400000, last_data_recv=400000)))
assert "does not tell" in d, d
d = tcpinfo.describe(tcpinfo.parse(raw(state=7)))
assert "already torn down, state 7" in d, d
d = tcpinfo.describe(tcpinfo.parse(raw(state=tcpinfo.CLOSE_WAIT, unacked=4, backoff=2)))
assert "its network stack is not answering" in d, d     # the radio sent FIN after going deaf
d = tcpinfo.describe(tcpinfo.parse(raw(unacked=1, last_ack_recv=6000, last_data_recv=6000)))
assert "not yet retransmitted" in d, d
assert "retransmitted in all" in d, d
assert tcpinfo.parse(b"\x01\x02") is None and tcpinfo.describe(None) == ""
assert tcpinfo.read(None) is None


class BadSock:
    def getsockopt(self, *a): raise OSError("not a TCP socket")


assert tcpinfo.read(BadSock()) is None
print("1) TCP_INFO: parsed, and read as 'not answering' / 'task quiet' / 'cannot tell'")


# 2) the liveness probe touches :80 only, and carries the CLI connection's TCP state
class Writer:
    def __init__(self, sock): self.sock = sock
    def get_extra_info(self, k): return self.sock if k == "socket" else None


class InfoSock:
    def getsockopt(self, level, opt, size):
        return raw(last_ack_recv=125000, last_data_recv=125000, unacked=2, backoff=5)


async def probe():
    ports = []
    real = C.discovery.port_open
    C.discovery.port_open = lambda ip, port, *a, **k: (ports.append(port), False)[1]
    C.LIVENESS_PROBES = (0.0, 0.01)
    real_socket_opt = getattr(tcpinfo.socket, "TCP_INFO", None)
    tcpinfo.socket.TCP_INFO = 11                 # pretend Linux on the dev box
    try:
        ctl = C.Controller({})
        ctl.slim = type("S", (), {"players": {}})()
        ctl.cli = type("L", (), {"_by_host": {"10.9.9.4": Writer(InfoSock())}})()
        said.clear()
        await ctl.probe_after_disconnect("02:00:00:00:00:04", "10.9.9.4")
    finally:
        C.discovery.port_open = real
        if real_socket_opt is None:
            del tcpinfo.socket.TCP_INFO
    assert ports == [80, 80], ports                       # never :61695
    lines = [s for s in said if "answers nothing on :80" in s]
    assert len(lines) == 2, said
    assert "Its CLI connection: TCP last ACK from it 125 s ago" in lines[0], lines[0]
    assert "its network stack is not answering" in lines[0], lines[0]


asyncio.run(probe())
print("2) the liveness probe opens :80 only and says what the kernel knows of the CLI socket")


# 2b) 0.6.0: who ended the session tells the two failures apart (firmware read + site 5):
# the radio ends it itself when it has gone deaf (back by itself in ~29 min), we end it after
# 90 s of silence when it froze as a whole (power cycle). Words only.
async def probe_kinds():
    real = C.discovery.port_open
    C.discovery.port_open = lambda ip, port, *a, **k: False
    C.LIVENESS_PROBES = (0.0,)
    try:
        ctl = C.Controller({})
        ctl.slim = type("S", (), {"players": {}})()
        ctl.cli = None
        out = {}
        for by in ("radio", "silence", ""):
            said.clear()
            await ctl.probe_after_disconnect("02:00:00:00:00:04", "10.9.9.4", by)
            out[by] = [s for s in said if "answers nothing on :80" in s]
    finally:
        C.discovery.port_open = real
    assert len(out["radio"]) == 1 and "gone deaf" in out["radio"][0] \
        and "~30 min" in out["radio"][0], out["radio"]
    assert len(out["silence"]) == 1 and "frozen as a whole" in out["silence"][0] \
        and "power cycle" in out["silence"][0], out["silence"]
    assert len(out[""]) == 1 and "whole unit is unreachable" in out[""][0], out[""]
    assert not any("wedged" in s for v in out.values() for s in v)


asyncio.run(probe_kinds())
print("2b) the probe line tells a deaf radio (it ended the session) from a frozen one "
      "(silence)")

# 3) drops and reboots are counted per radio, saved in /data and shown on its sensor
d = tempfile.mkdtemp()
C.DATA_DIR = d
ctl = C.Controller({})
mac = "02:00:00:00:00:04"
ctl.radios[mac] = {"rec": {"ip": "10.9.9.4", "name": "LARA test", "mac": mac}, "dev": None}
ctl._loop = None                                   # no probe task in this test
ctl.count_event(mac, "drop")
ctl.count_event(mac, "drop")
p = SourcePorts()
p.on_reboot = ctl.note_reboot
p.connected("10.9.9.4", 51290, "SlimProto"); p.confirm("10.9.9.4", 51290)
p.connected("10.9.9.4", 49153, "SlimProto")        # a reboot
p.connected("10.9.9.4", 49154, "CLI")              # the same boot: not counted again
attrs = ctl.sensor_states()[ctl.sensor_id(mac)][1]
assert attrs["drops"] == 2 and attrs["reboots"] == 1, attrs
assert attrs["last_drop"] and attrs["last_reboot"] and attrs["counted_since"], attrs
saved = json.load(open(os.path.join(d, C.RADIO_EVENTS_FILE), encoding="utf-8"))
assert saved["radios"][mac]["drops"] == 2 and saved["radios"][mac]["reboots"] == 1, saved
again = C.Controller({})                           # survives a restart
assert again.radio_events["radios"][mac]["reboots"] == 1
assert again.radio_events["since"] == saved["since"]
open(os.path.join(d, C.RADIO_EVENTS_FILE), "w").write("{broken")
said.clear()
fresh = C.Controller({})
assert fresh.radio_events["radios"] == {} and any("start again" in s for s in said), said
print("3) drops and reboots are counted per radio, kept across restarts, shown on the sensor")

# 4) a radio the controller does not know (no rec with that IP) costs nothing
ctl.note_reboot("10.9.9.99")
assert ctl.radio_events["radios"].get(mac, {}).get("reboots") == 1
print("4) a reboot of an unknown address is ignored")

# 5) review: a hand-edited or damaged counters file never breaks anything, and a drop's state
#    clean-up always happens (the count comes after it)
ctl.radio_events = {"v": 1, "since": "x", "radios": {mac: "garbage"}}
ctl.count_event(mac, "drop")
assert ctl.radio_events["radios"][mac]["drops"] == 1
ctl.radio_events["radios"][mac] = {"drops": "seven"}
ctl.count_event(mac, "drop")
assert ctl.radio_events["radios"][mac]["drops"] == 1
ctl.radio_events = None                                # worst case: the whole thing is gone
ctl._events_save_failed = False
said.clear()
ctl.count_event(mac, "drop")                           # logs once, raises nothing
assert any("counting a drop" in s for s in said), said
ctl.radio_events = {"v": 1, "radios": {mac: 5}}
assert ctl.sensor_states()[ctl.sensor_id(mac)][1]["drops"] == 0


async def drop_cleans_up():
    c = C.Controller({})
    c.radios[mac] = {"rec": {"ip": "10.9.9.4", "name": "LARA test", "mac": mac}, "dev": None}
    c._loop = asyncio.get_running_loop()
    c.target[mac] = "lara_000004"
    c.idle_since[mac] = 1.0
    c.radio_events = {"v": 1, "radios": {mac: "garbage"}}
    real = C.discovery.port_open
    C.discovery.port_open = lambda *a, **k: False
    C.LIVENESS_PROBES = (0.0,)
    try:
        c.on_slim_disconnect(type("P", (), {"mac": mac, "ip": "10.9.9.4"})())
        assert mac not in c.target and mac not in c.idle_since, "the clean-up was skipped"
        assert c.radio_events["radios"][mac]["drops"] == 1
        await asyncio.sleep(0.05)                        # let the probe task finish
    finally:
        C.discovery.port_open = real


asyncio.run(drop_cleans_up())
print("5) damaged counters cost nothing, and a drop always clears the radio's zone state")


# 6) the radio closing its audio-zone session itself: the "disconnected" line says so
async def radio_closes():
    import slimproto as sp
    lines = []

    class G(logging.Handler):
        def emit(self, r): lines.append(r.getMessage())

    logging.getLogger("lr3.slim").addHandler(G())
    srv = sp.SlimProtoServer("10.0.0.99")
    srv.src_ports = SourcePorts()
    ended = []
    srv.on_disconnect = lambda pl: ended.append(pl.ended_by)
    srv._server = await asyncio.start_server(srv._handle, "127.0.0.1", 0)
    port = srv._server.sockets[0].getsockname()[1]
    helo = (struct.pack("BB6s", 12, 0, bytes.fromhex("020000000004")) + bytes(26)
            + b"CSModel=squeezeslave,ModelName=LARA,mp3,wma")
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(b"HELO" + struct.pack("!I", len(helo)) + helo); await w.drain()
    for _ in range(50):
        if srv.players:
            break
        await asyncio.sleep(0.05)
    # Let the opening commands (sent FRAME_GAP apart since 0.6.0) arrive and be read first: Linux
    # answers closing a socket with unread data by a reset, and this test is about a clean close.
    while any(p._outbox for p in srv.players.values()):
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.02)
    await asyncio.wait_for(r.read(4096), 2)
    w.close()
    for _ in range(50):
        if any("disconnected" in x for x in lines):
            break
        await asyncio.sleep(0.05)
    for t in list(srv._tasks):
        t.cancel()
    srv._server.close()
    line = [x for x in lines if "disconnected" in x][-1]
    assert line.startswith("LARA 02:00:00:00:00:04 disconnected — it closed the connection"), line
    assert ended == ["radio"], ended            # what the probe line is chosen by (0.6.0)
    import socket as _s
    if hasattr(_s, "TCP_INFO"):                          # Linux: the kernel's view is on it
        assert "; TCP last ACK from it" in line, line


asyncio.run(radio_closes())
print("6) a session the radio closes itself is logged as such (with TCP state on Linux)")


# 7) review 0.5.15: after a reset the kernel keeps nothing — the line falls back to the TCP
#    snapshot taken before our last heartbeat
async def radio_resets():
    import slimproto as sp
    import socket as _s
    lines = []

    class G(logging.Handler):
        def emit(self, r): lines.append(r.getMessage())

    logging.getLogger("lr3.slim").addHandler(G())
    live = {"on": True}
    real_read = sp.tcpinfo.read
    sp.tcpinfo.read = lambda sock: (tcpinfo.parse(raw(last_ack_recv=21000, last_data_recv=21000,
                                                      unacked=4, backoff=3))
                                    if live["on"] else None)
    try:
        srv = sp.SlimProtoServer("10.0.0.99")
        srv.src_ports = SourcePorts()
        srv._server = await asyncio.start_server(srv._handle, "127.0.0.1", 0)
        port = srv._server.sockets[0].getsockname()[1]
        helo = (struct.pack("BB6s", 12, 0, bytes.fromhex("020000000007")) + bytes(26)
                + b"CSModel=squeezeslave,ModelName=LARA,mp3,wma")
        r, w = await asyncio.open_connection("127.0.0.1", port)
        w.write(b"HELO" + struct.pack("!I", len(helo)) + helo); await w.drain()
        for _ in range(50):
            p = srv.players.get("02:00:00:00:00:07")
            if p is not None and p.tcp_seen:
                break
            await asyncio.sleep(0.05)
        assert p.tcp_seen and p.tcp_seen[1]["unacked"] == 4, "no snapshot at the heartbeat"
        live["on"] = False                               # the kernel has torn it down
        sock = w.get_extra_info("socket")
        sock.setsockopt(_s.SOL_SOCKET, _s.SO_LINGER, struct.pack("ii", 1, 0))
        w.close()                                         # SO_LINGER 0: a reset, not a FIN
        for _ in range(60):
            if any("disconnected" in x for x in lines):
                break
            await asyncio.sleep(0.05)
        for t in list(srv._tasks):
            t.cancel()
        srv._server.close()
    finally:
        sp.tcpinfo.read = real_read
    line = [x for x in lines if "disconnected" in x][-1]
    assert "disconnected — it " in line and "; TCP last ACK from it 21 s ago" in line, line
    assert "at our last heartbeat" in line, line
    assert "its network stack is not answering" in line, line


asyncio.run(radio_resets())
print("7) after a reset the line shows the TCP state as of our last heartbeat")

# 8) review 0.5.15: a reboot judged at accept for a radio not yet in the inventory is counted
#    when its HELO puts it there
C.DATA_DIR = tempfile.mkdtemp()                           # a clean /data of its own
c = C.Controller({})
c._loop = None
c.note_reboot("10.9.9.8")                                 # not known yet: kept pending
assert "10.9.9.8" in c._reboot_pending and not c.radio_events["radios"], c.radio_events
pl = type("P", (), {"mac": "02:00:00:00:00:08", "ip": "10.9.9.8", "name": "LARA",
                    "caps": "", "dev_id": 12})()
c.on_slim_connect(pl)
assert c.radio_events["radios"]["02:00:00:00:00:08"]["reboots"] == 1, c.radio_events
assert "10.9.9.8" not in c._reboot_pending
c.on_slim_connect(pl)                                     # a later HELO does not count again
assert c.radio_events["radios"]["02:00:00:00:00:08"]["reboots"] == 1
print("8) a reboot seen before the radio was known is counted once it says HELO")

print("\nALL OK")
