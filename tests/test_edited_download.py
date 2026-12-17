"""A download whose MultiTrack.als was edited in Live and saved over (The Joy): the song is read from the
download as it came, in Live's Backup/ folder, and the edit becomes a set arrangement."""
import gzip
import wave
from pathlib import Path

from bridgework import existing_lyrics, scan
from bridgework import song_import as si

BPM = 132.0
SECS = 60.0                       # the download's audio: 60 s = 132 beats


def _wav(p: Path, seconds: float = SECS):
    p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(1000); w.writeframes(b"\0\0" * int(seconds * 1000))


def _clip(time, end, name, file, warped=True, loop=(0, 0), source=None):
    """A clip; warped ones say where their audio comes from (`source`, in beats of the file)."""
    src = time if source is None else source
    warp = (f'<WarpMarkers><WarpMarker Id="0" SecTime="{src * 60 / BPM}" BeatTime="0" />'
            f'<WarpMarker Id="1" SecTime="{(src + 100) * 60 / BPM}" BeatTime="100" /></WarpMarkers>') if warped else ""
    return (f'<AudioClip Id="0" Time="{time}"><CurrentStart Value="{time}" /><CurrentEnd Value="{end}" />'
            f'<Loop><LoopStart Value="{loop[0]}" /><LoopEnd Value="{loop[1]}" /></Loop><Name Value="{name}" />'
            f'<IsWarped Value="{"true" if warped else "false"}" />{warp}'
            f'<SampleRef><FileRef><RelativePath Value="{file}" /></FileRef></SampleRef></AudioClip>')


def _track(name, clips):
    return (f'<AudioTrack Id="1"><Name><EffectiveName Value="{name}" /></Name><DeviceChain>'
            f'<MainSequencer><Sample><ArrangerAutomation><Events>{"".join(clips)}</Events></ArrangerAutomation>'
            f'</Sample></MainSequencer></DeviceChain></AudioTrack>')


def _set(path: Path, tracks, markers):
    locs = "".join(f'<Locator Id="{i}"><Time Value="{t}" /><Name Value="{n}" /></Locator>'
                   for i, (t, n) in enumerate(markers))
    xml = (f'<Ableton Creator="Ableton Live 11.3"><LiveSet><Tracks>{"".join(tracks)}</Tracks>'
           f'<MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="{BPM:g}" /></Tempo>'
           f'<TimeSignature><Manual Value="201" /></TimeSignature></Mixer></DeviceChain></MasterTrack>'
           f'<Locators>\n<Locators>{locs}</Locators>\n</Locators>\n</LiveSet></Ableton>')
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(xml.encode()))


def _the_joy(folder: Path, backup_markers=True) -> Path:
    """The download as it came in Backup/ (unwarped clips, MultiTracks' markers and the blank one at the end),
    and MultiTrack.als edited over it: markers gone but the blank one, stems consolidated and shortened, the
    Guide cut and labelled (the Bridge moved earlier)."""
    for f in ("Bass.wav", "Guide.wav", "Guide-1.wav"):
        _wav(folder / "MultiTracks" / f)
    _wav(folder / "Samples/Processed/Consolidate/Bass [2026-01-12 200051].wav", 40.0)
    marks = [(0, "Count Off"), (8, "Intro"), (24, "Verse 1"), (56, "Chorus"), (88, "Bridge"), (120, "Ending"), (128, " ")]
    _set(folder / "Backup/MultiTrack [2026-01-12 163756].als", [
        _track("Bass", [_clip(0, SECS, "Bass", "MultiTracks/Bass.wav", warped=False, loop=(0, SECS))]),
        _track("Guide", [_clip(0, SECS, "Guide", "MultiTracks/Guide.wav", warped=False, loop=(0, SECS))]),
    ], marks if backup_markers else [(128, " ")])
    guide = [_clip(0, 4, "Guide", "MultiTracks/Guide-1.wav"),
             _clip(4, 20, "INTRO", "MultiTracks/Guide-1.wav"),
             _clip(20, 52, "VERSE 1", "MultiTracks/Guide-1.wav"),
             _clip(52, 68, "BRIDGE", "MultiTracks/Guide-1.wav", source=84),       # cut: from the Bridge
             _clip(68, 76, "ENDING", "MultiTracks/Guide-1.wav", source=116)]
    _set(folder / "MultiTrack.als", [
        _track("Bass", [_clip(0, 80, "Bass", "Samples/Processed/Consolidate/Bass [2026-01-12 200051].wav")]),
        _track("Guide", guide),
    ], [(128, " ")])
    return folder


def test_a_blank_marker_is_no_section(tmp_path):
    f = _the_joy(tmp_path / "The Joy-Pneuma-Db-132.00bpm")
    assert scan.download_edited(f)


def test_an_edited_download_is_read_from_its_backup(tmp_path):
    f = _the_joy(tmp_path / "The Joy-Pneuma-Db-132.00bpm")
    k = scan.classify(f)
    assert k.kind == "download" and k.main == "Backup/MultiTrack [2026-01-12 163756].als"
    song = si.read_multitracks(f)
    assert [s.name for s in song.sections if s.name] == ["Count Off", "Intro", "Verse 1", "Chorus", "Bridge", "Ending"]
    assert {s.file for s in song.stems} == {"Bass.wav", "Guide.wav"}
    assert scan.origin(f)[0] == "MultiTracks download"
    sets = {x["file"]: x for x in scan.found(f)["sets"]}
    assert sets["Backup/MultiTrack [2026-01-12 163756].als"]["main"]
    assert not sets["MultiTrack.als"]["main"]


def test_a_backup_without_markers_isnt_the_download(tmp_path):
    f = _the_joy(tmp_path / "The Joy-Pneuma-Db-132.00bpm", backup_markers=False)
    assert scan.classify(f).main == si.MAIN_SET


def test_unwarped_clips_end_after_their_audio_at_the_songs_tempo(tmp_path):
    # MultiTracks' Live 8 sets save an unwarped clip's end in seconds; the song isn't cut short to it
    f = _the_joy(tmp_path / "The Joy-Pneuma-Db-132.00bpm")
    song = si.read_multitracks(f)
    assert abs(song.length - SECS * BPM / 60) < 0.01


def test_the_edit_becomes_a_set_arrangement(tmp_path):
    f = _the_joy(tmp_path / "The Joy-Pneuma-Db-132.00bpm")
    existing_lyrics.try_import(f)
    arrs = si.load_settings(f).get("arrangements") or []
    edit = next(a for a in arrs if a["name"] == "Custom edit")
    # cut on the song's own sections, so it's an ordinary (editable) arrangement; The Joy's real edit, with
    # half bars, comes in as a set arrangement playing its own clips
    names = [x if isinstance(x, str) else x.get("name") for x in edit["sequence"]]
    assert [n.lower() for n in names] == ["intro", "verse 1", "bridge", "ending"]
    sets = {x["file"]: x for x in scan.found(f)["sets"]}
    assert sets["MultiTrack.als"]["what"] == "arrangement Custom edit, plays as cut: Bass has audio that isn't the download's"
