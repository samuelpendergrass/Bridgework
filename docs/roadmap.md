# Roadmap

Built in this order so each step is useful on its own.

## 0. Prove the formats ✅ (in progress)

- [x] Read ProPresenter .pro files: arrangements, groups, slide text.
- [x] Read and write .als files without disturbing anything we don't change.
- [x] Combine ProPresenter cue tracks with AbleSet `+LYRICS` clips.
- [ ] **Test on the playback Mac**: open the combined test file with AbleSet and
      ProPresenter running. Confirm lyrics show in AbleSet, ProPresenter follows,
      and the locator added by the tool opens cleanly.

## 1. Song import (command line)

- [x] Copy MultiTracks stems into the template; set aux sends from name rules.
- [x] Generate the AbleSet Sections track (Count In rule, one-bar shift).
- [x] Remove locators, set tempo, add empty lyrics tracks.
- [x] Keep the download untouched; write to `<song>/Tracks Builder/`.
- [ ] **Open the first import in Live** and compare it with a hand-built song.

## 1b. Arrangements from Planning Center

- [x] Lay a song out in a Planning Center arrangement's section order, picking
      the section copies with the fewest cut points (`import-song --sequence`,
      `pc-build-songs`).
- [x] Songs without section markers: read them from a straight-through set in
      the song folder.
- [x] Song editor Arrangements tab: arrangements kept with the song, built and
      exported to ProPresenter like Planning Center's.
- [x] Arrangements tab: the song as imported is always the first arrangement (named after its
      MultiTracks folder, read only); duplicate any arrangement, lock any arrangement as read
      only, import from Planning Center, start a new custom one. Blocks use the ProPresenter
      group colours, and each cut shows the Guide switching a bar early and the lyric slide
      showing its read-ahead beats early.
- [x] Arrangements tab editing: select several blocks (click, ⌘-click, ⇧-click, ⌘A) to move, copy or
      delete together; the strip always fits the window; a progress bar plays the arrangement as
      cut together (Space, click to jump); each block can take its audio from another section and
      keep or change its lyrics (or have none), with "Copy without lyrics" and a name for Live/AbleSet.
- [ ] Arrangements tab, later: Live-open lock and reload, ProPresenter arrangement
      check, crossfades at cuts, per-arrangement overrides.
- [ ] Open the three test arrangements in Live (Amazing, Who Else, Center).

## 2. Service builder (command line)

- [x] `pc-build-service`: songs in plan order and arrangement, shared Click /
      Guide / Sections / Lyrics, tempo steps, keys, locators and STOPs.
- [ ] Open the first service set in Live.

- Read a Planning Center plan (service order, keys, BPM).
- Stack songs, locators, tempo automation, transposition.
- Production tracks: LTC, video, trigger enables, ProPresenter item cues.
- Pads and gaps.

## 2b. Lyrics engine

- [x] Song lyrics stored per section (`lyrics.json`), read from existing cue
      tracks (`lyrics-import`).
- [x] Lyrics laid into arrangements and services; ProPresenter files with a
      matching arrangement, cues numbered straight through.
- [x] ProPresenter Items track (note 18 per plan item).
- [x] ProPresenter playlist export in plan order (`.proplaylist` next to the
      service set; songs on their service arrangement, blank placeholders).
- [x] Lyrics text from Planning Center, mapped to sections; browser editor
      (split / merge / edit / add slides, mapping).
- [x] Generate ProPresenter files from the text: one .pro with 1 Line and 2 Line
      groups and paired arrangements (style copied from existing files).
- [x] Tap-along timing in the song editor (snap 1/4 or 1/8); tapped songs get
      cues and ProPresenter arrangements in song sets and services.
- [x] Saving lyric timing writes it into the song's set in place (Lyrics tracks only).
- [ ] Read lyric edits made in Live back into the song.

## 3. The app

- Mac desktop app around the engine: Library, Song editor, Services, Settings.
- Google Drive status and downloads.

## 4. Lyrics and custom tracks in the app

- Lyric import (ProPresenter / text), tap-to-sync, slide previews.
- [x] Custom tracks: record from an interface input (Quick: core sections once;
      Complete: the whole song), "Nothing here" per section, key, Live set / aux,
      pickup; built into song and arrangement sets.
- [ ] Custom tracks, later: import an audio file, MIDI parts, service sets,
      rehearsal mixes and export, a latency calibration.
- ProPresenter arrangement and playlist export.
- Recording custom tracks; rehearsal mix exports (files only; never written to Planning Center).

## 5. Several Macs and people on the shared drive

Google Drive syncs files but doesn't know two people are editing the same song: if
two Macs change one file, it keeps both and the second becomes a conflict copy
(`lyrics (1).json`) without a warning. The app has to handle this itself.

Before a second person edits:

- [x] **Editing locks** for songs and services: opening a song in the Song editor
      writes a lock file in its `Tracks Builder/` folder (person, Mac, time).
      Others see "Sam is editing this on Playback Mac (since 7:40)" and get a
      read-only view. The lock is refreshed every minute or so while open; one not
      refreshed for ~10 minutes counts as abandoned. A **Take over** button (with a
      warning that the other person's unsaved changes are lost). Library moves and
      renames take a short lock while they run. Ties in with the Live-open lock in 1b.
- [x] **Check before saving:** remember each file's revision when loading; on save,
      if someone else saved in between, don't overwrite: offer to reload or show
      what changed. This is the safety net, since Drive takes seconds to a minute to
      sync a lock.
- [x] **Safe writes:** write to a temporary file and swap it in, so Drive never syncs
      a half-written file. Keep source data (lyrics, timing, arrangements, routing)
      in separate small files so people working on different parts of a song don't
      collide. Built files (.als, .pro) can always be rebuilt; source files are what
      need protecting.

Once more people use it:

- [ ] **Conflict copies:** find Drive's `(1)` copies and show them in the Library
      ("2 versions of Center's timing — pick one").
- [ ] **One app version everywhere:** every file records its format version; an
      older app won't write a file made by a newer one and asks for an update.
- [ ] **Edit only when online:** if the app can't reach Drive, viewing and playback
      work but editing is off (an offline Mac can't see anyone's locks).
- [ ] **Who did what:** each Mac has a name and person in Settings; an activity log
      ("Jess re-tapped timing on Center, Tue 7:12pm"); the last version of each
      source file kept beside it, on top of Drive's own version history.

Alternative considered: run the app on one always-on Mac and have everyone use it
in a browser, so only one program writes files. Simpler for conflicts, but that Mac
must stay on and reachable, and recording and Live playback still need their own
Macs. Locks are preferred so nothing depends on one machine.
