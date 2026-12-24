"""Sets as a song's audio: set arrangements (setaudio)."""
import gzip
import wave
from pathlib import Path

from bridgework import arrange, setaudio
from bridgework import song_import as si


def _clip(time, end, start, name="", file="MultiTracks/Bass.wav", pitch=0, bpm=76.0, warped=True, fin=0, fout=0):
    sec = 600 * 60 / bpm
    return (f'<AudioClip Id="0" Time="{time}"><CurrentStart Value="{time}" /><CurrentEnd Value="{end}" />'
            f'<Loop><LoopStart Value="{start}" /></Loop><Name Value="{name}" />'
            f'<IsWarped Value="{"true" if warped else "false"}" /><PitchCoarse Value="{pitch}" /><PitchFine Value="0" />'
            f'<Fades><FadeInLength Value="{fin}" /><FadeOutLength Value="{fout}" /></Fades>'
            f'<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" /><WarpMarker Id="1" SecTime="{sec}" BeatTime="600" /></WarpMarkers>'
            f'<SampleRef><FileRef><RelativePath Value="{file}" /><Path Value="/Volumes/Gone/{file}" /></FileRef></SampleRef></AudioClip>')


def _track(name, clips, on=True):
    return (f'<AudioTrack Id="1"><Name><EffectiveName Value="{name}" /></Name><DeviceChain>'
            f'<Mixer><Speaker><Manual Value="{"true" if on else "false"}" /></Speaker></Mixer>'
            f'<MainSequencer><Sample><ArrangerAutomation><Events>{"".join(clips)}</Events></ArrangerAutomation></Sample>'
            f'</MainSequencer></DeviceChain></AudioTrack>')


def _set(path: Path, tracks, tempo=129):
    xml = (f'<Ableton Creator="Ableton Live 11.3"><LiveSet><Tracks>{"".join(tracks)}</Tracks>'
           f'<MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="{tempo}" /></Tempo>'
           f'<TimeSignature><Manual Value="201" /></TimeSignature></Mixer></DeviceChain></MasterTrack></LiveSet></Ableton>')
    path.write_bytes(gzip.compress(xml.encode()))


def _wav(p: Path):
    p.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(1000); w.writeframes(b"\0\0" * 1000)


def _hits(folder: Path) -> Path:
    """A hand-cut set like Oh But God (wit hits): starts at beat 100 of the set, saved at the wrong tempo,
    stems down 4 semitones, three hits on the drums, the Perc switched off, a reference recording."""
    for f in ("Guide-1.wav", "Bass-1.wav", "Drums-1.wav", "Perc-1.wav", "Click.wav"):
        _wav(folder / "MultiTracks" / f)
    guide = [_clip(100, 104, 0, "Count In", "MultiTracks/Guide-1.wav"),
             _clip(104, 136, 4, "Intro", "MultiTracks/Guide-1.wav"),
             _clip(136, 168, 36, "V1", "MultiTracks/Guide-1.wav"),
             _clip(168, 200, 68, "CH", "MultiTracks/Guide-1.wav"),
             _clip(200, 210, 99, "Hits", "MultiTracks/Guide-1.wav"),
             _clip(210, 222, 300, "Ending", "MultiTracks/Guide-1.wav")]
    drums = [_clip(40, 40.001, 0, file="MultiTracks/Drums-1.wav"),        # parked before the song
             _clip(100, 200, 0, file="MultiTracks/Drums-1.wav"),
             _clip(202.5, 204.5, 150, file="MultiTracks/Drums-1.wav", fout=0.5),
             _clip(205.5, 207.5, 150, file="MultiTracks/Drums-1.wav")]
    _set(folder / "Song (wit hits).als", [
        _track("Click Track", [_clip(100, 222, 0, file="MultiTracks/Click.wav")]),
        _track("Guide", guide),
        _track("Drums", drums),
        _track("Bass", [_clip(100, 200, 0, file="MultiTracks/Bass-1.wav", pitch=-4),
                        _clip(210, 222, 300, file="MultiTracks/Bass-1.wav", pitch=-4)]),
        _track("Perc", [_clip(100, 200, 0, file="MultiTracks/Perc-1.wav")], on=False),
        _track("Reference MP3", [_clip(100, 222, 0, file="Samples/song.mp3")]),
    ])
    return folder / "Song (wit hits).als"


def _song(folder: Path) -> si.Song:
    secs = [si.Section("Count In", 0), si.Section("Intro", 8), si.Section("Verse 1", 40), si.Section("Chorus", 72),
            si.Section("Ending", 104), si.Section("", 112)]
    return si.Song(folder, "Song", "Db", 76.0, 4, [si.Stem("Bass", "Bass.wav"), si.Stem("Guide", "Guide.wav")], secs, length=120)


def test_a_set_is_read_as_audio(tmp_path):
    p = _hits(tmp_path)
    sa = setaudio.read(p, tmp_path)
    assert sa.start == 100 and sa.end == 222
    assert sa.set_bpm == 129 and sa.bpm == 76                   # the tempo box was saved wrong; the audio says 76
    assert any("saved at 129 BPM, but its audio is 76 BPM" in n for n in sa.notes)
    # each Guide clip is a bar before its section's downbeat; the Count In clip is the count-in
    assert [(n, a) for n, a, _ in sa.sections] == [("Count In", 0), ("Intro", 8), ("V1", 40), ("CH", 72),
                                                    ("Hits", 104), ("Ending", 114)]
    assert sa.pitch == -4
    names = {t.name: t for t in sa.tracks}
    assert "Reference MP3" not in names and names["Perc"].on is False   # switched off: kept, built switched off
    assert [c.time for c in names["Drums"].clips] == [100, 202.5, 205.5]
    assert names["Bass"].clips[0].file == "MultiTracks/Bass-1.wav"      # found by its path relative to the set


def test_a_set_arrangement_plays_its_own_clips(tmp_path):
    p = _hits(tmp_path)
    song = _song(tmp_path)
    seq = [{"name": n, "set": p.name} for n in ("Intro", "V1", "CH", "Hits", "Ending")]
    assert setaudio.set_of(seq) == p.name
    pl, _ = arrange.place(song, seq)
    assert [(x.name, x.dst_start) for x in pl] == [("Count In", 0), ("Intro", 8), ("V1", 40), ("CH", 72),
                                                    ("Hits", 104), ("Ending", 114)]
    secs = si.source_sections(song)
    assert [x.lyric_src for x in pl[1:]] == [1, 2, 3, -1, 4]        # lyrics by name: V1 = Verse 1, CH = Chorus; Hits none
    assert pl[2].src_start == secs[2][1]                             # placed on the song's own Verse 1 (lyric timing)
    ss = setaudio.song_for(song, seq)
    assert ss is not song and song.key == "Db" and ss.key == "A"    # the set's audio is 4 semitones down
    assert ss.set_path == p.name and ss.length == 122
    drums = next(s for s in ss.stems if s.name == "Drums")
    assert [(r.dst_start, r.src_start, r.src_end) for r in drums.clips] == [(0, 0, 100), (102.5, 150, 152), (105.5, 150, 152)]
    assert drums.clips[1].fade == 0.5 and drums.clips[0].warp
    bass = next(s for s in ss.stems if s.name == "Bass")
    assert {r.pitch for r in bass.clips} == {-4}
    assert next(s for s in ss.stems if s.name == "Perc").on is False
    # a clip written for the build: its own warp markers and transposition, on top of the service's
    c = si._audio_clip(bass, ss, 1, si.regions_for(bass, pl, ss)[1], transpose=3)
    assert '<PitchCoarse Value="-1" />' in c and 'BeatTime="-300"' in c
    assert setaudio.song_for(song, ["Intro", "V1"]) is song          # other arrangements: the song as it is


def test_sets_that_cant_be_laid_out_become_set_arrangements(tmp_path, monkeypatch):
    from bridgework import set_arrangements as sa
    p = _hits(tmp_path)
    song = _song(tmp_path)
    (tmp_path / "MultiTrack.als").write_bytes(b"")              # the download's own set (not an arrangement)
    monkeypatch.setattr(sa, "analyze", lambda s, path: {"reason": "plays at 129 bpm, not the song's 76"})
    got = sa.import_all(song, tmp_path)
    assert got["imported"] == ["wit hits"] and got["sets"] == ["wit hits"]
    a = next(a for a in si.load_settings(tmp_path)["arrangements"] if a["name"] == "wit hits")
    assert a["set"] == p.name and a["locked"] is True
    assert [x["name"] for x in a["sequence"]] == ["Intro", "V1", "CH", "Hits", "Ending"]
    # deleted since: not brought back by the next look
    si.save_settings(tmp_path, {"arrangements": []})
    assert sa.import_all(song, tmp_path, before=["wit hits"])["imported"] == []


def test_set_arrangements_are_kept_when_saved():
    from bridgework.editor import clean_arrangements
    a = clean_arrangements([{"name": "wit hits", "set": "Song (wit hits).als", "locked": False,
                             "sequence": [{"name": "Intro", "set": "Song (wit hits).als"}]}])[0]
    assert a["set"] == "Song (wit hits).als" and a["locked"] is True and a["sequence"][0]["set"] == "Song (wit hits).als"
    bad = clean_arrangements([{"name": "x", "set": "../../etc/x.als", "sequence": []}])[0]
    assert "set" not in bad


def test_a_sets_reference_recording_comes_with_it(tmp_path):
    p = _hits(tmp_path)
    _wav(tmp_path / "Samples" / "song.mp3")
    sa = setaudio.read(p, tmp_path)
    assert sa.reference is not None and sa.reference.name == "Reference MP3"
    ss = setaudio.song_for(_song(tmp_path), [{"name": "Intro", "set": p.name}])
    assert ss.set_reference is not None and ss.set_reference.on is False
    assert [r.dst_start for r in ss.set_reference.clips] == [0]


def test_the_editor_hands_a_set_arrangements_clips_to_the_browser(tmp_path):
    from bridgework import editor
    p = _hits(tmp_path)
    song = _song(tmp_path)
    seq = [{"name": n, "set": p.name} for n in ("Intro", "V1", "CH", "Hits", "Ending")]
    lay = editor.arrangement_layout(song, seq)
    assert lay["set"]["file"] == p.name
    plan = lay["plan"]
    drums = next(t for t in plan["tracks"] if t["name"] == "Drums")
    assert [(c["at"], c["len"]) for c in drums["clips"]] == [(0, 100), (102.5, 2), (105.5, 2)]
    assert drums["clips"][0]["file"].startswith("set:") and drums["clips"][1]["fout"] == 0.5
    assert next(t for t in plan["tracks"] if t["name"] == "Perc")["on"] is False
    assert any("Bass" in n and "pitch" in n for n in plan["notes"])
