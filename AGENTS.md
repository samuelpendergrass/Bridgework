# AGENTS.md: notes for AI coding assistants

Bridgework (formerly Tracks Builder, then StemBridge) builds Ableton Live playback sets for church services. It works from MultiTracks downloads, Planning Center plans and ProPresenter files. The sets carry AbleSet sections and lyrics, plus MIDI cues that drive ProPresenter. The repo owner makes every product decision.

Status and history aren't kept here, because they go stale. Ask the owner what's current.

## Running and testing
- Python 3.10+, **standard library only**. Don't add dependencies; pytest is used for tests only.
- App: `python3 -m bridgework app "<path to Productions/Tracks>"`. It serves on `127.0.0.1:8760`. Other commands are in `bridgework/cli.py`, and the Song editor runs alone with `song-editor` on port 8765.
- Tests: `python3 -m pytest -q`. GitHub Actions runs them on every push and pull request too; still **run the tests locally before every PR.**
- The UI is vanilla JS in `bridgework/app_page.html` and in `bridgework/editor_page/` (one file per part of the Song editor). `node --check` each script you change (`app_page.html`'s, extracted). Check UI changes in a browser (Chrome + Playwright with a stand-in song).

## Workflow
- Use one branch and one PR per piece of work. The owner sends small requests one after another: commit and push each to the open PR, check it, and reply briefly.
- **Merge only when the owner explicitly says so, every time.**
  - Before merging, check that the PR's `head.sha` matches the branch tip, and pass `sha=` to the merge call.
  - Check `git push` output; pushes have failed silently.
  - Push to `https://github.com/samuelpendergrass/Bridgework`. The API path is `repos/samuelpendergrass/bridgework`.
  - Force-push is blocked: resolve conflicts with a merge commit.
- Releases: Actions → **Release** → Run workflow on `main` with a new, higher version number (never reuse one). PR titles become the change log, so make them clear.

## Ground rules
1. **Never write to Planning Center.** The client is GET-only, enforced in `planning_center._send`.
2. **Never change the MultiTracks download.** Everything Bridgework writes goes in `<song>/Bridgework/`.
3. Song files live on a Google shared drive (`Productions/Tracks/`: `Library/`, `Services/`, `Config/`).
   - Library folders stay real Finder/Drive folders.
   - Nothing is erased: deletes move files to `_Deleted…` folders.
4. Warping is Complex Pro.
5. Sections sit on real downbeats, and the Guide calls one bar early.
6. **Zero point:** items are timed from their End, never from the end of a file. End is a song's **Ending**/**End** downbeat (not Outro), or the countdown's clock reading zero.
7. No STOP locators.
   - Locators mark only Planning Center items, plus `Call to Worship [nosong]` when the opening holds a pad before the first song (Straight in has none).
   - Song locators carry a key (1 to 9) and a MIDI note on channel 10 (`service.LOCATOR_NOTES`) by the song's number in the service order; other items don't count. Past 9 songs there are none, and the build says so. Call to Worship is key 0.
   - Stops are a `Pause +PAUSE` clip on the Sections track.
   - Loops are `<Section> +LOOP`.
8. Lyrics: tap timing once per lyric section and reuse it. The only built-in layouts are **Default** (the chunks: the smallest slides, the ones that are tapped; `lyric_text.DEFAULT`) and Español; every other layout is a plain name made in the editor (nothing is hardcoded to "1 Line" / "2 Line"). A layout groups the Default chunks into slides any way; a slide shows when the chunk its first words come from was tapped (`lyric_text.layout_offsets`), and a song's default layout is `timing.default_layout`. A section whose slides don't start where a chunk starts (or that is timed separately) keeps cues of its own for that layout (`timing.own[layout][section].offsets`, `lyric_text.own_offsets`), tapped in the editor; every other section follows the chunks. Words sung again inside one section (a Tag twice in a Refrain) are `timing.again[section]`: the same timing, so many beats later; the import finds them, and `[]` means someone took it off. One `.pro` per song: Blank, then a set of groups per layout (named "<layout> <section>"), and an arrangement "<arr> <layout>" for each, mirroring the Arrangements tab. Song sets carry a "Lyrics <layout> +LYRICS" track per layout the song has (Default first), then Español. A service picks a layout by name (or "@default" for each song's own); a song without it uses its own default (`lyric_text.resolve_layout`). Tracks and presentations read from sets made elsewhere keep their own names ("1 Line" / "2 Line"): a 1 Line track becomes the chunks, a 2 Line track becomes a layout named "2 Line" (`existing_lyrics`). The ProPresenter style files keep their names ("ProPresenter Style (1 Line).pro" for Default, "(2 Line).pro" for every other layout). In a made layout the slide viewer shows one tile per Default chunk with a frame around the chunks that are one slide (`chunkRuns` in the editor page): drag a chunk onto another to make one slide of everything from one to the other (`groupChunks`), or onto empty space to set it apart (`setChunkApart`); "Edit words" turns a section into free text, which then needs timing of its own. Keep ALL CAPS. The Español layout works the same way over the Spanish for each chunk (`blocks[].slides["Español"]`, own cues `timing.own["Español"]`, built by `spanish_lyrics.layout_text` + `lyric_text.steps(..., "Español")`): until a section is grouped, reworded or retapped it isn't saved and follows the Spanish of the song's default layout; a song that has it builds its Spanish track from those slides and cues instead of copying the English layout (not for songs with alternates). The words beside the slide viewer are always editable text (⌥ Return splits a slide); the line-by-line translation lives under Import lyrics ▾.
9. Every JSON file starts with `"format": 1` (`shared.write_json`). An older app never writes over a newer file.
10. Editing locks: only the editing Mac writes `editing.json`. Others use Ask to edit (`edit-request.json`).
11. Names:
    - **Song Name [Arrangement]**, and **[Complete Multitracks]** for the download as it comes.
    - Song sets are rebuilt in place, with no v1/v2 files.
    - A song lives in one folder. Other folders *borrow* it ("Borrowed from", "Return to", "Loaned to"). Never say "pin" or "share".
12. Keep it simple; the owner prefers buttons and chips to drop-downs.
    - UI text is plain.
    - The nautical flavour (the `VOICE` table in `app_page.html`) is only for loading/status lines, next to the plain text.
    - Never paste lyrics or secrets into chat, docs or commits.

## Technical notes
- **`.als` files** are gzipped XML, edited as text.
  - Every AutomationTarget, ModulationTarget, Pointee and `ControllerTargets.N` id must be unique, and `NextPointeeId` must be updated.
  - RelativePathType is 3 for songs and 1 for services.
  - An unwarped clip's LoopStart is in seconds; a warped one's is in beats.
  - XML templates are in `bridgework/skeletons/`; Live 12 versions are used when the template is Live 12.
- **Crossfades** are Live's own: `FadeOutLength` on the first clip, and `CrossfadeInState 1` on its partner with `LoopStart` moved in.
  An arrangement block with `bleed` and `"hard": true` moves the cut itself by that much instead (no crossfade).
- **A set's levels** are the track's fader and each clip's own gain (`SampleVolume`): Live turns a consolidated clip down after normalizing its file, so a set's audio without its clip gain is far too loud.
- **MIDI cues:** note 19 is a ProPresenter slide (velocity = slide number in the selected arrangement); note 18 is a playlist item.
- **`.pro` files are protobuf.** Field 10 is the selected arrangement, 11 the arrangements, 12 the groups (field 3 is the colour as RGBA floats), and 13 the cues. When replacing text, stretch the text-attribute ranges to the new length, or ALL CAPS is lost. A `.proplaylist` is a slightly malformed zip64 holding a `data` protobuf.
- **Hand-built sets:** Guide clips are split one bar before each section. Only clips whose file is the song's `Guide.wav` have a readable source position.
- **Tracks (the Tracks tab):** one list per song in `Bridgework/Custom/custom.json`, each track with a `role`: `reference` (one per song, always a file), `harmony` or `instrument`. A track is recorded (takes per core section) or a file (`file`, lined up like below). Read the Reference with `custom_tracks.reference(folder)` / `si.song_reference(folder)` and save it with `custom_tracks.set_reference`; never `song.json`'s old `reference` (moved into the list on first load). Added files go in `Bridgework/Audio/`, the reference in `Bridgework/Reference/`.
- **References:** a file track (the reference, or any added file) lines up by one `offset`, by `marks` (its own tempo), or by a section `map`: `[[song beat from, to, file seconds at from, at to]]`, `null` seconds where the recording doesn't have that part. A map wins over the others. The Reference tab's **Find sections** builds it in the browser (`smFind`: chroma of the stems against the recording, one layout chosen for the whole song, never reusing audio); the build cuts the Reference clips by it (`si.reference_clips`), and the Lyrics tab plays the stems where it has gaps. What someone has checked isn't asked again: `length_ok` on the reference, `map_auto.ok` for sections.
- **Existing sets:** ask `scan.classify(folder)` / `scan.song_sets(folder)` what a folder is and which sets belong to it; don't add new name rules elsewhere. A set's tempo is its audio's (`setaudio.audio_tempo`), never the tempo box. `python3 -m bridgework survey "<Tracks>"` prints what the scan makes of the whole Library (read only).
- **Front-end:**
  - Requests stay relative (`fetch("api/…")`).
  - The editor's `$()` sets every attribute given, so pass `disabled` only when it's true.
  - The app's `h()` skips null/false and sets `checked`/`selected` from truthiness, so pass real booleans.
  - Views re-render from state with `render()`. Background polls must not re-render unless the data changed.
- **Servers** bind to 127.0.0.1 and check Origin.
- **Planning Center:**
  - Each person signs in with OAuth 2 + PKCE (S256). Bridgework is a *public* OAuth app in Planning Center: the Client ID is built in (`planning_center.CLIENT_ID`) and there is **no client secret** anywhere. No Personal Access Tokens.
  - Tokens are kept in the macOS Keychain. Access tokens last 2 h and refresh by themselves; refresh tokens last up to 90 days.
  - The redirect is `http://localhost:8760/pco/callback`.

## Module map
| File | Role |
|---|---|
| `editor_page/` | The Song editor's page: `page.html`, `editor.css` and a script per part, which `editor.py` joins in the order of `PAGE_JS` (each one's line there says what it holds). They share one scope, like the single file they came from: a name is declared once across all of them, and code that runs at load can only use files above it. A new file goes in `PAGE_JS` |
| `editor_files.py`, `editor_arrangements.py`, `editor_song.py` | What the Song editor's requests work with: recordings and waveforms; arrangements cleaned, laid out and kept in step with the sections; the song as the page gets it (`song_payload`) |
| `editor.py` | The Song editor's server (requests, the editing lock). Song editor: Song, Tracks (reference + custom tracks), Stem Mix, Lyrics, Cues, Arrangements. The Song tab's section sheet (`secSheet`) types sections like the lyric editor's lines; it keeps the cursor across redraws (`sheetKeep`/`sheetRestore`) and holds a new section as a draft row until it has a name. Its From a recording card (a Bridgework song): `detectTempo` and `findDownbeat` on the reference set the song's tempo and the reference's offset so the first downbeat lands on the recording's. The app's Add song › From a recording (`madeDialog`, `addRecording` in `app_page.html`) does the same for a new song, so nobody types a BPM first |
| `app_page.html`, `app.py` | Main app (Library, Services, Settings) and its APIs |
| `find.js` | Finding a place in the app, or a song, from the chat's box: type "pad" and it lists where to go, with no model. `FIND` is the list of places, with the words someone new would use for each; `findMatch(text, …)` picks from it, `fdLooking(text)` says whether Return goes there or asks the chat, and `findGo(place, song)` goes there. `chat_page.js` shows the list. It only takes people places, never changes anything. **A new panel, tab or tool gets a line in `FIND`**; a renamed one changes there too (`tests/test_find.py` checks) |
| `actions.py`, `connect/claude/` | What an AI can ask for, as single actions (`/api/actions/<name>`): read a service or song, try an arrangement, save it, use it in a service, undo. Each changes one thing and leaves the rest of the file alone, never sends lyrics, and says in plain words why it can't. A new one goes in `ACTIONS` with its test. `connect/claude` is the add-on for the Claude desktop app (an MCP server): it only passes calls to the open Bridgework, so nothing is decided there. `python3 connect/claude/pack.py` makes `dist/Bridgework.mcpb` |
| `ui.css`, `ui.js` | What both pages share, put in by `themes.dress`: see Shared pieces. Anything both pages have goes here, once |
| `themes.py` | The colors of the pages, as themes (Settings > Colors, kept per Mac). The pages' CSS names a color, `var(--attn)`, and never spells one out (a test checks); on a canvas, `tok("attn")`. A new color goes in `CLASSIC` and `GRAPHITE`; a new theme is one more entry in `THEMES`. Section colors aren't in a theme: `pro_build.py` |
| `song_import.py` | Reads MultiTracks sets; builds song sets |
| `service.py`, `layout.py`, `production.py` | Service layout, transitions, pads, LTC, videos, trigger gates, countdown |
| `rig.py` | Where a set's sound and MIDI go, from Settings (Config/settings.json `rig`): each Aux Return's output, the Main and headphones, ProPresenter's MIDI port, what the pads and Drum Pad feed and what plays it. `prepare` writes them over the template's, in song and service sets; blank is always the template's, and the template keeps only what makes sound. Also makes the tracks a template lacks (Sections, lyrics, LTC, video, triggers). Shared by every Mac, so a port this one lacks is only worth a look |
| `build_notes.py` | What the build has to say, for the build summary: each note is a `Note` (still a string, for the log) with a kind from `KINDS`: to fix (solid "!", will go wrong on the day), to check (dashed "?", may be on purpose) or info (folded away), the lane it's drawn on and where its button goes. A new build note needs a kind here |
| `arrange.py`, `set_arrangements.py` | Arrangements; importing hand-built sets |
| `editor_page/borrow-bars.js`, `arrange.item_swaps` / `swap_bars`, `song_import.swapped` | Some bars of an arrangement's block playing other bars of the song: `"swap": [{at, bars, audio, from, vocals}]` on the block (bars from 0, `audio` a `source_sections` index; the vocal tracks are off there unless `vocals` is true). Placements stay whole, so lyrics, cues, the Click and the Guide don't move; `swapped` cuts them into pieces only where audio is laid (`stem_regions`, `clip_regions`, the editor's `regions`). Repeating is several swaps in a row. `fix_section_references(…, before)` keeps them on the same audio when sections change |
| `rebuild.py` | An existing Ableton version rebuilt from the raw multitracks: finds by sound where in the download the set plays, writes that as an ordinary arrangement (and his levels as a mix), checks every stem beat by beat and lets the person see both (`wave_of`, `_labels`) and hear them from any spot before anything is saved (`rebuildDialog` in `app_page.html`: Compare and keep one, or Rebuild… on one arrangement). It says what doesn't match; the person decides. A set that plainly plays the download's own files straight through (`plain`) is known without listening, and one found to be the download is remembered (`settle`, song.json `same`, with the set's size and time) so Rebuild… stops offering |
| `lyric_text.py`, `lyrics.py`, `song_lyrics.py`, `existing_lyrics.py` | Lyrics text, timing, alternates, cues |
| `cues.py`, `editor_page/cues-tab.js` | MIDI and OSC cues for other gear (a pedalboard, lights), kept with the song per section in `Bridgework/cues.json` and laid wherever the section lands (`place`), one track per device in song and service sets. A device is a name and MIDI or OSC, with no presets for makes of gear (owner's choice); devices are shared (Config/settings.json `cue_devices`). A MIDI device's output (Live's name for the port, `midi_ports.py`) and channel are picked in Settings > Production tracks and written into its track (`set_output`); blank means the template's own track of that name. One clip carries its program change, control changes (clip envelopes on `ControllerTargets.<CC + 2>`) and notes, laid out as a set saved by Live 12.4. OSC is clips on an AbleSet `+OSC` track. `cues.fires` says what plays where in a set; the build (`tracks`) and the Service editor's cue lanes (`app.cue_row`, `cueLanes`) both go by it. `cues.place` / `tracks` take the list of cues, so a service can get its own later. Cues save themselves a moment after each change; `follow` keeps them with their sections |
| `cue_numbers.py` | "Built for this set" (against "Song patches"): a device's cues numbered through one service, for a board or cue list made for it. The default and the way of counting are the device's (`mode`, `set`), a service's choice and lock are service.json `production.cue_sets`. `cues.fires` applies it (`number`) when a device has `count` (`for_service`), so a song's own set always sends its saved numbers |
| `set_lyrics.py` | A song with lyrics compared with its finished set: fills in missing timing (never over someone's work), and keeps what they disagree on as questions, with the answers and an undo (`Bridgework/set-lyrics.json`). `bring_over`: when copies become one, an Ableton copy's lyrics go into the kept song part by part, by section name, under the same rules |
| `lyric_regions.py` | `lyrics-regions` and the Tools tab: names a set's cue track(s) for AbleSet, from a `.proplaylist` (whole set; note 18 item, note 19 slide) or a `.pro` / playlist item (one song) |
| `tools.py` | The app's Tools APIs (the button beside the gear): files picked by hand, preview, write a new copy |
| `guide_sections.py` | Tools > Write sections: a set's sections from its Guide track(s), onto the `Sections` track right under each Guide (`homes`; made if there isn't one there, others left alone) in a new copy. Picks the Guide(s) (`best`: one per stretch of the set), reads clip names where the Guide is cut, else compares what's said with the cues in `Config/Guide` (`listen`, `recognize`); what isn't a cue is shown for the person to hear and name, never guessed |
| `pro_from_set.py` | Tools > Write ProPresenter file: a `.pro` or `.proplaylist` from a set's lyric regions (words and order only), cues renumbered |
| `match_loudness.py` | Tools > Match song loudness: a set's top-level groups are its songs; each is measured as it's heard (integrated LUFS, tracks' power added up) and turned as a whole. Groups on Sends Only: a track's sends leave before the group's fader, so the tracks' faders move, not the group's. The page measures the files (`loudPower`) |
| `lyric_translate.py` | `lyrics-translate`: a `Spanish +LYRICS` track lined up with the English one (SundayBridge's convention), translated with its MLX model or from a worksheet |
| `pro_*.py`, `propresenter.py`, `protobuf.py`, `rtf.py` | ProPresenter files |
| `guide_choice.py` | The finished set's own Guide on a song with its download (Song tab, Click and Guide: As downloaded / Yours): for any set that plays straight along the download with a Guide of its own, what it plays is written to `Bridgework/Your guide.wav` and used wherever the download's Guide was (song.json `guide_from`); it stays when the set goes |
| `set_rehearsal.py` | A whole service's rehearsal tracks: joins each song's mix (made by the Song editor page, `?render=1`) into one file per part, in the service folder. Where songs and pads go comes from the Live set's own layout (`app.rehearsal_timing`, `service.pad_spans`, which the build uses too) |
| `spanish_lyrics.py` | Spanish lyrics kept with the song (`LyricText.spanish`): one Spanish slide per English 1-line slide, each with the English it was written for (`realign`), state published / translated / checked. The Lyrics tab's Español layout (slides and cues of its own: `has_layout` / `layout_text` / `resync_layout`) and its line-by-line translation view (Import lyrics ▾); a published version laid over the sections (`match_published`); a review sheet (`review_csv` / `read_review`); the `Spanish +LYRICS` track in song and service builds on the English clip times, 1 or 2 line as Settings has the services, no notes |
| `chat.py`, `chat_page.js` | The chat (`docs/chat.md`): the conversation, what the model is told and may do, section shorthand ("ch2"), and the changes it proposes (`/api/chat…`). The model only looks up and proposes; Apply saves, with `actions.py`. `chat_page.js` is the page's side, put into `app_page.html` by `app.app_page()` |
| `alt_intro.py` | An alternate intro asked for in the chat: hears it in the message, asks which section and how the verse after it plays, and works out the arrangement without the model |
| `dynamics.py` | One section's dynamics in others, asked for in the chat: hears it, asks what's missing, and swaps only those blocks' audio |
| `versions.py` | A tag or a shorter version asked for in the chat: hears it, asks where to start or what to leave out, and works it out |
| `borrow.py` | Some bars of one section in another, asked for in the chat: hears it, asks what wasn't said, and works it out |
| `instrumental.py`, `add_section.py` | A section made instrumental, and a new one added ("a turnaround after chorus 2"), asked for in the chat: hear it, ask what wasn't said, and work it out |
| `past.py` | When a song was last played, in what key and who led it, from Planning Center (read only), for the chat: the song's note first, then who was scheduled |
| `local_model.py` | The model on this Mac that answers in the chat: installing Ollama, downloading and picking a model, and asking it (or another program on this Mac with `/v1/chat/completions`). Never an address off this Mac |
| `spanish_engine.py` | The Spanish translation model: installing Homebrew's `mlx-lm` and the model, and running it as its own process |
| `rehearsal.py` | Rehearsal tracks: the part each track is, what never changes key (`keeps_pitch`, also used by service sets and custom takes), custom takes in a mix, MP3/M4A files, changing key and installing the tools (the mixing itself is in the editor page, `rhExport`) |
| `made.py` | Songs without tracks (sections with an optional odd last bar `beats`, `click` off by default in an Ending/Outro, `linked`: false to edit one on its own; `id` that stays with a section when it moves, and `section_moves` says where each went, so `editor_arrangements.follow_made_moves` carries lyrics, timing, hand-picked parts, takes and section-lined-up files along; `bars_of` is the bar list the click, guide and Live time signature follow); Guide-cue slots; how the Guide counts a bar (`guide_groups`: Full, or the bar in 1/2, 1/3, 1/4 stored as part sizes like `3+3`, or 2+2+3 for an uneven meter; `guide_ticks`), apart from the click; a download's click made by Bridgework (`render_set_click` → `Bridgework/Click.wav` for song.json `click_unit`, swapped in by `use_set_click` when `click.json` matches the song; steady tempo only) |
| `ableton_import.py` | Add song › From Ableton: a MultiTracks download (its MultiTrack.als, or the .zip, unzipped) comes in whole under its own name; a hand-made Ableton set comes in as just the set and the audio it plays (kept at their places in its project); audio outside the project is refused (Collect All and Save first). Also Arrangements › Add Ableton set (`add_set`): into the song's `Sets/`, then `setsong.sync` makes it an arrangement or another key of one |
| `scan.py` | **What a Library folder is, in one place:** download / own set / Live projects (shown as "Ableton song") / made ("Bridgework song") / not a song; the sets that belong to a song (one song per recording); Ignore; the Origin label; what the song panel lists |
| `library.py` | Library folders, ids, borrowing, copies |
| `libcache.py` | The Library's cache on this Mac (`~/Library/Application Support/Bridgework/library-cache.json`): each song's entry kept with a fingerprint of its folder (paths, sizes, modified times; nothing read, so nothing downloaded from Drive), plus set tempos by size and time. Download state, editing and imports are always fresh (`app.cached_entry`) |
| `drive_pins.py` | Which folders Finder keeps offline (Offline access > Available offline), read from Google Drive's own database, read only; None when it can't be read. The `com.apple.fileprovider.pinned` attribute isn't the pin |
| `art.py` | A song's album artwork for the Library list: the image in its folder (found by name and size only), shown through `/api/library/art` as a small copy made with `sips` and kept in `~/Library/Application Support/Bridgework/Artwork/` |
| `planning_center.py` | Planning Center client (GET only) |
| `updater.py`, `applog.py`, `shared.py`, `als.py` | Self-update, logs, JSON versioning, `.als` helpers |

## Shared pieces
Both pages build with these (`ui.js`, looks in `ui.css`), so a change is made once. `tests/test_shared_ui.py` checks that a page doesn't make its own.

| For | Use |
|---|---|
| Buttons, one of a few, cards, message boxes | `.btn` (`primary`, `danger`, `small`), `play` for one that plays sound (`on` while it does), `.seg`, `.card` with `.cardhead` and `.cardbody`, `.okbox` / `.warnbox` / `.errbox` |
| A card that opens and closes, with a pin | `foldCard` for a whole one (Settings: `sec`), `foldable` for a card already made (Song editor: `pane`, beside the Library: `sidePanel`) |
| Something that needs a look | A mark on a picture of the thing it's about, not a paragraph: `bsMark("fix")` (solid "!", will go wrong), `"check"` (dashed "?", may be on purpose), `"done"` (green "✓"). `.bsm` marks a stretch or block, `.bscard` below is the open one: a title, one short line and the buttons that settle it. Used by the build summary, the rehearsal tracks window (`setMarks`) and lining up a reference (`mapMarks`) |
| What's in an arrangement, as a small bar to look at (`app_page.html`, the Library's Arrangements panel) | `arrSecs(song, arrangement)`, read by `askSecs` from `app.arrangement_sections`; `secShort` for V1, C2 |
| Section colors; a theme color on a canvas | `sectionColor(name, own)`; `tok("attn")` |
| Listening to a recording (Add song › From a recording, the Song tab's From a recording, the Reference) | `detectTempo`, `roundTempo`, `tempoNear` (half or double), `detectKey`, `findDownbeat` |
| A time | `clock(seconds)`: 4:05, 1:04:05. To the hundredth: `fineClock` |
| Progress | `progBar()`: keep the one it gives and move it with `set(0 to 1, "words")` |
| A window over the page | `popup(title, [contents], options)`. Escape, a click beside it and Tab are handled; one drawn from the page's state has an `id`. Its buttons go in `.dlgbtns` |
| A yes or no; a line of text; something to read | `await ask("Delete “X”? What happens.", "Delete", {danger: true})`; `await askText(title, value, options)`; `tell(title, text)`. Never `confirm`, `prompt` or `alert`. In the Song editor, about something in the song: `sure` and `named`, which stop if the song was read again meanwhile |
| Showing someone where something is | `spotlight(find, options)`: waits for it, scrolls to it and outlines it for a moment |
| Leaving something with unsaved changes | `await askLeave("What has the changes.", save)`: Save, Stay or Leave without saving; true when it's all right to go. `save` throws to say why it couldn't, and the window stays open |
| Saying it worked, or what went wrong | `toast(text)`, `toast(text, true)` |
| Which service is open, and switching it | `svcTab` in the top bar (its date and Library folder), `setService`; the page itself is called the Service editor only in code and notes, never in the UI |
| Playing part of a service (`app_page.html`) | `lsPlayItem` (the countdown, a pad set on an item), `lsPlaySong`, `lsPlay` (a transition); `lsOnward` / `lsPrefetch` + `lsHandover` go from one to the next, and the panel with them. `itemPad` says when a pad set on an item plays: a test holds it to `service.pad_spans` |
| Dragging a pad in the transition picture (`app_page.html`) | `padHandles`, `padMoved` (limits and steps), `padSet`; the time between (the handle, or the next song's own bar) is `gapHandle`. Changes while it plays: `lsRetime`; the lyrics (layout, hidden, held or moved slides): `lsReword` |
| The Service editor's play buttons | `lsPlayBtn`, `lsChip`, `lsMute`, `lsWords`, `lsAfter` (`app_page.html`) |
