# LR3 AudioZone — project context

Hand-off / working context for this repo. (Claude Code loads this automatically.)
Human-facing usage docs are in `README.md`; this file is the technical state + decisions.

## What this is

A **Home Assistant add-on** that turns **Spotify Connect into audio on ELKO EP "LARA" radios**.
Spotify goes in (librespot → Liquidsoap → Icecast MP3 mount `/default`); the add-on is also a
minimal **Slim server** — **SlimProto** on TCP 3483 (audio transport) plus an **LMS CLI** on TCP
9595 (the LARA's control/display channel) — that discovers LARAs and, when Spotify is playing,
pushes them (`strm`) to fetch+play the mount, activating the LARA "audio zone". When Spotify
goes idle the add-on stops the stream and powers the LARA back down.

**There is no fallback radio.** The mount carries Spotify or silence; the LARA is in the zone
only while Spotify actually plays. (Removed in 0.2.0 — the fallback-radio/preset approach was
the LR3-Stream-era workaround.)

Split off from **LR3-Stream** (https://github.com/vlioscz/LR3-stream-addon), which kept just the
stable stream + Spotify Connect. This repo owns everything about **driving LARA via the Slim server**.

- Repo: https://github.com/vlioscz/LR3-AudioZone (public). Add-on folder: `lr3_audiozone/`.
- Target HW: **HA Green / arm64** (also amd64). Default port **8121**, SlimProto **3483**.
- Owner communicates in **Czech**; keep replies in Czech.

## Current status

- ✅ **Validated on a real LARA** (fw **3.7.001**, MAC 00:0A:59:F2:23:1C, CSModel=squeezeslave):
  the SlimProto **HELO gate PASSED** — LARA connects to :3483, advertises **`mp3`** (+wma), and a
  pushed `strm-s` switched it to the "Audio zóna" source. So the existing Icecast **MP3** stack
  works directly (no FLAC/PCM mount needed).
- ✅ **Audio proven on the real LARA** (2026-07-27): 60 s of continuous playback, zero underruns,
  and a clean stop. Getting there needed `server_ip=0` in `strm-s` (see the table below) — that
  single field is why the zone used to switch on but stay silent.
- ✅ **The LARA really does use the LMS CLI on :9595** — it logs in, polls, and reports its own
  volume there. Serving it is not optional if you want its display/buttons to behave.
- ✅ **In daily production use since 0.3.x** at three installations, two of them with three
  radios. Everything below ("what has not run on hardware") is long since obsolete: the whole
  Spotify-driven loop, multi-radio, groups and the idle→off machine all run in the field.
- **Current version 0.6.0 (released 2026-12-23).** It merges two parallel
  drafts of the firmware handover #2–#6 (0.5.17 in the main checkout, 0.6.0 in a worktree), so
  0.5.17 was never released. In it: the volume scale and the radio's + / − buttons (see
  "Volume"); `strm-q` before every start; every frame to a radio ≥ 50 ms after the previous one
  and no `aude` (the radio runs only the first command of a packet); the probe line tells a deaf
  radio from a frozen one; the CLI's "stop + volume right after login" counts as a reboot;
  `buffer_seconds` has no effect and no longer moves `rate_target`. Volume, buttons, `strm-q`
  and packets were checked on a real test radio (see "Live test radio").
  Added 2026-12-23 from handover #8 (owner: "work it in, then check, test and release" —
  code by the add-on session, check and live test by the live-test session, commit only after
  its report): **A** `strm-q` before the underrun recovery's start too; **B** a radio that
  says it plays but has fetched nothing for 30 s while its mount's source runs is started once
  more (`restart_if_silent`); **C** `stop_station_first` — Stop the radio's own station over
  :61695 before a fresh zone start. Details under "Why it happens", "The zombie state" and
  "Device facts".
  **Live-radio result before release** (live-test session, 2026-12-23, code from this
  checkout): start over a playing station 8/8 (Stop sent each time, sound after 4.1–4.2 s
  against 3.8–4.0 s without); 75 station → zone switches in a row with **no deaf radio**
  (before: deaf after 28 and 18); source stalled 10–60 s → sound back by itself 9/9 (before:
  0/5 from 15 s); underruns 6.5–9 s 12/12; radio ↔ group 19/19; option off 3/3, nothing sent;
  the 0.3 s after Stop is enough; all 7 test suites on Windows and in a container.
  **Known exceptions, unchanged:** a `stop` within `STOP_ECHO_GRACE` (6 s) after our OWN zone
  switch-off is taken for the echo of our `strm-q` (one stop-button test of 8 hit exactly that,
  as in 0.5.x); and the opposite direction — a person starting a station over a PLAYING zone —
  loses memory just the same (measured afterwards: deaf after 13, 8, 12, 19 switches; with Stop
  first 91 in a row fine), which the add-on does not cause and cannot prevent (README: "press
  Stop before every switch").
- **0.5.16** (raspotify 0.48.2 → 0.48.4 = librespot 0.8.0-99b6088: picking a
  song in a playlist no longer plays the first one, librespot #1795; flags and the onevent
  hook unchanged, only `--enable-device-auth` added, and the `Loading <…>` log line gained
  `from <artists>`. **Still open:** ~1.3 % of songs stop mid-way and are skipped —
  `Skipping to next track, unable to get next packet … Deadline expired` (a stalled CDN range
  request never re-requested; site 5: 30 in 2 277 loads). Fix only in librespot PR #1791,
  unmerged and unreviewed as of 2026-12-22; owner's decision: wait for it in raspotify, no
  own librespot build — the image is built on each customer's HA Green, a Rust build there
  is not an option, and own binaries of unmerged code are ours to maintain.
  0.5.15 radio health: probe on :80 only, the kernel's TCP state of a
  failing radio in the log, drop/reboot counters on the sensors; 0.5.14 source port + reboot
  verdict on every connect line, `stream_watch` quiet about a dead address; 0.5.13 `stream_watch` diagnostic; 0.5.12 no leaked-password defaults;
  0.5.11 groups of one/all/overlapping radios; 0.5.10 a zone starts only on `playing`; 0.5.9 rate_match clean-up; 0.5.8 added
  `sensor.lr3_audiozone`).
- **Passwords (0.5.12).** The Supervisor's `app_pwned` check (daily) hashes every `password`
  option and looks it up in Have I Been Pwned; non-empty only. Our defaults were `changeme`
  (1.35 M breaches) and `elkoep` (864), so HA reported "insecure secrets" — and its offered
  fix is EXECUTE_STOP, i.e. stopping the add-on (never recommend it). Now both default to ""
  (`password?`): run.sh makes a random 36-hex `source_password` per start when empty and
  exports it as `LR3_SOURCE_PASSWORD` (Icecast config, controller, pacer, Liquidsoap all use
  it; verified in the image: admin 200 with it, 401 with `changeme`, pacer connected); an
  empty `lara_password` means the factory `elkoep`, used only by `park_on_zone_off`. Saved
  options survive updates, so existing installs must clear the two fields once. 0.5.0 replaced Liquidsoap in the zone path with `pacer.py` to
  fix the growing lag — **confirmed in the field 2026-10-10** (third-party install: backlog
  ±5 B/s, radio buffer 108–110 KB for hours, a 2 h 41 min session with no dropout, one push
  per room change). 0.5.1 makes the HA sensors actually appear (s6 token, see that section).
  0.5.2 fixed the pacer losing ~0.4 % to its rate changes (the "+600 ppm" puzzle).
  Sensors confirmed in the field on 0.5.1. Single-unit freezes are a site matter
  (see "Unit freezes" below), not an open add-on issue.

## Repo layout

```
lr3_audiozone/
  config.yaml        add-on manifest + options (port, zone_name, idle_timeout, cli_*, lara_*)
  build.yaml         arm64/amd64 Debian base images
  Dockerfile         apt: icecast2 liquidsoap ffmpeg jq dbus avahi-daemon python3
                     + librespot from the raspotify .deb; COPY lr3ctl -> /opt/lr3ctl
  run.sh             PID 1: dbus+avahi, Icecast, the controller; writes the librespot
                     --onevent hook. Liquidsoap is started by the controller, per zone.
  icecast.xml.tpl    Icecast config template
  radio.liq.tpl      Liquidsoap: librespot (Spotify) -> silence. Nothing else.
  translations/      config UI labels (cs, en)
  lr3ctl/            the controller (Python, stdlib only)
    controller.py    zones (one per radio + group), pipeline supervision, the on/off machine,
                     rate steering (update_rates), HA sensors (sensor.lr3_lara_<mac6>)
    pacer.py         one zone's audio when rate_match is on: librespot -> paced PCM -> ffmpeg
                     -> Icecast SOURCE. The clock of the zone. (Liquidsoap only with it off.)
    slimproto.py     SlimProto server :3483 — strm/aude/audg, STAT parsing
    lmscli.py        LMS CLI server :9595 — the LARA's control/display channel
    srcport.py       source port per radio -> "rebooted or only reconnected" (0.5.14)
    tcpinfo.py       Linux TCP_INFO of a radio's connection, read not sent (0.5.15)
    streamwatch.py   stream_watch diagnostic: download stations from HA, log pauses (0.5.13)
    discovery.py     UDP broadcast + the TCP /24 sweep that actually finds them
    elkoproto.py     ELKO 61695 protocol (obfuscation, builders, parsers)
    laradev.py       one LARA over 61695 — `park_on_radio()` on zone-off
```

## Zones — one Spotify device per radio

Since 0.3.0 the add-on is **multi-radio**. At start-up `controller.py` sweeps the LAN
(`discovery.find_radios`), reads each LARA's own name, and brings up **one pipeline per radio**:
its own librespot (→ its own Spotify Connect device), Liquidsoap and Icecast mount.

| radios found | Spotify devices |
|---|---|
| 0 | one, named `zone_name` — drives whatever dials in later (discovery may be blocked) |
| 1 | just that radio (a group device would be a second name for the same speaker) |
| ≥2 | one per radio **plus** `group_name` ("LARA All") feeding all of them |

Mounts: `lara_<last 6 MAC hex>` per radio, `all` for the group, `default` for the no-radio
fallback. Device names come from the radio's config, optionally prefixed "LARA "
(`lara_name_prefix`; never doubled if the name already starts with LARA). Duplicate names get a
MAC tail. `Controller.render_liq()` fills `radio.liq.tpl` per zone — **`run.sh` no longer starts
Liquidsoap**, the controller owns those processes and restarts any that die (`supervise_zones`).

**Custom groups (`groups`)** sit between the per-radio zones and "LARA All". Since **0.5.11**
a group may hold one radio, all radios, or the same radios as another group — a second name
for the same speakers is what a relay automation on the per-radio sensor needs to tell "terrace,
seating" from "terrace, everything" (`docs/rele-podle-zony.md`). Owner's decision 2026-10-16,
reversing 2026-10-08's "keep it out, the colleague forks it": the colleague never forked, his
"ALL Terasa"/"ALL Auta" (all three radios) were skipped at every start, and nobody who does not
configure such groups notices anything. Groups are sorted smallest first (stable) so a
smaller group wins a shared radio regardless of config order (mounts stay `grpN` by config
index). Refused (new): a name another device has (own device, `group_name` with 2+ radios, an
earlier group; case-insensitive). A missing member is still only warned about and the group is
built from the radios found, if at least two of a multi-radio group are (as before); member names also match without diacritics. Each
group costs a librespot + pacer + ffmpeg, running all the time. `_pro-kolegu/vlastni-verze-skupiny.md` (untracked fork notes) is obsolete.

**The device set is fixed at start-up** (deliberate — the alternative churns processes). A radio
that only turns up later on SlimProto is added to the inventory and follows the group zone, but
gets no device of its own until the add-on restarts; the log says so.

## How routing works

`controller.py` `tick()`s every second. The per-zone Spotify-active flag comes from
`librespot --onevent` writing `/tmp/spotify_state_<mount>`. For each radio, `zone_for()` walks
the zones — **specific zones first, group last** — and takes the first active one that covers it,
so playing to a radio's own device pulls it out of a group session without touching the others.
A LARA that dials in on :3483 is **added to the inventory even if the scan never saw it**
(`on_slim_connect`), so the add-on works on networks that eat broadcasts.

- Spotify active → `slim.push_stream(mac, "default")`: `strm-s` to
  `http://<our_ip>:<port>/default` (preceded by `strm-q`, see "Switching a playing radio"). Until 0.5.16
  also `aude 1 1` and an `audg`; this firmware does not know `aude`, and the `audg` set the
  radio to full volume (see "Volume").
- Spotify idle for `idle_timeout` s → `zone_off()`: `strm-q` (power off is state only), and — **only if
  `park_on_zone_off` is on, which it is not by default since 0.3.6** — `select_source(RADIO)`
  + `stop` over 61695 (`laradev.park_on_radio`). SlimProto alone only **mutes**, so the unit
  stays lit showing a dead audio zone; parking it on the station list is what a person walking
  up to the radio expects. That was the default until 0.3.6 and it is now opt-in, because it
  is the only thing we do that no Slim server does and it sits inside the sequence before two
  customer radios froze (see below). 61695 is also the **only** authenticated path we use
  (`lara_username`/`lara_password`); discovery, SlimProto and the CLI are unauthenticated.

## Unit freezes — a site matter until proven otherwise

Since the add-on drives them, individual LARAs at one site have wedged hard enough to need a
power cycle (from 2026-08). **Per-unit faults are investigated by that site's own session**
(private site folder, outside this repo) and are not tracked here. The add-on gets involved
only once a fault is **confirmed on several units and the add-on can fix it**; a fault of one
unit goes to ELKO as a ticket from the site. The firmware analysis may explain the mechanism.

What the add-on took from them, and keeps:
- The radios had run a year without a freeze with **"Audio zone function" off**, i.e. with
  their SlimProto client never running. "It worked before" is no evidence about our traffic.
- A wedging unit has been seen burning outbound source ports (~640 in two hours) and closing
  its SlimProto socket while its CLI socket stays ESTABLISHED — one task dies, the box wedges.
- So: **never answer it with retries, shorter cooldowns or more recovery**, and do not write
  to :61695 (`park_on_zone_off` is off by default since 0.3.6). Since 0.3.8 a radio whose last
  word was STMu is not pushed again until it sends another STAT (`Player.stat_seq` vs
  `Controller._stall_seq`). Since 0.4.2 every session drop is followed by a liveness probe
  (5/30/120 s), so the log itself says whether the unit was still alive — since 0.5.15 on :80
  only: in 40 probes at site 5 :61695 never once answered differently. What still touches
  :61695: the discovery sweep once per add-on start, `park_on_zone_off` if someone turns
  it on, and since 0.6.0 `stop_station_first` (on by default, owner's decision 2026-12-23):
  before a zone **really switches on** (no `target` yet — not on a mount switch, not on a
  recovery), one unauthenticated status query `FF FB FB CC 00 00` and, only if the answer says
  "own stations" (byte 1 = 0) and playing/loading/connecting (byte 5 = 1–3), one Stop
  `FF FB FB CC 04 00`. New connection per command, `STATION_TIMEOUT` 0.35 s each, one try,
  then the zone starts regardless (≤ ~1 s, in its own task — the loop and a group's other
  radios never wait). **Never any other command there**: "next station" (0x0A) froze a radio
  solid on the first try. `station_command` refuses anything but 0x00 and 0x04.
- The firmware read (2026-12-22) splits the failures into two kinds seen on several units — a
  radio that goes **deaf** (ends the session itself, back by itself in ~29 min) and one that
  **freezes** (silent, power cycle) — and since 0.6.0 the probe line names which (see
  "Device facts"). Still words only.
- Since 0.5.15 the log says **whether a failing radio still acknowledges at TCP level**
  (`tcpinfo.py`, Linux TCP_INFO, read from the kernel, nothing sent): on the "disconnected"
  line when the radio ends the session itself (every ~29-minute outage at site 5 began that
  way, never with our 90 s reaper), on the reaper's line, and on each liveness probe for the
  radio's still-open CLI connection. "its network stack is not answering" (our segments
  unacknowledged and retransmitted) vs "still acknowledges, but the task … has gone quiet".
  And each `sensor.lr3_lara_*` carries `drops`, `reboots`, `last_drop`, `last_reboot`,
  `counted_since` (`/data/radio_events.json`) — the recorder keeps their history when the
  HA log has rolled over. Reboots counted are srcport.py's REBOOTED verdicts, which include
  breakers and saved settings, not only crashes.
- Since 0.5.14 the log also says whether a radio that came back **rebooted or only
  reconnected** (`srcport.py`, asked for by the firmware analysis, 2026-12-02). Its TCP stack
  takes every source port from one counter that restarts at 49153 on boot and only climbs
  (wraps at 65535), so both connect lines — `LARA connected: … from <ip>:<port> — …` and
  `CLI client connected: (<ip>, <port>) — …` — compare the port with the highest one seen
  from that IP on either server: **lower or equal** = `the radio REBOOTED` (one boot never
  repeats a port: 10-24 and 10-26 at site 5 came back on the 49153 they already had),
  higher = `no reboot`, with the ports used in between and, for that outage only, the time
  since the SlimProto session dropped. Details that four review rounds forced, keep them:
  - Both servers judge at **accept** (the HELO line only prints it; a known radio that
    closes before HELO gets its own `closed … before saying HELO` line). A port ≤ 8 below
    one accepted ≤ 10 s earlier *by this process*, on **monotonic** time, is the two
    connections of one reconnect out of order (HA Green has no RTC; its wall clock starts
    behind after a power cut and NTP steps it).
  - Only an IP that said **HELO** is a radio (`confirm()`); a scanner touching :3483 is not.
  - The highest port per radio is kept in `/data/source_ports.json` with `alive`, the last
    sign of life of the process (every save, `close()` at shutdown, `touch()` hourly from the
    loop — so a crash or power cut costs at most an hour). Site 5's log: 25 add-on restarts
    in two months, one while a radio was down — without the file that reboot was invisible.
    The time the add-on was not running (`alive` → this process's start, NOT → now: round 3
    caught that; the start is worked out on corrected time, `now − (mono − start_mono)`, round 4)
    is not watched: a higher port then says a reboot could hide if the radio
    could have burnt that many (100/h assumed), and a lower one may be a wrap; within 8
    connections of a fresh boot "no reboot" says it cannot be ruled out.
  - Replaying site 5's log (scratchpad harness, not in the repo) called all 15 known
    reboots right and showed both kinds of "came back after ~29 min": 10-03 a reboot, 11-11
    not (+452 ports in 16 days). Read-only; no new log lines in normal operation.

## ⚠️ The underruns are a constant source-clock deficit, ~1640 ppm (2026-09-30)

Measured from the `playing:` progress lines 0.3.8 added, on a third-party 3-radio install
(172.16.0.x, not one of our sites). The LARA's input buffer **drains linearly** the whole time
it plays:

```
12:18:17  306 s in,  6.8 MB fetched, in_buf=49696 B
12:23:17  619 s in, 13.7 MB fetched, in_buf=38104 B   -38.6 B/s
12:28:17  931 s in, 20.5 MB fetched, in_buf=25912 B   -40.6 B/s
12:33:17 1244 s in, 27.4 MB fetched, in_buf=14432 B   -38.3 B/s
12:38:17 1556 s in, 34.3 MB fetched, in_buf= 2344 B   -40.3 B/s
12:39:01  STMu -> mode=stop
```

**All three radios drain at the same ~39 B/s (1570–1850 ppm, mean ~1640).** Three independent
crystals would not agree to within a few percent of each other, so this is **our source running
slow**, not the players: at 192 kbps we owe 24000 B/s and deliver about 23961.

Consequences, and they matter:

- A 64 KB buffer empties in **~28 min**, which is exactly the observed underrun cadence and
  exactly site 5's "54 underruns in a month, not tied to track boundaries".
- **Raising `buffer_seconds` does not fix this — it only lengthens the cycle** (4 s ≈ 42 min).
  That was the advice given after the 2026-09-23 freeze and it is a palliative, not a cure.
- **Not Liquidsoap's clock** — that was the first theory and it is wrong. `src/clock.ml` sleeps
  to an *absolute* deadline (`t0 + frame_duration*ticks - time()`), so a late wake-up is paid
  back by the next one and error cannot accumulate. Two unrelated hosts also cannot agree on
  the same 39 B/s; one firmware can.
- **Reported fixed in the field on 2026-10-02** ("problém s bufferem se zdá být vyřešen") after
  0.4.1 went on the third-party 3-radio install. Not yet confirmed from a log: the proof is the
  `playing:` lines holding `in_buf` level across half an hour, and that log has not been read.
- **Fixed in 0.4.0 by moving the output to 48 kHz** (`samplerate`, default 48000). At 48 kHz an
  MP3 frame is exactly `144*bitrate/48000` bytes (576 at 192 kbps) with no padding bit, and
  48 kHz is what a standard 12.288 MHz audio crystal divides down to exactly, while 44.1 kHz
  needs 11.2896 MHz. Either mechanism predicts the same fix. **Confirm from the field before
  believing it**: the `playing:` lines show `in_buf` directly, so a flat `in_buf` over half an
  hour is the proof, and a still-falling one means the theory was wrong.
- ⚠️ `input.external.rawaudio` must keep `samplerate=44100` explicitly — librespot always emits
  44100 and that parameter defaults to the *frame* rate, so without it the PCM is read 8.8 %
  too fast.
- ✅ **48 kHz CONFIRMED on hardware (2026-10-04).** Third-party 3-radio install, same log,
  before and after:

  ```
  09-30 (44.1 kHz)  in_buf 49616 → 37648 → 25840 → 14128 → 2264   -39 B/s, STMu x13 that day
  10-03 (48 kHz)    in_buf 62400 → 85312 → 108224 → 130312 → ... → 126972 over 75 min
  ```

  The buffer now **fills** from the start threshold to the player's full 131072 B and holds
  there. **Underruns: 13 on the day before the change, 0 in the four days since.**
- ❌ **The "~62 KB ceiling" was wrong** and is retracted. The radio grows past it to ~130 KB
  once the source can keep up. At 44.1 kHz it never could, so the number only ever went down
  from there and looked like a cap.
- ⚠️ **But the start threshold IS capped at ~60 KiB.** Every session at two installs set to
  `buffer_seconds` 4.0 (96 KB requested in `strm-s`) reads `in_buf` 60–64 KB 12–21 s in — dozens
  of sessions, never higher. So above ~2.6 s the setting does nothing at all; the docs said
  "only makes you wait longer" in 0.4.9 and that was wrong too. Corrected in 0.5.0.

## Add-on behaviour fixed from field logs (0.5.4 → 0.5.13)

**2026-10-10 20:41 local (18:41 UTC) — NOT a freeze, and the add-on's own doing.** Customer:
"the radio switches off while I'm listening to radio" (its own stations, not Spotify). The log
has nothing from Obývák for hours, then CLI `play` 18:41:25 UTC with Spotify silent → **we
pushed it into the audio zone**, swapping the station for silence; `stop` 18:41:54 (zone_off);
`play` 18:41:58 (pushed again); then a reconnect from source port 49154 at 18:43:38 — the
**customer pulled the PoE cable** to restart it (confirmed), not a crash. The LARA sends `play`
over the CLI from its own buttons while on its own stations: 21 such pushes in this log, one
radio 5.5 days after its last Spotify track. Since 0.5.4 `play`/`power_on` from a radio are
**never acted on** (owner's decision: the radio follows Spotify, not its buttons), and a real
`stop` while Spotify still plays holds the radio off until that Spotify session ends (`_held`)
— before, the next tick pushed it straight back (site 5, 03:13 local the same night).
Note also: a superseded session never runs the liveness probe — the reconnect is the evidence.
And **all add-on log times up to 0.5.3 are UTC** (s6 scrubbed `TZ`); 0.5.4 logs local time with
the offset (`logtime.py`).

**2026-10-11/12, site 5: "the radios start playing by themselves" — 0.5.4's hold, my bug.**
Someone pressed stop on the radio while Spotify kept playing on their phone (account
`31oguaz…`), so the radio was held off (0.5.4) — and the hold was released by the first tick
on which the zone looked idle, which a track boundary provides (`end_of_track`, ~1 s; 8 s when
a track fails to load). Obývák: held 14:21, back ON 15:42:58 (family out); held 16:18, back ON
17:39:37, paused from the app 26 s later. KP2: held 22:46, back ON **00:14:00**; the customer
pressed buttons (ignored), then cut the breaker ~00:24 — the 00:26 "answers nothing … wedged"
lines for all three radios are that breaker, NOT freezes. 0.5.6: a hold ends only on
`paused`/`stopped`/`session_disconnected`, on ≥ max(60 s, idle_timeout) of quiet, or when
another zone takes the radio; it survives the radio reconnecting (a breaker-cycled radio
must not wake up playing).

**0.5.7 — stop on the last radio ends Spotify (owner's rule).** The bundled librespot has no
control API (checked in the image: no `org.mpris.MediaPlayer2` in the binary; its D-Bus code is
zbus for Avahi), so the only way to stop Spotify is to end librespot's session:
`Controller.end_spotify_session(mount)` SIGTERMs the zone's librespot, found via `/proc` by
`LR3_MOUNT` (works under the pacer and under Liquidsoap), and writes `stopped` into its state
file so the next tick does not push the radio back. The engine restarts librespot in ~3 s,
listed again and idle. Triggered by a real CLI `stop` (not our echo) while Spotify plays, when
no other radio is still on that mount: own zone → always; group → only the last radio.
Verified in the image: the target zone's librespot got a new PID, the other zone's was
untouched. Not yet observed on a phone how the Spotify app presents it (expected: stopped).

**0.5.10 — librespot taking a session over by itself switched a radio on.** Site 5, 2026-10-13
05:32: the dealer websocket dropped, librespot logged `trying to take over control
automatically`, loaded the previous evening's last track at a stale position (`Invalid start
position of 1906695 ms`) and emitted `loading`, then `paused` a second later. The 1 s tick saw
`loading` (in ACTIVE_EVENTS) and pushed KP2 into its audio zone: two minutes of silence, then
OFF. Eight such takeovers in six weeks of that log; only this one fell on a tick, but in the
daytime it would cut off the station being listened to (the 2026-10-10 complaint, again).
`Controller.spotify_playing()` now gates the start: a zone becomes active only once its
session has `started` — an event outside PREPLAY_EVENTS (`loading`/`preloading`/
`track_changed`), i.e. `playing` (`started`/`changed` in old librespot). A started session
stays started through track changes (`end_of_track` → `loading` keeps the zone, as before) and
ends on paused/stopped/session_disconnected or 60 s (HOLD_RELEASE_QUIET) of not being busy.
A busy-but-not-playing session is logged after 10 s, and one that goes quiet without playing
logs `loaded a track and stopped again without playing it`. ⚠️ The state file keeps only the
latest event and a start within 30 s of a track's end is followed by `preloading` (the next
track; librespot 0.8.0 `TimeToPreloadNextTrack`, immediate for a cached file) in well under a
second — so the hook also writes `/tmp/spotify_played_<mount>` (a timestamp) on every
`playing`/`started`/`changed`, and a new mark starts the session unless the latest event is a
pause/stop (`spotify_played()`; the first look only notes the mark, an old one starts
nothing). Found by the 0.5.10 review in simulation (half of such starts ~20 s late), before
release. Cost: ON up to ~1 s later. `sensor_states` and `nag_if_muzzled` still use plain
`spotify_active`; the CLI `pressed` check uses it OR `_spotify_started`, so a stop in the gap
between two songs (`end_of_track`, 8 s for a failed track) holds the radio too — before, the
next song switched it straight back on (not once the state says paused/stopped: the started
flag lags a tick, and a stop in the same second as a pause in the app must not end it).
Hardening from the final review: the hook writes both files via `.tmp` + `mv` (a read used to
be able to hit a truncated, empty state = "session over"); `spotify_playing()` reads mark,
then state, once each per zone (two reads let a takeover's `paused` slip between them); and
`Controller.pause()` cuts the loop's 1 s wait short (0.2 s steps, `LOOP_SLICES`) when a mark
changes — Icecast gives a joining radio no burst (`burst-size 0`), so pushing ~0.5 s after
`playing` cut that much off the first song. Deferred (low): moving a radio from LARA All to
its own device now waits for the own session's `playing` + ZONE_SETTLE (~2 s more than 0.5.9);
two pre-existing group/own-zone hand-over quirks (a stop on own device while /all plays, a
failed track in an own session) are unchanged since 0.5.9.

**`stream_watch` (0.5.13, diagnostic, off unless filled in).** `lr3ctl/streamwatch.py`: one
daemon thread per URL downloads the stream from the HA box (plain socket, HTTP/1.0, IPv4 only
like a radio) and logs pauses ≥ 2 s with their length, delivery < 90 % of `icy-br` over 10 s,
dropped connections (GIVE_UP 30 s), a peer address on connect and an hourly summary.
Built for site 5's "ČEKÁM…" (Obývák, Radiožurnál, 2026-10-19): HA shares the radio's switch
and router, so a drop seen here at the same moment = router/line/server, only on the radio =
the radio. Review fixes before release: a malformed URL used to raise in run() before the Slim
servers started (now `check_url` + try/except — a diagnostic must never take the radios'
server down), playlist URLs that hang up at once are backed off. ⚠️ Docker Desktop on the dev
PC proxies port-80 HTTP: every stream answers 400 inside the test container — test it on the
host, not in the image. ~1.4 GB/day per URL at 128 kbps.
Since 0.5.14 an address that stays unreachable is re-warned every 10 min for the
first hour, then only every 6 h (`FAIL_NOTE_SLOWDOWN`/`FAIL_NOTE_LATER`), and gets no hourly
"0 MB" summary while it is down — one dead address (301 → https) had filled 31 % of a
10 000-line HA log in 24 days at site 5; now ~100 lines (test 9 in `test_streamwatch.py`).
An address that answers and hangs up at once (playlist, "offline" page) counts as down the
same way (test 10: 13 lines a day), and so does one that sends its header and then nothing
(test 11): until 0.5.14 each attempt logged "connected again" — 1 400 to 5 600 lines a day,
found in review. The outage now ends only when a connection still delivers data after
`SHORT_LIVED` (`self.fed`, `established()`); while down, the per-connection "no data" and
"slow" lines stay quiet. Test 7 sends its "full rate" 1.5× over and keeps the stream
flowing past the watcher's close: at exactly the rate, or with the data ending inside the
last window, a busy Windows box read a second slow stretch (flaky since 0.5.13).

**The radios' rate is per session, not per radio** (site 5, same log): KP2 settled at −3250
on 10-11 and at −1350 on 10-12, both with a steady 109 KB buffer; Obývák −3250 on 10-13.
Firmware session, 2026-12-22: at site 5 these are **two values**, not a spread — 40 of 43
sessions ≈ −3 280 ppm, 3 ≈ −1 310 ppm — and the second holds after a reboot until the radio
has played one of its own stations (~85 %). (So the zone clock is not always the same; the
firmware session's 2026-12-14 "the zone always runs at SC_FREQ 1067" is retracted.) The
loop copes (it steers by the buffer; the learned base is only a starting point). The one
consequence: on a shared mount radios ~2000 ppm apart leave the slower one ~45 B/s of surplus
in Icecast — its 512 KB queue fills in ~3 h of continuous group play, then that radio is
dropped and re-pushed (a short gap). Site 5 has not used LARA All since 10-01; noted, not
changed.

## ✅ The lag that grows: the radios run 0.33 % slow at 48 kHz (measured 2026-10-09, fixed in 0.5.0)

0.4.7's backlog lines answered it, on the third-party install (zone HOUSE, two radios, 06:45 on):

```
06:45–07:00  in_buf 62 → 130 KB        the surplus first fills the radio's own buffer (~75 B/s)
07:14–09:00  Icecast backlog +68…+89 B/s, 22 readings, mean ~78 B/s ≈ +11.7 s of audio/hour
09:01:08     Obývák STMu   09:01:30 Koupelna STMu   (full in_buf a minute earlier)
09:05        backlog +892 B/s = Icecast writing off what it held for them
```

At 48 kHz the LARAs consume ~3250 ppm **less** than real time (at 44.1 kHz they consumed
~1640 ppm **more** — opposite signs, so this is how the firmware derives each rate, not one
crystal). The surplus fills the radio (to ~130 KB), then Icecast's per-listener queue; at
`queue-size` (512 KiB ≈ 22 s) Icecast drops the listener, the radio plays out its buffer, STMu,
`recover_if_stalled` re-pushes, music resumes ~22 s further on. **2 h 16 min both times**:
10-08 11:45:32 → 14:01:38 (three radios within 21 s), 10-09 06:45:08 → 09:01:08 (two within 22 s).
Peak lag just before ≈ 22 + 5.4 + 0.4 s — the colleague's "30 s".

**No knob inside Liquidsoap 2.1 fixes it.** Its clock sleeps to absolute CPU deadlines and
every speed operator still fills the same samples per tick, so its output byte rate is exactly
24 000 B/s, full stop. Only the bytes per wall-clock second matter, so 0.5.0 replaces Liquidsoap
in the zone path (`rate_match`, default `auto` = on; `off` restores Liquidsoap unchanged):

- **`pacer.py`** (one process per zone) is the clock. It reads librespot's PCM (reader-paced:
  it decodes ahead and blocks on a full pipe) at `44100 × (1 + ppm/10⁶)` frames/s against an
  anchor (no drift accumulation), pads silence when librespot writes nothing (mount never
  drops), and feeds an ffmpeg (`libmp3lame`, CBR, `-write_xing 0 -id3v2_version 0
  -flush_packets 1`) that has no clock of its own. It does the Icecast `SOURCE` itself so the
  password never sits in an ffmpeg URL (ffmpeg echoes URLs into errors → the add-on log).
- **`Controller.update_rates`** steers `ppm` through `/tmp/lr3_rate_<mount>`: a slow PI loop on
  the radio's reported `in_buf` (STAT, every 5 s), target `size − 20 KB` (~108 KB ≈ 4.6 s), the
  hungriest radio decides on a shared mount, clamp ±8000 ppm, learned base saved to
  `/data/rate_ppm.json` per mount (ignored if samplerate/bitrate changed). Starting points:
  `DEFAULT_PPM = {48000: -3250, 44100: 0}` (0.5.9; −4800 in 0.5.2–0.5.8 was a misreading,
  see below). Since 0.5.9 the integral (the learned base) only runs once a session's initial
  fill is over (`RATE_SETTLE_BAND` 8 KB from target, or `RATE_SETTLE_MAX` 15 min in); a push
  onto the mount (a radio joining a playing group, a re-push) starts that wait again, and a
  buffer reading taken before the radio's latest push is not used.
- **Pitch is untouched** — it is set by the radio's crystal, as before. `ppm` changes only how
  fast we ask Spotify for the next second of music.
- Verified: 4-hour simulations for offsets −5000…+1640 ppm (incl. wrong-sign prior) settle at
  target with zero Icecast backlog; and end to end in the real image (icecast 2.4.4, ffmpeg,
  pacer, real `update_rates`, a simulated slow radio). **Field proof to look for**: the 5-minute
  `Icecast backlog` line reading ~0 for hours, now with `pacing … ppm, radio buffer … KB`.

⚠️ Do **not** lower Icecast's `queue-size` as a "fix" for this — it only shortens the cycle.

**Field result, 0.5.0 on the same install (2026-10-09 14:37 → 10-10 09:25):** 76 backlog
readings at −4…+5 B/s, radio buffer 108–110 KB, no STMu at all, a 15:17–17:58 session of
2 h 41 min. **But the loop settled at +500…+800 ppm, not −3250.**

**Solved in 0.5.2 — it was the pacer, not the clocks.** 0.5.1 logged the source rate per
wall-clock second and a clock-skew line: no skew line in three hours (clocks agree within
300 ppm), and `source` steady at **23 885 B/s** while the pacer believed it sent 24 014 (+598).
`Pacer.set_ppm` re-anchored at `emitted`, forgiving whatever had come due since the last tick
(~25 ms on that box) — and the controller nudges the rate every 5 s, so ~0.5 % of the output
vanished. Reproduced offline (27 ms loop, a change every 5 s: −5267 ppm vs −5390 in the
field); fixed by re-anchoring at the old rate's target; regression test in `test_pacer.py`.
My clock-disagreement theory (wall stepped by NTP, monotonic not) was wrong and is retracted.

~~Consequences: the radios' real rate at 48 kHz is −4800 ppm~~ — ❌ **WRONG, retracted
2026-10-14.** The pacer bug was real; its size and the −4800 were not. **The radios take
−3250 ppm at 48 kHz (~23 922 B/s)**, as the Liquidsoap-era backlog had already said — so
Liquidsoap *did* deliver 24 000 B/s and there is no mystery there either.

What misled: Icecast refreshes a mount's `total_bytes_read` only every **5 s**
(`client_stats_update = current + 5` in source.c). The 5-minute poll runs every ~300.5 s, so
nine windows in ten hold 300 s of data (read **0.17 % low**: the "steady 23 885") and every
~10th holds 305 s (**1.5 % high**: the "odd" 24 279–24 332 readings). −4800 was the low
reading. Proof, from the colleague's 0.5.8 log (10-14, a 6 h 22 min session, 76 polls,
backlog ±4 B/s, buffer 108 KB): pacing settled at −3260; the mean of all `source` readings
gives −3104…−3268 depending on correction; the radios' own byte counters give 23 923 B/s;
0.5.1's three hours give the same 23 923 from the radio counter. So in 0.5.1 the pacer
believed +571 while sending ~−3280: the bug cost ~0.4 %, not 0.5 % (the offline reproduction
"matched" a biased field number). The pacer has been exact since 0.5.2 (setting vs measured
agree to ~50 ppm).

0.5.9: `DEFAULT_PPM[48000] = −3250`; the `source` figure is measured from one fixed point
since the session went steady, with its honest ± (≤ 5 s of data over the span); the base no
longer integrates the initial fill (that windup saved −2256 / −2598 after short sessions and
made the 10-14 start overshoot to 115 KB for 80 min — reproduced in a simulation, fixed:
112 KB); `rate_ppm.json` is `"v": 3` and an ignored file is now logged once. Function was
never affected by any of this: the loop steers by the radio's buffer.

The `bytes_rx` counter is not trustworthy as a rate **while the radio's buffer is full**: on
0.4.9 (Liquidsoap) it climbed at ~30.4 KB/s then, which no 24 kB/s source can deliver. With
the buffer held below full (rate_match) it agrees with the corrected Icecast rate to ~0.01 %.

## The lag that grows over a session (history — the analysis before the measurement)

Reported from the third-party install: after ~an hour of playing, switching took about 30 s;
stopping and starting cleared it and it was instant again. **This is NOT the site 5 problem** —
that install had no queue failures and zero underruns at the time, so it is not librespot
losing its context. It is pure accumulated lag, and it resets with a new listener connection.

Arithmetic that fits: `icecast.xml.tpl` sets `<queue-size>524288</queue-size>`, i.e. **21.3 s**
at 192 kbps, which is the most Icecast will let a listener fall behind. Add the radio's own
~5.4 s and Liquidsoap's 0.4 s and the ceiling is ~27 s. A new connection starts with an empty
queue, which is why stop/start fixes it.

⚠️ **Do not "fix" this by lowering `queue-size`.** If there is a real surplus, a smaller queue
does not remove it — Icecast drops the listener once the queue fills, turning a latency problem
into a dropout every few minutes. Find out whether the surplus is real first.

0.4.7 measures it: per mount, the **change** in (bytes read from the source − bytes sent to
listeners) between two polls of Icecast's admin stats. The absolute difference is meaningless
because the listener joins after the source, but its rate of change is exactly the surplus.
A log line every five minutes gives B/s and seconds-of-audio per hour. If it reads ~0 once the
buffer has filled, the lag is a one-off fill and only `idle_timeout` matters; if it stays
positive, there is a rate mismatch to engineer away.

## A radio that goes blind — stops sending readable STATs (open, reported in 0.4.9)

Site 5's Obývák (2c:6a:6f:10:3a:ce) sent its **last readable STAT at 2026-10-08 22:43:09**, an
hour after `21:40:40 STMu -> mode=stop`, and then in the 2026-10-09 00:58–01:43 window played
**12 tracks with zero STAT-derived log lines** while the session stayed open — so the 90 s
`SESSION_SILENCE` reaper never fired and something kept arriving on the socket.

Consequences, and the third one is the bad one:

- the `playing:` progress lines stop, so `in_buf` and the backlog are invisible;
- `mode` freezes at whatever it last said;
- **`recover_if_stalled` is silently disabled.** The 0.3.8 guard requires
  `p.stat_seq > self._stall_seq[key]`, i.e. a STAT *after* the underrun — and no STAT ever
  arrives again. A protection that turns itself off without saying so is worse than none.

A restart cures it (new session, the radio re-announces itself), which is why it is easy to
miss. 0.4.9 adds the two reports that were DEBUG-only — unrecognised frame kinds and runt
STATs, once per kind per session — plus `warn_if_blind()` after `STAT_SILENCE = 120 s`.

⚠️ **This was the third time the answer sat at DEBUG** (librespot stderr → 0.3.4, the Icecast
stats failure → 0.4.8, this → 0.4.9). The logger level is hardcoded INFO and cannot be raised
from the add-on options, so a diagnostic written at DEBUG is a diagnostic that does not exist.
Write it at INFO, once, and say what the consequence is.

Note for 0.5.0: `update_rates` steers by the same STATs, so a blind radio also stops steering
its mount — the rate is then held where it was, which is safe (it does not drift), but a
blind radio is now one more reason to want the frame-kind line.

**Status 2026-10-09:** 0.4.9 is live at site 5 (`05:27:12`, `idle_timeout=120s`,
`buffer=4.0s`). The first 40 s showed only the handshake `SETD` frames (see the protocol
section — they carry the radio's name and are benign), and no playback happened in that window,
so the question is still open. What to look for in the next log with real playback:
the frame-kind line for Obývák, the blind warning, and `Icecast backlog +N B/s`.

## ⚠️ `idle_timeout` must exceed the pipeline lag, or songs get cut off

`zone_off` ends with `strm-q`, and this firmware answers `STMf` — it **flushes** everything it
has buffered and not yet played. The listener is always behind the app:

| stage | lag |
|---|---|
| Liquidsoap `input.external` | 0.4 s |
| Icecast backlog | grows; ~25 s measured after an hour |
| the LARA's own `in_buf` (pinned at ~130 KB since 48 kHz) | 5.4 s @ 192 kbps |

So if the timeout is shorter than that total, the tail of whatever was playing is thrown away.
Site 5 ran `idle_timeout` 20 s and the customer reported *"no song ever finishes, the sound
always stops before the end"* — the lag was ~30 s, so the last ~10 s of each track went in the
flush. It only bites when something interrupts playback mid-track (there, librespot losing its
Spotify context), because that is when the timeout fires at all.

0.4.6 warns below `IDLE_TIMEOUT_FLOOR` (45 s). **Note the interaction with 48 kHz**: before it,
the buffer was always near-empty and the lag was ~2 s, so a short timeout was harmless. Fixing
the underruns is what made the radio sit on a full buffer — and made this visible.

## Switching a playing radio to another mount (fixed in 0.4.3)

`push_stream` used to send `strm-s` with the new URL straight at a player that was already
streaming. This firmware does not replace the stream: it stops fetching entirely. Caught in the
field on 2026-10-02 — Obývák was 4079 s / 106.8 MB into `/lara_10318e`, got `-> play /all`, and
`bytes_received` froze on the spot while `in_buf` went 126528 → 0 with no sound.

**Every stall warning in that log — 18 of them — lands 30–31 s after a push**, i.e. the radio
fetched nothing for the whole detection window following a mount change. It is not specific to
the group: individual→individual switches do it too. 0.4.3 sends `strm-q` first when
`current_mount` is set and differs, both commands back to back on the same connection.

⚠️ **And that `strm-q` produced a double push until 0.5.0.** The radio answers it with STMf,
which sets `mode=stop` until the new stream's STMs a few seconds later; `recover_if_stalled`
saw a stopped radio with a fresh STAT and pushed again ~3 s after every switch (6 of 19
switches in the colleague's log). Since 0.5.0 **every** push in `route()` starts
`REPUSH_COOLDOWN`, and the stall's STAT count is noted even inside the cooldown.

**Why it happens, and the 0.6.0 rule (real radio, 2026-12-22).** The radio opens a new stream only
once its zone state is "stopped". Only `strm-q`, an underrun or the end of the SlimProto session
sets that — walking over to its own station does not. `strm-s` without it is accepted (STMc,
`elapsed` runs) and nothing is fetched, for ever; a `strm-q` releases the waiting `strm-s` within
0.2 s. That is the "zombie state". So since 0.6.0 `strm-q` goes before **every** start —
including, since the 0.6.0 review, the underrun recovery. The first 0.6.0 left the recovery out
("that radio is stopped already"), and the live radio proved it wrong (2026-12-23): `STMu`, the
source came back, the radio was already fetching again on its OLD connection, our bare `strm-s`
landed in that and left it "playing" with `in_buf=0` and nothing fetched until Spotify was
paused. The STMf our own `strm-q` brings is swallowed (`_flush_due`), so the mode stays `play`
and the 30 s stall warning covers every start; read as "stopped", it had a slow start (low
bitrate) re-pushed every 15 s. `_flush_due` is a timestamp valid for `FLUSH_ANSWER` (5 s): a
radio that is really stopped may never answer the `strm-q`, and an excuse kept for ever would
swallow its next real stop. That `strm-q` followed at once by `strm-s` brings no CLI `stop`
(live radio: none in 73 starts), so no guard is needed for it.

**One command per TCP packet.** The radio runs the first command in a packet and drops the rest
(7 of 7 on a real radio; 12 of 12 obeyed when sent as separate packets). `_send` therefore queues
and leaves `FRAME_GAP` (50 ms) between frames without blocking the caller — a group's radios must
start together. The firmware knows only `strm` and `audg`; `aude`/`vers`/`setd` are ignored.

## Group → individual transitions (open, 2026-10-02)

Hypothesis from the field: leaving **LARA All** for a radio's own zone is where a radio gets
stuck fetching nothing. Two of the three observations offered for it are **not** evidence, and
the third is:

- `main_all → silence_all` is a **Liquidsoap fallback event on the /all mount**, not anything
  the controller does. It fires when the "LARA All" librespot goes inactive. Its ordering
  against our push is simply which librespot reported first; nothing overlaps in the controller.
- A radio still reporting `/all` with a full buffer *after* the group went silent is **by
  design**: nothing has told it to stop, the mount now carries silence, and `tick()` only calls
  `zone_off` after `idle_timeout`. That is the idle branch, not a leaked stream.
- **Real:** `push_stream` sends `aude 1 1` + `strm-s` and **never `strm-q`**, even when
  `p.current_mount` is already set (slimproto.py). A mount change therefore overwrites the
  stream in place, where a real LMS terminates/flushes first. Already raised in the September
  adversarial review as P1 #14 and deliberately deferred ("adds a packet to the very teardown
  path we suspect; ship only after the park is gone and the backoff is in"). The park is gone.

⚠️ Do **not** implement the suggested "stop everything, wait for confirmation, then push" — that
is more packets and more waiting on the path that is already suspect. The minimal change is a
single `strm-q` immediately before `strm-s` when `current_mount` is set, which is what LMS does.
**Wait for a log that contains the failure.** The 0.4.1 first `playing:` line lands ~20 s after a
switch, so a radio that did not pick up shows `in_buf=0` with frozen bytes right there.

**The zombie state.** After an underrun a radio can come back claiming to play while fetching
nothing at all — `bytes_rx` frozen, `in_buf=0`, `elapsed` still climbing, no sound. Two radios
sat like that for **4875 s** in this log. A re-push **to the same mount does not clear it**; the
one thing that did was a push to a *different* mount (the group zone), after which all three
fetched again within two seconds. This is what a user reports as "it played all morning and now
it will not pick up Spotify". Without 0.3.8's stall warning it is completely invisible.
Explained since (real radio, 2026-12-23): a `strm-s` without `strm-q` into a radio that is still
— or again — on a stream; fixed at the source by `strm-q` before every start. **And the 0.6.0
safety net (`Controller.restart_if_silent`):** after a source outage of 15 s or more the radio
came back "playing" with nothing fetched 5 of 5 times, because the recovery start arrived while
the source still stood and afterwards the add-on saw `mode=play`. Now a radio that reports
`play`, still sends STATs (`in_buf_at` within `RATE_FRESH`), has fetched nothing for
`SILENT_RESTART_AFTER` (30 s) and whose mount's source is shown to run (Icecast's
`total_bytes_read` grew between two looks ≥ `SOURCE_CHECK_SPAN` 6 s apart — one look per span,
not per tick) is started **once** more (`strm-q` + `strm-s`, `route(fresh=False)`). Not again
until bytes have flowed (`Player.flowed_at`, set only when `bytes_rx` grows — a push resets
`_rx_at` but not this) — no loop, no shorter delay. Unreadable stats: nothing happens. The
Icecast read runs in a thread, so afterwards it re-checks that nothing moved meanwhile (same
`target`, same `Player`, still `play`, no hold, no start in flight, no other push) — else a stop
button pressed in that second would be undone (review of 0.6.0, round 1).

⚠️ **Underruns are the thing to fix, not the recovery.** 54 in one month at that site, 52 of
them on the single radio in daily use, and they are *not* tied to track boundaries or cache
eviction (33 of 54 are >60 s from either). They are what the customer experiences as "the music
cuts out and comes back, or stops altogether". That site ran `buffer_seconds` 2.6 (62 KB) —
under the 64 KB the hardware probe found steady. Raise the buffer before touching anything else.

⚠️ **`control_mode: off` is NOT a safe parking state**, despite having been recommended as one.
With the servers down the radios keep dialling :3483 and :9595 and get connection refused, and
this firmware has no reconnect backoff — each refused attempt burns an outbound source port.
Measured at site 5 over ~47 h in that mode: Obývák went 49154 → 51290, **~40 ports/hour**
against a normal-operation baseline of ~0.35/hour, i.e. two orders of magnitude more of exactly
the behaviour that preceded a freeze. To take radios out of the loop for real, un-tick **"Audio
zone function"** on each device; `off` is for a short diagnostic window only.

⚠️ Do **not** "fix" this by adding retries, shortening cooldowns or making recovery more
aggressive: every extra attempt asks a device that is visibly running out of sockets for
another one. Do not blind-write anything else over 61695. (0.6.0's single silent-radio restart
and its station Stop are bounded exceptions the owner decided on with evidence from a live
radio — one each, never repeated in a loop.)

## Home Assistant sensors (0.5.0)

One `sensor.lr3_lara_<last 6 MAC hex>` per radio, posted through the Supervisor's Core API
(`homeassistant_api: true`, `SUPERVISOR_TOKEN`).

⚠️ **The token is not in our environment.** The HA base image boots through s6-overlay v3
(`/init`, visible in the log as `s6-rc: info: …`), which runs our CMD with a scrubbed
environment and keeps the container's variables as files in `/run/s6/container_environment/`
— that is what `with-contenv` does for other add-ons. 0.5.0 read only `os.environ`, logged
"no Supervisor token" and created nothing; found at the first site. `supervisor_token()`
checks both since 0.5.1. Anything else from the container environment has the same problem. State = the Spotify device (zone name) the
radio is pushed to (`self.target`), or `off`; attributes radio/mount/spotify(playing|idle)/
mac/ip. Posted on change from a background task (blocking urllib in a thread — never on the
loop that carries the heartbeat), re-posted every 5 min because HA forgets API-set states on
restart, set to `unavailable` on shutdown, failures logged once. Read-only by design: asked
for so a relay can switch speakers by the device picked in Spotify (`docs/rele-podle-zony.md`).
API-set entities have no unique_id — not renameable in the UI; that is accepted.

**`sensor.lr3_audiozone` (0.5.8)** — the add-on's own sensor, asked for so a customer sees
the thing is being worked on: state = version; attributes `release` (count of `## ` in the
CHANGELOG baked into the image at /etc/lr3), `versions_here`/`counted_since`/`updated`/
`history` from `/data/versions.json` (one entry per *change* of version; nothing recorded
before 0.5.8 and the Supervisor keeps no install/update dates, so every site starts at 1),
`running_since`, `radios`, `addon` (the slug). Card + restart guide: `docs/karta-na-dashboard.md`.
Facts checked against Supervisor/Core source on 2026-10-12, so they are not re-researched:
- `/addons/self/*` (info, restart, stop…) is open to any add-on with its token — the
  Supervisor's `api_bypass` is matched before `hassio_api` is consulted. The slug comes from
  `/addons/self/info`; fallback: hostname with `-`→`_` (set even under host_network).
- slug = `sha1(repo URL as typed, lowercased)[:8]` + `_lr3_audiozone`; the README badge URL
  gives **`162678ec_lr3_audiozone`**, a trailing `/` or `.git` gives another.
- `hassio.addon_restart`/`addon_stop` (and `app_*` from HA 2026.2) are **admin-only since
  HA 2026.5**; a script keeps the caller's user, an automation runs without one → for a
  non-admin: input_button + automation. The Supervisor integration also has a hidden
  `switch.lr3_audiozone` (start/stop, HA 2025.10+) — not recommended to customers: a stopped
  add-on makes the radios retry ~40×/h (see `control_mode: off`).

**Not** an integration, by decision (2026-10-09): someone else has already made a LARA
integration, and anyone playing from Spotify does not need one. Control of the radio from HA
would also mean traffic on :61695, the port we stopped writing to because of the freezes
(the 0.6.0 station Stop is the one, narrow exception).

## Spotify availability (`spotify_remote_access`, 0.3.5)

Spotify Connect reaches a device two ways, and they are independent: **zeroconf/mDNS** on the
LAN, and **Spotify's own backend** once the device is logged in. librespot logs in by itself
whenever a cached credentials blob exists — so storing the login silently publishes the zone
to that one account *worldwide*, which is how an installer ended up seeing a customer's radio
from mobile data. Facts established from the librespot 0.8.0 source, against earlier folklore:

- Cached credentials do **not** suppress zeroconf. `no_discovery_reason` depends only on the
  compiled-in backend and `--disable-discovery`; login state never enters it.
- A logged-in librespot keeps serving the zeroconf pairing endpoint and `handle_add_user`
  builds credentials straight from the request, with no check against the active or cached
  user — **any** account on the LAN can take a zone over, and the takeover rewrites the
  stored blob. So "it remembers my login" is **not** ownership, it is the opposite.
- A blob can only arrive via a zeroconf `addUser` from the LAN. So `Authenticated as` in a
  librespot log is proof that mDNS worked at that site for at least one phone.
- `--disable-credential-cache` sets the credential path to `None` in 0.8.0, so librespot
  neither writes **nor reads** one: the flag is what actually releases an account. Deleting
  the file (`purge_stored_logins`, `prepare_credentials`) is belt-and-braces — it keeps an
  auth blob out of `/data` and every HA backup, and it is the only protection left if that
  flag is ever unavailable. Delete by **glob, not per zone**: a radio unplugged while the
  switch is flipped is not in `self.zones` and would keep its login for ever.
- `probe_cred_cache_flag()` fails **towards passing the flag**. Guessing "unsupported" would
  silently store logins while the UI promises it does not; guessing "supported" wrongly makes
  librespot exit at once, which is loud and now visible in the log.
- Spotify's "Sign out everywhere" explicitly excludes speaker-class devices. It does **not**
  release a librespot blob; only deleting the file does.

Login and audio cache are deliberately separate dirs (`--system-cache` vs `--cache`) so
releasing a login does not discard up to 1 GB of audio per zone.

**Volume (0.6.0, measured on a real radio 2026-12-22): Spotify's slider plus the radio's own
+ / − buttons.** librespot keeps its software volume, i.e. **no** `--volume-ctrl` flag:
`--volume-ctrl fixed` (0.2.1–0.3.2) strips the Connect device of its volume capability and the
slider disappears from the Spotify app. The radio's side:
- `audg` works. The radio reads only `old_gain` (frame bytes 6–9), on the LMS 0–128 scale
  (`_OLD_GAIN`, one entry per 5 %); `new_gain` only as zero = mute. Up to 0.5.16 we sent 0–65536,
  so anything from 1 % up was 100 % — "30 %" lit all 7 bars on the display, in the right scale
  2. That is the whole reason `audg` was written off as dead and the 0.3.2 answer "failed".
- In the zone the buttons change nothing by themselves: they send `mixer volume +5` / `-5` and
  wait for our `audg` (`step_volume`). An **absolute** value is a report and is never answered.
  Mute reports 0, unmute the real level — hence `Player.muted`.
- The radio reports its level when it *enters* the zone from another source and after a reboot,
  not when it was in the zone already (a zone switched off stays "in the zone"). So the last
  level is kept in `/data/volumes.json`; unknown counts as 50 %, the radio's boot default.
  After a reboot the report can arrive before the HELO; it is then recorded by MAC.
- **A zone start never sets the level** (owner's decision, 2026-12-22): it is one level, shared
  with the radio's own stations. `zone_volume` only places the Spotify slider. Do not put an
  `audg` back into the connect or start path.
- 5 % is 3.5 dB (measured on LINE OUT, 2026-12-23), so 50 % is 35 dB below full. "Spotify is quiet since 0.6.0" = the radio's level.
- `audg` is taken only in the audio zone — also after the zone was switched off, while the radio
  still stands in it (real radio, 2026-12-23) — and brings no report back, so there is no loop to fear.
- Rejected (owner, 2026-12-22): 100 % at every zone start and the old level restored after. More
  packets, and a source switched on the radio itself would leave its stations at 100 % — which
  0.5.16 already did 2 times in 8 at site 5.

⚠️ **The event hook writes only playback events into `spotify_state_*` (allowlist, 0.5.3)**:
`playing|paused|stopped|loading|preloading|started|changed|track_changed|end_of_track|
unavailable|session_disconnected`. Everything outside `ACTIVE_EVENTS` reads as "not playing",
and until 0.5.2 the hook was a *denylist* (only `*volume*` was kept out) — so seeked,
shuffle/repeat/auto_play changes, session_client_changed and, most likely, librespot's
`position_correction` marked a playing zone idle; `idle_timeout` later the zone went OFF
mid-song and came back ON with the next track. Signature in the log: `zone OFF`, then within
seconds `Loading <next track>` + `zone ON`, with the previous track having run to its natural
end (third-party install 2026-10-10: OFF 10:39:44 / 11:06:04, idle onset ~250 s into tracks of
484 s and 377 s; also 10-03 and 10-08 on 0.4.x, so not caused by the pacer — though the pacer's
slower position may make `position_correction` more frequent). Unknown events now change
nothing. Since 0.5.3 `tick()` also logs every active↔idle change with the event that caused it
(`Spotify on /<mount> went quiet (paused)`), which is what this hunt lacked.
**✅ Confirmed in the field 2026-10-14** (colleague's install, 0.5.8): a 6 h 22 min session,
~144 track loads, three active→idle transitions in all, none of them an OFF mid-song; the
OFF→ON-with-next-track signature last appears on 0.5.1 (10-10).
Latent, harmless so far: librespot reports `unavailable` when the *preloaded next* track
cannot be played, ~30 s before the current one ends, and that reads as idle (1 s there, the
replacement loaded at once). Were the replacement ever to take ≥ `idle_timeout`, the zone
would go OFF under an audible track. Not changed: treating `unavailable` as playing would be
wrong when it is the current track.

⚠️ **The idle countdown must be cleared on every playing tick** (`tick()`), not only when a
radio is pushed to a new mount — `route()` returns early once the radio is already on that
mount, so it never reaches its own `idle_since.pop()`. Getting this wrong (0.3.0–0.3.3) froze
the timestamp at the session's first blip, after which one idle tick — the gap between two
tracks — switched the zone off at once. Symptom: music stops mid-album and resumes seconds
later; in the log `zone OFF` immediately followed by `zone ON` with the *same* track.

`zone_off()` is **idempotent** (`_parked`): our `strm-q` makes the LARA echo `stop` back on the
CLI, which is not a button press. Without the guard every switch-off parked the radio twice
and a late echo could kill a zone that had already restarted.

**Latency** is a stack of buffers; keep them in mind before adding another:
Liquidsoap `input.external` (0.4 s) → mp3 encode → Icecast burst (**0**, `burst-on-connect 0`) →
the LARA's own start threshold. That last one dominates: **a fixed 64 KB** (2.7 s at 192 kbps)
— fw 3.7.001 reads neither `threshold` nor `autostart` from `strm-s` (firmware read
2026-12-22), so `buffer_seconds` changes nothing on the radio at any value (since 0.6.0 it no
longer moves `rate_target` either; above ~4.2 s it used to push the target towards full).
- The LARA's own buttons arrive over the LMS CLI (`play`/`stop`/`power`/`button`). Since 0.5.4
  only `stop`/`power_off` act (`Controller.on_cli_command`: zone off + hold while that Spotify
  session lasts); `play`/`power_on` are logged and ignored — they also arrive while the radio
  is on its own stations, and acting on them swapped the station for a silent zone. `pause` is
  ignored too since 0.5.5 (it sent `strm-p`: one radio paused on a live stream falls behind,
  and past ~20 s Icecast drops it). No radio has ever sent pause or reported `STMp` in our logs
  (site 5 + third-party install, 2 weeks); if `STMp -> mode=pause` ever appears, the LARA paused
  itself and that is the evidence to design a reaction from. jump_fwd/jump_rew: unmapped. A stop
  from the radio stops **our stream to it**, not Spotify: librespot has no local control API
  here, so the app keeps showing the zone as playing until someone pauses it.

**What the LARA displays.** It polls `<mac> current_title ?` and `<mac> artist ?` every few
seconds while playing, so those two answers *are* its two display lines. The librespot event
hook writes the track from `track_changed` into `/tmp/spotify_track_<mount>` (line 1 title,
line 2 artists joined with ", "), `Controller.update_now_playing()` copies it onto the Player,
and `lmscli._title()`/`_artist()` serve it — falling back to the zone name when no track has
been reported, which is better than a blank display. Env var names differ across librespot
versions, so the hook tries `NAME`/`TRACK_NAME`/`ITEM_NAME` and `ARTISTS`/`ARTIST`/`ALBUM_ARTISTS`.

`control_mode`: `slimproto` (default) or `off` (discover + log only; safe for testing).
Preset control (path A over 61695) still exists in `laradev.py` but is no longer wired up.

## LARA protocol (reverse-engineered; verified on a real device)

Implemented in **`lr3_audiozone/lr3ctl/elkoproto.py`** (self-tested against captured packets).

- **Obfuscation**: whole packet XORed with a fixed 1024-byte mask (embedded base64 in elkoproto.py),
  keyed by a random 0–699 int; magic header `FF FA FA FF`. `admin`/`elkoep` defaults.
- **Discovery**: the probe is documented as a **UDP broadcast** to `255.255.255.255:61695`
  (reply → DeviceID==3 = LARA; gives ip/name(win-1250)/mac/fw). (The colleague's three
  3.7.001 units DO answer it — all 20 starts in one log — so what follows is about the
  reference unit and its network, not the firmware as such.) ⚠️ **fw 3.7.001 never answers
  it** — not broadcast, not directed broadcast, not unicast, no variant byte helps. The identical
  probe sent over **TCP 61695** answers instantly and `parse_discovery_reply` takes it unchanged.
  That TCP probe is the **only** source of the device's user-assigned name (e.g. "LARA Koupelna"),
  which the add-on needs to name Spotify devices — hence `discovery.find_radios()` sweeps the
  local /24 on TCP. Key radios by **MAC** (stable across DHCP).
- **Control = TCP 61695** (connect-per-command): select_source (RADIO=1/AUX=3/DLNA=4),
  select_station(index), play/stop/volume, read status/stations. ⚠️ config-read leaks plaintext
  passwords → never log raw packets. ⚠️ never blind-write presets (a write Saves the whole list).
- **SlimProto = TCP 3483** (the Slim server): player HELO → server pushes `strm` (arbitrary URL +
  control). Byte layouts in `slimproto.py`, verified vs squeezelite/aioslimproto AND a real LARA.

### strm-s parameters — DO NOT change without re-probing (fw 3.7.001)

Found by probing 8 variants against the real LARA (2026-07-27). Everything else left it stuck in
`STMc` with `bytes_received=0` — the source switched to "Audio zóna" but no audio was ever fetched,
which is why earlier sessions saw the zone light up yet stay silent.

| field | value | why |
|---|---|---|
| `server_ip` | **0** | **The fix.** 0 means "the slim-server address from the radio's own settings" (not "the control connection's IP", as we thought); a non-zero address is a firmware bug — it reads uninitialised memory (firmware read 2026-12-22). Probe B (`autostart=1, thr=20, ip=ours`) failed, C (identical but `ip=0`) fetched instantly. |
| `autostart` | `'1'` | **Not read** by this fw (firmware read 2026-12-22). |
| `threshold` | `64` (KB) | **Not read** either: the radio always starts at > 64 KB. The July probes' "20 underran within seconds" must have had another cause. The player's input buffer is 131072 B. |

Verified: 60 s continuous play, `bytes_rx` 1.46 MB, `in_buf` steady ~62 KB, zero underruns; `strm-q`
closes the audio connection (`STMf`) and the LARA stays off (the `aude 0 0` sent with it did
nothing: this firmware does not know `aude`).

**This firmware knows only `strm` and `audg`, and executes only the FIRST command of each TCP
segment** (firmware read 2026-12-22, `FUN_0003dea4`/`FUN_0003db30`; `aude`, `vers`, `setd`
appear nowhere in the image). Linux can merge two small writes into one segment even with
TCP_NODELAY (autocorking; merging on retransmission), hence `FRAME_GAP` — see "Switching a
playing radio" for how frames leave. Field value small (~10 %: of 113 zone starts at site 5 one
fetched nothing, and that has another explanation too).

### Real-device findings (fw 3.7.001) — already applied in code

- **HELO caps offset varies**: caps ("CSModel=…,mp3,…") sit at ~byte 34, not 24. `_on_helo` now
  finds the first long printable run (`re.search(rb"[ -~]{8,}", data[8:])`) instead of a fixed offset.
- **Status/stations `d[10]`**: this fw returns `d[10]==1` where the reference lib expects `0`;
  `parse_status_reply`/`parse_stations_reply` no longer match on `d[10]` (payload offsets unchanged).
- **Minimal listener drops the player after ~17 s** — the `strm-t` heartbeat holds the connection
  (20 s timer in the radio). The `vers`/`setd`/`aude` handshake is not needed (real radio, 2026-12-22).
- **STAT frames are 51 bytes, not 53** — this fw omits the trailing `error_code`. `_on_stat` tries
  the long layout, then the short one. (`elapsed_seconds` is field 11, `elapsed_ms` field 13.)
- **The only other frame it sends is `SETD`, and it carries the radio's own name** (0.4.9's
  frame report, site 5, 2026-10-09). One per player, right after the handshake, and nothing
  else for the rest of the session:

  ```
  05:27:17 LARA 2c:6a:6f:10:3a:c6 sends b'SETD' frames (18 B)   "LARA koupelna"     (13)
  05:27:20 LARA 00:0a:59:f2:2c:3c sends b'SETD' frames (21 B)   "LARA koup. patro"  (16)
  05:27:26 LARA 2c:6a:6f:10:3a:ce sends b'SETD' frames (16 B)   "LARA Obývák"       (11, cp1250)
  ```

  The payload lengths differ by exactly the differences between the three names. It is **not**
  an answer to our `setd 0x00` (this firmware does not know `setd`): the radio sends it by
  itself after connecting (firmware read 2026-12-22). Currently dropped on the floor. Worth wiring up:
  it is a **second, scan-free source of the user-assigned name**, which today only the TCP
  61695 sweep provides. That would name a radio that dials in on :3483 without having been
  discovered (the "it follows LARA All but gets no device until you restart" case, and the one
  install where the sweep's reliability is unknown).
  It also means `SETD` is **not** what the blind Obývák was sending instead of STATs — on a
  healthy session it appears once and never again.
- **The LARA does open the LMS CLI connection on :9595** — confirmed, open question #4 answered.
  Observed session, verbatim: `login admin elkoep` → `<mac> artist ?` → `<mac> stop` →
  `<mac> mixer volume 95` → then `<mac> playlist tracks ?` roughly every 5 s **while it is in
  audio-zone mode, playing or not** (firmware read 2026-12-22 — so these polls are no proof
  that anything plays), plus `artist ?` / `current_title ?`. It **never sends `listen 1`** — this fw polls rather
  than subscribing, so `LmsCliServer.notify()` is dead weight here (kept for other firmware).
  - ⚠️ **It goes completely quiet when it is not playing** — "every 5 s forever" was wrong and
    0.3.6 believed it, closing any connection silent for 120 s. Every radio then reopened one
    every two minutes (280 closes / 283 opens in 4 h at a customer's site), burning source ports
    in the same shape as the runaway that preceded a freeze. **Never put an idle timeout on a
    CLI connection.** Close a connection only when the same host opens a replacement.
  - That `stop` right after login is **not a button press**. Acting on it made the
    controller flap (push → "stop" → power off → next tick pushes again), hence `HANDSHAKE_GRACE`.
    **It is a restart sign** (firmware read 2026-12-22, flag 0x100001d2 set at boot, cleared
    once sent): `stop` + the absolute `mixer volume <n>` right after login come only on the
    first login after a (re)start, never on a plain reconnect. Site 5: with 17 of 23
    port-detected reboots; of 88 "no reboot" connections only one had it — Obývák
    2026-12-11 04:19:39, volume=50 (the boot default), the other two radios rebooted the same
    minute: a reboot the port missed (it had burnt ports against an unreachable HA and climbed
    past its old maximum). Since 0.6.0 `lmscli._boot_sign` → `SourcePorts.boot_sign` logs it
    and counts the reboot unless the port did within 120 s. Its absence proves nothing.
  - `mixer volume <n>` is the LARA reporting its level (recorded, never answered);
    `mixer volume +5`/`-5` are its buttons and need an `audg` back — see "Volume".
  - It opens a **new** CLI connection without closing the old one — after a failed write
    (firmware read). If we then close the old one, the radio may close the **new** one with an
    error and open another within 5 s (seen once, 2026-11-11 22:19:14). Harmless; left as is.

### Pointing a LARA at us (the required device-side config)

Enable **"Audio zone function"** and set the slim-server IP = HA. Two ways:
- **ELKO Configurator** (Windows), or
- the LARA **web UI** (`http://<lara-ip>`, HTTP **Digest** auth, realm "LARA"): SPA "LARA
  configurator" (index.html/index.js), section **"Audio zone function"** = checkbox
  `controll_bit_az` (config `audio_zone_enabled`) + IP fields `slim_ip_1..4` (config `audio_zone_ip`).
  Saved via its own POST — set it there, don't blind-write config over 61695.
- There is also a **CLI port 9595 + LMS username/password** (the LMS CLI). As of 0.2.0 we
  **serve it** (`lmscli.py`): line-based, space-separated, per-token URL-encoded; the server
  echoes the request with the answer appended (a trailing `?` is replaced by the value);
  `listen 1` turns the connection into a subscriber for pushed events. Implemented: `login`,
  `version`, `players`, `player`, `serverstatus`, `<mac> status/mode/power/mixer volume/time/
  title/playlist …`, plus `play`/`stop`/`pause`/`button` mapped back onto the zone actions.
  Unknown verbs are echoed unchanged and logged once — a real device teaches us the rest.

### Device facts learned in the field (2026-10/11) — general to the LARA

- **Station "File name" goes in WITHOUT a leading slash** — the radio prepends "/" itself.
  `/x.mp3` makes it request `GET //x.mp3`, which Icecast 2.4.4 (play.cz) drops at once while
  rozhlas.stream tolerates it, so the mistake only shows on some servers.
- **A stalled station is never re-dialled.** When the server stops sending but keeps the
  connection open, the LARA shows "ČEKÁM…" for ever; Play restarts it at once.
- **rozhlas.stream (82.99.175.139–142, ČRo/BlueTone) silently freezes long-lived
  connections** — 17 in 73 h across its four IPs (sometimes two IPs in the same second),
  74 in a later 18.6 days; a reconnect is always instant. `http://icecast8.play.cz/cro1-128.mp3`
  (82.99.175.137, Icecast 2.4.4, same operator) had none. No other official Radiožurnál MP3
  source exists.
- **Network Watchdog** in the LAN settings: checkbox, Period 30 s, Count 3. It **pings the
  gateway** (firmware read, 99 %) and restarts the radio after ~90–120 s without an answer —
  so it also restarts healthy radios when the router is down that long. Saving LAN settings
  restarts the radio. Recommended in the README since 0.6.0: it brings a deaf radio (below)
  back in ~2 min instead of ~29; it does nothing for a frozen one.
- **Two decoder clocks (global site-5 analysis, 2026-12-09, firmware read + field).** Playing
  its own stations the LARA regulates the VS10xx clock by how full its 128 KB ring is (it
  settles around 65–69 %), so it follows whatever rate the server delivers. **Confirmed on a
  real radio** by the site-5 relay experiment (2026-12-11/12, 3 sessions: probes "to full"
  at 150 s / +600 s / +1 800 s left 47.4/42.8/47.9, 48.4/43.5/48.6, 47.7/42.2/48.4 KB below
  full — the regulator's 48 / 43–44 / 47 predicted, a fixed clock would not). Its range
  against real time is **~−9 670…+8 205 ppm** (SC_FREQ 1102…1047; the top step matches the
  +8 205 a relay that kept the ring full measured, to 0.2 ppm). In the audio zone (SlimProto)
  that regulator does **not** run: the clock is fixed for the session, which is why we
  measured +1 640 ppm at 44.1 kHz and −3 250 ppm at 48 kHz regardless of fill, and why the
  zone needs `rate_match` (at 48 kHz it takes one of two values, see "per session" above).
  A full ring does not overwrite unread data (the TCP receive path refuses what does not fit).
- **Two different failures, told apart by the log since 0.6.0** (firmware session,
  `firmware/PRO-ADDON.md` #5, every session end at site 5 sorted, seen on several units):

  | | goes DEAF | FREEZES |
  |---|---|---|
  | who ends SlimProto | the radio, ~20 s after the last `strm-t` it heard | we do, after 90 s of silence |
  | buttons | work | dead |
  | back | by itself after ~29 min (~2 min with Network Watchdog) | power cycle only |
  | likely cause | network memory full (~60 %) | waiting without a timeout, probably on the decoder (~60 %) |

  `Player.ended_by` ("radio"/"silence") picks the probe line's wording when :80 is silent.
  A short RESET press is probably read by the main loop (~75 %): it works on a deaf radio,
  not on a frozen one. Words only — nothing reacts or recovers.
- **What makes a radio go deaf: replacing anything that is PLAYING, in both directions** (own
  measurements on a real unit, 2026-12-23, ~92–95 %). Picking another station while one plays,
  starting the audio zone over a playing station, or starting a station over a playing zone
  costs the firmware a little memory each time; the radio goes deaf until it restarts after
  10–28 station→station/zone switches, and after 13, 8, 12, 19 zone→station switches (watchdog
  restarts after 85–90 s in the test). With a Stop first: 120 + 80 station switches, 73 zone
  starts and 91 zone→station switches in a row without one. Commands, web requests and the zone
  itself do not cost memory (5 × 66 s of load, 150 commands: nothing). Hence
  `stop_station_first` (0.6.0) for the one direction the add-on causes; the other (a person
  starting a station over Spotify) it cannot influence — the README tells people to press Stop
  on the radio before every switch. The radio does **not** answer our Stop with a CLI `stop` (live
  radio, 73 cycles, 293 commands: a CLI `stop` came only when the source was switched from the
  zone to a station, `0C 01`), so there is no echo guard and the radio's stop button keeps
  working in the zone right after such a start (test 62).
- **"Alive but deaf" = the lwIP heap (firmware G4, ~70–75 %).** No pbuf pool: every pbuf, PCB
  and segment comes from one ~20 KB lwIP heap (MEM_SIZE 0x5000). The Ethernet RX refill (a
  6-slot ring of 1 536 B PBUF_RAM) stops when the heap is full, so frames are dropped silently
  while TX goes on. The MAXRTX abort below frees the heap, which is why RX returns without a
  reboot; orphaned PCBs with nothing to send never time out, which would be a permanent wedge.
  The trigger is not read (candidate: orphaned PCBs). First field line, 0.5.15, site 5 KP1
  2026-12-12 10:42: "disconnected — it closed the connection; TCP last ACK from it 0 s ago,
  last data 20 s ago, 1 segment(s) of ours unacknowledged, 11 retransmitted" while its CLI
  kept sending every 5 s; back after 88 s with a reboot. (tcpinfo's "last ACK from it" is
  Linux's `rcv_tstamp`, i.e. the last segment from it of any kind — read it as such.)
- **The ~29-minute return is most likely lwIP giving up a stuck connection (~60 %).** The
  firmware's lwIP 1.4 runs with stock constants (12 retransmissions, 20 ms slow timer,
  initial RTO 3 s): a connection with one RTT sample is aborted after 767 × ~113 ticks ×
  20 ms ≈ 28:53–29:24 — the observed 1 715–1 774 s. Its error callbacks only clear flags (no
  reset), which explains returns without a reboot. Meanwhile the radio closes SlimProto by
  itself within ~20 s and burns a source port every ~5 s on CLI reconnect attempts that never
  reach us (its receive path is deaf), while its old CLI connection stays open on our side —
  which is the socket the probe's TCP_INFO reads. Nothing in this calls for more traffic from
  us; the 0.5.15 TCP_INFO lines are how to confirm it. After a reset the kernel keeps nothing,
  so the "disconnected" line then shows the snapshot taken at our last heartbeat.
- **No soft restart outside the web UI** — none in SlimProto, the LMS CLI or the 61695
  commands we know. A wedged radio means a power cycle (a managed PoE switch can do it remotely).
- **The third-party integration `elkoep_lara`** (github.com/exKAjFASH/media_player.elkoep_lara,
  lib 0.2.1) opens a fresh TCP connection to :61695 on every 10 s poll (~8 600/day/radio),
  its `init()` switches the source to RADIO (pulls a radio out of the audio zone) and
  `pause()` sends STOP. Ask whether a site runs it before reading a freeze log.
- **HA's options form can save stale values** (site 5: `stream_watch` URLs reverted to
  `….mp` twice, 404 in the log); the add-on never writes its options. Fix: ⋮ → Edit in YAML,
  save, reload the page.

## Live test radio (since 2026-12-22)

The owner has a LARA for tests (fw 3.7.001, no speaker; since 2026-12-23 its LINE OUT can be
recorded by a sound card, `ton_zkouska.py` plays a test tone in place of Spotify and measures it). Tools, log and results: `LR3-AudioZone-sites/firmware/ziva-zkouska/`
(`ziva_zkouska.py` = raw protocol pokes, `addon_zkouska.py` = this repo's `slimproto.py` +
`lmscli.py` against the radio, `VYSLEDKY.md`). Audio zone → the PC's IP, CLI port 9090.

## Phase — on-device validation

**Done (2026-07-27, against the real LARA):** CLI connection confirmed; `strm-s` parameters found
and playback verified for 60 s; `strm-q` + `aude 0 0` stops the fetch and keeps it off; `audg`
volume applied; the CLI handshake `stop` no longer causes a flap. `strm` alone is enough — no
61695 SOURCE-select was needed.

**Done on HA (0.2.1 / 0.2.2)** — the whole loop runs: Spotify plays → LARA plays (latency now
~2 s after the buffer work); disconnect → noticed in ~5 s → after `idle_timeout` the LARA goes
back to the station list, verified working. `aude 0 0` was confirmed to only **mute**, which is
why the 61695 source switch is unconditional now.

**Done on a customer's 3-radio install (0.3.4)** — multi-radio runs, but its log exposed the
idle-countdown flap above (76 `zone OFF` against 37 `zone ON` in one log) and two
`STMu` underruns after which the LARA dropped the SlimProto connection and only came back
minutes later. The flap is fixed; the underruns are not yet explained.

**Left**
1. ~~`zone_volume` scale~~ — solved in 0.6.0, see "Volume".
2. The `STMu` underruns above — whether the flap caused them or CPU/network contention does.
3. Whether every phone in a household actually sees a zone over mDNS. Unconfirmed at the
   1-radio install (its owner was away); at the 3-radio install it is proven indirectly —
   two of its three zones had a stored login, and a login can only arrive through a zeroconf
   `addUser` from the LAN, so discovery demonstrably worked there for at least one phone.

## Build / dev conventions

- HA keeps saved options across updates → new config.yaml defaults don't auto-apply.
- Git Bash (MSYS) on the dev PC rewrites any argument starting with `/` for native Windows
  programs (`python … /cro1-128.mp3` arrives as a Windows path). Keep such paths inside the
  script text, not in argv.
- Line endings: `.gitattributes` forces **LF** (Linux container). `*.png` binary.
- Commit only when the user asks; end commit messages with `Co-Authored-By: Claude Opus 4.8`.
  main is the release branch the add-on installs from; push there directly.
- Bump `version:` in `config.yaml` on each shippable change (currently 0.1.0, scheme 0.x in dev),
  and add the matching entry to `lr3_audiozone/CHANGELOG.md` (HA shows it in the add-on's
  Changelog tab and when offering the update). English, one `## <version>` section per release.
