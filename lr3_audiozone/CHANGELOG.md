# Changelog

## 0.6.0

- **The + and − buttons on the radio work while Spotify plays.** Until now they did nothing in
  the audio zone: the radio asks the add-on to change the volume, and the add-on did not answer.
- **⚠️ Spotify may play quieter than before — turn the radio up.** Every zone start used to push
  the radio to full volume by mistake (the level was sent in the wrong scale, so anything meant
  100 %), and the radio could stay at full volume for its own stations afterwards. Now the
  add-on leaves the radio's volume alone. The radio has one level for its stations and for
  Spotify; set it with its buttons. After a power cut a LARA starts at 50 %.
- `zone_volume` still sets where the slider in the Spotify app starts, and nothing else.
- Right after this update the add-on may not know how loud a radio is until the radio enters the
  zone from one of its stations. The first press of + or − then counts from 50 %.
- **A radio no longer stays silent when Spotify starts after its own station.** In rare cases
  the radio took the command to play and then never fetched any sound. The add-on now always
  ends the previous stream first — also when it restarts a radio after a dropout, where the
  missing stop could leave the zone silent until Spotify was paused.
- **A radio that says it is playing but receives nothing is started once more.** After a
  longer interruption of the music a LARA could come back "playing" with nothing to play. If it
  has received nothing for 30 seconds, is still talking to the add-on and the music source is
  running, the add-on starts it again — once, and not again until sound has flowed. (On a test
  radio, after a 20–60 s interruption 0.5.16 stayed silent 3 times out of 3; 0.6.0 came back
  6 times out of 6.)
- **Spotify stops the radio's own station before it takes over** (`stop_station_first`, on by
  default). Replacing a playing internet station costs this firmware a little memory each time;
  after roughly 10 to 30 such switches the radio stops receiving until it restarts. If a radio is
  playing one of its stations when Spotify starts, the add-on first asks it what it is doing
  and sends it Stop — two short commands on its control port (61695), nothing else. It never
  delays the start by more than about a second. Turn it off if you prefer nothing to be sent to
  that port. The same memory loss happens the other way round, when a station is started on the
  radio over playing Spotify — the add-on cannot prevent that one, so **press Stop on the radio
  before every switch**.
- **Commands to a radio are never sent in one network packet.** A LARA obeys only the first one
  in each packet and ignores the rest, so a start could occasionally get lost. The add-on also no
  longer sends `aude`, a command this firmware does not know.
- **The log tells a radio that went deaf from one that froze.** When a radio drops out and its
  web page does not answer, the line now says which: it ended the connection itself (it has gone
  deaf — it usually comes back by itself within about 30 minutes) or it went silent (frozen, or
  without power — it needs a power cycle). The README explains both and recommends the radio's
  Network Watchdog.
- **A restart the source port missed is now caught.** Right after a restart a LARA reports
  "stopped" and its volume as soon as it logs in, and never does that on a plain reconnect. The
  log and the radio's sensor (`reboots`) now count such a restart too.
- `buffer_seconds` is marked as having no effect (the radios start at 64 KB whatever they are
  told), and it no longer influences how full the add-on keeps a radio's buffer.

## 0.5.16

- **Picking a song in a playlist plays that song.** Sometimes Spotify started the first
  song of the list instead of the one you tapped. The Spotify engine (librespot, from
  raspotify) is updated from 0.48.2 to 0.48.4, which fixes it.
- The same update stops the `base64 decoding failed` warnings in the log, and a malformed
  pairing request from the local network no longer crashes the engine.
- **Not fixed yet:** now and then (about 1 song in 80) a song stops in the middle and,
  after up to ~16 s of silence, the player moves on, sometimes skipping the following song
  too. That is a known librespot fault (a piece of the song never arrives from Spotify and
  is not asked for again); its fix has not been accepted by the librespot project yet and
  will come with a later update.

## 0.5.15

- **Less traffic to a radio that is in trouble.** After a radio drops its audio-zone
  connection, the add-on checks whether it is still alive on its web port only; it no
  longer knocks on the radio's control port (61695) at that moment. In months of logs the
  second port never told anything the first did not. (The radio search at add-on start still
  uses that port once, as before.)
- **The log says whether a failing radio's network is still answering.** When a radio's
  connection ends — it closes it itself, or goes silent — the line now adds what the Home
  Assistant box's own network stack knows about that connection: when the radio last
  acknowledged anything, and whether what we sent it was left unacknowledged. That tells a
  radio whose network has stopped from one where only the audio task hung. Nothing extra is
  sent to the radio; it is only read. (After a reset the line gives the state as of the last
  heartbeat, a few seconds before.)
- **Each radio's sensor counts its dropouts and reboots.** `sensor.lr3_lara_*` gains
  `drops`, `reboots`, `last_drop`, `last_reboot` and `counted_since`, kept across restarts,
  so Home Assistant's history shows when a radio had trouble long after the log has rolled
  over. Reboots include planned ones (a power cut, saved settings).

## 0.5.14

- **The log now tells a radio that rebooted from one that only reconnected.** Both
  connections a radio opens to the add-on (the audio zone and its control channel) are
  logged with the radio's source port. A LARA numbers its connections from one counter that
  starts again when it boots, so a port no higher than the last one seen from that radio
  means it rebooted — the line says `the radio REBOOTED` — and a higher one means it only
  reconnected, with how many connections it made in between and, after a dropout, how long
  after the audio zone dropped. Useful when a radio that froze "comes back by itself". The
  last port of each radio is kept in `/data/source_ports.json`, so restarting or updating
  the add-on does not blind it; where the add-on cannot be sure — a radio only a few
  connections from a fresh boot, or a long stretch when the add-on was not running — the
  line says so instead of guessing. Nothing is sent to the radios; the add-on only reads
  what each connection already carries.
- **`stream_watch` no longer floods the log with an address that is down.** An address that
  cannot be reached is reported every 10 minutes for the first hour, then once every
  6 hours, and gets no hourly "0 MB" summary while it is down. One dead address had filled
  a third of a Home Assistant log in three weeks, pushing everything else out.
- **`stream_watch`: an address that answers but does not stream** — it hangs up at once
  (a `.pls`/`.m3u` playlist, an "offline" page), or sends its header and then nothing —
  used to log "connected again" on every attempt: 1 400 to 5 600 lines a day. It is now
  treated like an address that is down, as above; "connected again" is said once a
  connection really streams. A stream that has played before is no longer asked whether it
  is a playlist when one reconnect is cut short.
- The `stream_watch` description now says plainly that nothing is stored: the data is
  thrown away as it arrives, the ~1.4 GB a day per address is network traffic.

## 0.5.13

- **New diagnostic option `stream_watch`.** List internet-radio addresses (`http://…`) and
  the add-on downloads them continuously from the Home Assistant box, logging every pause
  in the data of 2 s or more (with its length), every stretch where data arrives slower than
  the station plays, every dropped connection, and once an hour a short summary. Made for a radio that keeps showing "waiting" on its own station: if the
  same stream stalls here at the same moment, the cause is the router, the line or the
  station's server; if only the radio stalls, it is the radio. Off unless you fill it in.
  Each address downloads about 1.4 GB a day at 128 kbps, so empty the list when you are
  done. A malformed address is reported and skipped; it cannot stop the add-on.

## 0.5.12

- **No more "insecure secrets" warning.** Home Assistant checks password options against
  lists of leaked passwords, and the add-on's defaults were on them: `changeme` (the
  internal Icecast password) and `elkoep` (the radios' factory password). Both fields are
  now empty by default. An empty `source_password` makes the add-on use a random one, new
  at every start — nothing needs to know it, the radios do not use it. An empty
  `lara_password` means the radios' factory password, used only by `park_on_zone_off`.
- **If you see the warning now, clear both fields in the add-on's configuration** (or
  set your own) and restart the add-on — an update never changes options you have saved.
  Do **not** use the "fix" Home Assistant offers for it: that stops the add-on.
- `changeme` also let anyone on your network into the Icecast server (feed a zone or
  disconnect the radios); a random password closes that too.

## 0.5.11

- **A group may now hold a single radio, or every radio.** Each group is its own Spotify
  device, and each radio's sensor in Home Assistant names the device it is playing — so one
  LARA driving several speakers through relays can switch them by the device someone picks:
  "Terrace – seating" with just the terrace, "Everywhere – cars" and "Everywhere – terrace"
  with all the radios, and so on. Until now such groups were skipped at start-up (the log
  said so, but nothing showed up in Spotify).
- **When groups overlap, the smaller one wins** a radio they share, whatever order they are
  listed in (before, the first listed won).
- Radio names in a group may now be typed without diacritics ("Obyvak").
- **New:** a group whose name another Spotify device already has (a radio's own device,
  "LARA All", or an earlier group) is skipped, with the reason in the log — two devices of
  one name cannot be told apart in the app.
- Each group is a separate Spotify player that runs all the time (some CPU, and up to
  `audio_cache_mb` of disk), so create only the ones you will use.

## 0.5.10

- **Fixed: a radio could switch itself into the audio zone on its own.** When the connection
  to Spotify drops for a moment, the Spotify part of the add-on sometimes resumes the last
  session by itself: it loads the last song and pauses it a second later. The add-on took
  the loading for playing and switched the radio on — at one site at 5:32 in the morning,
  for two minutes of silence. In the daytime that would cut off the station someone is
  listening to. Now a radio is switched on only once Spotify really plays. Starting music
  from the phone is unaffected: the add-on now notices the music starting within a fifth of
  a second, so the first song is not clipped. When a session loads and pauses by itself,
  the log says so and no radio is touched.
- **The radio's stop button between two songs now counts.** Pressed in the second of silence
  between two tracks (or the few seconds when a track fails to load), it used to be ignored
  and the next song switched the radio straight back on. Now it silences the radio as it
  does mid-song.

## 0.5.9

Housekeeping for the pacing that keeps the delay from growing. Nothing audible changes:
the radios are steered by their own buffer, as before. What changes is where each session
starts and what the log says.

- **New zones start from the radios' real rate.** At 48 kHz the LARAs measured so far play
  about 0.33 % slower than nominal (−3250 ppm); each site still learns its own. 0.5.2 put −4800 there, misread from Icecast's byte
  counter, which Icecast refreshes only every five seconds. A six-hour session on 0.5.8
  showed the true figure three independent ways.
- **The rate a zone learns is no longer skewed by the start of each session.** Filling the
  radio's buffer at the start was being learned as if the radio played fast. After a short
  session the saved rate was off by about 1000 ppm, and the next session overshot the
  buffer target for over an hour. Now learning starts once the buffer is full enough — also when a radio joins a group
  that is already playing.
  Rates saved by earlier versions are discarded once, and the log says so.
- **The `source` figure in the five-minute log line is honest.** It is averaged over the
  whole steady part of the session and shows its margin of error. Until now the figure
  was wrong by 0.17 % most of the time and by 1.5 % now and then.

## 0.5.8

- **New sensor for a dashboard: `sensor.lr3_audiozone`.** Its state is the version running;
  its attributes say which release of the add-on that is (this one is the 34th), how many
  versions have run on this installation and when this one arrived, the last few with
  their dates, when the add-on last started, and how many radios it found. The count per
  installation starts with this release: nothing recorded updates before it, so every
  installation begins at 1. A restart is not counted, only a change of version.
- **Ready-made dashboard cards**:
  [docs/karta-na-dashboard.md](https://github.com/vlioscz/LR3-AudioZone/blob/main/docs/karta-na-dashboard.md)
  (in Czech) — one with the information above, which needs nothing else set up, and an
  optional one with a restart button. The add-on now logs its own id, which the restart
  action needs. Home Assistant lets only administrators restart an add-on, so for other
  users the guide goes through a helper button and an automation. There is deliberately no "switch off"
  button: with the add-on stopped, the radios keep trying to reconnect, about forty times
  an hour.

## 0.5.7

- **Stop on the radio now stops Spotify too — when it is the last radio listening.** Until
  now the radio's stop button could only silence the radio: Spotify on the phone played on
  into nothing (once for 81 minutes) and still showed as playing. Now, when the radio you stop
  is the last one on that Spotify device — always so for a radio's own device, and for a group
  once its last radio is stopped — the add-on ends the Spotify session there, so the phone
  stops too and the device shows up again, idle, a few seconds later. Stopping one radio of a
  group that others are still playing only silences that one radio, as before.

## 0.5.6

- **Fixed: a radio switched off with its own stop button could switch itself back on**,
  minutes or hours later — at one site three times in a day, the last at a quarter past
  midnight. The button stops the radio, but Spotify on the phone carries on playing to it;
  0.5.4 kept the radio off until that Spotify session ended, and mistook the second of
  silence between two songs for the end. Now only pausing or stopping Spotify itself (or a
  minute or more of real silence, such as a playlist running out) lets the radio follow
  Spotify again. A radio switched off at the breaker stays off the same way when it comes back.
- What to tell people: **the radio's stop button silences the radio, not Spotify.** To end it
  properly, pause Spotify on the phone.

## 0.5.5

- **The pause button on a radio is now ignored too**, like play. It used to pause just that
  radio — but the stream is live, so on resuming the radio played on behind everyone else by
  however long it had been paused, and a pause of more than about twenty seconds ended with the
  streaming server dropping the radio. The radio follows Spotify: pause it in the app. (No
  radio has ever sent pause in the logs we have, so in practice nothing changes.)

## 0.5.4

- **Fixed: pressing play on a radio could switch off the station it was playing.** The
  LARA reports its own play button to the add-on even while it is on its own stations, and
  the add-on answered by switching the radio into its audio zone — which, with Spotify not
  playing, meant silence. To the person in the room that is the radio switching itself off.
  It happened twenty-one times in two weeks at one site. Now only Spotify switches a radio
  into the audio zone; the radio's play button is noted in the log and otherwise ignored.
- **A radio stopped with its own button now stays stopped** while Spotify carries on, until
  that Spotify session ends. Before, the add-on switched it straight back on a second later,
  so the stop button seemed not to work. Note that the button stops the stream to that
  radio, not Spotify itself: the app keeps showing the radio as playing until it is paused
  there.
- **The log is now in local time**, with the offset written out (`20:41:25+0200`). It was in
  UTC without saying so — two hours off in summer — because Home Assistant's time zone did
  not reach the add-on, the same way the access token did not in 0.5.0.
- The five-minute progress line for each playing radio now also shows the lowest its buffer
  fell and the longest gap between its reports. A healthy network holds both steady; a weak
  link shows up there as dips and late reports long before it turns into a dropout.

## 0.5.3

- **Fixed: a radio could switch off in the middle of a song while Spotify kept playing**,
  and come back on with the next track. Seen twice in one morning at a three-radio install,
  both times in a track longer than six minutes, and it predates 0.5 — it happened on 0.4.x
  too, so it is not something the recent updates introduced. Spotify reports far more than
  "playing" and "paused": seeking, shuffle and repeat, corrections of the playback position,
  another phone taking over. The add-on treated every one it did not recognise as "stopped",
  and two minutes later switched the zone off. Only playback events count now.
- The log now says, once, whenever Spotify starts or stops on a zone and which event did it
  — so "the radio switched itself off" can be told apart from a pause, the end of the queue,
  or anything else.

## 0.5.2

- **The pacing now sends exactly what it means to.** Every time the add-on nudged a zone's
  rate — every few seconds — the pacing quietly dropped the slice of audio that had just come
  due, about 0.5 % of the stream in all. The steering made up for it, so nothing was audible
  and the delay held steady, but every rate it reported and learned was off by that much. The
  new log line from 0.5.1 is what showed it: the radios were taking 23 885 B/s while the
  pacing believed it was sending 24 014. Rates learned by 0.5.0 and 0.5.1 are discarded on
  update, so the first few minutes of each zone re-learn them.
- The descriptions no longer give a percentage for how far the radios are off: the 0.33 %
  quoted before was measured against the old engine, which turned out to be slightly off
  itself on that machine. Measured directly, the radios play about 0.5 % slow at 48 kHz.

## 0.5.1

- **The Home Assistant sensors now actually appear.** 0.5.0 looked for its access token
  only in the environment, but Home Assistant starts this add-on through s6-overlay, which
  keeps the environment in files instead — so the add-on found no token, said so once in the
  log, and never created a single sensor. It now looks there too.
- **First result from a real installation for the new pacing:** on a three-radio install the
  radios' buffer has held at about 108 KB and the streaming server's backlog at zero for
  hours on end, including a session of 2 h 41 min — the previous version dropped the radios
  after 2 h 16 min, every time. Room changes are pushed once.
- The five-minute backlog line no longer prints absurd figures (+2.6 MB/s) for the first
  reading after the radios rejoin — it was comparing against a sample from the evening
  before. It also shows the bytes per second actually sent, and says so if the machine's two
  clocks disagree: that is the likeliest explanation for why the new engine settled at a
  slightly different rate on that site than the old one had measured.

## 0.5.0

- **The delay that grew during long listening is fixed.** Measured on a three-radio install:
  at 48 kHz the LARAs play about 0.33 % slower than real time, so audio sent in exact real
  time piled up in front of them — twelve seconds behind the app after an hour, and after
  2 h 16 min (to the minute, on two different days) the streaming server gave up on the
  radios, the music stopped for a moment and came back twenty seconds further on. The add-on
  now sends each zone at the pace its radios actually play: it watches how full each radio's
  buffer is and adjusts by a fraction of a percent, so the delay stays at about five seconds
  however long you listen. The sound itself is unchanged. This replaces the audio engine for
  the zones (Liquidsoap is no longer in the path), so there is a new option, **Send at the
  radio's own pace** (`rate_match`): `auto` (on) by default, and `off` brings the previous
  engine back if anything sounds wrong. The five-minute log line now shows the pacing and the
  radio's buffer next to the backlog, which should stay at about zero.
- **New: a Home Assistant sensor for every radio**, `sensor.lr3_lara_xxxxxx`, whose state is
  the Spotify device that radio is playing — or `off`. It is there for automations, such as
  switching speaker relays according to which device was picked in Spotify; see
  `docs/rele-podle-zony.md`. The add-on now asks for Home Assistant API access to post it;
  it reads nothing from Home Assistant.
- **Moving music to another room no longer pushes the radio twice.** Since 0.4.3 a radio is
  told to stop its old stream first, and its "stopped" answer was being mistaken for a
  dropout, so a second push followed three seconds later and the radio buffered all over
  again — in a third of the room changes in one log.
- The start-up log names every radio in a group instead of just the first one, which made a
  two-room group look like a single radio.
- **The description of "How long LARA buffers" was wrong twice and is corrected.** Every
  session on two installs set to 4.0 s started playing at about 60 KB anyway: above about
  2.6 s the setting simply has no effect.
- The start-up banner no longer says the radios go back to their station list (that has
  been off by default since 0.3.6).

## 0.4.9

- **A radio that stops reporting itself is now visible in the log.** One of the radios at a
  customer's site went quiet in a way nothing noticed: it stayed connected and kept playing,
  but stopped sending the status messages everything else depends on. The result was over a
  day with no buffer figures, no playing state, and the automatic recovery from dropouts
  silently switched off — because it waits for a status message that never came. The add-on
  now says so after two minutes, and also reports once what the radio *is* sending instead.

## 0.4.8

- Stopping or restarting the add-on no longer leaves three `Task was destroyed but it is
  pending!` errors in the log. They came from the checks 0.4.2 runs on a radio that drops out:
  every radio drops out when the add-on stops, so every shutdown logged errors about a
  perfectly clean stop.
- If the add-on cannot reach the streaming server's statistics, it now says so once instead of
  staying quiet — otherwise the backlog measurement added in 0.4.7 could simply never appear
  and nobody would know why.

## 0.4.7

- **The log now measures how far behind the radios are getting.** After a long listening
  session a radio can end up tens of seconds behind the app — noticeable when you switch
  rooms, and cleared by stopping and starting playback. Part of that lag builds up inside
  the streaming server where nothing could see it. Every five minutes the add-on now reports
  whether that backlog is growing, and by how many seconds of audio per hour. No behaviour
  change; this is the measurement needed before the lag can sensibly be fixed.

## 0.4.6

- **A short idle timeout cuts the ends off songs — the add-on now says so.** Switching a zone
  off tells the radio to throw away everything it has buffered and not yet played, and the
  radio runs several seconds behind the app (sometimes tens of seconds after a long session).
  If the timeout is shorter than that lag, the last seconds of whatever was playing are
  discarded. Anything under 45 seconds now produces a warning in the log, and the setting's
  description explains the trade-off.

## 0.4.5

- A group that lists **every** radio is now refused, with a note in the log saying why: that
  is exactly what "LARA All" already does, and a second device for it would only be another
  name for the same thing. Groups are for picking *some* of the rooms.

## 0.4.4

- **New: your own groups of rooms.** "LARA All" has always been all-or-nothing. You can now
  define extra Spotify devices for hand-picked sets — say one called "Inside" with just the
  bathroom and the living room. Name the radios the way they appear in the Spotify app;
  capitals and the "LARA " prefix do not matter. Choosing a single room still takes priority
  over any group it belongs to.
- **Switching rooms no longer stutters.** Handing a Spotify session from one room to another
  briefly leaves both looking active, and the add-on was acting on that — switching the radio
  across and straight back a second later. Harmless before 0.4.3; since then each bounce
  re-buffers the radio, which is why switching started to feel slow. A change now has to hold
  for three seconds before it counts. Starting and stopping are unaffected.

## 0.4.3

- **Moving music from one room to another, or into "LARA All", no longer leaves a radio
  silent.** Switching a radio that was already playing used to hand it the new stream without
  stopping the old one, and this firmware does not cope: it stopped fetching altogether and
  went quiet while everything still looked correct. The old stream is now ended first.
- The log shows the add-on version again. It has been printing a blank since 0.4.0.

**And the 48 kHz change in 0.4.0 is confirmed working.** On a three-radio site: thirteen
dropouts on the day before the update, and none at all in the four days since. The radios now
fill their buffers to the brim and hold them there for over an hour instead of slowly running
dry every twenty-six minutes.

## 0.4.2

- **When a radio drops out, the add-on now checks by itself whether the unit is still alive**
  and writes the answer in the log. Until now the only way to tell a radio that has lost just
  its audio-zone connection from one that has locked up completely was for somebody to walk up
  to it before pulling the breaker. The add-on now tries its web page and its control port a
  few seconds, half a minute and two minutes after the drop, and says which it is. It stops
  as soon as the radio comes back, and it is only a connection attempt — nothing is sent.

## 0.4.1

- The first "playing" line in the log now appears about twenty seconds after a zone starts,
  instead of after five minutes. That first line is the only place you can see how much audio
  the radio actually took before it began — which is what decides whether raising the buffer
  setting achieves anything, and it was missing exactly when it was needed.

## 0.4.0

**The music should stop cutting out.** Every radio we have measured, at two unrelated sites,
consumed audio a fraction faster than the add-on could deliver it — about 39 bytes a second.
That is tiny, but it is relentless: the radio's buffer drained steadily and ran dry roughly
every 26 minutes, the sound stopped, and sometimes it did not come back on its own. It never
lined up with a track change, which is why it looked random for so long.

- **The stream now goes out at 48 kHz instead of 44.1 kHz**, which is what removes the
  mismatch. If anything sounds wrong, Output sample rate can be put back to 44100.
- **Raising the buffer was never going to fix this** and the option now says so: a radio never
  holds more than about 62 KB no matter what it is told, so a bigger setting only makes you
  wait longer before the first sound.
- **"Starting volume" now works.** It used to be sent to the radio, which ignores it on this
  firmware, while the Spotify slider stayed at full — so setting 50 % changed nothing. It now
  sets where the Spotify slider starts, which is the only volume that does anything here.
- The log says which version is running again. 0.3.10 tried to and printed `v?`.
- A zone that has just been switched on no longer reports that it has "fetched nothing" for
  however long it had been idle beforehand.

If the music still stops after half an hour, the log now shows exactly why: look for the
`playing:` lines and whether `in_buf` falls steadily.

## 0.3.10

- **The log now says which version is running.** Until now nothing did, so answering "did the
  update actually land?" meant guessing from the wording of other messages. The first line of
  the log is now `LR3 AudioZone v0.3.10 — mode=slimproto …`, which also shows at a glance
  whether the radios are being controlled at all.

## 0.3.9

- **"Ovládání LARA = off" now says so when it matters.** In that mode the add-on streams
  Spotify but never switches a radio into its audio zone — which looks exactly like a fault:
  the phone hands playback over, the Spotify device behaves perfectly, and the radio just sits
  there, off or still playing whatever station it was on. It is meant as a temporary
  diagnostic setting, and left on by accident it is silent. It now warns loudly at start-up,
  and again, naming the zone, whenever Spotify is actually playing into the void.

## 0.3.8

A radio at a customer's site stopped playing on a Wednesday evening and was still dead 38 hours
later, with a black display, until its mains lead was pulled. The add-on log now times that
precisely, and the picture it gives changes what this release does.

- **A radio that has gone quiet is no longer pushed a fresh stream.** When a LARA runs out of
  audio it reports an underrun and stops, and since 0.3.4 the add-on has immediately sent it
  the stream again. That works — 52 times in the month covered by the log. The 53rd time, the
  underrun was the last thing the radio ever said, and a second later we pushed a new stream
  into a unit that was already gone. The add-on now waits for the radio to speak again before
  pushing, so a unit that has fallen silent is simply left alone. The cost is a few seconds
  more silence when the radio is fine; the gain is that nothing is sent to one that is not.
- **The log now says when a radio is "playing" but has stopped fetching audio.** This is the
  reported symptom where the music stops while the phone still shows Spotify streaming to the
  room — and it would, because Spotify talks to the add-on, not to the radio, and has no idea
  what the radio is doing. The counters that prove it were previously invisible.
- A short progress line per playing radio every five minutes: how far in, how much fetched,
  and how full its buffer is.

**Worth checking your buffer setting.** Underruns are the root of both symptoms, and they are
frequent: 54 of them in a month at that site, almost all on the one radio that gets daily use.
It was running a buffer of 2.6 s, just under the 2.7 s that is the only value ever verified on
real hardware. If a radio of yours cuts out, raise **"How long LARA buffers"** to 4-5 seconds.
Sound then starts a few seconds later after you press play, and stops dropping out.

## 0.3.7

- **Fixes a mistake in 0.3.6: idle CLI connections are no longer closed.** 0.3.6 closed any
  control connection that had said nothing for two minutes, believing the radio polls it every
  five seconds for ever. It does not — it polls while it is playing and goes quiet otherwise.
  At a customer's site that meant **280 connections closed and 283 reopened in under four
  hours**, with every radio taking a fresh network port every two minutes. That is a slower
  version of the very behaviour seen just before a radio froze solid, so this is worth
  updating for even though nothing visibly misbehaved.
- The problem 0.3.6 was aiming at — the radio opening a second control connection and never
  closing the first — is now handled properly: the old connection is closed when the
  replacement arrives, never merely because a connection is quiet.
- **New option: how much Spotify audio each zone caches on disk** (`audio_cache_mb`, default
  200 MB). It used to be a fixed 1 GB *per zone*, so a house with three radios could put 4 GB
  of streamed music on the storage of a Home Assistant Green — which is soldered in, and gets
  written to for every track played, for a cache that only helps if the same track comes round
  again soon. Set it to 0 to switch it off; playback is unaffected either way.

Good news from the same site, on 0.3.6: all three radios stayed connected for four hours with
no dropouts, the zone stopped switching itself off between tracks (five switch-ons against one
switch-off, where an earlier log had 37 against 80), and nothing was written to the radios'
configuration port at all.

## 0.3.6

Two radios at a customer's site locked up hard enough to need the mains pulled — dead buttons,
dead web page, invisible on the network. The cause is **not identified**. This release removes
or bounds everything the add-on does that a normal Slim server would not, because that is where
an untested firmware path is most likely to be.

- **The switch back to the station list over port 61695 is now OFF by default**
  (`park_on_zone_off`). It is the one thing here that no Logitech server does — a write on the
  vendor's configuration port, into a unit that is mid-teardown of its audio zone — and it sits
  inside the sequence before both freezes. With it off, a zone that stops just leaves the audio
  zone on the display until somebody touches the radio. That is untidy; a frozen radio is a
  trip to the wall unit.
- **A radio that is not being driven is never switched off.** A LARA reports `stop` on the CLI
  as state sync after it connects, and that was taken for a button press: measured on the
  customer's log, **48 of 82 switch-offs fired on a radio the add-on had never pushed** — and
  one of those was the last thing ever sent to a unit that then froze.
- **A CLI command naming an unknown radio no longer executes against a different one.** The
  lookup fell back to "the first radio in the list", so one radio's stop, play or volume could
  land on another. It needs two or more radios to bite.
- **Timestamps on every add-on log line.** Reconstructing the freezes meant inferring the time
  of each line from the Liquidsoap output around it; the best answer available was a two-hour
  bracket.
- **Dead sessions are detected and closed.** A radio answers our 5 s heartbeat, so silence for
  90 s (SlimProto) or 120 s (CLI) means the socket is abandoned however healthy TCP thinks it
  is. One such socket stayed open for eight hours against a radio that had frozen, with nothing
  in the log to say so. This is diagnostics, not a cure — nothing was accumulating.
- A radio that reconnects now has its previous SlimProto session closed, as real LMS does.
- **Default buffer raised to 2.7 s (64 KB at 192 kbps)** — the only value ever validated on
  hardware. 1.5 s shipped since 0.2.1 and was never probed. **Default `idle_timeout` raised to
  60 s**, so every zone transition — the code path under suspicion — happens far less often.
  These two are changed defaults, so **existing installations keep their old values**: set them
  by hand in Configuration.

If your radios have never locked up, `park_on_zone_off` can be turned back on to keep the old
tidy-up behaviour.

## 0.3.5

- **New option: "Spotify access from outside the network", off by default.** Until now the
  add-on stored the Spotify login of whoever first selected a zone, which quietly registered
  that zone with Spotify's servers: from then on **that one account saw the radio from
  anywhere in the world**, while the rest of the household only ever saw what local discovery
  gave them. With the option off, no login is stored, and the zones are offered to everyone
  on your own network and to nobody outside it.
- **Turning it off also releases an account that is already stored** — every saved login is
  deleted when the add-on starts, including those of radios that happen to be switched off at
  the time. This is the way to hand a system over to its owner after setting it up with your
  own phone.
- **Updating changes behaviour**: the option is new, so existing installs get the new default
  and their stored login is deleted at the first start. Every zone then has to be selected in
  the Spotify app once more. To keep the old behaviour, turn the option **on** in
  Configuration before or right after updating.
- One trade-off worth knowing before you leave it off: if librespot restarts — it does, when
  the connection to Spotify drops — the zone comes back unclaimed and somebody has to pick it
  in the app again. With the option on, the stored login let it rejoin by itself.
- The Spotify login and the cached audio now live in separate directories, so releasing a
  login no longer throws away up to 1 GB of cached audio per zone.
- Worth knowing either way: having the login stored is **not** ownership. Anyone on the
  network can take a zone over, and doing so replaces the stored login with theirs.

## 0.3.4

- **Music no longer stops mid-album and start again a few seconds later.** The idle countdown
  was started by the first non-playing moment of a session and then never restarted, because
  the code that cleared it only ran when a radio was pushed to a *new* mount. From
  `idle_timeout` seconds after that first moment onwards, a single one-second gap — the pause
  between two tracks — switched the zone off instantly, and the next tick switched it back on.
  On a customer's install this fired dozens of times a day. The countdown now restarts on
  every tick the zone is playing, so only a real pause of `idle_timeout` seconds ends it.
- **Switching a zone off no longer happens twice.** Our own `strm-q` makes the LARA report
  `stop` back over the LMS CLI, which was taken for a button press: the radio was parked on
  its station list twice, and a late echo could kill a zone that had just started again.
  Stops coming from a radio we ourselves stopped within the last few seconds are now ignored;
  a stop genuinely pressed on the radio still works.
- **An underrun no longer leaves a radio silent for minutes.** When the LARA stops playing but
  keeps its control connection, nothing noticed — the add-on still believed it was playing and
  never pushed the stream again, so the radio stayed quiet until it happened to reconnect.
  It is now detected and the stream is pushed again (at most once every 15 s).
- **librespot's own log now appears in the add-on log.** It was written to a file inside the
  container, where nothing outside a shell could see it — and it is where "Published zeroconf
  service", "Authenticated as …" and connection failures to Spotify are reported, i.e. the
  answers to why a zone is missing from the Spotify app or keeps dropping out.

## 0.3.3

- **Volume is back in the Spotify app** — librespot handles it in software again and the
  slider is the single control. `--volume-ctrl fixed` is gone: it strips the Connect device
  of its volume capability entirely (that's why the slider had disappeared), and the radio
  has nothing to hand volume to — on fw 3.7.001 its buttons only mute/unmute during zone
  playback and `audg` has no audible effect.
- `mixer volume` / `mixer muting` from the radio are recorded as state and logged at INFO,
  as evidence for anyone who wants to give those buttons a real effect one day.

## 0.3.2

- Attempt to make the LARA's volume buttons drive the volume (answering their
  `mixer volume` with `audg`). On fw 3.7.001 this turned out to change nothing audible —
  superseded by 0.3.3.

## 0.3.1

- **The display shows the playing track** (title + artist) instead of the zone name.
  The track comes from the librespot event hook and is served over the LMS CLI, which is
  literally the LARA's two display lines.

## 0.3.0

- **One Spotify Connect device per radio**, named after the radio's own configured name;
  with two or more radios also a group device (**"LARA All"**) that plays to all of them.
  A radio's own device takes precedence over the group.
- Discovery: fw 3.7.001 never answers the UDP probe, so radios are found by a TCP sweep
  of the /24 on port 61695 — also the only source of their names.
- The controller now owns the per-zone Liquidsoap processes (starts, restarts, stops them).
- New options: `group_name`, `lara_name_prefix`, `scan_subnet`. `zone_name` is now only the
  fallback used when no radio is found.

## 0.2.2

- One way to leave the zone: `strm-q` + mute + return to the station list, always.
  The `lara_off_action` option is gone — every other value left a dead zone on the display.
- `idle_timeout` default lowered to 8 s. A track change does not count as a pause.

## 0.2.1

- Latency cut from ~4.5 s to ~2 s: the LARA's buffer is now derived from the new
  `buffer_seconds` option, Icecast burst-on-connect is off, Liquidsoap's input buffer
  is smaller.
- On zone-off the LARA is parked on its station list over port 61695 (this is the one
  path that needs `lara_username` / `lara_password`), because `aude 0 0` alone only mutes.

## 0.2.0

- **The fallback radio is gone.** The add-on drives the LARA directly: Spotify plays →
  zone on; idle for `idle_timeout` → zone off. Options `fallback_enabled`, `fallback_url`,
  `fallback_delay` removed — re-save the add-on configuration if the update complains.
- **LMS CLI server** on :9595 — the LARA really does log in there and poll for state;
  serving it is required for its display and buttons.
- `strm-s` parameters verified on a real LARA (fw 3.7.001): `server_ip=0` is what makes
  the radio actually fetch the stream; 60 s of continuous playback, zero underruns.
- New options: `idle_timeout`, `zone_volume`, `cli_port`, `cli_username`, `cli_password`.

## 0.1.0

- Initial scaffold: Spotify Connect (librespot → Liquidsoap → Icecast) + a minimal Slim
  server (SlimProto :3483) that pushes the stream to LARA radios.
