"""SlimProto (Squeezebox) server — the way we drive a LARA's audio zone.

Drives a SlimProto player (LARA with "Audio zone function" enabled + slim-server IP = us)
to fetch + play our Icecast MP3 mount, with play/stop/power/volume control. Byte layouts
verified against squeezelite + music-assistant/aioslimproto AND a real LARA (fw 3.7.001).

The player fetches audio DIRECTLY from server_ip:server_port (our Icecast), not proxied.

Power: SlimProto has no "power" opcode — LMS powers a player down by muting its outputs
(`aude 0 0`) after stopping the stream, and tells the UI over the CLI (`<mac> power 0`).
`set_power()` keeps that state for the CLI (`lmscli.py` mirrors it), but since 0.6.0 it
sends nothing: fw 3.7.001 knows only `strm` and `audg` (firmware read, 2026-12-22), so `aude`
did nothing — except that, landing in the same TCP segment as the `strm-s` behind it, it
could make the radio drop that `strm-s` (it executes only the first command of a segment).
The silence after a zone ends is `strm-q`'s doing. See `_send()` for the spacing.
"""
from __future__ import annotations

import asyncio
import collections
import json
import logging
import os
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
# A LARA (fw 3.7.001) runs only the FIRST command of whatever one TCP packet brings and drops
# the rest without a word: 7 of 7 pairs sent in one packet on a real unit (2026-12-22), while
# 12 of 12 sent as two packets were both obeyed (in the firmware: no loop over the frames,
# FUN_0003dea4/FUN_0003db30). The kernel may merge writes that follow each other closely, even
# with TCP_NODELAY, so every frame to a radio leaves at least this long after the previous one.
FRAME_GAP = 0.05
# `audg` old_gain, the LMS 0-128 scale, one entry per 5 % — the radio looks the value up in
# exactly this table. Up to 0.5.16 we sent 0-65536, so anything from 1 % up meant 100 %.
_OLD_GAIN = (0, 2, 5, 8, 12, 16, 22, 27, 33, 39, 46, 53, 60, 68, 75, 84, 92, 101, 110, 119, 128)
# What a LARA is set to after a restart. Stands in for a level we have never been told.
DEFAULT_VOLUME = 50
# A volume of 0 this soon after a push is the radio's real level, not its mute button.
ENTRY_REPORT = 3.0
# The STMf that answers our own strm-q arrives at once. One later than this is the radio's own
# news — and a radio that was already stopped may not answer the strm-q at all, so an excuse
# kept for ever would swallow its next real stop (0.6.0 review).
FLUSH_ANSWER = 5.0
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
        # The radio's own volume in %, or None until it has told us. It reports it when it enters
        # the zone from another source and after a restart — not when it was in the zone already,
        # which is why the last known value is also kept on disk (SlimProtoServer).
        self.volume: int | None = None
        self.muted = False          # its mute button; `volume` then holds the level under it
        self.pushed_at = -1e9       # when we last sent it a stream
        # When we sent strm-q before a start, while its STMf is still to come; None otherwise.
        self._flush_due: float | None = None
        # When bytes_rx last went UP — real audio arriving, as opposed to `_rx_at`, which a push
        # also resets. Says whether a radio restarted for silence has fetched since (0.6.0).
        self.flowed_at = -1e9
        self._outbox: collections.deque = collections.deque()   # frames waiting for FRAME_GAP
        self._sent_at = -1e9
        self._flush_timer: asyncio.TimerHandle | None = None
        # Who ended the session: "radio" (it closed or reset it), "silence" (we closed it
        # after SESSION_SILENCE without a word) or "bye". Said by the liveness probe, because
        # the two failures look different: a radio that has gone deaf ends the session
        # itself ~20 s after it last heard us; a frozen one just goes quiet.
        self.ended_by = ""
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

    @property
    def shown_volume(self) -> int:
        """The level to report to anyone who asks: what is heard, so 0 while muted."""
        return 0 if self.muted or self.volume is None else self.volume

    def has_codec(self, name: str) -> bool:
        return name.lower() in self.caps.lower()


class SlimProtoServer:
    def __init__(self, our_ip: str, icecast_port: int = 8121, buffer_kb: int = 36,
                 on_connect=None, on_disconnect=None, on_state=None,
                 ports_file: str | None = None, volumes_file: str | None = None):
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
        # Each radio's last known volume, by MAC. A radio that stayed in the audio zone while the
        # add-on restarted does not report it again, and its buttons only send +5/-5.
        self._volumes_file = volumes_file
        self._volumes: dict[str, int] = self._load_volumes()
        self._volumes_save_failed = False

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
        """Queue one command. It leaves at once, or FRAME_GAP after the previous one.

        Returns without waiting for that: the frames are tiny, and holding the caller up would
        start the radios of a group one gap after another instead of together.
        """
        player._outbox.append(_frame(command, payload))
        if player._flush_timer is None:
            self._flush(player)

    def _flush(self, player: Player):
        player._flush_timer = None
        if not player._outbox:
            return
        wait = player._sent_at + FRAME_GAP - time.monotonic()
        if wait <= 0:
            try:
                player.writer.write(player._outbox.popleft())
            except Exception:
                pass
            player._sent_at = time.monotonic()
            wait = FRAME_GAP
        if player._outbox:
            player._flush_timer = asyncio.get_running_loop().call_later(wait, self._flush, player)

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
                    if player:
                        player.ended_by = "bye"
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
            if player:
                player.ended_by = "silence"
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
            if player:
                player.ended_by = "radio"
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
        player.volume = self._volumes.get(mac_str)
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
        # The usual LMS greeting. fw 3.7.001 knows neither `vers` nor `setd` (its SETD with
        # the radio's name is sent unprompted, not in answer) and what holds the connection is
        # the `strm-t` heartbeat below (the radio drops a session after 20 s without one).
        # Kept because they are harmless and other SlimProto firmware expects them.
        # Since 0.6.0 no `aude` (unknown to this firmware) and no `audg`: the radio keeps its
        # own volume, and one sent here would set a radio reconnecting mid-zone to our default.
        await self._send(player, b"vers", b"7.9")
        await self._send(player, b"setd", bytes([0xFE]))
        await self._send(player, b"setd", bytes([0x00]))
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
        if bytes_rx > player.bytes_rx:
            player.flowed_at = now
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
        if event == b"STMs":
            player._flush_due = None
        elif (event == b"STMf" and player._flush_due is not None
              and time.monotonic() - player._flush_due < FLUSH_ANSWER):
            # The answer to the strm-q we put before a start, not news: the new stream is on its
            # way. Taking it for "stopped" would hide a start that never fetches from the stall
            # check, and have a slow one (a low bitrate fills the 64 KB in over 15 s) pushed
            # again and again by the underrun recovery, never getting to play.
            player._flush_due = None
            return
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
        # and so do we now.
        #
        # Since 0.6.0 before every start, not only on a switch. The radio opens the new stream
        # only once its audio zone counts as stopped, and leaving the zone for its own station
        # does not count: on a real unit (2026-12-22) `strm-s` after that was accepted and then
        # nothing was fetched for over 90 s, until a `strm-q` released it within 0.2 s. It does
        # not touch a station that is playing.
        #
        # And on the recovery path too, without exception (0.6.0 review, live radio 2026-12-23):
        # after an underrun the radio may already be fetching again on its old connection when
        # the source comes back, and a `strm-s` into that left it "playing" with in_buf=0 and
        # nothing fetched until Spotify was paused — the zombie state. A radio that is really
        # stopped may not answer this strm-q with STMf; FLUSH_ANSWER keeps that harmless.
        if p.current_mount is not None and p.current_mount != mount:
            log.info("LARA %s is switching from /%s to /%s — stopping the old stream first",
                     mac, p.current_mount, mount)
        await self._send(p, b"strm", _strm_body(b"q"))
        p._flush_due = time.monotonic()
        # Start the stall clock now. It measures the gap since the last byte arrived, and
        # after a long pause that gap is hours old — which is why a freshly switched-on
        # zone used to report 'has fetched nothing for 37269s' in the same second.
        p._rx_at = time.monotonic()
        p._stall_logged = False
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
        await self.set_power(mac, True)
        p.pushed_at = time.monotonic()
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
        """LMS-style power state, as the CLI reports it (`power ?`, status).

        Sends nothing since 0.6.0: LMS would send `aude`, but fw 3.7.001 does not know it, and
        sent right before `strm-s` it could cost us that `strm-s` (see FRAME_GAP). What silences
        a radio when its zone ends is `strm-q`.
        """
        p = self.players.get(mac)
        if not p or p.powered == on:
            return
        p.powered = on
        log.info("LARA %s power=%s", mac, "on" if on else "off")
        self._notify(p, "power")

    async def set_volume(self, mac: str, vol: int):
        """Set the radio's own volume (0–100). Only ever in answer to its volume buttons.

        fw 3.7.001 reads only the *old-style* gain (the first field, LMS's 0–128 scale, looked
        up in its own table) and from the new-style field only whether it is 0 (= mute). Until
        0.6.0 we sent 0–65536 in both, so anything from 1 % up meant 100 % — which is why
        `audg` looked as if it did nothing. The radio takes `audg` only in the audio zone
        (after `strm-s`) and answers nothing, so there is no echo to loop on. Its steps are 5 %.
        """
        p = self.players.get(mac)
        if not p:
            return
        vol = int(max(0, min(100, vol)))
        # old_gain is the one this firmware reads; new_gain (16.16) only as "zero = mute".
        old = _OLD_GAIN[(vol + 2) // 5]
        new = int(vol / 100.0 * 65536)
        await self._send(p, b"audg", struct.pack("!LLBBLL", old, old, 1, 255, new, new))
        self._know_volume(p, vol)
        self._notify(p, "volume")

    async def step_volume(self, mac: str, step: int) -> int | None:
        """The radio's + or - button. In the zone it changes nothing by itself: it asks us."""
        p = self.players.get(mac)
        if not p:
            return None
        base = DEFAULT_VOLUME if p.volume is None else p.volume
        # While muted either button only unmutes, as on the radio's own stations.
        vol = base if p.muted else max(0, min(100, base + step))
        await self.set_volume(mac, vol)
        return vol

    def volume_reported(self, mac: str, vol: int, on_login: bool = False):
        """The radio said how loud it is. Never answered: an `audg` back would undo a mute.

        After a reboot this can arrive before the radio's HELO (its two connections race), so
        there may be no Player yet. It must not be lost then: the HELO would bring back the level
        from before the reboot, and the next button press would jump to it.
        """
        vol = max(0, min(100, vol))
        p = self.players.get(mac)
        if p is None:
            self._save_volume(mac, vol)
            return
        entry = on_login or time.monotonic() - p.pushed_at < ENTRY_REPORT
        if vol == 0 and not entry:
            p.muted = True          # its mute button; the level underneath has not changed
        else:
            self._know_volume(p, vol)

    def _know_volume(self, p: Player, vol: int):
        p.volume, p.muted = vol, False
        self._save_volume(p.mac, vol)

    def _save_volume(self, mac: str, vol: int):
        if self._volumes.get(mac) == vol:
            return
        self._volumes[mac] = vol
        if not self._volumes_file:
            return
        try:
            with open(self._volumes_file + ".tmp", "w") as f:
                json.dump(self._volumes, f)
            os.replace(self._volumes_file + ".tmp", self._volumes_file)
            self._volumes_save_failed = False
        except OSError as e:
            if not self._volumes_save_failed:
                self._volumes_save_failed = True
                log.warning("cannot save %s (%s) — after the next add-on start the volume "
                            "buttons of a radio may start from %d %%",
                            self._volumes_file, e, DEFAULT_VOLUME)

    def _load_volumes(self) -> dict[str, int]:
        if not self._volumes_file:
            return {}
        try:
            with open(self._volumes_file) as f:
                return {str(m): max(0, min(100, int(v))) for m, v in json.load(f).items()}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError, TypeError, AttributeError) as e:
            log.warning("cannot read %s (%s) — starting without the saved volumes",
                        self._volumes_file, e)
            return {}

    def stream_url(self, mount: str) -> str:
        return f"http://{self.our_ip}:{self.icecast_port}/{mount.lstrip('/')}"
