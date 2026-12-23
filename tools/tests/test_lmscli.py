#!/usr/bin/env python3
"""Offline checks for slimproto.py + lmscli.py. No device, no network.

    python tools/tests/test_lmscli.py

Covers the things a real LARA taught us and that are easy to break again:
frame/struct sizes, the 51-byte STAT layout, every CLI command we answer,
the handshake grace window, and the volume decision.
"""
import asyncio
import os
import struct
import sys
from urllib.parse import unquote

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "lr3_audiozone", "lr3ctl"))
import lmscli  # noqa: E402
import slimproto as sp  # noqa: E402
from lmscli import LmsCliServer  # noqa: E402

MAC = "00:0a:59:f2:23:1c"


class W:
    def get_extra_info(self, _k): return ("10.0.0.98", 3483)
    def write(self, _d): pass
    async def drain(self): pass


# --- slimproto struct sanity -------------------------------------------------
assert sp._STAT_LEN == 53 and sp._STAT_LEN_SHORT == 51, (sp._STAT_LEN, sp._STAT_LEN_SHORT)
http = b"GET /default HTTP/1.0\r\n\r\n"
body = sp._strm_body(b"s", autostart=b"1", server_port=8121, server_ip=0,
                     threshold=36, output_threshold=10, http=http)
assert body[:1] == b"s" and body[1:2] == b"1"
assert len(body) - len(http) == 24, len(body)
assert struct.unpack("!H", sp._frame(b"strm", body)[:2])[0] == len(body) + 4
print("slimproto: strm body 24 B + HTTP, frame length ok, STAT 53/51 B")

p = sp.Player(MAC, 12, "CSModel=squeezeslave,ModelName=LARA,Firmware=3.7.001,wma,mp3", W())
srv = sp.SlimProtoServer("10.0.0.99", 8121)
# 51-byte STAT — what fw 3.7.001 actually sends (no trailing error_code)
short = struct.pack(sp._STAT_FMT_SHORT, b"STMs", 0, 0, 0, 131072, 63488, 1461962, 0, 99,
                    5000, 4990, 58, 0, 58500, 0)
srv._on_stat(p, short)
assert p.mode == "play" and abs(p.elapsed - 58.5) < 0.01, (p.mode, p.elapsed)
assert p.name == "LARA", p.name
print(f"slimproto: 51-byte STAT parsed -> mode={p.mode} elapsed={p.elapsed}s")


# The field report this guards: music stops, yet the phone still shows Spotify streaming to
# the zone. A LARA whose fetch has stalled goes on reporting `play`, so bytes_received is the
# only thing that gives it away — and it used to be visible at DEBUG only, on a logger whose
# level cannot be raised from the add-on options.
class _Clock:
    t = 1000.0
    def monotonic(self): return self.t


_clk = _Clock()
sp.time = _clk
stall = sp.Player(MAC, 12, "ModelName=LARA,mp3", W())
stall.mode = "play"
srv._track_progress(stall, in_buf=62000, bytes_rx=1_000_000)
assert not stall._stall_logged
_clk.t += 10; srv._track_progress(stall, in_buf=62000, bytes_rx=1_100_000)
_clk.t += 20; srv._track_progress(stall, in_buf=61000, bytes_rx=1_100_000)
assert not stall._stall_logged, "a short coast on the input buffer is normal"
_clk.t += 25; srv._track_progress(stall, in_buf=400, bytes_rx=1_100_000)
assert stall._stall_logged, "45 s without a single byte while 'playing' must be reported"
_clk.t += 5; srv._track_progress(stall, in_buf=62000, bytes_rx=1_200_000)
assert not stall._stall_logged, "and recovery must be reported too, not left hanging"
stall.mode = "stop"
_clk.t += 999; srv._track_progress(stall, in_buf=0, bytes_rx=1_200_000)
assert not stall._stall_logged, "a radio that is not playing is not stalled"
sp.time = __import__("time")       # the real clock back: the frame spacing below runs on it
print("slimproto: a 'playing' LARA that fetches nothing is detected and logged")


# --- what goes to the radio, and when ------------------------------------------------------
_sent = []          # (monotonic time, frame)


class _W:
    def get_extra_info(self, _k): return ("10.0.0.9", 3483)
    def write(self, d): _sent.append((__import__("time").monotonic(), d))
    async def drain(self): pass
    def close(self): pass


def _cmds():
    """Every frame sent, in order: 'q', 's', 'aude', 'audg'..."""
    return [chr(f[6]) if f[2:6] == b"strm" else f[2:6].decode() for _, f in _sent]


async def _settle():
    await asyncio.sleep(sp.FRAME_GAP * 5)


async def _slim_checks():
    s2 = sp.SlimProtoServer("10.0.0.99", 8121, buffer_kb=64)
    pl = sp.Player(MAC, 12, "ModelName=LARA,mp3", _W())
    s2.players[MAC] = pl

    # A LARA opens the new stream only once its zone counts as stopped (real unit, 2026-12-22:
    # started again after its own station, it fetched nothing for 90 s until a strm-q came).
    # So `q` goes before every start: the first one, a switch, and a repeat while it "plays".
    for mount in ("lara_a", "all", "all"):
        _sent.clear(); await s2.push_stream(MAC, mount); await _settle()
        assert _cmds()[:2] == ["q", "s"], (mount, _cmds())
        # The STMf that strm-q brings is our own doing. Read as "stopped", it hid a start that
        # never fetches from the stall check and had a slow one pushed again every 15 s.
        s2._apply_event(pl, b"STMf"); assert pl.mode == "play", pl.mode
    s2._apply_event(pl, b"STMf"); assert pl.mode == "stop", "one strm-q excuses one STMf"
    s2._apply_event(pl, b"STMs"); assert pl.mode == "play"
    # ...and on the recovery path too (0.6.0 review, live radio): after an underrun the radio may
    # already be fetching again on its old connection, and a bare strm-s left it a zombie.
    s2._apply_event(pl, b"STMu")
    _sent.clear(); await s2.push_stream(MAC, "all"); await _settle()
    assert _cmds() == ["q", "s"], _cmds()
    # A radio that was really stopped may never answer that strm-q: the excuse must not last,
    # or its next real STMf would be swallowed and its stop never seen.
    pl._flush_due -= sp.FLUSH_ANSWER + 1
    s2._apply_event(pl, b"STMf"); assert pl.mode == "stop", pl.mode
    print("slimproto: strm-q before every start, the underrun recovery included; an unanswered "
          "one is not an excuse for ever")

    # The radio obeys only the first command in a TCP packet, so no two may leave together —
    # and nobody waits for the gap, or a group's radios would start one after another.
    _sent.clear()
    t0 = __import__("time").monotonic()
    pl.powered = False
    await s2.push_stream(MAC, "lara_a"); await s2.set_volume(MAC, 30)
    assert __import__("time").monotonic() - t0 < sp.FRAME_GAP, "sending must not block"
    await _settle()
    assert _cmds() == ["q", "s", "audg"], _cmds()      # no `aude`: this firmware does not know it
    gaps = [y[0] - x[0] for x, y in zip(_sent, _sent[1:])]
    assert min(gaps) >= sp.FRAME_GAP * 0.9, gaps
    # The 5 s heartbeat is a task of its own and must not share a packet with a push either.
    _sent.clear()
    await asyncio.gather(s2._send(pl, b"strm", sp._strm_body(b"t")), s2.push_stream(MAC, "all"))
    await _settle()
    gaps = [y[0] - x[0] for x, y in zip(_sent, _sent[1:])]
    assert _cmds() == ["t", "q", "s"] and min(gaps) >= sp.FRAME_GAP * 0.9, (_cmds(), gaps)
    print("slimproto: every command in its own packet, in order, without blocking")

    # audg: old_gain on the LMS 0-128 scale (bytes 6-9), new_gain zero only for silence.
    for vol, old in ((0, 0), (5, 2), (30, 22), (50, 46), (55, 53), (100, 128)):
        _sent.clear(); await s2.set_volume(MAC, vol); await _settle()
        f = _sent[-1][1]
        assert f[2:6] == b"audg" and int.from_bytes(f[6:10], "big") == old, (vol, f)
        assert (int.from_bytes(f[16:20], "big") == 0) == (vol == 0), (vol, f)
        assert pl.volume == vol
    print("slimproto: audg uses the scale the radio reads")

    # Buttons: relative to what the radio last told us; muted, they only unmute.
    s2.volume_reported(MAC, 55)
    assert await s2.step_volume(MAC, +5) == 60 and await s2.step_volume(MAC, -5) == 55
    pl.pushed_at = -1e9
    s2.volume_reported(MAC, 0)
    assert pl.muted and pl.volume == 55 and pl.shown_volume == 0
    assert await s2.step_volume(MAC, +5) == 55 and not pl.muted
    s2.volume_reported(MAC, 0); s2.volume_reported(MAC, 55)         # mute, unmute on the radio
    assert not pl.muted and pl.volume == 55
    s2.volume_reported(MAC, 0, on_login=True)                       # really at zero
    assert not pl.muted and await s2.step_volume(MAC, +5) == 5
    await s2.set_volume(MAC, 100); assert await s2.step_volume(MAC, +5) == 100
    await s2.set_volume(MAC, 0); assert await s2.step_volume(MAC, -5) == 0
    pl.volume = None
    assert await s2.step_volume(MAC, -5) == sp.DEFAULT_VOLUME - 5
    assert await s2.step_volume("00:0a:59:aa:bb:cc", 5) is None
    while pl._outbox:               # let the levels queued above leave before the next check
        await asyncio.sleep(sp.FRAME_GAP)
    print("slimproto: volume buttons count from the radio's own level")

    # A radio already in the zone does not report its level again after an add-on restart.
    import os
    import struct
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "volumes.json")
        s3 = sp.SlimProtoServer("10.0.0.99", 8121, volumes_file=path)
        s3.players[MAC] = pl; s3.volume_reported(MAC, 35)
        s4 = sp.SlimProtoServer("10.0.0.99", 8121, volumes_file=path)
        _sent.clear()
        helo = struct.pack("BB6s", 12, 0, bytes.fromhex(MAC.replace(":", "")))
        back = await s4._on_helo(helo + b"\0" * 10 + b"ModelName=LARA,mp3", _W())
        await _settle(); s4.players.clear()
        assert back.volume == 35, back.volume
        assert not {"audg", "aude"} & set(_cmds()), "connecting must not touch the radio's volume"
        # After a reboot the report can beat the HELO. Lost, the next press would jump from the
        # level before the reboot: 35 on disk, 50 on the radio.
        s4.volume_reported(MAC, 50, on_login=True)
        back = await s4._on_helo(helo + b"\0" * 10 + b"ModelName=LARA,mp3", _W())
        await _settle(); s4.players.clear()
        assert back.volume == 50, back.volume
        for bad in ("nonsense", "[1]", '{"x": "y"}'):
            with open(path, "w") as f:
                f.write(bad)
            assert sp.SlimProtoServer("10.0.0.99", 8121, volumes_file=path)._volumes == {}
    print("slimproto: the last known volume survives a restart; connecting changes nothing")


asyncio.run(_slim_checks())


class FakeSlim:
    def __init__(self): self.players = {MAC: p}; self.calls = []
    def stream_url(self, m): return f"http://10.0.0.99:8121/{m}"
    async def step_volume(self, mac, n): self.calls.append(("step", mac, n)); return 60
    def volume_reported(self, mac, v, on_login=False): self.calls.append(("report", v, on_login))
    async def pause(self, mac, on): self.calls.append(("pause", mac, on))


fake = FakeSlim()
invoked = []


async def on_cmd(mac, verb):
    invoked.append((mac, verb))


cli = LmsCliServer(fake, username="lms", password="secret",
                   zone_names={"lara_f2231c": "LARA Koupelna", "all": "LARA All"},
                   fallback_name="Audio zóna", on_command=on_cmd)


async def ask(line, writer=None):
    tokens = [unquote(t) for t in line.split(" ") if t]
    out = await cli._dispatch(tokens, writer or W())
    return unquote(" ".join(lmscli._enc(t) for t in out)) if out is not None else None


async def run():
    p.powered, p.mode, p.current_mount, p.volume = True, "play", "lara_f2231c", 90
    p.title, p.artist = "Bohemian Rhapsody", "Queen"

    for line in ["login lms secret", "version ?", "listen 1", "players 0 100",
                 "player count ?", "player id 0 ?", "serverstatus 0 100",
                 f"{MAC} status 0 10 tags:gald", f"{MAC} mode ?", f"{MAC} power ?",
                 f"{MAC} mixer volume ?", f"{MAC} time ?", f"{MAC} playlist tracks ?",
                 f"{MAC} playlist path 0 ?", f"{MAC} connected ?", f"{MAC} albums 0 5",
                 f"{MAC} wibble frobnicate"]:
        r = await ask(line)
        assert r is not None and "\n" not in r, (line, r)
    print("cli: every implemented command answers on a single line")

    # the display: these two polls ARE the LARA's two lines
    assert (await ask(f"{MAC} current_title ?")).endswith("Bohemian Rhapsody")
    assert (await ask(f"{MAC} artist ?")).endswith("Queen")
    assert "title:Bohemian Rhapsody" in await ask(f"{MAC} status 0 10")
    assert "artist:Queen" in await ask(f"{MAC} status 0 10")
    p.title = p.artist = ""
    assert (await ask(f"{MAC} current_title ?")).endswith("LARA Koupelna")
    print("cli: current_title/artist serve the track, falling back to the zone name")

    # An absolute volume is the radio's report and is never answered (an audg back would undo a
    # mute); +5/-5 are its buttons, which do nothing until the server sets the level.
    fake.calls.clear()
    await ask(f"{MAC} mixer volume 55")
    assert fake.calls == [("report", 55, False)], fake.calls
    fresh = W(); cli._session_start[id(fresh)] = __import__("time").monotonic()
    await ask(f"{MAC} mixer volume 0", fresh)
    assert fake.calls[-1] == ("report", 0, True), fake.calls
    fake.players = {}                       # not connected over SlimProto yet: still recorded
    await ask(f"{MAC.upper()} mixer volume 50", fresh)
    assert fake.calls[-1] == ("report", 50, True), fake.calls
    fake.players = {MAC: p}
    fake.calls.clear()
    for line in ("mixer volume +5", "mixer volume %2B5", "mixer volume -5"):
        assert "volume" in await ask(f"{MAC} {line}")
    assert fake.calls == [("step", MAC, 5), ("step", MAC, 5), ("step", MAC, -5)], fake.calls
    fake.calls.clear()
    await ask(f"{MAC} mixer volume +"); await ask(f"{MAC} mixer volume ?")
    assert fake.calls == [], fake.calls
    p.volume = 90
    print("cli: volume buttons are answered, volume reports are only recorded")

    # transport commands are honoured outside the handshake window...
    invoked.clear()
    for line in (f"{MAC} play", f"{MAC} stop", f"{MAC} power 0", f"{MAC} button pause"):
        await ask(line)
    assert (MAC, "play") in invoked and (MAC, "stop") in invoked and (MAC, "power_off") in invoked
    # pause goes to the controller like the rest (which ignores it, 0.5.5) — never straight
    # out as strm-p, which paused one radio on a live stream and let it fall behind
    assert (MAC, "pause") in invoked and ("pause", MAC, True) not in fake.calls

    # ...and ignored inside it: the LARA sends `stop` right after login as state sync
    invoked.clear()
    fresh = W()
    cli._session_start[id(fresh)] = __import__("time").monotonic()
    for line in (f"{MAC} stop", f"{MAC} play", f"{MAC} playlist play x"):
        await ask(line, fresh)
    assert invoked == [], f"handshake-grace leak: {invoked}"
    print("cli: handshake grace ignores the LARA's initial stop/play")

    # `stop` + an absolute volume inside the grace window = the radio has just restarted
    # (0.6.0, firmware read). Read-only: it only reaches the reboot verdict.
    class Ports:
        def __init__(self): self.signs = []
        def boot_sign(self, ip, port): self.signs.append((ip, port))

    ports = Ports()
    fake.src_ports = ports
    t0 = __import__("time").monotonic()

    def session(age=0.0):
        w = W()
        cli._session_start[id(w)] = t0 - age
        cli._boot_seen[id(w)] = ("10.0.0.98", 49153, set())
        return w

    p.current_mount = None                             # a radio that has just started
    w = session()
    await ask(f"{MAC} stop", w)
    assert ports.signs == [], "stop alone proves nothing"
    await ask(f"{MAC} mixer volume 50", w)
    assert ports.signs == [("10.0.0.98", 49153)], ports.signs
    await ask(f"{MAC} stop", w); await ask(f"{MAC} mixer volume 50", w)
    assert len(ports.signs) == 1, "judged once per session"
    w = session(age=lmscli.HANDSHAKE_GRACE + 1)       # too late: an ordinary stop + report
    await ask(f"{MAC} stop", w); await ask(f"{MAC} mixer volume 50", w)
    assert len(ports.signs) == 1, ports.signs
    w = session()                                      # a button press is not a report
    await ask(f"{MAC} stop", w); await ask(f"{MAC} mixer volume +5", w)
    assert len(ports.signs) == 1, ports.signs
    # a radio we have put into a zone has not just started: its stop is a press or our echo,
    # its volume the report a zone start brings (review of 0.6.0)
    w = session()
    p.current_mount = "lara_f2231c"
    await ask(f"{MAC} stop", w); await ask(f"{MAC} mixer volume 50", w)
    assert len(ports.signs) == 1, "a radio in a zone gave a restart sign"
    p.current_mount = None
    # after a reboot the CLI can log in before the radio's SlimProto HELO
    saved = fake.players; fake.players = {}
    w = session()
    await ask(f"{MAC} stop", w); await ask(f"{MAC} mixer volume 50", w)
    assert len(ports.signs) == 2, "the sign must be seen while the radio is not on SlimProto yet"
    fake.players = saved
    del fake.src_ports
    print("cli: stop + its volume right after login is reported as a restart (once, in time, "
          "even before its SlimProto HELO)")

    # nothing connected must not raise
    fake.players = {}
    for line in ("players 0 100", f"{MAC} status 0 10", f"{MAC} mode ?"):
        assert await ask(line) is not None
    print("cli: survives having no player connected")

    # A command naming a radio that is not connected must not be executed against a different
    # one. The old players[0] fallback made one radio's stop land on another; it needs two or
    # more radios to bite, which is why it only ever showed up on a multi-radio site.
    fake.players = {MAC: p}
    assert cli._player("00:0a:59:aa:bb:cc") is None
    assert cli._player(MAC) is p
    print("cli: an unknown MAC resolves to nothing, never to another radio")

    # An idle CLI connection is a healthy one. 0.3.6 closed anything silent for 120 s, on the
    # belief that a LARA polls every 5 s for ever — it does not, it goes quiet when it is not
    # playing. The result was every radio burning a fresh source port every two minutes, which
    # is the shape of the behaviour that preceded a radio freezing solid.
    srv2 = LmsCliServer(FakeSlim(), port=19595, zone_names={}, fallback_name="Z")
    await srv2.start()
    r1, w1 = await asyncio.open_connection("127.0.0.1", 19595)
    await asyncio.sleep(0.4)                       # say nothing at all
    w1.write(b"version ?\n"); await w1.drain()
    assert b"version" in await asyncio.wait_for(r1.readline(), 5), "an idle session was reaped"

    # ...but a reconnect from the same host supersedes the old connection, which is what the
    # firmware actually does: it opens a new one and never closes the one it walked away from.
    r2, w2 = await asyncio.open_connection("127.0.0.1", 19595)
    w2.write(b"version ?\n"); await w2.drain()
    assert b"version" in await asyncio.wait_for(r2.readline(), 5)
    assert await asyncio.wait_for(r1.read(1), 5) == b"", "the superseded connection stayed open"
    for w in (w1, w2):
        w.close()
    print("cli: idle connections survive; a reconnect closes the one it superseded")


asyncio.run(run())
print("\nALL OK")
