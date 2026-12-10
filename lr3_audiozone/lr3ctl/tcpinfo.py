"""What the kernel knows about one of our TCP connections to a radio — read, never sent.

When a radio stops answering, the one question nobody could answer from our log was whether
its network stack was still alive: does it still acknowledge what we send (one task of the
firmware died), or has it stopped acknowledging anything (the stack or the whole loop is
stuck)? The kernel keeps exactly that for every socket (Linux TCP_INFO): how long since the
last ACK and the last data from the other side, how much we sent that it never acknowledged,
how often the kernel retransmitted. Reading it costs nothing and sends nothing — the
project's rule for a struggling radio (CLAUDE.md: do less, never more).

Linux only; anywhere else, or on any error, `read()` returns None and callers say nothing.
"""
from __future__ import annotations

import socket
import struct

# struct tcp_info (include/uapi/linux/tcp.h), the stable head of it: 8 bytes of u8, then u32s.
_FMT = "<8B24I"
_SIZE = struct.calcsize(_FMT)        # 104 bytes, up to tcpi_total_retrans
_FIELDS = ("state", "ca_state", "retransmits", "probes", "backoff", "options", "wscale",
           "flags", "rto", "ato", "snd_mss", "rcv_mss", "unacked", "sacked", "lost", "retrans",
           "fackets", "last_data_sent", "last_ack_sent", "last_data_recv", "last_ack_recv",
           "pmtu", "rcv_ssthresh", "rtt", "rttvar", "snd_ssthresh", "snd_cwnd", "advmss",
           "reordering", "rcv_rtt", "rcv_space", "total_retrans")
ESTABLISHED = 1
CLOSE_WAIT = 8      # the other side sent FIN; what it acknowledged before that still counts


def parse(raw: bytes) -> dict | None:
    if not raw or len(raw) < _SIZE:
        return None
    return dict(zip(_FIELDS, struct.unpack_from(_FMT, raw)))


def read(sock) -> dict | None:
    """TCP_INFO of a socket (an asyncio TransportSocket works), or None."""
    opt = getattr(socket, "TCP_INFO", None)
    if sock is None or opt is None:
        return None
    try:
        return parse(sock.getsockopt(socket.IPPROTO_TCP, opt, _SIZE))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def describe(ti: dict | None) -> str:
    """One clause for a log line: the numbers, then what they mean. Empty if nothing known."""
    if not ti:
        return ""
    ack = ti["last_ack_recv"] / 1000
    data = ti["last_data_recv"] / 1000
    nums = (f"last ACK from it {ack:.0f} s ago, last data {data:.0f} s ago, {ti['unacked']} "
            f"segment(s) of ours unacknowledged, {ti['total_retrans']} retransmitted in all")
    if ti["state"] not in (ESTABLISHED, CLOSE_WAIT):
        return f"TCP {nums} (connection already torn down, state {ti['state']})"
    if ti["unacked"] and (ti["backoff"] or ti["retransmits"]):
        meaning = "it no longer acknowledges what we send: its network stack is not answering"
    elif ack < 15 and data > 60:
        meaning = ("its network stack still acknowledges, but the task behind this connection "
                   "has gone quiet")
    elif ti["unacked"]:
        meaning = "not yet retransmitted, so this alone does not tell"
    else:
        meaning = "nothing of ours outstanding, so this alone does not tell"
    return f"TCP {nums} — {meaning}"
