"""One rule for existing sets (Dec 8): a set is editable only when its stems play what its Guide's layout
plays, the song as imported only when that is the song straight through, and anything else readable plays
as it was cut, with lyrics and mixes still working."""
import gzip
import wave
from pathlib import Path

from bridgework import set_arrangements as sa, setaudio
from bridgework import song_import as si

BPM = 76.0


def _clip(time, end, start, name="", file="MultiTracks/Bass.wav", pitch=0):
    sec = 600 * 60 / BPM
    return (f'<AudioClip Id="0" Time="{time}"><CurrentStart Value="{time}" /><CurrentEnd Value="{end}" />'
            f'<Loop><LoopStart Value="{start}" /></Loop><Name Value="{name}" />'
            f'<IsWarped Value="true" /><PitchCoarse Value="{pitch}" /><PitchFine Value="0" />'
            f'<Fades><FadeInLength Value="0" /><FadeOutLength Value="0" /></Fades>'
            f'<WarpMarkers><WarpMarker Id="0" SecTime="0" BeatTime="0" /><WarpMarker Id="1" SecTime="{sec}" BeatTime="600" /></WarpMarkers>'
            f'<SampleRef><FileRef><RelativePath Value="{file}" /><Path Value="/Volumes/Gone/{file}" /></FileRef></SampleRef></AudioClip>')


def _track(name, clips, gain=1.0):
    return (f'<AudioTrack Id="1"><Name><EffectiveName Value="{name}" /></Name><DeviceChain>'
            f'<Mixer><Speaker><Manual Value="true" /></Speaker><Volume><Manual Value="{gain}" /></Volume></Mixer>'
            f'<MainSequencer><Sample><ArrangerAutomation><Events>{"".join(clips)}</Events></ArrangerAutomation></Sample>'
            f'</MainSequencer></DeviceChain></AudioTrack>')


def _set(path: Path, tracks):
    xml = (f'<Ableton Creator="Ableton Live 11.3"><LiveSet><Tracks>{"".join(tracks)}</Tracks>'
           f'<MasterTrack><DeviceChain><Mixer><Tempo><Manual Value="{BPM}" /></Tempo>'
           f'<TimeSignature><Manual Value="201" /></TimeSignature></Mixer></DeviceChain></MasterTrack></LiveSet></Ableton>')
    path.write_bytes(gzip.compress(xml.encode()))
    return path


def _song(folder: Path) -> si.Song:
    for f in ("Guide.wav", "Bass.wav", "Drums.wav", "BGVS.wav"):
        p = folder / "MultiTracks" / f
        p.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(1000); w.writeframes(b"\0\0" * 1000)
    (folder / "MultiTrack.als").write_bytes(b"")                 # the download's own set
    secs = [si.Section("Count In", 0), si.Section("Intro", 8), si.Section("Verse 1", 40), si.Section("Chorus", 72),
            si.Section("Ending", 104), si.Section("", 112)]
    stems = [si.Stem(n, f"{n}.wav") for n in ("Guide", "Bass", "Drums", "BGVS")]
    return si.Song(folder, "Song", "D", BPM, 4, stems, secs, length=112)


def _guide():
    """The Guide in its own order, each clip a bar before its section (as hand-built sets have it)."""
    return _track("Guide", [_clip(0, 4, 0, "Count In", "MultiTracks/Guide.wav"),
                            _clip(4, 36, 4, "Intro", "MultiTracks/Guide.wav"),
                            _clip(36, 68, 36, "V1", "MultiTracks/Guide.wav"),
                            _clip(68, 100, 68, "CH", "MultiTracks/Guide.wav"),
                            _clip(100, 112, 100, "Ending", "MultiTracks/Guide.wav")])


def _whole(name, file):
    return _track(name, [_clip(0, 112, 0, file=f"MultiTracks/{file}")])


def test_stems_recut_under_an_unchanged_guide_play_as_cut(tmp_path):
    """Holy Forever (Big Intro): the Guide and sections are the song's, but the intro's stems come from
    the chorus. It used to be skipped as "the song as imported"; now it plays as cut, and says why."""
    song = _song(tmp_path)
    recut = [_clip(0, 8, 0, file="MultiTracks/{}"), _clip(8, 40, 72, file="MultiTracks/{}"),
             _clip(40, 112, 40, file="MultiTracks/{}")]
    p = _set(tmp_path / "Song (Big Intro).als", [
        _guide(),
        _track("Bass", [c.replace("{}", "Bass.wav") for c in recut], gain=0.5),
        _track("Drums", [c.replace("{}", "Drums.wav") for c in recut]),
        _whole("BGVS", "BGVS.wav"),
    ])
    a = sa.analyze(song, p)
    assert a.get("cut") and a["reason"] == "Intro is cut from Chorus (2 tracks re-cut)"
    got = sa.import_all(song, tmp_path)
    assert got["imported"] == ["Big Intro"] and got["sets"] == ["Big Intro"]
    assert got["from"][0]["cut"] == a["reason"]
    arr = next(x for x in si.load_settings(tmp_path)["arrangements"] if x["name"] == "Big Intro")
    assert arr["locked"] is True and [x["name"] for x in arr["sequence"]] == ["Intro", "V1", "CH", "Ending"]
    # lyrics by section, and the set's own level comes with its stems
    pl, _ = setaudio.placements(song, arr["sequence"])
    secs = si.source_sections(song)
    assert [secs[x.lyric_src][0] for x in pl[1:]] == ["Intro", "Verse 1", "Chorus", "Ending"]
    stems = {s.name: s for s in setaudio.song_for(song, arr["sequence"]).stems}
    assert stems["Bass"].db == -6.0 and stems["Drums"].db == 0.0


def test_a_set_whose_stems_follow_its_guide_is_still_the_song(tmp_path):
    song = _song(tmp_path)
    p = _set(tmp_path / "Song (lyrics).als", [_guide(), _whole("Bass", "Bass.wav"), _whole("BGVS", "BGVS.wav")])
    assert sa.analyze(song, p) == {"reason": sa.SAME}
    got = sa.import_all(song, tmp_path)
    assert got["imported"] == [] and got["skipped"] == [{"file": p.name, "reason": sa.SAME}]


def test_a_cut_that_follows_its_guide_stays_editable(tmp_path):
    """Verse 1 left out, Guide and stems cut together: an ordinary arrangement, editable."""
    song = _song(tmp_path)
    cut = lambda f: [_clip(0, 40, 0, file=f), _clip(40, 72, 72, file=f), _clip(72, 84, 104, file=f)]   # on the downbeats
    p = _set(tmp_path / "Song (short).als", [
        _track("Guide", [_clip(0, 4, 0, "Count In", "MultiTracks/Guide.wav"), _clip(4, 36, 4, "Intro", "MultiTracks/Guide.wav"),
                         _clip(36, 68, 68, "CH", "MultiTracks/Guide.wav"), _clip(68, 80, 100, "Ending", "MultiTracks/Guide.wav")]),
        _track("Bass", cut("MultiTracks/Bass.wav")),
    ])
    a = sa.analyze(song, p)
    assert "sequence" in a, a


def test_a_set_with_no_guide_still_plays_named_by_its_audio(tmp_path):
    """No Guide, no markers: nothing names its sections. It plays as cut, its parts named for the download
    sections its audio plays (the chorus twice), with their lyrics."""
    song = _song(tmp_path)
    twice = lambda f: [_clip(0, 72, 0, file=f), _clip(72, 104, 72, file=f), _clip(104, 136, 72, file=f),
                       _clip(136, 144, 104, file=f)]
    p = _set(tmp_path / "Song (double chorus).als", [_track("Bass", twice("MultiTracks/Bass.wav")),
                                                     _track("BGVS", twice("MultiTracks/BGVS.wav"))])
    got = sa.import_all(song, tmp_path)
    assert got["imported"] == ["double chorus"], got
    arr = si.load_settings(tmp_path)["arrangements"][0]
    assert [x["name"] for x in arr["sequence"]] == ["Intro", "Verse 1", "Chorus", "Chorus", "Ending"]
    pl, _ = setaudio.placements(song, arr["sequence"])
    secs = si.source_sections(song)
    assert [(x.dst_start, secs[x.lyric_src][0]) for x in pl[1:]] == \
        [(8, "Intro"), (40, "Verse 1"), (72, "Chorus"), (104, "Chorus"), (136, "Ending")]


def test_an_unknown_label_takes_the_lyrics_its_singers_sing(tmp_path):
    """A part named "Turn Around" isn't one of the song's sections: its lyrics come from what the vocal
    stems play there (the chorus); a part where they drop out has none."""
    song = _song(tmp_path)
    p = _set(tmp_path / "Song (turn).als", [
        _track("Guide", [_clip(0, 4, 0, "Count In", "MultiTracks/Guide.wav"), _clip(4, 36, 4, "Intro", "MultiTracks/Guide.wav"),
                         _clip(36, 68, 68, "Turn Around", "MultiTracks/Guide.wav"), _clip(68, 76, 0, "Hits", "MultiTracks/Guide.wav"),
                         _clip(76, 88, 100, "Ending", "MultiTracks/Guide.wav")]),
        _track("BGVS", [_clip(0, 36, 0, file="MultiTracks/BGVS.wav"), _clip(36, 72, 68, file="MultiTracks/BGVS.wav"),
                        _clip(80, 92, 100, file="MultiTracks/BGVS.wav")]),
    ])
    rel = p.name
    seq = sa.set_arrangement(song, tmp_path, p)["sequence"]
    assert setaudio.set_of(seq) == rel
    pl, _ = setaudio.placements(song, seq)
    secs = si.source_sections(song)
    lyr = [(x.name, None if x.lyric_src in (None, -1) else secs[x.lyric_src][0]) for x in pl[1:]]
    assert lyr == [("Intro", "Intro"), ("Turn Around", "Chorus"), ("Hits", None), ("Ending", "Ending")]


def test_a_sets_level_is_the_default_and_the_songs_mix_goes_on_top():
    body = ('<Speaker>\n<LomId Value="0" />\n<Manual Value="true" /></Speaker>'
            '<Volume>\n<LomId Value="0" />\n<Manual Value="1" /></Volume>')
    stem = si.Stem("Bass", "Bass.wav", db=-6.0)
    assert 'Manual Value="0.5011872336"' in si.stem_mixer(body, stem, {})
    assert 'Manual Value="1.995262315"' in si.stem_mixer(body, stem, {"Bass": {"db": 6.0}})
    off = si.Stem("Bass", "Bass.wav", on=False, db=-6.0)
    assert 'Manual Value="false"' in si.stem_mixer(body, off, {"Bass": {"db": 2.0}})
    assert si.stem_mixer(body, si.Stem("Bass", "Bass.wav"), {}) == body      # nothing to change
