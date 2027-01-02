# Chat

The chat is part of Bridgework. It was tried on a `chat` branch first; its work goes to `main` like everything else now.
It runs on a model on the same Mac, with no account (Settings > Local model). An AI from elsewhere works through the Claude
desktop add-on (`connect/claude/`), which has the same commands and questions (`bridgework/addon.py`).

## The design the owner has seen
**One conversation, two places:**
- **Full chat.** Clicking the Bridgework logo opens it where the Song and Service editors go; the service order stays on the
  left. Pointing at the logo highlights it with a "Chat" label, and it stays highlighted while the chat is open. There is no
  Chat tab and no Ask button.
- **The strip.** Always along the bottom of the Library and the Song and Service editors, beside the sidebar and not under it. One line to
  type in. "Open in Chat" goes to the full chat. In the Library it's about the song that's open in the list, and the arrangement
  clicked in it (until one is, what the service plays). With no song open it still finds places and answers questions.

**A change is shown before it's saved:**
- The strip grows by a row: what it is, "Not saved yet", Listen, Service / Song (where to look at it), Cancel, Apply. The page
  itself shows the change, outlined. After Apply, the row has Undo.
- In the full chat it's a card: the song's sections now and after, what else moves (when the message starts), and the same
  buttons. "Show in service" goes to the page with the strip showing the change.
- While it works, it says what it's doing and for how long, with Stop, and the page can still be used.

**Section shorthand.** Typing "ch2" opens a list of the song's real sections.
- One clear match is highlighted, and typing on uses it. An unclear one ("down chorus") is picked from the list; the best
  guess is first and says why ("Quietest, drums drop out"). That needs the song's tracks; without them it only lists the choruses.
  Esc leaves it as typed.
- A picked section becomes a label in its section color, and the model is given that exact section, not the shorthand.
- The song is the one named, or else the one the conversation is about, or the one selected.

**Finding a place.** The same box lists places in the app and songs as you type ("pad", "harbor light lyrics"), from
`find.js`, without the model.
- When it reads as looking for something, the first one is highlighted and Return goes there. When it reads as a request or a
  question ("mute the electric guitar"), nothing is highlighted: Return asks the chat, ↓ picks a place.
- Sections come first when the last word is one ("bridge"), with up to three places under them.
- "Where do I" with nothing after it lists every place. A place in a song asks which song when none is open.
- No places while the chat's own question is waiting, or once a section label is in the message.

## How it's built
- `chat.py` looks up the service, the song and the sections the words mean before the model sees a message, so a small model
  has less to get wrong. Nothing the model can call saves anything.
- **Commands** (`commands.py`). A request goes first to the steps that know its wording (below), which are instant. Whatever they don't
  hear goes to the model, which picks one command and fills in its blanks: `new_intro`, `add_section`, `make_instrumental`, `use_dynamics`,
  `borrow_bars`, `fade`, `crossfade`, `leave_out`, `repeat_section`, `play_from`, `make_shorter`, `set_order`, `use_arrangement`, `use_regular`, `slow_down`, the service's own (below), or `not_sure` when it could be
  two things. It also has `read_service`, `read_song`, `propose_mix`, `last_played` and `cant_do`. Commands run the same code as the
  steps, so they ask the same questions and make the same changes. To teach the chat something new, add a command, not a wording.
  - A blank nothing in the message is about is emptied (`grounded`), so Bridgework asks instead of taking the model's guess.
  - `settled` puts right a few mix-ups where what was said is plain: "finish on chorus 2" filled in as where to start, or "into the bridge" as after it.
  - `doubt` sends a command back once when it leaves out something other than what was said, or would lose sections on borrowed tracks.
- **The service itself** (`in_service.py`): `change_song` (key, tempo, a saved mix, when the lyrics show, their layout), `section_switch` (loop a
  section, or no words up in it), `between_songs` (time, stop or play through, pad), `service_start`, `skip_item`, and `check_service`, which only answers.
  - Few commands with several blanks each, as every command is more for a small model to read. Add a blank before adding a command.
  - Each change is a list of `ops`, one value of `service.json` each, with what it was. Apply refuses if one isn't what it was any more, and so does Undo.
  - The card says what each thing was and would be (`rows`). Another change to the service adds to the one that's waiting. One to a song's sections waits beside it, with its own Apply.
  - A key, tempo or length nobody said is asked for, with the answers as buttons. The answer doesn't go through the model.
- **Files** (`chat_files.py`): `build_set` (the service's Live set) and `rehearsal_tracks` (one song, some of the songs, or the whole set; only some parts,
  focus or practice alone, MP3 or M4A, without the click, guide or pads, another key). The page makes these, so a command answers with a `run`: what would be made, in words, and what the page fills in.
  - Nothing starts before the card's **Build Live set** or **Export** is pressed (`chMake`), and a typed "yes" only points at the button. It then runs the same code in the same window as the page's own buttons. **Options…** opens the export window filled in, without starting.
  - An export that needs something first (the transposer, a tagged part) stops at the window, which says what.
  - One song goes out as the service plays it: its arrangement, key and mix there. With a song open and no song or set named, it asks which.
  - What's asked for once isn't kept as the export window's choices for next time.
- **What it can't do** (`cant_do`): the model says what they want in a few words (`place`), and the page shows buttons to where that's done, found with `find.js`.
- Bridgework writes what a change does ("That's the song from Chorus 2 to its own ending") from the section numbers, not the model.
- Apply saves the arrangement and uses it in the service, or neither. Undo takes back both, unless something was changed since.
- A song open in the Song editor on this page: Apply asks to save what's unsaved, changes the song, and opens it again. A song
  open anywhere else is still refused.
- `local_model.py` and Settings > Local model: Ollama by default, or any program on this Mac with `/v1/chat/completions`. The
  models offered are `local_model.MODELS`; which one is best is still being tested.
- "What key did Robin sing All Hail in last time?": `last_played` (`past.py`) reads Planning Center's past services, never ones
  to come. "Last time" means at the kind of service they're in; one they name, a person, or "any service" looks wider, as does a song
  that kind never had. Each date says which service it's from. A question right after ("what key did Robin
  sing it in?", "and before that?") is about the same song, and what was read isn't read again. If the last time was only a tag (by the name of the item, its
  arrangement or a note), it gives the last full one too. (A song's own `song_schedules` lists only what's to come.) What's
  read is kept until Bridgework quits. There's no field for who led a song, so `led.py` reads
  what's written on it (description, details, notes): a "Lead: Robin" line with the other parts under it ("Alto: Ann (Below Robin)"; brackets never name
  a singer), or words such as "Robin leads, Ann harmony". A nickname counts as the person. When nothing says, the answer says that, and never lists
  everyone who was scheduled. Bridgework words it, so the model can't get the key wrong. Someone else on lead rules that day out.
  "Who sang this last time?" with the song known goes straight to the lookup, without the model.
- **Answers as a table.** An answer can have a `table` beside its one-line `text`: `{"head", "rows", "on", "first", "of", "note"}`. Bridgework fills
  it in and the page draws it (`chTable`), with "Show more" past the first few rows. `chat.spelled` puts it in words for the model and the Claude add-on.
  `last_played` shows the last few times with the one asked about in bold: it reads on for three (at most `WORTH` more services), and adds others only
  when they're on this Mac already. The parts on that day are under it. `check_service` shows a service's songs, keys, tempos or lengths.
  When the model writes out every song in the service itself, the table takes its place.
- **What a past set had** (`last_set.py`): "what mix did we use last time we did Hail?", "one or two line lyrics?", "what controller did we use?", the tempo and the
  arrangement. It comes from the record kept with every build (`records.py`), so no model and no Planning Center: the last service that's over whose set had the
  song, and for that service the last build on or before its day. It says when the mix was changed since. Services built before there were records aren't known, and it says so.
- **Who was on a part** ("who played drums last time we did Hail?", "who was in the band?"): `past.who_played`, from Planning Center's schedule, without those who
  declined, and marking anyone who hadn't confirmed. When Planning Center can't be asked, the team in the record, as it was when the set was built. "Who sang" and "who led" still go to `past.py`'s leader.
- One part changed ("take out the turnaround"): `leave_out`, `repeat_section` and another intro start from what the song plays in the service, or the
  change that's waiting, and keeps the rest with its fades and cues, so the model never has to list the whole song. Another intro takes
  the place of the one there, unless they say "before" or "keep".
- **What a change starts from** (`_playing`): the change that's waiting, else what the service plays. "Build a version with..." starts
  over (`AFRESH`): from what the service played before the chat changed it, as a new arrangement. The card says what it started from.
- **Where a change goes** (`_saving`). A change to a section they named is made in the arrangement they're on, and so is anything more
  done to what the chat made or changed in this conversation. Undo puts it back. "Build a version" or "as a new arrangement" makes a new
  one, and so do tags and shorter versions. Anything else is asked (`either`): another intro, a whole new order, "just for this week", or
  an arrangement another coming service plays too, as it would change there as well. One that's locked, or isn't saved with the song, can't
  be changed, so that's a new one and the card says why. Apply refuses if it was changed by hand in between.
- **The regular version** (`usual.py`, `use_regular`): the arrangement played most in the last 10 times at this kind of service, or the one Planning Center has for it.
  It asks which, unless they said "Planning Center". What was played comes from the services saved in Bridgework, and for the others from Planning Center's name for the arrangement.
  Those already read are on this Mac; when too few are, looking through the rest is one of the answers, as it's slow. Going back to Planning Center's takes the service's own pick off, as a click on it does.
- The chat reads what's saved. If the song open in the Song editor has changes that aren't, it asks to save them before it answers.
- **Dynamics** (`dynamics.py`), "use Verse 3 dynamics for Verse 1 and Verse 2": Bridgework hears it and swaps only the audio of those
  blocks, as dropping a section onto another does in the Arrangements tab. Lyrics stay with their own sections and nothing moves. If
  it isn't clear whose dynamics, or where, it asks. Feel, vibe, energy, intensity and the like are the same thing (`FEEL`). Volume
  and levels are too, but only from one section to another: "keys volume down in Verse 1" is a mix. Wording it doesn't hear gets to the model's `use_dynamics`.
- **Vocal tracks are off** on a block that plays another section's audio, as they'd sing its words (`"vocals": false` on the block).
  Vocals in the Arrangements tab mutes them on any block the same way.
  "Keep the vocals" in the message leaves them on, and so does Vocals in the Arrangements tab. An arrangement saved without it plays
  as it always did.
- **Alternate intros** (`alt_intro.py`). Bridgework hears
  the wording, always asks which section unless one was named, then asks once how what follows should play: every verse before the
  first chorus, down or with another verse's dynamics and their own lyrics. The intro is that section's music under the name Intro
  with its lyrics off, which also leaves the vocal tracks out. It takes the place of the Intro, or of the turnaround or instrumental
  the song opens on. A question has its answers as buttons (`ask` on the turn); typing one works, and anything else drops the question.
- **Tags and shorter versions** (`versions.py`), also without the model, and always as new arrangements. "Use All Hail as a tag" asks
  where to start unless it was said, then plays from there to the song's own ending. "Make it shorter" or "cut it to about 4 minutes"
  lists what the song plays with the time each section saves and the new length as they're picked (`cut` on the turn). It never picks
  or suggests any: what can go depends on the song. Sections they name skip the question, and so does "from the first chorus straight to the bridge", which leaves out what's between. A tag put together from several
  sections still goes to the model.
- **A section made instrumental** (`instrumental.py`), without the model: "make the first bridge an instrumental" asks whether it should
  use another section's audio (then which) or keep its own music with the vocals and lyrics off, unless they said.
  "No vocals on the first bridge" keeps its own music, and asks whether the lyrics stay up for people to sing.
- **A new section** (`add_section.py`), without the model: "add a turnaround after chorus 2" asks which section it should use, then all of it or
  only some bars. The section after "after" is only the place. Turnarounds, instrumentals, interludes and breakdowns have no vocals or lyrics.
- **The song stays** (`Chat.about`, `chContext`): once a message names a song, the next ones are about it, with its label in the box, whatever is open. Naming or opening another song
  moves on, and × on the label goes back to the one that's open.
- **The labels are what it's told.** The box shows the song, the arrangement and the section that's picked or playing (`chLooking`, from the Song editor's `bwAt`, or `chLibAt` in the Library), and
  `chSends` sends just those: `arrangement` only when the open one isn't what the service plays ("" when its label was taken off: the whole song), and
  `section` {section, name, nth: which time it plays}. "This section" and "here" are turned into that section before anything reads the message (`pointed`).
  A change to an arrangement the service doesn't play is saved with the song, and the service keeps its own.
- **No question comes round twice.** A name that fits a section exactly ("Chorus 2A", "Chorus 2 (2nd time)") is that section (`exactly`), buttons
  say "(1st time)" when there's a 2nd, one picked from the list is that section whatever the arrangement calls it (`chip`), and if an answer would bring the same question back the chat stops and says so (`AGAIN`).
- **Fades and crossfades** (`fades.py`): "fade out the bridge over 2 beats", "fade the drums in on chorus 2, 1 bar", "crossfade chorus 1 into
  the bridge, 2 seconds". Any length in beats, bars or seconds; it asks when none was said, and which section when several fit. Saved on the
  block as the Arrangements tab does (`fade`, `fadein`, `fades` for one track, `cross`). Click and Guide never fade.
- **Some bars from another section** (`borrow.py`), without the model: "use the first 4 bars of pre ch 2 for pre ch 1", "put the last 2
  bars of chorus 3 on the last 2 bars of chorus 1". Only those bars change: the section keeps its length, its lyrics and the rest of
  its own audio, and vocals are off in the borrowed bars unless they say "with the vocals". "Repeat them" fills the section. It asks
  which section, how many bars, or where they go when that wasn't said, except that the first bars of one go to the first bars
  of the other. The card marks the borrowed bars. Saved as `swap` on the block (`arrange.swap_bars`).
- A mix ("without the electrics, pad quieter") is which tracks are off or changed. `propose_mix` takes the words and Bridgework
  finds the tracks. With nothing said it's shown with every track on, rather than asked about. Listen plays it exactly as it
  would be saved. Apply saves it with the song and uses it in the service; a song's first mix is also its default, as in Stem Mix.
- A small model can ask the same question again and again. The second time, it's told they answered; if it asks once more, Bridgework
  says what the chat can do instead.
- Settings > Local model > What it knows shows the very text the model is sent (`chat.knows`): instructions, actions, and what was
  looked up for the last message. Those are for reading only. The person's own notes there are added after the instructions, on this
  Mac only (`local_model` in the app's settings file).
- The conversation is kept until Bridgework quits.

## Not there yet
- Past services are only looked up by song, so not "what did we open with at Easter?".
- A past service is read from Planning Center once and then kept on this Mac, from a week after it. A note added to it later than that isn't seen.
- Exporting stems, a reference or lyrics, building one song, writing or timing lyrics, cues, changing a saved mix, the Library, Settings and Tools have no command. It says so, with a button to the place.
- In the Song view the new order is shown in the strip, above the box, not drawn into the Arrangements tab.
- A small model still gets some requests wrong (`tests/local_model/` scores them), which is why nothing is saved before Apply.
