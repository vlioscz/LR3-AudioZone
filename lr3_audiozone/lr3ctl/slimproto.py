"""SlimProto (Squeezebox) server — the way we drive a LARA's audio zone.

Drives a SlimProto player (LARA with "Audio zone function" enabled + slim-server IP = us)
to fetch + play our Icecast MP3 mount, with play/stop/power/volume control. Byte layouts
verified against squeezelite + music-assistant/aioslimproto AND a real LARA (fw 3.7.001).

The player fetches audio DIRECTLY from server_ip:server_port (our Icecast), not proxied.

Power: SlimProto has no "power" opcode — LMS powers a player down by muting its outputs
(`aude 0 0`) after stopping the stream, and tells the UI over the CLI (`<mac> power 0`).
That is what `set_power()` does; `lmscli.py` mirrors it to the LARA's CLI connection.
"""
from __future__ import annotations

import asyncio
import logging
import re
import struct
import time

import tcpinfo
from srcport import SourcePorts

log = logging.getLogger("lr3.slim")

SLIMPROTO_PORT = 3483
# We heartbeat every 5 s and the player answers each one with a STAT, so a session that has
# said nothing for this long is dead however healthy TCP thinks it is.
SESSION_SILENCE = 90
# A playing LARA fetches in bursts and can legitimately coast on its input buffer for a few
# seconds, so only a much longer gap means the audio has actually stopped.
STALL_AFTER = 30.0
# One progress line per playing radio at this interval. Sparse on purpose: the HA log ring
# buffer is the evidence store, and nine days of history only survived because it is sparse.
PROGRESS_EVERY = 300.0
# ...except the first one, which comes early. It is the only chance to see how much the radio
# actually took before it started, and that number was missing exactly when it was needed: how
# full a LARA fills is what decides whether raising buffer_seconds buys anything at all.
FIRST_PROGRESS_AFTER = 20.0
_MP3_CODEC = b"m\x3f\x3f\x3f\x3f"  # 'm' = mp3 + 4 ignored pcm bytes

# STAT payload (player -> server), big-endian, unpadded. Fields:
#   0 event  1 num_crlf  2 mas_init  3 mas_mode  4 rptr_buf_size  5 rptr_buf_fullness
#   6 bytes_received  7 signal_strength  8 jiffies  9 output_buf_size  10 output_buf_fullness
#   11 elapsed_seconds  12 voltage  13 elapsed_ms  14 server_timestamp  [15 error_code]
# LARA fw 3.7.001 sends **51 bytes** — it omits the trailing error_code. Try the long layout
# first, fall back to the short one.
_STAT_FMT = "!4sBBBLLQHLLLLHLLH"
_STAT_FMT_SHORT = "!4sBBBLLQHLLLLHLL"
_STAT_LEN = struct.calcsize(_STAT_FMT)
_STAT_LEN_SHORT = struct.calcsize(_STAT_FMT_SHORT)

# Player event codes -> the mode string the LMS CLI reports.
_MODE_BY_EVENT = {
    b"STMs": "play", b"STMr": "play", b"STMl": "play",
    b"STMp": "pause",
    b"STMf": "stop", b"STMu": "stop", b"STMo": "stop", b"STMn": "stop",
}


def _frame(command: bytes, payload: bytes = b"") -> bytes:
    """Server->player frame: 2-byte BE length (incl. 4-byte command) + command + payload."""
    body = command + payload
    return struct.pack("!H", len(body)) + body


def _strm_body(cmd: bytes, *, autostart: bytes = b"0", flags: int = 0, server_port: int = 0,
               server_ip: int = 0, replay_gain: int = 0, threshold: int = 0,
               output_threshold: int = 0, http: bytes = b"", codec: bytes = _MP3_CODEC) -> bytes:
    """The 24-byte strm struct (+ optional embedded HTTP request)."""
    return struct.pack(
        "!cc5sBcBcBBBLHL",
        cmd,                       # b's' start, b'q' stop, b'p' pause, b'u' unpause, b't' status
        autostart,                 # b'0'..b'3'  ('3' = direct + autostart)
        codec,                     # 5 bytes: format + 4 pcm bytes
        threshold & 0xFF,          # KB to buffer before autostart
        b"0",                      # spdif: '0' = auto
        0,                         # transition duration (s)
        b"0",                      # transition type: '0' = none
        flags & 0xFF,              # 0x20 if https
        output_threshold & 0xFF,   # output buffer (tenths of a second)
        0,                         # reserved
        replay_gain & 0xFFFFFFFF,  # 16.16 gain; doubles as the strm-'t' heartbeat id
        server_port & 0xFFFF,
        server_ip & 0xFFFFFFFF,    # 0 => player uses the control-connection IP
    ) + http


class Player:
    def __init__(self, mac: str, dev_id: int, caps: str, writer: asyncio.StreamWriter):
        self.mac = mac
        self.dev_id = dev_id
        self.caps = caps
        self.writer = writer
        self.ip = (writer.get_extra_info("peername") or ("", 0))[0]
        self.current_mount: str | None = None
        self.powered = False
        self.mode = "stop"          # play | pause | stop  (from STAT events)
        self.elapsed = 0.0          # seconds into the stream
        self.volume = 90
        self.title = ""    # track name, as the LARA's display shows it
        self.artist = ""
        # Counters the LARA reports in every STAT. They are the only evidence we have that it
        # is really still pulling audio: a unit whose fetch has stalled keeps saying "play"
        # and keeps its display lit, so nothing else distinguishes it from one that is fine.
        self.bytes_rx = 0
        self.in_buf = 0
        self.buf_size = 0           # its input buffer's capacity (131072 on fw 3.7.001)
        self.in_buf_at = 0.0        # when in_buf was last reported — rate_match steers by it
        self._rx_at = 0.0           # when bytes_rx last advanced
        self._reported_at = 0.0     # when we last wrote a progress line
        self._stall_logged = False
        # Network health between us and the radio, since the last progress line: the lowest the
        # buffer got, and the longest silence between two STATs (normally 5 s, the heartbeat).
        # A clean wired path holds both steady; a struggling link (a mesh backhaul, a flaky
        # switch) shows up as dips and late reports long before it becomes a dropout.
        self._in_buf_low: int | None = None
        self._stat_at = 0.0
        self._stat_gap = 0.0
        # Counts STAT frames. The controller uses it to tell a radio that has
        # stalled but is still answering from one that has gone silent for good.
        self.stat_seq = 0
        self._seen_ops: set = set()   # frame kinds already reported for this player
        # (monotonic time, TCP_INFO) read just before each heartbeat — after a reset the
        # kernel has torn the socket down and only this snapshot says what came before.
        self.tcp_seen: tuple[float, dict | None] | None = None

    @property
    def name(self) -> str:
        m = re.search(r"ModelName=([^,]+)", self.caps)
        return m.group(1) if m else "LARA"

    def has_codec(self, name: str) -> bool:
        return name.lower() in self.caps.lower()


class SlimProtoServer:
    def __init__(self, our_ip: str, icecast_port: int = 8121, buffer_kb: int = 36,
                 on_connect=None, on_disconnect=None, on_state=None,
                 ports_file: str | None = None):
        self.our_ip = our_ip
        self.icecast_port = icecast_port
        # KB the player buffers before it starts. This IS the dominant latency in the chain,
        # so it is derived from the bitrate (see Controller) rather than fixed. Must stay well
        # under the 131072 B input buffer the LARA reports.
        self.buffer_kb = max(8, min(120, int(buffer_kb)))
        self.players: dict[str, Player] = {}
        self.on_connect = on_connect        # callback(Player)
        self.on_disconnect = on_disconnect  # callback(Player)
        self.on_state = on_state            # callback(Player, what: str) — for the LMS CLI
        self._server: asyncio.AbstractServer | None = None
        self._tasks: set[asyncio.Task] = set()   # strong refs to the per-player heartbeats
        # Each radio's source ports, shared with the LMS CLI server: a port no higher than the
        # last one seen from it means it rebooted (srcport.py). Log only, nothing is sent.
        self.src_ports = SourcePorts(path=ports_file)

    async def start(self):
        self._server = await asyncio.start_server(self._handle, "0.0.0.0", SLIMPROTO_PORT)
        log.info("SlimProto server listening on :%d", SLIMPROTO_PORT)

    def _notify(self, player: Player, what: str):
        if not self.on_state:
            return
        try:
            self.on_state(player, what)
        except Exception:
            log.exception("on_state callback failed")

    async def _send(self, player: Player, command: bytes, payload: bytes = b""):
        try:
            player.writer.write(_frame(command, payload))
            await player.writer.drain()
        except Exception:
            pass

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        player: Player | None = None
        close_note = ""
        peer = writer.get_extra_info("peername")
        # Judged at accept, like the CLI side, so that the two connections of one reconnect
        # are compared in the order they arrived; the verdict waits for the HELO's log line.
        ip, port = (peer or ("", 0))[:2]
        port_note = self.src_ports.connected(ip, port, "SlimProto")
        try:
            while True:
                # A live player answers our 5 s heartbeat with a STAT, so silence this long
                # means the socket is dead even though TCP still calls it ESTABLISHED. One of
                # these sat open for eight hours against a radio that had frozen, with nothing
                # in the log to say so.
                hdr = await asyncio.wait_for(reader.readexactly(8), SESSION_SILENCE)
                op = hdr[:4]
                length = struct.unpack("!I", hdr[4:8])[0]
                data = await reader.readexactly(length) if length else b""
                if op == b"HELO":
                    player = await self._on_helo(data, writer, port_note)
                    port_note = ""      # a second HELO on the same socket is not news
                elif op == b"STAT":
                    if player:
                        self._on_stat(player, data)
                elif op == b"BYE!":
                    break
                else:
                    # Once per kind per session, at INFO. A radio that goes quiet in a way we
                    # cannot see is how site 5 spent a day invisible: it kept the connection
                    # alive with something, but sent no STAT we could parse, so the progress
                    # lines stopped, `mode` froze and the underrun recovery silently switched
                    # itself off. If it is talking to us, the log should say in what.
                    if player is not None and op not in player._seen_ops:
                        player._seen_ops.add(op)
                        log.info("LARA %s sends %r frames (%d B) — not something we read; "
                                 "noting it once", player.mac, op, length)
                    else:
                        log.debug("slim <- %r from %s (%d B)", op, peer, length)
        except asyncio.TimeoutError:
            # Before closing: does it still acknowledge our heartbeats at TCP level (one task
            # died) or not at all (its stack is stuck)? Read from the kernel, nothing sent.
            ti = tcpinfo.describe(tcpinfo.read(writer.get_extra_info("socket")))
            log.warning("LARA %s sent nothing for %ds (a healthy radio answers our heartbeat "
                        "every 5 s) — treating the session as dead and closing it%s",
                        player.mac if player else peer, SESSION_SILENCE, f"; {ti}" if ti else "")
        except (asyncio.IncompleteReadError, ConnectionError, OSError) as e:
            # The radio ended it itself (FIN or reset) — how every ~29-minute outage at one
            # site began. Were our last heartbeats still unacknowledged when it did? Said on
            # the "disconnected" line below; read from the kernel, nothing sent.
            ti = tcpinfo.describe(tcpinfo.read(writer.get_extra_info("socket")))
            if not ti and player is not None and player.tcp_seen:
                at, snap = player.tcp_seen
                d = tcpinfo.describe(snap)
                if d:
                    ti = f"{d} (as of {time.monotonic() - at:.0f} s before, at our last heartbeat)"
            how = "reset" if isinstance(e, ConnectionResetError) else "closed"
            close_note = f" — it {how} the connection" + (f"; {ti}" if ti else "")
        finally:
            if player is None and port_note:
                # A known radio that hung up before its HELO: the verdict on its port (a
                # reboot, say) is in the books, and the next line will be judged against it.
                log.info("LARA at %s:%s closed its audio-zone connection before saying HELO%s",
                         ip, port, port_note)
            if player and self.players.get(player.mac) is player:
                del self.players[player.mac]
                log.info("LARA %s disconnected%s", player.mac, close_note)
                self.src_ports.dropped(player.ip)
                if self.on_disconnect:
                    try:
                        self.on_disconnect(player)
                    except Exception:
                        log.exception("on_disconnect callback failed")
            try:
                writer.close()
            except Exception:
                pass

    async def _on_helo(self, data: bytes, writer: asyncio.StreamWriter,
                       port_note: str = "") -> Player:
        dev_id, _rev, mac = struct.unpack("BB6s", data[:8])
        mac_str = ":".join("%02x" % b for b in mac)
        # Capabilities are an ASCII "k=v,...,codec,codec" string whose byte offset varies by
        # firmware (LARA fw 3.7.001 puts it at ~34, not 24). Find the first long printable run
        # after dev_id+mac instead of assuming a fixed offset.
        m = re.search(rb"[ -~]{8,}", data[8:])
        caps = m.group(0).decode("latin1", "replace") if m else ""
        old = self.players.get(mac_str)
        player = Player(mac_str, dev_id, caps, writer)
        self.players[mac_str] = player
        if old is not None and old.writer is not writer:
            # A second HELO from a MAC we already hold means the radio reconnected without
            # closing the first socket. Real LMS closes the old one on sight; leaving it open
            # keeps a socket alive on a device that has very few of them.
            log.info("LARA %s reconnected — closing its previous session", mac_str)
            try:
                old.writer.close()
            except Exception:
                pass
        # The source port as well: whether it went down since the last connection is the
        # only way the add-on can tell a radio that rebooted from one that just reconnected.
        ip, port = (writer.get_extra_info("peername") or ("", 0))[:2]
        log.info("LARA connected: mac=%s dev=%d caps=%r from %s:%s%s", mac_str, dev_id, caps,
                 ip, port, port_note or self.src_ports.confirm(ip, port))
        # Setup handshake that makes the player ready to emit audio.
        await self._send(player, b"vers", b"7.9")
        await self._send(player, b"setd", bytes([0xFE]))
        await self._send(player, b"setd", bytes([0x00]))
        # Start powered-down: outputs muted until Spotify actually plays. Without this the
        # LARA can sit in the audio zone silently "on" from the moment it dials in.
        await self._send(player, b"aude", bytes([0, 0]))
        await self.set_volume(mac_str, player.volume)
        # Keep a reference: a bare create_task can be garbage-collected mid-flight, and losing
        # the heartbeat costs us the connection ~17 s later.
        task = asyncio.create_task(self._heartbeat(player))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        if self.on_connect:
            try:
                self.on_connect(player)
            except Exception:
                log.exception("on_connect callback failed")
        self._notify(player, "connect")
        return player

    def _on_stat(self, player: Player, data: bytes):
        """Track mode + elapsed time from the player's STAT frames (feeds the LMS CLI)."""
        if len(data) >= _STAT_LEN:
            f = struct.unpack(_STAT_FMT, data[:_STAT_LEN])
        elif len(data) >= _STAT_LEN_SHORT:
            f = struct.unpack(_STAT_FMT_SHORT, data[:_STAT_LEN_SHORT])
        else:
            if len(data) >= 4:
                tag = ("runt", data[:4])
                if tag not in player._seen_ops:
                    player._seen_ops.add(tag)
                    log.info("LARA %s sends %r STAT frames of only %d bytes — too short to "
                             "read, so its buffer and playing state stay invisible",
                             player.mac, data[:4], len(data))
                else:
                    log.debug("LARA %s runt STAT %r (%d B)", player.mac, data[:4], len(data))
                self._apply_event(player, data[:4])
            return
        player.stat_seq += 1
        player.elapsed = f[13] / 1000.0 if f[13] else float(f[11])
        log.debug("LARA %s STAT %r out_buf=%d/%d in_buf=%d/%d bytes_rx=%d elapsed=%.1f",
                  player.mac, f[0], f[10], f[9], f[5], f[4], f[6], player.elapsed)
        player.buf_size = f[4]
        self._track_progress(player, in_buf=f[5], bytes_rx=f[6])
        self._apply_event(player, f[0])

    def _track_progress(self, player: Player, in_buf: int, bytes_rx: int):
        """Notice — and say out loud — when a 'playing' LARA has stopped fetching audio.

        Reported from the field: the music stops, yet the phone still shows Spotify streaming
        to the zone. It would: Spotify Connect ends at librespot, and the LARA sits downstream
        of that, invisible to the app. Nothing on our side noticed either, because a LARA whose
        fetch has stalled can go on reporting `play` — only these counters give it away, and
        they were DEBUG-only, on a logger whose level cannot be raised from the add-on options.

        Detection only. It deliberately does not act: this firmware is already suspected of
        running itself out of sockets, and asking a struggling unit for another connection is
        how that gets worse. `recover_if_stalled` still handles the case where it admits it
        stopped.
        """
        now = time.monotonic()
        player.in_buf = in_buf
        player.in_buf_at = now
        if player._stat_at:
            player._stat_gap = max(player._stat_gap, now - player._stat_at)
        player._stat_at = now
        if bytes_rx != player.bytes_rx:
            if player._stall_logged:
                log.warning("LARA %s is fetching audio again after %.0fs of silence",
                            player.mac, now - player._rx_at)
                player._stall_logged = False
            player.bytes_rx = bytes_rx
            player._rx_at = now
        elif player._rx_at == 0.0:
            player._rx_at = now

        if player.mode != "play":
            player._in_buf_low, player._stat_gap = None, 0.0
            player._stall_logged = False
            # Arrange for the first line of the next session to come early, not in five minutes.
            player._reported_at = now - PROGRESS_EVERY + FIRST_PROGRESS_AFTER
            return

        stalled = now - player._rx_at
        if stalled >= STALL_AFTER and not player._stall_logged:
            player._stall_logged = True
            log.warning("LARA %s says it is playing but has fetched nothing for %.0fs "
                        "(in_buf=%d B) — the audio has stopped at the radio, not in Spotify",
                        player.mac, stalled, in_buf)
        low = player._in_buf_low
        player._in_buf_low = in_buf if low is None else min(low, in_buf)
        if now - player._reported_at >= PROGRESS_EVERY:
            player._reported_at = now
            log.info("LARA %s playing: %.0f s in, %.1f MB fetched, in_buf=%d B "
                     "(lowest %d B, longest gap between reports %.1f s)",
                     player.mac, player.elapsed, player.bytes_rx / 1_048_576.0, in_buf,
                     player._in_buf_low, player._stat_gap)
            player._in_buf_low, player._stat_gap = None, 0.0

    def _apply_event(self, player: Player, event: bytes):
        mode = _MODE_BY_EVENT.get(event)
        if mode and mode != player.mode:
            player.mode = mode
            log.info("LARA %s %s -> mode=%s", player.mac, event.decode("ascii", "replace"), mode)
            self._notify(player, "mode")

    async def _heartbeat(self, player: Player):
        hb = 0
        while self.players.get(player.mac) is player:
            hb = (hb + 1) & 0xFFFFFFFF
            # Before sending: the previous heartbeat has had 5 s to be acknowledged.
            player.tcp_seen = (time.monotonic(),
                               tcpinfo.read(player.writer.get_extra_info("socket")))
            await self._send(player, b"strm", _strm_body(b"t", replay_gain=hb))
            await asyncio.sleep(5)

    # --- public API ------------------------------------------------------------
    async def push_stream(self, mac: str, mount: str) -> bool:
        """Power the LARA up and tell it to play http://<us>:<icecast_port>/<mount>.

        Parameters below are not free choices — they were found by probing a real LARA
        (fw 3.7.001); every other combination left it in STMc with bytes_received=0:

        * ``server_ip=0`` — **the** fix. A LARA ignores an explicit address here and only
          fetches when told "use the IP of the control connection". Harmless for us: the
          add-on serves Icecast from the same host it runs the SlimProto server on.
        * ``autostart='1'`` (buffer, then start) rather than '3' — this firmware does not
          take the "direct streaming" variants.
        * ``threshold`` in KB must fit the player's input buffer, which it reports as
          131072 B — 200 KB was simply unreachable. It is also the biggest single source
          of latency, so it comes from ``buffer_kb`` (the controller derives it from the
          bitrate). 20 KB underran within seconds; ~1.5 s of audio is the working floor.
        """
        p = self.players.get(mac)
        if not p:
            return False
        # Replacing the URL under a player that is already streaming does not work on this
        # firmware: measured in the field, a radio 68 minutes into /lara_10318e was sent
        # `strm-s` for /all and simply stopped fetching — bytes_received frozen, in_buf from
        # 126 KB to nothing, no sound. A real Slim server terminates the current stream first,
        # and so do we now. Both commands go out back to back on the same connection, in order,
        # so this costs no time and adds no waiting to a path we would rather keep short.
        if p.current_mount is not None and p.current_mount != mount:
            log.info("LARA %s is switching from /%s to /%s — stopping the old stream first",
                     mac, p.current_mount, mount)
            await self._send(p, b"strm", _strm_body(b"q"))
        # Start the stall clock now. It measures the gap since the last byte arrived, and
        # after a long pause that gap is hours old — which is why a freshly switched-on
        # zone used to report 'has fetched nothing for 37269s' in the same second.
        p._rx_at = time.monotonic()
        p._stall_logged = False
        await self.set_power(mac, True)
        path = "/" + mount.lstrip("/")
        host = f"{self.our_ip}:{self.icecast_port}"
        http = (
            f"GET {path} HTTP/1.0\r\nHost: {host}\r\n"
            "Connection: close\r\nAccept: */*\r\n\r\n"
        ).encode()
        body = _strm_body(
            b"s", autostart=b"1", threshold=self.buffer_kb, output_threshold=10,
            server_port=self.icecast_port, server_ip=0,
            http=http,
        )
        await self._send(p, b"strm", body)
        p.current_mount = mount
        p.mode = "play"
        log.info("LARA %s -> play %s", mac, path)
        self._notify(p, "play")
        return True

    async def stop(self, mac: str):
        p = self.players.get(mac)
        if p:
            await self._send(p, b"strm", _strm_body(b"q"))
            p.current_mount = None
            p.mode = "stop"
            p.elapsed = 0.0
            p.title = p.artist = ""   # the track is gone; don't leave it on the display
            self._notify(p, "stop")

    async def pause(self, mac: str, paused: bool = True):
        p = self.players.get(mac)
        if p:
            await self._send(p, b"strm", _strm_body(b"p" if paused else b"u"))
            p.mode = "pause" if paused else "play"
            self._notify(p, "mode")

    async def set_power(self, mac: str, on: bool):
        """LMS-style power: enable/mute the player's outputs. Off = the zone goes dark."""
        p = self.players.get(mac)
        if not p or p.powered == on:
            return
        await self._send(p, b"aude", bytes([1, 1]) if on else bytes([0, 0]))
        p.powered = on
        log.info("LARA %s power=%s", mac, "on" if on else "off")
        self._notify(p, "power")

    async def set_volume(self, mac: str, vol: int):
        p = self.players.get(mac)
        if not p:
            return
        vol = int(max(0, min(100, vol)))
        g = int(vol / 100.0 * 65536)
        await self._send(p, b"audg", struct.pack("!LLBBLL", g, g, 1, 255, g, g))
        p.volume = vol
        self._notify(p, "volume")

    def stream_url(self, mount: str) -> str:
        return f"http://{self.our_ip}:{self.icecast_port}/{mount.lstrip('/')}"
