# LR3 AudioZone — Home Assistant Add-on

**English** | [Česky](README.cs.md)

[![Add repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fvlioscz%2FLR3-AudioZone)

**Spotify Connect → ELKO EP "LARA".** The add-on finds LARA radios on your network and
**offers each of them in Spotify as its own Connect device**, named after that radio — plus
"LARA All", which plays to all of them at once. You pick where the music goes on your phone,
and the add-on switches the radio into its **audio zone** (acting as a **Slim server**). When
you stop playing, the radio is released back to its own controls. No fallback radio, no presets.

> **Where this comes from.** LR3 AudioZone grew out of
> **[LR3-Stream](https://github.com/vlioscz/LR3-stream-addon)**, which was just the stable
> Icecast stream plus Spotify Connect, with no control over the radios. **LR3-Stream is no
> longer maintained** (last change August 2026) — all the work happens here now. If you are
> running it, this add-on replaces it: the same stream, and it drives the LARAs as well.

```
 "LARA Bathroom"   librespot ─► pacer ─► ffmpeg ─► Icecast /lara_f2231c ──► LARA Bathroom
 "LARA Living rm"  librespot ─► pacer ─► ffmpeg ─► Icecast /lara_aabbcc ──► LARA Living room
 "LARA All"        librespot ─► pacer ─► ffmpeg ─► Icecast /all ─────────► both at once

        SlimProto server (:3483) ── strm ──► radios  (tells them what to fetch)
        LMS CLI server  (:9595) ◄── state + buttons ── radios
```

## How it works

1. On start-up the add-on **scans the network and finds LARA radios** along with their names
   (TCP 61695 sweep).
2. For **each radio** it starts its own **librespot** → the radio shows up in Spotify as a
   separate Connect device named after it (e.g. "LARA Bathroom").
   With **two or more** radios there is also **"LARA All"**, which plays to all of them at
   once, and you can define **your own groups** of hand-picked rooms (`groups`).
   With a single radio the group device is not shown — it would just be a second name for the
   same speaker.
3. Each zone's audio is encoded to MP3 and goes into its own **Icecast** mount. When Spotify
   is not playing, the mount carries silence — so it never goes down and a LARA can start
   fetching it at any time. It is sent **at the pace the radios actually play**, not by the
   clock: a LARA runs a fraction of a percent off real time, and audio sent in exact real time
   used to pile up in front of it until the delay reached tens of seconds (`rate_match`).
4. The add-on is also a **Slim server** — two services:
   - **SlimProto** on TCP `:3483` — audio transport (start/stop) and the radio's volume.
   - **LMS CLI** on TCP `:9595` — the text channel the LARA uses to ask what is playing and to
     send its own button presses back to us. This is also how we feed it the **track title and
     artist**, so the display shows the playing track, not the zone name.
5. When Spotify starts playing, the add-on sends `strm-s` to the affected radios → they **switch
   into the audio zone** and play. A radio's own device takes precedence over any group: start
   music on "LARA Bathroom" in the middle of a group session and the bathroom leaves the group
   while the others keep playing.
6. **Volume has two controls:** the slider in the Spotify app, and the radio's own + and −
   buttons. The radio keeps one level for its stations and the audio zone alike, and the add-on
   leaves it as it is when a zone starts — so a radio turned down for its stations plays Spotify
   quietly too. After losing power a LARA starts at 50 %.
7. When Spotify stops and `idle_timeout` passes, the add-on sends `strm-q`, which stops the
   sound. The radio keeps showing the audio zone until somebody touches it; switching it back
   to the station list over port 61695 is **opt-in** (`park_on_zone_off`, off by default — see
   the note below).
8. **The radio's own buttons:** only Spotify switches a radio into the audio zone — play and
   pause on the radio are ignored. **Stop** silences that radio; if it was the last radio
   playing that Spotify device (always, for a radio's own device; for a group, once its last
   radio is stopped), Spotify itself is stopped as well, so the phone stops too.

> **New radio on the network?** The set of Connect devices is fixed at start-up — after adding
> a radio, **restart the add-on**. Until then the add-on does control it (it follows "LARA All"),
> but it gets no Spotify device of its own.

## Prerequisite: point the LARA at HA as its slim server

Every LARA must have **"Audio zone function"** enabled in its configuration, with the slim
server IP set to your HA address and the **CLI port** matching the `cli_port` option
(default 9595). Set it either in the **ELKO Configurator**, or directly in the **LARA web UI**
(`http://<lara-ip>`, admin/password login) → the **"Audio zone function"** section.
The SlimProto port is 3483.

## Configuration

| Option | Default | Description |
|---|---|---|
| `port` | `8121` | Icecast stream port (this is where the LARA fetches audio from). |
| `source_password` | empty | Icecast internal password (stream source and admin page). The LARA does not need it. Empty = a random one at every start; the old default `changeme` is on the leaked-password lists, which is why Home Assistant may report this add-on as using insecure secrets — clear the field. |
| `bitrate` | `192` | Bitrate of the MP3 sent to the LARA (kbps). |
| `spotify_bitrate` | `320` | Spotify quality (96/160/320). Needs Premium. |
| `samplerate` | `48000` | **Leave this alone.** At 44100 every LARA measured consumes audio about 39 B/s faster than we can deliver it, so its buffer bleeds out and the music stops roughly every 26 minutes — whatever the buffer is set to. 48000 removes the mismatch; 44100 is kept only for comparison. |
| `rate_match` | `auto` | **Leave at `auto`** (= on). Sends each zone at the pace its radios really play, so the delay stays at about 5 s instead of growing by 12 s an hour until the radio is dropped. `off` = the previous engine (Liquidsoap, exact real time). |
| `spotify_remote_access` | `false` | Off: no Spotify login is stored, zones are visible to everyone on your network and to nobody outside it (turning it off also deletes a login stored earlier). On: the last account to select a zone stays logged in and sees it from anywhere — which is not ownership, anyone on the network can still take the zone over. |
| `audio_cache_mb` | `200` | Spotify audio cached on disk **per zone** (0 = none). It was a fixed 1 GB each until 0.3.7 — four zones meant up to 4 GB written to the HA Green's soldered storage. |
| `zone_name` | `Audio zóna` | Fallback name — used only when no radio is found. |
| `group_name` | `LARA All` | Name of the device playing to all radios (only with 2+ radios). |
| `groups` | `[]` | Your own extra devices for hand-picked sets of rooms, e.g. "Inside" = bathroom + living room. Name the radios the way they appear in Spotify; the "LARA " prefix and capitals do not matter. A group may also hold a single radio or all of them, and a radio may be in any number of groups — a second name for the same speakers is what switching relays by the chosen device needs ([docs/rele-podle-zony.md](docs/rele-podle-zony.md)). When groups overlap, the smaller one wins a shared radio. The name must not be taken by another device. Each group is a separate Spotify player running all the time (CPU, and up to `audio_cache_mb` of disk), so create only the ones you use. |
| `lara_name_prefix` | `true` | Prefix names with "LARA " ("LARA Kitchen" vs. "Kitchen"). |
| `scan_subnet` | empty | Subnet to sweep, e.g. `10.0.0`. Empty = the one HA lives in. |
| `zone_volume` | `90` | Where the Spotify slider starts for each zone. `0` = leave it at full. It sets the Spotify volume only; the radio's own level is left as it is and changes with the buttons on the radio. |
| `buffer_seconds` | `2.7` | **No effect.** The radios (firmware 3.7.001) start playing at 64 KB whatever they are told; the option is kept only so saved settings stay valid. |
| `idle_timeout` | `60` | Seconds of Spotify silence before the radio is released. **Do not set this low** — see the warning below. Under 45 the add-on warns you in the log. |
| `control_mode` | `slimproto` | `slimproto` = control the LARA. `off` = discover and log only; for short diagnostic windows only, see below. |
| `park_on_zone_off` | `false` | Off: when the music stops, only the stream is stopped; the radio keeps showing the audio zone until somebody touches it. On: also switch the source back to the station list over port 61695. Read the note below before turning it on. |
| `stop_station_first` | `true` | When Spotify starts on a radio that is playing one of its own internet stations, first ask the radio what it is doing and send it Stop (two short commands on port 61695, no password). Replacing a playing station without a stop makes the radio go deaf after roughly 10 to 30 switches — see "Radios dropping out" below. Never delays the start by more than about a second. Off: the zone starts straight over the station, as before 0.6.0. |
| `cli_port` | `9595` | LMS CLI port — must match "CLI port" in the LARA's configuration. |
| `cli_username` / `cli_password` | empty | Login the LARA sends on the CLI. Leave empty if it has none. |
| `lara_username` | `admin` | LARA user — only needed for `park_on_zone_off` (port 61695). |
| `lara_password` | empty | LARA password, only for `park_on_zone_off`. Empty = the radio's factory password; fill it in only if you changed it on the radios. |
| `lara_hosts` | `[]` | Manual LARA IPs for when the scan can't find them. |
| `stream_watch` | `[]` | Diagnostic: internet-radio addresses (`http://…`) to download continuously, logging every pause of 2 s or more, slow delivery and every dropped connection — to tell a radio's own trouble from the network's. Nothing is stored (the data is thrown away at once), but each address moves about 1.4 GB a day at 128 kbps; empty it when done. |

> **Updating from 0.1.x?** The `fallback_enabled`, `fallback_url` and `fallback_delay` options
> are gone. If the add-on complains about unknown options after updating, open its
> **Configuration** and save it again (the Supervisor keeps previously saved options).
> `fallback_delay` was replaced by `idle_timeout`.

## Home Assistant sensors

Every radio gets a sensor, `sensor.lr3_lara_xxxxxx` (the last six characters of its MAC; the
exact names are listed in the add-on log at start-up). Its state is the **Spotify device that
radio is playing** — "LARA Terrace", "LARA All", one of your groups — or `off`. Use it in
automations: for instance, one LARA driving several speakers through relays can switch them
according to which Spotify device was picked. A step-by-step guide with a ready-made
automation (in Czech): [docs/rele-podle-zony.md](docs/rele-podle-zony.md).
Since 0.5.15 its attributes also count the radio's trouble: `drops` (lost audio-zone
connections), `reboots` (times it came back from a restart — planned ones like a power cut or
saved settings included), `last_drop`, `last_reboot` and `counted_since`. Home Assistant's
history then keeps when it happened, long after the add-on log has rolled over.

Since 0.5.8 there is also **`sensor.lr3_audiozone`** for the add-on itself: its state is the
version running, and its attributes say which release that is, how many versions have run
on this installation (counted from 0.5.8 on) and when the add-on last started. Ready-made
dashboard cards are in [docs/karta-na-dashboard.md](docs/karta-na-dashboard.md) (in Czech):
one with this information, which needs nothing else set up, and an optional one with a
**restart button** that also works for users who are not administrators.

## ⚠️ A short `idle_timeout` cuts the ends off songs

Ending a zone tells the radio to throw away everything it has received and not yet played, and
the radio is always several seconds behind the app — about five with `rate_match` on, and up
to half a minute with it off, once a long session has built up a backlog. If the timeout is
shorter than that lag, the last seconds of whatever was playing are discarded. One site ran 20 s and the
customer reported that *no song ever finished*. **60 is a good value**, and the only cost is the
zone lingering on the display a little longer after the music stops.

## ⚠️ Radios dropping out or locking up

LARAs (firmware 3.7.001) fail in **two different ways**, seen on several units, and the add-on's
log tells them apart (since 0.6.0; from a reading of the firmware and every dropout at one
three-radio site):

- **The radio goes deaf** — it keeps sending but receives nothing (most likely its small
  network memory has filled up). It ends its audio-zone session by itself, its web page does not
  load, but its buttons still work. It **comes back by itself after about 29 minutes.** The log
  says *"it is restarting, or it has gone deaf"*.
- **The radio freezes** — everything stops: buttons, display, network. The add-on closes the
  session after 90 s of silence. Only **unplugging the power** brings it back. The log says
  *"it has most likely frozen as a whole (or lost power)"*.

**What makes a radio go deaf** (our own measurements on a real unit, December 2026): replacing
**anything that is playing**, in either direction — picking another station while one plays,
starting Spotify over a playing station, or starting a station over playing Spotify — costs the
firmware a little memory each time, and after roughly 10 to 30 such switches the radio goes deaf
until it restarts. Stopping first avoids it: 200 station switches, 73 Spotify starts and 91
station starts over Spotify in a row, each with a Stop before it, without a single deaf radio.
Since 0.6.0 the add-on stops a playing station before Spotify takes over
(`stop_station_first`); the other direction is up to whoever is at the radio. So: **press Stop
on the radio before every switch** — before picking another station, and before switching from
Spotify to a station.

**Recommended: switch on the radio's Network Watchdog** (in its LAN settings: checkbox, period
30 s, count 3). It pings the router and restarts the radio when it gets no answer for about
90–120 s — so a deaf radio is back in ~2 minutes instead of ~30. It does not help a frozen
radio. Be aware that it also restarts healthy radios whenever the router is down for longer
than about two minutes (and saving the LAN settings restarts the radio once).

The add-on never answers either failure with retries or extra traffic; it only reports. (The one
restart it does make is for a radio that says it is playing but has received nothing for 30 s
while the music source is running — once, not again until sound has flowed.) Since
0.4.2 the log says whether a radio that drops off still answers on its web page, and since
0.5.15 what Home Assistant's own network stack knows about the radio's connections.

If it happens to you: **before** pulling the mains, try a short press of the RESET pin — if it
works, the radio had only gone deaf; if nothing happens, it had frozen. To take
the radios completely out of the loop, un-tick "Audio zone function" in each radio's own web UI.
Do **not** use `control_mode: off` for that: with the add-on's ports closed the radios retry
them constantly (measured at ~40 fresh connections an hour against ~0.35 in normal operation),
which is harder on them than running normally. **Set it back to `slimproto` afterwards** — while
it is `off` the radios never play, and the only sign of it is a warning in the log.

## Status

- ✅ **In daily use at several installations**, including two three-radio sites.
- ✅ **The whole loop works on real hardware** (fw 3.7.001): Spotify starts playing → the radio
  switches into the audio zone and plays; stop the music → after `idle_timeout` it is released.
- ✅ **The dropouts every ~26 minutes are fixed** (0.4.0, confirmed in the field): the output
  moved to 48 kHz. Thirteen dropouts the day before the change, none in the four days after,
  and the radios now hold a full buffer for over an hour instead of slowly running dry.
- ✅ **Moving music from one room to another** no longer leaves a radio silent (0.4.3) and no
  longer stutters (0.4.4).
- ✅ **The display shows the playing track** — title and artist go out over the LMS CLI (:9595).
- ✅ **The delay no longer grows during long sessions** (0.5.0, confirmed in the field). It
  used to grow by 12 s an hour until the radio was dropped after 2 h 16 min. Since the
  add-on started sending at the radios' own pace, a three-radio site has held a steady
  buffer and zero backlog for hours, including a 2 h 41 min session.
- 🔎 **Open:** the radios' own dropouts and freezes above (a firmware matter; the log tells
  which one it was).
- Test tool that needs no add-on deployment:
  `python tools/zone_test.py <this-machine-ip> --proxy <mp3-stream-url>`
