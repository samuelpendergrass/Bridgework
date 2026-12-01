

def test_played_files_lists_where_a_sets_audio_lives(tmp_path):
    import gzip
    from bridgework import scan
    song = tmp_path / "Library" / "Weekend" / "Song"
    for f in ("MultiTracks/Click.wav", "MultiTracks/Bass.wav", "Samples/Processed/Consolidate/Keys.wav"):
        (song / f).parent.mkdir(parents=True, exist_ok=True)
        (song / f).write_bytes(b"x")
    ref = lambda rel: (f'<AudioClip><SampleRef><FileRef><RelativePathType Value="3" /><RelativePath Value="{rel}" />'
                       f'<Path Value="/nowhere/{rel}" /></FileRef></SampleRef></AudioClip>')
    old = lambda d, n: (f'<AudioClip><SampleRef><FileRef><RelativePath><RelativePathElement Dir="{d}" /></RelativePath>'
                        f'<Name Value="{n}" /></FileRef></SampleRef></AudioClip>')         # Live 9/10, as MultiTracks ships it
    track = lambda *rels: '<AudioTrack Id="1"><Name><EffectiveName Value="t" /></Name>' + "".join(
        r if r.startswith("<") else ref(r) for r in rels) + "</AudioTrack>"
    xml = "<Ableton><LiveSet><Tracks>" + track("MultiTracks/Click.wav", old("MultiTracks", "Bass.wav")) + "</Tracks></LiveSet></Ableton>"
    (song / "MultiTrack.als").write_bytes(gzip.compress(xml.encode()))
    got = scan.played_files(song, "MultiTrack.als")
    assert (got["folder"], got["files"], got["missing"]) == ("MultiTracks", 2, 0)
    xml = "<Ableton><LiveSet><Tracks>" + track("MultiTracks/Click.wav", "Samples/Processed/Consolidate/Keys.wav", "Samples/Gone.wav") + "</Tracks></LiveSet></Ableton>"
    (song / "Edit.als").write_bytes(gzip.compress(xml.encode()))
    got = scan.played_files(song, "Edit.als")
    assert got["folder"] == "" and got["files"] == 3 and got["missing"] == 1
    assert ["MultiTracks", 1] in got["folders"] and ["Samples/Processed/Consolidate", 1] in got["folders"]
    assert scan.played_files(song, "Nope.als") is None
