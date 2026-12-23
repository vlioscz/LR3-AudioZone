"""Did the radio reboot, or did it only open a new connection? Its source port says.

A LARA (fw 3.7.001, an lwIP stack) picks the source port of every outgoing TCP connection
from one counter that starts at 49153 when it boots and only ever goes up (wrapping at
65535 back to 49152) — seen in the field as a unit back from a reboot on port 49153. Our
two servers see that counter from both of its connections to us: SlimProto (:3483) and the
LMS CLI (:9595). So, per radio:

* a port **lower than or equal to** the highest one we have seen from it means the counter
  started again, i.e. the radio rebooted (a software reset, a watchdog, a power cut) — the
  same port twice is a reboot too: one boot never hands out a port twice;
* a higher one means the same boot carries on, and the difference is how many connections
  it made in between (the port burning that preceded the freezes at one site).

Why the add-on logs it: a unit that "comes back by itself" after a freeze either rebooted
or only re-opened a socket, and those point at different causes. Until now the answer was
read by hand from the CLI line's port, and the SlimProto side did not log its port at all.
Read-only: nothing here sends anything anywhere. In normal operation it adds no log lines
of its own — it extends the two connect lines that were already there (it speaks up once if
its file in /data cannot be read or written, and for a SlimProto connection that closes
before saying HELO, whose verdict would otherwise be lost).

Traps it handles (each one found in review or by replaying a real log through it):
* Both connections of one reconnect arrive within a second, and the order we accept them
  in need not be the order the radio opened them. A port a few below one seen seconds ago
  is that reordering, not a reboot (and not a second reboot after a real one).
* The highest port is kept in /data, so an add-on restart or update does not blind it — in
  one site's log the add-on restarted 25 times in two months, once while a radio was down.
  What happened while the add-on was not running is not watched, and the verdict says so:
  a radio that rebooted then and has since climbed past the old port looks like one that
  did not, and a long gap could hide a wrap. A clock that is behind after a power cut (no
  RTC), or stepped by NTP later, cannot turn a reboot into a reordering: that window only
  applies to ports this process saw, and runs on monotonic time.
* The counter can wrap at 65535; a lower port that a wrap could explain is reported as
  ambiguous, not as a reboot.
* Only radios are judged. The CLI port also takes other clients, whose operating systems
  pick ports at random; an address counts as a radio once it has said HELO on SlimProto.
* A radio within a handful of connections of a fresh boot could have rebooted and made as
  many again before reaching us; "no reboot" says it cannot be ruled out then.
"""
from __future__ import annotations

import json
import logging
import os
import time

log = logging.getLogger("lr3.ports")

PORT_FIRST = 49152          # lwIP's TCP_LOCAL_PORT_RANGE_START; the first port used is 49153
PORT_LAST = 65535
# If wrapping at 65535 would have reached the new, lower port in this many connections or
# fewer, a lower port may be the counter wrapping rather than a reboot.
WRAP_WINDOW = 512
# A port at most this many below the highest one, seen at most this long after it, is the
# two connections of one reconnect being accepted out of order — not a reboot. A reboot
# cannot fit in that window: the radio takes far longer than that to boot.
REORDER_PORTS = 8
REORDER_SECONDS = 10.0
# The CLI reconnecting this soon after the SlimProto session came back is the same outage,
# so it carries the "after its session dropped" figure too; later, it is unrelated.
SAME_OUTAGE = 60.0
# While the add-on is not running the radios keep dialling it and each refused attempt burns
# a port (~40 an hour measured at one site). A lower port after that long unwatched may be
# the counter wrapping, if it could have burnt through to it at this rate (generous).
UNWATCHED_BURN = 100
TOUCH_EVERY = 3600.0    # a sign of life in the file this often (one small write an hour)
# A reboot the port already called this recently is the one the CLI's boot sign is about.
BOOT_SIGN_SAME = 120.0
FILE_VERSION = 1


def _span(s: float) -> str:
    s = max(0.0, s)
    if s < 120:
        return f"{s:.0f} s"
    if s < 2 * 3600:
        return f"{s / 60:.0f} min"
    if s < 2 * 86400:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.1f} days"


class SourcePorts:
    """Per radio IP: the highest source port seen, and when its session last dropped."""

    def __init__(self, clock=time.time, path: str | None = None, mono=time.monotonic):
        # Wall-clock time for what is kept in `path` (its age must mean something to the next
        # process), monotonic time for what only this process compares: the reorder window
        # must not open or close because the clock was stepped (HA Green has no RTC, so after
        # a power cut it starts behind and NTP steps it later).
        self._clock = clock
        self._mono = mono
        self._top_mono: dict[str, float] = {}   # ip -> when this process saw its highest port
        self._path = path
        self._max: dict[str, tuple[int, float, str]] = {}     # ip -> (port, when, channel)
        self._reboot: dict[str, tuple[int, float, str]] = {}  # ip -> (port, when, channel)
        self._reboot_mono: dict[str, float] = {}   # ip -> when (monotonic) its last reboot was called
        self._conn_at: dict[tuple[str, str], float] = {}      # (ip, channel) -> last connect
        self._dropped: dict[str, float] = {}                  # ip -> SlimProto session end
        self._laras: set[str] = set()                         # ips seen on SlimProto
        self._save_failed = False
        self.on_reboot = None   # callback(ip), set by the controller: counted on the sensor
        # The radios went unwatched from the previous run's last sign of life (`alive` in the
        # file: its clean stop, or its hourly touch() before a crash or power cut) to this
        # start — not to "now": from here on this process watches them itself.
        self._started_mono = mono()     # the start, kept on the monotonic clock: see below
        self._alive = 0.0
        self._touched = mono()
        self._load()

    # --- persistence ---------------------------------------------------------------------
    def _load(self):
        if not self._path:
            return
        try:
            with open(self._path) as f:
                saved = json.load(f)
            if saved.get("v") != FILE_VERSION:
                return
            self._alive = float(saved.get("alive") or 0.0)
            for ip, (port, when, channel) in saved.get("radios", {}).items():
                if isinstance(port, int) and PORT_FIRST < port <= PORT_LAST:
                    self._max[ip] = (port, float(when), str(channel))
                    self._laras.add(ip)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, AttributeError):
            log.info("the radios' last source ports in %s could not be read — the first "
                     "connection of each radio is not compared with the time before this "
                     "start", self._path)

    def close(self):
        """The add-on is stopping: note when, so that the next start knows how long the
        radios went unwatched (an update or restart: seconds, not the days since a radio
        last connected)."""
        self._save()

    def touch(self):
        """Called every loop tick; once an hour it notes that this process is alive, so a
        crash or a power cut (no close()) costs at most an hour of "unwatched" time."""
        if self._mono() - self._touched >= TOUCH_EVERY:
            self._touched = self._mono()
            self._save()

    def _save(self):
        if not self._path:
            return
        try:
            with open(self._path + ".tmp", "w") as f:
                json.dump({"v": FILE_VERSION, "alive": self._clock(), "radios": {
                    ip: list(v) for ip, v in self._max.items() if ip in self._laras}}, f)
            os.replace(self._path + ".tmp", self._path)
        except OSError as e:
            if not self._save_failed:
                self._save_failed = True
                log.info("could not keep the radios' source ports in %s (%s) — after the next "
                         "add-on start a reboot that happened meanwhile goes unnoticed", self._path, e)

    # --- events --------------------------------------------------------------------------
    def dropped(self, ip: str):
        """Its SlimProto session ended (closed, reset, or reaped as silent)."""
        if ip:
            self._dropped[ip] = self._clock()

    def connected(self, ip: str, port: int, channel: str) -> str:
        """Record a new connection; return what it says about the radio, for the log line
        (empty when there is nothing worth saying, e.g. a client not known as a LARA).
        Call it when the connection is accepted, on both servers, so the two are compared
        in the order they arrived."""
        try:
            return self._connected(ip, port, channel)
        except Exception:   # a diagnostic must never cost a radio its session
            log.exception("source-port bookkeeping failed for %s:%s", ip, port)
            return ""

    def confirm(self, ip: str, port: int) -> str:
        """It said HELO on SlimProto, so it is a radio: from now on (and after restarts) its
        ports are judged. Returns the note for an address seen for the first time - one
        already known got its verdict when the connection was accepted. Only a HELO marks a
        radio: a port scanner touching :3483 must not get its random ports judged."""
        try:
            if not ip or ip in self._laras or not isinstance(port, int):
                return ""
            self._laras.add(ip)
            self._save()
            n = port - PORT_FIRST
            booted = (f"; it has made at least {n} connection{'s' if n != 1 else ''} since it "
                      f"last booted" if 0 < n <= PORT_LAST - PORT_FIRST else "")
            return f" — first connection from it seen so far{booted}"
        except Exception:
            log.exception("source-port bookkeeping failed for %s:%s", ip, port)
            return ""

    def boot_sign(self, ip: str, port: int):
        """The radio said, on its CLI connection, that it has just started.

        Right after logging in on the CLI, fw 3.7.001 sends `stop` and its absolute volume
        only on the first login after a (re)start: a flag set at boot and cleared once sent
        (firmware read, 2026-12-22). Site 5: it came with 17 of 23 reboots the source port
        caught, and with 1 of 88 connections the port called "no reboot" — and that one was a
        reboot (default volume 50, its two neighbours rebooted the same minute; it had burnt
        ports against an unreachable HA and climbed past its old maximum). So it confirms a
        reboot even against the port; its absence proves nothing (6 reboots came without it).
        Logged, and counted on the sensor unless the port already counted this one."""
        try:
            if not ip or ip not in self._laras:
                return
            # Monotonic, like the reorder window: HA Green has no RTC, and NTP steps its wall
            # clock exactly when a power cut has rebooted the radios too (review of 0.6.0).
            mnow = self._mono()
            seen = self._reboot_mono.get(ip)
            if seen is not None and mnow - seen <= BOOT_SIGN_SAME:
                log.info("CLI client %s:%s sent `stop` and its volume right after logging in, "
                         "which a LARA does only after a restart — confirms the reboot",
                         ip, port)
                return
            # Dated like the connection it came on when that is the highest port, so that a
            # SlimProto connection from a port just below it reads as "the same boot".
            top = self._max.get(ip)
            when = top[1] if top is not None and top[0] == port else self._clock()
            self._reboot[ip] = (port, when, "CLI")
            self._reboot_mono[ip] = mnow
            log.info("CLI client %s:%s sent `stop` and its volume right after logging in, "
                     "which a LARA does only after a restart — the radio REBOOTED, although "
                     "its source port did not show it", ip, port)
            if self.on_reboot:
                self.on_reboot(ip)
        except Exception:   # a diagnostic must never cost a radio its session
            log.exception("reboot bookkeeping failed for %s:%s", ip, port)

    def _connected(self, ip: str, port: int, channel: str) -> str:
        if not ip or not isinstance(port, int) or not 0 < port <= PORT_LAST:
            return ""
        now = self._clock()
        mnow = self._mono()
        last_here = self._conn_at.get((ip, channel))
        slim_at = self._conn_at.get((ip, "SlimProto"))
        self._conn_at[(ip, channel)] = now
        prev = self._max.get(ip)
        judged = ip in self._laras

        drop = self._dropped.get(ip)
        after_drop = ""
        if drop is not None and (last_here is None or drop > last_here) and (
                channel == "SlimProto" or slim_at is None or drop > slim_at
                or now - slim_at <= SAME_OUTAGE):
            after_drop = f", {_span(now - drop)} after its audio-zone session dropped"

        if prev is None or not judged:
            # Nothing to compare with yet, or not known as a radio (yet): keep the
            # baseline, say nothing - confirm() speaks for a radio's first HELO.
            if prev is None or port > prev[0]:
                self._max[ip] = (port, now, channel)
                self._top_mono[ip] = mnow
            if prev is None and judged:
                self._save()
                return f" — first connection from it seen so far{after_drop}"
            return ""

        top, top_at, top_ch = prev
        # Seen by this process, or only remembered from before this start (/data)? While the
        # add-on was not running, the radio was not watched: refused reconnects burn ~40
        # ports an hour, it may have booted and climbed past `top`, or wrapped. How many
        # connections that could be: the time the add-on was not running (from the previous
        # run's last sign of life to this start) at a generous burn rate.
        watched = ip in self._top_mono
        # This start in wall time, worked out now rather than read at start-up: a box
        # without an RTC starts behind after a power cut and NTP steps it later, and a
        # start time read then would make the outage look shorter than it was (review 4).
        started = now - (mnow - self._started_mono)
        down = 0.0 if watched else max(0.0, started - max(top_at, self._alive))
        burn = down / 3600 * UNWATCHED_BURN
        if (watched and port < top and top - port <= REORDER_PORTS
                and mnow - self._top_mono[ip] <= REORDER_SECONDS):
            # Opened before the connection we happened to accept first; the highest port
            # stays where it is.
            boot = self._reboot.get(ip)
            if boot is not None and boot[1] == top_at:
                return (f" — the same boot as the {top_ch} connection from port {top} "
                        f"{_span(now - top_at)} ago{after_drop}")
            return (f" — no reboot: opened just before the {top_ch} connection from port "
                    f"{top} {_span(now - top_at)} ago{after_drop}")

        if port <= top:
            self._max[ip] = (port, now, channel)
            self._top_mono[ip] = mnow
            self._save()
            # How many connections it would take to get here by wrapping instead of booting.
            to_wrap = (PORT_LAST - top) + (port - PORT_FIRST)
            if to_wrap <= max(WRAP_WINDOW, burn):
                where = "" if watched else " while the add-on was not running"
                return (f" — source port went back from {top} to {port}: the counter may "
                        f"just have wrapped at {PORT_LAST}{where}, so this does not prove a "
                        f"reboot{after_drop}")
            self._reboot[ip] = (port, now, channel)
            self._reboot_mono[ip] = mnow
            if self.on_reboot:
                try:
                    self.on_reboot(ip)
                except Exception:
                    log.exception("counting the reboot of %s failed", ip)
            moved = (f"source port {port} again, as on its {top_ch} connection "
                     f"{_span(now - top_at)} ago" if port == top else
                     f"source port went back from {top} to {port}")
            return f" — {moved}: the radio REBOOTED (not just a new connection){after_drop}"

        self._max[ip] = (port, now, channel)
        self._top_mono[ip] = mnow
        self._save()
        boot = self._reboot.get(ip)
        if boot is not None and (last_here is None or boot[1] > last_here):
            # The reboot was already seen on the other connection; this is the same boot,
            # not evidence of a radio that carried on without one.
            b_port, b_at, b_ch = boot
            return (f" — the same boot as the {b_ch} connection from port {b_port} "
                    f"{_span(now - b_at)} ago{after_drop}")
        used = port - top
        tail = (f", {used} source port{'s' if used != 1 else ''} used since its {top_ch} "
                f"connection {_span(now - top_at)} ago")
        # Had it rebooted since `top`, it would now be at PORT_FIRST + the connections made
        # since that boot. A reboot hides only if it could have made `since_boot` of them
        # before reaching us: a handful at most while we watch (its first connections after
        # a boot are to us), the burn of the unwatched time otherwise.
        since_boot = port - PORT_FIRST
        if since_boot <= REORDER_PORTS:
            return (f" — no reboot seen{tail} (it is so close to a fresh boot that one "
                    f"cannot be ruled out){after_drop}")
        if not watched and since_boot <= REORDER_PORTS + burn:
            return (f" — no reboot seen{tail}; the add-on was not running for "
                    f"{_span(down)} of that, enough for a reboot then to hide{after_drop}")
        if after_drop:
            return f" — no reboot, only a new connection{tail}{after_drop}"
        return f" — no reboot{tail}"
