# Design notes

Decisions made while designing Bridgework. Screen mockups:
https://claude.ai/artifact/4vgAS91GRf1za8ZKGukmdf

## The app

Three areas, plus a settings gear on every screen:

- **Library** – every song, in folders that are real folders in Google Drive.
  Shows song setup status (what's missing, with Resume) and Google Drive status
  (on this Mac / uploading / online only). Arrangements can be marked read only.
- **Song editor** – everything about one song, in tabs:
  Reference · Stem Mix · Lyrics · Custom tracks · Arrangements.
  A song title picker at the top switches songs (search, "this service" /
  folder / all songs filters, ‹ › to step through the service). No picker while
  importing a new song.
- **The service** (a tab named by its date and Library folder, with an arrow that
  switches services) – build the Live set for a Planning Center plan (weekend,
  students, young adults, special services).

Importing is an action (Library → Import song), not a screen. It opens the new
song on Stem Mix.

**Find** (⌘K, or the button at the top) is for people who don't know yet where things are. It lists the app's
places by the words they'd use ("metronome", "gap", "dark mode"), and songs; "all hail lyrics" goes straight to that
song's lyrics. It goes there, opens the panel and outlines it, so next time they know the way. It never changes
anything, and there's no AI in it. If the chat comes (the `chat` branch, where ⌘K is its own), a model only has to
choose from the same list (`FIND` in `find.js`) when someone asks in a way the words don't catch.

## Song data

Lyrics, slide timing and custom tracks belong to the **song**, attached to its
sections. Arrangements are orders of sections, so everything follows when
sections move or repeat. An arrangement can override a spot (shown as "custom
in this arrangement").

## Stem Mix

- MultiTracks downloads stay untouched. Everything Bridgework writes goes in
  a `Bridgework` folder inside the song folder.
- Every stem keeps its own track. Stems reach the auxes through **sends** to
  return tracks; aux returns go to interface outputs.
- Stem → aux by name rules (Settings → Auxes & stem rules). Live instruments
  (drums, bass, acoustic) and Reference are never routed by default but stay in
  the set for rehearsal exports. EG and Keys stems are chosen per song (lead or
  rhythm; lead or pads).
- Waveform per stem with play / scrub / solo to check routing by ear.
  (Built: song editor → Stem Mix. Routing changes are saved with the
  song in `Bridgework/song.json` and used by every build; Save & build makes
  the straight-through song set.)
- **Reference track**: optional .wav/.aif/.mp3, auto-synced to the stems
  (offset, or warp if it's a different version), with nudge. (Built: pick a
  file from the song folder, set the start offset with nudges, listen against
  the Guide; a WAV reference goes into the set as an unrouted Reference track.
  Auto-sync and warping a different version are still to come.)
- **AbleSet Sections track**: one clip per section on its real downbeat (the
  MultiTracks section markers); **Count In** runs from bar 1 to the first
  section. The Guide is what runs a bar ahead (its cue is in the bar before).
  Section labels can be corrected before building.

## Lyrics and ProPresenter

- ProPresenter is driven by MIDI on Network (Session 1), channel 1:
  - **note 19** – trigger slide, **velocity = slide position in the selected
    ProPresenter arrangement** (1 = first slide).
  - **note 18** – trigger playlist item, velocity = position in the playlist.
- At every cut in an arrangement the **Guide switches one bar early**, so its
  spoken cue announces the section you're jumping to. Lyrics will need the same
  care: a cue sung as a pickup just before a cut belongs to the next section
  (check when lyrics are placed into arrangements).
- Each Live arrangement gets a ProPresenter arrangement in exactly the same
  order (every repeat listed). Cues are numbered 1, 2, 3 … straight through so
  ProPresenter's Next slide is always correct if tracks stop.
- Velocity tops out at 127: warn if an arrangement has more slides.
- Partial sections (half chorus) get their own group.
- **Combined lyrics tracks**: one MIDI clip per slide, clip name = lyric text,
  track name has `+LYRICS`. AbleSet shows the lyrics; Live still plays the
  ProPresenter notes. 2-line slides join lines with ` \ `.
  A layout's cue times are a subset of the chunks' (Default) times, unless a section keeps cues of its own.
- Only the chosen layout's lyrics track goes in the service set.
- Lyric sources (Import lyrics menu): Planning Center (default), a ProPresenter
  .pro file, or a text file (headings like VERSE 1, [Chorus], Bridge:; blank
  lines are ignored: every line is a chunk),
  or typed.
- **Song lyrics** live in `<song>/Bridgework/lyrics.json`: every cue is
  stored against the section it's sung in, with its offset from that section's
  downbeat (negative = pickup). Any arrangement or service lays each section's
  cues wherever that section lands. Layouts: Default (the chunks), plus any made in the editor. A set made
  elsewhere keeps its own track names ("1 Line" becomes the chunks, "2 Line" a layout).
- **Lyrics text comes from Planning Center**: each arrangement's `lyrics` field
  (plain text with CAPITAL section headings, e.g. from the SongSelect import).
  Blocks are mapped to the song's sections by name; a section like "Pre Chorus"
  with numbered blocks (PRE-CHORUS 1, 2) takes block n for its n-th run in the
  song. Default = one line per slide (the chunks); other layouts group them. The editor fixes the rest
  (split / merge / edit / add slides, change the mapping). Replaces importing
  CCLI into ProPresenter first.
- **Lyrics editor** lives in the song editor (Lyrics tab), one song at a time.
  It shows only the song's core lyric sections (Verse 1, Chorus ...), never the
  whole song, which depends on the arrangement. Each is a rounded box with its
  slides left to right and, aligned beside them, one row per slide for editing.
  Which core section each song section uses is matched by name (and set in the
  Arrange view). Option-Return splits a slide at the
  cursor and Backspace at the start of a slide joins it to the one above, as
  in ProPresenter. Arrangements and services build their slides from these
  groups in section order. Import from any of the
  song's Planning Center arrangements (read only).
- **ProPresenter export** (Export to ProPresenter in the song editor, and in
  service builds for songs whose lyrics come from text): **one .pro holds every
  layout** – each lyric section as a group per layout ("Default Verse 1",
  "<layout> Verse 1"): Blank first, then all the Default groups, then each layout's. Arrangements come per layout, "<name>
  Default" and "<name> <layout>": "Song" (the song in its own order) and one per
  Planning Center arrangement. Slide look is copied from style files
  (`Tracks/Template/ProPresenter Style (1 Line).pro` / `(2 Line).pro`, else the
  the first song with "1 Line"/"2 Line" presentations). Group colours follow the
  church defaults (Verse blues, Chorus reds, Bridge purples, PreChorus pink, Tag
  red, Intro/Ending/Outro olive, Interlude/Vamp/Turnaround green, Blank black;
  numbered sections beyond the list use their base colour); table in pro_build.py.
  Settings > Colors can change them for the church (`section_colors` in
  Config/settings.json, changes only), and the Song tab for one song
  (`colors` in song.json); `pro_build.colors_for` puts the three together. A
  file gets its colours when it's written, so one already exported keeps its old
  ones until it's exported again.
- **Blank slides between sections**: when an arrangement is built, a section
  with no lyrics (Intro, Interlude, Instrumental, Ending, a turnaround) that is
  longer than 2 bars gets a blank slide at its start; a shorter one keeps the
  previous slide up (`lyric_text.HOLD_BARS`), and so do the bars a lyric
  section is stretched over (`timing.extend`): the blank waits for the end of
  the stretch. A service can say otherwise (`production.lyrics_hold`): in a
  song's sections, the white Lyrics bar runs on for as long as the last words
  stay up, and dragging its edge changes it. The service's choices go into
  the steps themselves (`service.screen_choices`), so the set, the Spanish and
  the ProPresenter arrangement count the same slides.
- **Songs without section markers**: the sections come from the Guide track's
  clip labels in MultiTrack.als (or a hand-built set in the folder): the Guide
  is cut at each cue, a bar before its section, so each section starts a bar
  after its clip. Labels are written out (V1 → Verse 1, PreCH → Pre-Chorus,
  CH → Chorus); a clip still named after the track (the tail) is skipped.
  Unwarped clips store their start in seconds, warped ones in beats. When the
  sections change, the lyrics are matched to them again by name.
- **Lyric sections vs song sections**: identical lyric sections (Planning
  Center's CHORUS 1 and CHORUS 2 with the same words) are merged into one
  (CHORUS), tapped once and played wherever either was. Each lyric section
  lists the song sections it "Plays at" (link / unlink; ✂ splits a lyric
  section at a slide, ⤒ joins it onto the one above). Its length is the song
  section's, changed by dragging the end of the bar under its slides
  (timing.extend, beats, may be negative); slides past the end, or not tapped,
  are greyed and left out of the export. Back-to-back song sections with the
  same lyrics count as one stretch when the slides run past the first.
- **Lyric editor** (song editor → Lyrics): one screen for the slides and their
  timing. At the top, the tap controls; under them a bar for the whole song
  with every section (lyric sections in their ProPresenter group colour) and a
  mark at each slide change of the version shown; then the layouts
  bar; then each lyric section with its slides, its text rows (each row
  starts with when that slide shows, as bar.beat) and Autofill / Record /
  Delete in its header.
- **Tap timing** (in the lyric editor): plays chosen stems
  (every stem plus the song's reference recording by default — the reference is any audio file in
  the song folder or Bridgework/Reference, with an offset in seconds —
  otherwise Guide, BGVS, Choir, Piano) in the browser; Space marks the next
  1-line slide (or a blank for a lyric-less section longer than a bar),
  Backspace undoes, Return plays/pauses, **Record sections** records one lyric section at a time: a two-bar
  pre-roll with a one-bar click count-in, taps until the section's last slide (or its end), a short pause,
  then a one-bar pre-roll into the next section that still needs taps. Each
  section can be recorded again on its own. The highlighted row is the slide
  currently showing. **Only the core lyric sections are tapped, once each** (against any
  one of their occurrences, picked from a menu); that timing, in beats from the
  section's downbeat, is reused every time the song comes back to the section
  and in every arrangement. Taps snap to the downbeat by default (or 1/2, 1/4,
  1/8). **Autofill** spaces a section's slides on downbeats (e.g. every 2
  bars) so only odd sections need recording; a tapped slide can be nudged with
  ← / →. **Slides show on export** (per song: on the beat, 1 beat or 2 beats
  early) moves every slide that much earlier when sets are built; taps stay on
  the grid.
  Blanks go on the downbeat of sections without lyrics. 2-line slides change
  at the 1-line slide that starts them. Songs with tapped lyrics get +LYRICS
  clips and a matching ProPresenter arrangement (exact slide order) in song sets
  and services, like songs with hand-made cues.
- **Where timing comes from**: existing hand-made cue tracks (`lyrics-import`
  finds the cue track, the .pro and the arrangement it was made for); new songs:
  match CCLI blocks to sections (drag in the app), then **tap along once**,
  quantized to the grid (1/4 or 1/8 note, a setting). a layout's cues follow the chunks.
- **Services**: one `+LYRICS` track (`--lyrics Default|<layout>|@default`); each song's
  cues number from 1 in its own presentation; a "ProPresenter Items" track plays
  note 18 at every plan item (velocity = playlist position) so ProPresenter is
  on the right song. A song's cues never cross into the next song.

## Custom tracks

Recorded audio, imported audio files or recorded MIDI, stored with the song.
Each is **rehearsal only** or routed into the Live set (e.g. a house bass that
replaces the MultiTracks bass, an extra guitar part, a sub bass MIDI part for a
template instrument). The key each was recorded in is saved, so every track is
pitched correctly when the song is transposed.

Rehearsal mixes come from **Settings → Rehearsal rules** (role ↔ Planning Center
positions, what to highlight, a "without my part" version, click/guide).
- Song editor export: this song only, one mix per role, saved as files named
  for the Planning Center **arrangement** (uploaded by hand; the app never
  writes to Planning Center).
- Services export: whole set with transitions and/or per song, one mix per
  scheduled person, saved as files named for the **service plan**.

## Services (the Live set)

Track order, top to bottom:

1. Locators – one per Planning Center item, named from Planning Center;
   non-song items get `[nosong]` for AbleSet. Stop markers are `STOP +STAY` or
   `STOP +JUMP` locators.
2. Production group – LTC, Video 1, Video 2, ProPresenter item (note 18),
   trigger enables.
3. Drum Pad (Aux 2) – instrument from the template, live input.
4. Transition pads (Aux 8) – instrument from the template; clips hold the root
   note of the next song.
5. Click, Guide, Sections, Lyrics – one track each for the whole service.
6. One group per song with its stems.

Details:

- **Where it's saved** – `Tracks/Services/<service type>/<date> <service type> - <plan title>/`
  holds `<service type> <date>.als` and `.proplaylist` (always the current set; the
  previous build is copied to `History/<time>/` first), `service.json` (our state and the
  Planning Center plan id), `history.jsonl` and `ProPresenter/`. Audio stays in the Library,
  referenced relative to the set. Template and Samples live in `Tracks/Config/`
  (`bridgework migrate-layout` or Settings moves an older folder there).
- **Flow** – songs with no Planning Center header between them roll straight
  through (no pause; see Gaps). A header between songs, or a non-song item, ends the run
  with a STOP. Each non-song item gets a `[nosong]` locator, 4 bars and a STOP.
- **Warping** – Complex Pro for all audio.
- **Tempo** – automation per song; BPM editable per service (warn over ±8%).
- **Keys** – transposition from the plan key vs. the library key, by the
  smallest move (−5 to +6). Click and Guide are never pitched.
- **Gaps** – measured from where the song really ends (the downbeat of its
  Ending) to the next song's first downbeat, in the first song's beats: that is
  what people hear, so it lands on the first beat (or bar, picked per
  transition) that leaves room for the count-in. A key change's count-in waits
  for its pad. Songs start on whole beats in the set: the silent gap gets its own
  tempo to come out even, a short bar puts the song on a bar line, and warp
  markers keep the ring-out at its own speed (`service.join_steps`, `Bend`).
- **Pads** – same-key transitions: start 2 bars before the previous song ends,
  slow fade in/out. Key-change transitions: start when the previous song ends
  (never earlier). Both continue into the next song (default +2 bars, or to the
  end of its Intro).
- **LTC** – starts at the countdown at a chosen hour (01:00:00:00), restarts one
  hour later at each song locator, stops after the last song.
- **Trigger enables** – generated steady tone, songs only; the number of
  trigger-enable tracks comes from Settings.
- **Countdown** – 4 files: songs 1–3 and last song, each for Video 1 and
  Video 2, in sync. Last song's key is stored; the app suggests a transpose
  (match the key, land on the 5th, or leave) but it's always your call.
- **Downloads** – the build waits until every file is on this Mac; the service's
  files are kept available offline.
- **ProPresenter playlist export** – `<service>.proplaylist` next to the set: one
  item per Planning Center item except headers, in plan order (so note 18's
  velocity = item number). Songs are copies of their .pro with the service's
  arrangement selected; other items are one-slide blank placeholders. Songs
  without lyric timing go in as their raw .pro.

## Settings

Room profiles with hardware output mapping (default below), auxes and stem
rules, a variable list of trigger enables, rehearsal rules, MIDI/ProPresenter
notes, library and template.

| Output | Default |
|---|---|
| 1–2 | Video 1 |
| 3–4 | Video 2 |
| 5–6 | Aux 1 Percussion |
| 7 | Aux 2 Drum Pad |
| 8 | Aux 3 Bass Synth |
| 9–10 | Aux 4 Lead Electric |
| 11–12 | Aux 5 Rhythm Electric |
| 13–14 | Aux 6 Piano |
| 15–16 | Aux 7 Lead Keys |
| 17–18 | Aux 8 Pad Keys |
| 19–20 | Aux 9 Strings |
| 21–22 | Aux 10 Background Vocals |
| 23 | Aux 11 Click |
| 24 | Aux 12 Guide |
| 25 | LTC |
| 26–29 | Trigger enables: Kick, Snare, Rack Tom, Floor Tom |

## Working with Live

- Saves in Live are picked up automatically (the app re-reads changed files).
- While a song is open in Live, editing it in the app is locked.
- Read-only arrangements open in Live as a working copy.

## Planning Center

- Sign-in: a Personal Access Token (app id + secret) saved in the macOS
  Keychain; Settings has Sign in / Sign out. If Bridgework is ever shared
  with other churches, switch to Planning Center OAuth (one login per church).
- The token acts as the person who made it: it sees what they can see.
- Read: service types, plans, items (songs with arrangement, key, BPM, section
  order; headers, media and other items for locators and ProPresenter).
- **Never writes to Planning Center.** The client only sends GET requests; any
  other request is refused in code (and tested). Rehearsal mixes are exported
  to files for someone to upload by hand, not sent to Planning Center.

