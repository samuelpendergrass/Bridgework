# Bridgework

**Organize stems, map lyrics, build sets.**

Builds Ableton Live playback sets for church services from MultiTracks
downloads, ProPresenter files and Planning Center plans, with AbleSet lyrics and
sections and MIDI cues that drive ProPresenter.

- **Design mockups:** https://claude.ai/artifact/4vgAS91GRf1za8ZKGukmdf
- **Design notes:** [docs/design.md](docs/design.md)
- **Roadmap:** [docs/roadmap.md](docs/roadmap.md)

## Status

Early engine work. The parts that work today run from the command line.

## Requirements

Python 3.10 or newer. No other packages are needed to run it; tests use pytest.

## The app

Open Bridgework in the browser (only this Mac can reach it):

```
python3 -m bridgework app "Productions/Tracks"
```

Give it the Tracks folder, the one with `Library` and `Services` in it
(and `Config`, which holds `Template/Template.als`). It's remembered, so after the first time `python3 -m bridgework app` is
enough. The page has the Library, the Song editor, the open service and Settings:

- **Library:** every song in `Library` with its key and BPM, arrangements, what
  it still needs (lyrics, timing, a build) and whether its files are on this
  Mac or online only in Google Drive (**Keep on this Mac** shows it in Finder to pin). Click a song to
  open it under its row: move or loan it, lock, duplicate or edit its arrangements, or open its newest build in Live.
  The order, beside the list's **Song** heading: name, artist, key, BPM, date added, last played, or most played this year
  or last. What was played comes from the past services in Planning Center that belong to the folder (All songs: every service).
- **Song editor:** the song editor (Reference, Stem Mix, Lyrics, Cues, Custom tracks,
  Arrangements) for the chosen song, with a song switcher on top.
- **The service** (the tab named by its date and folder, such as “Dec 27 Weekends”;
  the arrow beside it switches services, from any page): open a saved service (they open from the Services folder
  without asking Planning Center) or pick a plan from Planning Center, check the
  service order against the library (missing songs, keys, downloads, lyric
  timing), preview and adjust the set, refresh from Planning Center with a
  review of what changed, and build the Live set and ProPresenter playlist. The
  Library tab lists saved services next to the songs.
- **Settings** (the gear): the Tracks folder, Planning Center sign-in, service
  defaults, the ProPresenter library path, and the auxes, stem rules, MIDI notes
  and template in use.

## Commands

List a ProPresenter file's slides in arrangement order (slide 1 = MIDI velocity 1):

```
python3 -m bridgework slides "Center (1 Line)(MIDI Cues).pro"
python3 -m bridgework slides "Center (1 Line)(MIDI Cues).pro" --arrangement Bethel
```

Turn a song's ProPresenter cue tracks into AbleSet `+LYRICS` tracks that still
drive ProPresenter:

```
python3 -m bridgework combine-lyrics \
  "Multitrack with Lyrics MIDI.als" \
  "Center (1 Line)(MIDI Cues).pro" \
  "Center (2 Line)(MIDI Cues).pro" \
  "Center - Combined Lyrics.als" \
  --locator Center
```

Add `--new-arrangement "Gateway full"` to also write copies of both
ProPresenter files with a new arrangement that plays straight through in the
same order as the cues (blanks in the middle included), and renumber the cues
1, 2, 3 ... so ProPresenter's Next slide is always right. Where a cue run uses
only part of a section, a small "(part)" group is added. The original
arrangements and slides are left as they are.

Name a whole service's cue track for AbleSet from the service's ProPresenter
playlist. The track has note 18 (playlist item) and note 19 (slide) cues; each
song's slides and arrangement come from the playlist, so nothing has to be
matched by hand:

```
python3 -m bridgework lyrics-regions "Service.als" "Service.proplaylist"
```

It writes `Service + AbleSet lyrics.als` beside the set (the original is
untouched): one clip per cue, a slide's clip named with its words, the track
flagged `+LYRICS`, and every note kept so ProPresenter still follows. Anything
that doesn't line up (a slide number past the end of a song, a playlist item with
no cue) is listed. Add `--dry-run` to only check.

For one song, give its `.pro` instead (no playlist or note 18 needed):

```
python3 -m bridgework lyrics-regions "Song.als" "Song.pro" [--arrangement "Name"]
```

In a set with several songs, `--song 2` names only the second song's cues (counted
by their note-18 cues). `--item N` takes one song from a playlist instead of a `.pro`.

The same is in the app under **Tools** (beside the gear), with a preview before anything is
written, bar ranges for sets without note 18, and 1 Line and 2 Line tracks together.

### Asking Claude (a test)

With the add-on, you can ask the Claude desktop app things like "play All Hail King Jesus as a tag after I Speak
Jesus this week, from chorus 2 on". Claude reads the service and the song's sections from the Bridgework that's open
on the same computer, says what it would change, and after your yes saves it and uses it in that service.
It has the same commands as the chat in Bridgework: another intro, a new section, a section made instrumental, another
section's dynamics, some bars borrowed, a fade or crossfade, sections left out or repeated, a tag, a shorter version, a whole new order, or an
arrangement the song already has. In the service, it can change a song's key, tempo, mix and lyrics, loop a section, slow down into one,
and set the time, a stop or a pad between songs. What you didn't say, such as which section an intro should use, it asks.
A request is about the next service coming up unless you name another: a date,
"next week" or part of its name ("youth"), as long as it's in Bridgework's service list. When several fit, Claude asks.
It changes an arrangement you have only when you ask for a change in it, and it can undo what it did. It can't delete
anything, build the Live set, export tracks or write to Planning Center. The chat in Bridgework can start those two.
Song titles, sections, keys and the service order go to Claude as part of the chat; lyrics don't.

```
python3 connect/claude/pack.py
```

makes `dist/Bridgework.mcpb`. Each release has it too, with the same version number as the app:
[the newest one](https://github.com/samuelpendergrass/Bridgework/releases/latest/download/Bridgework.mcpb). Open Bridgework, then
double-click that file and choose Install. Claude doesn't update it by itself: to update, install the newer file the same way.

### Counting in to a section

In the Song editor's Arrangements, select a section and press **Count in** beside Guide cue: the Guide counts the bar before it
("Chorus, 2, 3, 4"), in place of what it said there. The arrow on the button picks other bars of the section to count in to, several if you
like, and how a bar is counted in the song's meter, as on the Song tab. Each count has a marker above the waveform. Drag it, or click it and
press ← or →, to count in to another beat.
The numbers are always the real beats, so a count to beat 3 says "1, 2, 3, 4, 1, 2". The numbers and names come from `Config/Guide`.

### Changing a song for one service

For a down chorus or a cut that's only for this weekend, open the song in the service and click
**Change for this service…** under Arrangement. A window opens with the Song editor's arrangement tools, starting
from what the song plays there now. Nothing is kept until you pick one of its buttons:

- **Use for this service only** gives the service its own version, shown as "Full, changed for this service". The Live set,
  ProPresenter file, lyrics, cues, rehearsal tracks and lengths all use it. The song and every other service stay as they are.
- **Save as a song arrangement…** names it and adds it to the song's arrangements, to use any week. This service plays it from there.

After that:

- **Drop changes…** goes back to what it was started from. Picking another arrangement only sets your changes aside.
- The same song in another service offers it too ("changed for Dec 20"), to start from.
- If the arrangement it was started from changes later, the service says so and keeps playing its own version until you change it.

It's kept in the service's `service.json`. A Bridgework from before this plays the same parts, as an
arrangement called "Full (changed)", and can't edit it.

### What was used last time

Every time a service's Live set is built, Bridgework keeps a record of it in the service's `Records` folder: each song's mix and
levels, lyrics layout, arrangement, key and tempo, the controller, and the plan as Planning Center had it then, with its notes and
the team, with their positions and who hadn't confirmed (anyone who declined is left out). Changing a song later doesn't change it. What was used is the last build on or before the day of the service.

Ask the chat: "what mix did we use last time we did this song?", "did we use one or two line lyrics?", "what controller did we use last time?",
"who played drums last time we did this?".

To see them, open the list of services in the top bar and choose **⋯ > Builds on record…** beside one. **Remove…** takes out a build
that was only a test. If Planning Center can't be reached, the set is still built, and the record has everything else.

### Cues

The Song editor's **Cues** tab stores MIDI and OSC cues with the song, for a pedalboard,
the lighting desk or anything else. Add a MIDI or OSC device and name it, then play the
song and press C to drop a cue, or add it to a section, and label it. Each new note is one
higher than the last. Every section has its own cues, so a song can build: **Use again**
adds a cue that is already in the song, and **Copy to** gives a section's cues to the
ones you pick. Pick each MIDI device's output and channel
in **Settings > Production tracks**; Bridgework makes its track, so the template doesn't
need one. (A track of that name in Template.als is used when no output is picked.) OSC is
sent by AbleSet Pro.

In the Service editor, each song has a **Cues** row under Layout: a lane for every device you
have, with a mark where each cue plays in that service and what it sends. Click one to see it
or edit it in the song. A device the song has no cues for says so, and takes you to add some.

**Tap tempo.** A MIDI device with tap tempo, like a pedalboard, can follow each song's BPM. Turn it
on under **Tempo** beside the device in **Settings > Production tracks** and type the controller
number its MIDI manual gives for tap tempo (64 on a Helix; 30 on a Kemper, with a tap value of 1).
It uses the output and channel of the device's cues. Every set then taps the song's BPM on each beat
of the count-in, or on the first four beats of a song that has none. A tempo change inside a song is
tapped once it lands. The Cues row shows the taps; click them to leave a song out of it in that
service. If presets store their own tempo, set the device to keep one tempo for all of them (on a
Helix, **Global Settings > MIDI/Tempo > Tempo Select > Global**), or a preset change can undo the taps.

**Song cues or service cues.** Under each device's name in that row is what it gets in this
service. *Song cues* are sent as they're saved with each song, the same in every service.
*Service cues* stay where they are in the songs but are numbered in order through this service,
for a device that's set up for one service at a time. The same window lists every cue in order
to set the device up from (**Copy list**), and **Keep these numbers** holds them when songs move,
with new cues added after them. Pick what each device usually gets, and its **Numbering**, in
**Settings > Production tracks**: a MIDI device can count programs, notes, or a control change
inside each program, and an OSC device needs its command, with {n} where the number goes.

Two examples. A pedalboard with one preset per song and its snapshots inside: a program and a
control change, with a new program for each song. A grandMA3 cue list: the command
`/cmd "Goto Sequence 1 Cue {n}"`. (grandMA2 doesn't list OSC among its remote inputs: use a MIDI
device that counts notes, and give each note a command in its MIDI Remotes.)

### Outputs and the template
Where everything goes is picked in Settings, for every Mac: each Aux Return's output, the Main and
headphones (**Stems**), ProPresenter's MIDI port (**Lyrics**), and the pads, Drum Pad, video, trigger
and LTC tracks with their volumes (**Production tracks**). Anything left blank is as Template.als has
it. The template itself is for the pad and Drum Pad sounds, effects, and any extra tracks of your own (in a
group for service sets, outside one for song sets). Ports are the ones on the Mac that plays the
service; building says when this Mac doesn't have one.

### Rehearsal tracks

On the Song editor's **Stem Mix** and **Custom tracks** tabs, the **Rehearsal** column
says whose part each track is. Drums, bass, piano, acoustic, electric and named vocal
parts are tagged from the track's name (**Settings > Rehearsal** sets the parts and the words); click a tag to take that track out, or ▾ to
pick another part. **Export > Rehearsal tracks…** then makes two MP3s for each part: *focus*
(that part at full level) and *practice* (the part left out); everything else, Click and Guide
included, sits 12 dB down in both (or 6 or 18), in
`<song>/Bridgework/Rehearsal/`. Tagged tracks play even if the stem mix turns them off for the live player.
Where an instrument has a tagged track and untagged ones (the other guitar parts), the
export names the untagged ones and asks whether to **Mute** or **Play** them; Mute is the default. **Key** exports in another key: Click, Guide,
drums and percussion stay as they are (**Settings > Rehearsal** says which parts and
track names never change key; service sets follow the same list). Tempo is the song's own. MP3 needs `lame` (or
`ffmpeg`) and changing key needs `rubberband`; **Settings > Rehearsal** installs both
with Homebrew. M4A works without either.

Every Song editor tab has **Export**, **Save** and **Save & build** at the top right.
**Export** makes one thing: the full band or your reference recording as an MP3 (in an
arrangement and key), rehearsal tracks, the ProPresenter file, or the Live sets.
**Save & build** makes the Live sets and the ProPresenter file. Rehearsal tracks take
longer, so they're only made from Export. Every export summary has **Show in Finder**.

The arrow beside **Pad every transition** opens one volume for every transition's pad, countdown included. It's
kept with the service, and goes for **Listen**, the Live set and the rehearsal tracks. Pads on items and songs stay as
they are; where one plays on the same pad track, the Live set puts it on a copy of that track ("… (items)").

In the service, **Export > Rehearsal tracks for the set** makes one focus and one
practice file per part for the whole service: its songs in order, each in the service's
key, arrangement and mix, spaced by the service's timing (overlaps included; the
next song's Click and Guide take over), with a short silence where playback pauses or an
item is left out. The service's pads between songs and on songs play too, from the
template's own recordings (**Pads** turns them off). Countdowns, the call to worship,
other items and their pads aren't in them. Parts start on for the team positions scheduled in
Planning Center (read only). They go in the service's `Rehearsal/` folder.

**Tools > Write ProPresenter file** goes the other way, for lyrics edited or moved
around in Live. It takes only the lyric regions' words and order (every velocity is
assumed wrong): one slide per region, a `.pro` for one song or a `.proplaylist` for
several (split at song start cues, else locators), and a new copy of the set with the
cues numbered to match. It uses the styles in `Config/Template`.

**Tools > Match song loudness** takes a set where each song is a group and turns the songs up or down
so they're equally loud, in a new copy of the set. It measures what you'd hear (tracks that are off, or
that reach no Aux Return or output, don't count; neither do Click and Guide) and matches every song to the
quietest, or to one you pick. A song moves as a whole, so its own mix stays. In a set on **Sends only** the
group's fader doesn't change what reaches the Aux Returns, so it moves every track's fader in the song by the same amount.
It doesn't hear plug-ins or MIDI instruments.

In a service, **Match song loudness** in the Service panel does this every time you build the Live set, so the set
comes out matched to its quietest song. The first build with a song listens to its tracks; after that it's remembered on that Mac.

**Tools > Write sections** puts AbleSet sections on a `Sections` track under a set's
Guide (made if there isn't one there), from what the Guide calls out. A Guide cut into clips named by section is read from the names; one that isn't is
listened to and compared with the cues in `Config/Guide`. It picks the Guide track itself
(several, when each song has its own) and you can pick others. Check the list first: hear
each cue, rename it, move it a bar or leave it out. You get a new copy of the set.

Its translation model is installed from **Settings > Lyrics** (Homebrew's `mlx-lm`,
then the model, about 4.5 GB; Apple silicon only).

**Tools > Write Spanish lyrics** is `lyrics-translate` with proofing: English and
Spanish side by side, saved as you go in `<set> Spanish lines.json`, with a table to
export and import, and a new copy of the set with the Spanish track.

Add a Spanish lyrics track for SundayBridge. SundayBridge shows Spanish lyrics on
phones from an AbleSet track named `Spanish +LYRICS` (or `Español`, `ES`) whose
clips line up with the English `+LYRICS` ones. This copies the English track
beside it with the same clips and the names translated; the Spanish clips hold no
MIDI, and the English track is not touched:

```
python3 -m bridgework lyrics-translate "Service.als" --translate [--glossary glossary.txt]
```

`--translate` uses the same local model SundayBridge uses for captions
(Qwen2.5-7B-Instruct 4-bit with MLX: `pip install mlx-lm`, Apple silicon only;
Bridgework itself adds nothing). Each different line is translated once, so a
repeated chorus reads the same everywhere. The glossary is `English => Spanish`
lines. Without the model, `--export lines.json` writes each English line once
with a blank `es` to fill in, and `--worksheet lines.json` builds the track from
it; `--table check.csv` writes each English line beside its Spanish, in service order, for someone to review; a line with no Spanish gets no clip and phones show the English one. Review
the Spanish before a service: it's a machine translation of song words.

Import a song straight from a MultiTracks download. The download stays as it
is; the new set goes in a `Bridgework` folder inside the song folder:

```
python3 -m bridgework import-song \
  "Library/Another Like You (Live)-We Must Respond-Ab-69.50bpm" \
  "Config/Template/Template.als" \
  --route "EG 1=Rhythm Electric" --route "Keys 1=Lead Keys"
```

Stems are sent to the aux returns by name (drums, bass and acoustic stay in the
set but aren't routed). EG and Keys stems are flagged to check, since they're
lead/rhythm and lead/pads song by song; `--route` sets them. Add `--dry-run` to
see the routing and sections without writing anything.

### Planning Center

Bridgework reads service plans with a Planning Center **Personal Access
Token**, Planning Center's sign-in for tools used only by your own church.

1. Sign in at https://api.planningcenteronline.com/personal_access_tokens with
   an account that can see your Services plans, and create a token (name it
   "Bridgework"). Copy the Application ID and Secret (the secret is shown once).
2. On the Mac: `python3 -m bridgework pc-login`, paste both. The token is
   checked and saved in the Keychain, never in the repo or the shared drive.
3. `python3 -m bridgework pc-plans` lists upcoming plans;
   `python3 -m bridgework pc-plan <service type id> <plan id>` shows the
   service order with each song's arrangement, key, BPM and section order.

To build every song in a plan in its Planning Center arrangement (read only;
nothing is written to Planning Center):

```
python3 -m bridgework pc-build-songs <service type> <plan> "Library" "Config/Template/Template.als"
```

Each song goes to `<song>/Bridgework/<Song> - <Arrangement> vN.als`. The
song's sections are matched to the arrangement's section order, using the
copies that keep cut points to a minimum.

To build the whole service set (saved in `Services` next to `Library`):

```
python3 -m bridgework pc-build-service <service type> <plan> "Library" "Config/Template/Template.als"
```

### Lyrics

`python3 -m bridgework lyrics-import "<song folder>"` reads a song's existing
hand-made ProPresenter cue track into `Bridgework/lyrics.json` (each cue
stored against its section). After that, song builds and service builds fill
the lyrics tracks and write ProPresenter files whose arrangement matches.

Lyrics straight from Planning Center (read only), mapped to the song's sections:

```
python3 -m bridgework pc-lyrics <service type> <plan> "Library"
python3 -m bridgework song-editor "Library/<song folder>"
```

`song-editor` (or `lyrics-editor`) opens one song in the song editor in the browser
(Reference, Stem Mix, Lyrics, Cues, Custom tracks, Arrangements)
(this Mac only). Import from any of the song's Planning Center arrangements,
change which lyrics each section uses, and edit the slides for the 1 Line and
2 Line versions: Option-Return splits a slide at the cursor, Delete at the
start of a slide joins it to the one before (as in ProPresenter). Lyrics are
saved with the song and reused by every arrangement and service. **Export to
ProPresenter** writes `Bridgework/<song>.pro` with both versions in one file:
"<arrangement> 1L" and "<arrangement> 2L" for the song as imported (named after
the MultiTracks folder, e.g. "Center (Live)-Church Moments-Ab-66.00bpm 1L") and
for each arrangement on the Arrangements tab, and nothing else; saved edits
are kept if a plan import runs again (unless `--force`). Saving the lyrics (⌘S)
also writes the timing straight into the song's newest set (`<Song>.als` or the
highest `<Song> vN.als`): only the clips on its "Lyrics 1 Line / 2 Line +LYRICS"
tracks are replaced, and the .pro next to it is rewritten to match. Play on the
Lyrics tab uses the reference recording when the song has one, otherwise all the
full stems.

The **Custom tracks** tab records parts the stems don't have (harmonies, a
house bass part …) from an audio interface input, with pre-roll and a
count-in, against the reference or the stems plus the other custom tracks.
**Quick** records each core section once (sections that share lyrics, or a
name) and plays it at every repeat; **Complete** records the whole song in one
pass, and ● on a section patches just that section. A track can sit sections
out ("Nothing here", e.g. no harmonies on Verse 1). Each track has the key it
was recorded in, Rehearsal only or Live set (with its aux), and a pickup kept
before each section. Takes are 24-bit WAVs in `Bridgework/Custom/`, and
every song and arrangement build gets a track per custom track.

The **Arrangements** tab keeps arrangements with the song (in
`Bridgework/settings.json`): click or drag the song's sections into a strip,
drag to reorder, ⌥-drag to copy, Delete to remove. Each part shows where it comes
from in the song and which lyrics it plays; cuts are marked, with the bar count
and length. Drop a section onto another to give it that audio: its lyrics stay, and the
vocal tracks are off there until **Vocals** turns them on. For only some bars, select the
section, drag across its bars under the strip, and drop them on another section (or press its
name): only those bars change, and **Repeat to fill** plays them to its end. Planning Center arrangements can be copied in to change them (read
only, as always). **Save & build** writes `<Song> - <Arrangement> vN.als` and its
.pro. The ProPresenter file mirrors this tab: a Planning Center arrangement is
only in it once it's copied in here.

## Tests

```
python3 -m pip install pytest
python3 -m pytest
```

Tests use small made-up files only. Song files, audio, and ProPresenter files
stay out of the repository (see `.gitignore`); keep your own copies in a
`samples/` folder for local testing.

## Packaged Mac app and updates

`packaging/build_mac.sh` builds `Bridgework.app` (Python bundled, nothing to install). GitHub Actions
does it for you: push a version tag and both Mac types (Apple silicon and Intel) are built, tested and
attached to a GitHub release.

```
git tag v0.2.0 && git push origin v0.2.0
```

On each Mac, open **Settings → About & updates**. The first time, paste a read-only GitHub token (a
fine-grained token with *Contents: Read-only* on this repo; it's kept in the Keychain). After that the
page shows when a newer version exists, and **Update** downloads it, swaps the app and reopens it.
Updates never happen on their own, so nothing changes during a service. Songs and settings live outside
the app and are untouched.

First install on a Mac: unzip the release, drag `Bridgework.app` to Applications, then right-click →
Open once (the app is ad-hoc signed, not notarized). Later updates made by the Update button skip that step.
