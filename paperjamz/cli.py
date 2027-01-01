"""Command line: python -m paperjamz <command> ..."""
import argparse
import glob
import json
import os
import struct
import sys

from . import api


def _files(paths):
    """Files, folders, installers or archives -> list of .pjs / .pji paths (temporary extractions are cleaned up at exit)."""
    from . import source
    return source.resolve(paths, progress=lambda m: print(m, file=sys.stderr)).files


def cmd_info(a):
    for f in _files(a.paths):
        d = api.Doc(f)
        print("== %s" % f)
        print("\n".join("  " + l for l in d.info))
        for i, st in enumerate(d.streams):
            print("  %s  %d Hz  %.2f s" % (st["label"], st["rate"], st["nsamples"] / st["rate"]))


def cmd_extract(a):
    for f in _files(a.paths):
        for p in api.Doc(f).export_all(a.out, a.format):
            print(p)


def cmd_retone_reel(a):
    import hashlib, json, os
    from . import retone
    d = open(a.instrument, "rb").read()
    wav, layout = retone.make_reel(d, rate=a.rate, gap=a.gap)
    os.makedirs(a.out, exist_ok=True)
    base = os.path.splitext(os.path.basename(a.instrument))[0]
    wp, jp = os.path.join(a.out, base + "_reel.wav"), os.path.join(a.out, base + "_reel.json")
    for p in (wp, jp):
        if os.path.exists(p):
            raise SystemExit("%s already exists; move it or choose another folder (nothing is overwritten)" % p)
    open(wp, "wb").write(wav)
    json.dump(layout, open(jp, "w"), indent=1)
    print(wp); print(jp)
    print("%d sounds, %.0f s. Put the WAV in your DAW, run it through the tone, render the whole thing as one WAV at %d Hz, then use retone-build." % (len(layout["streams"]), layout["streams"][-1]["start"] + layout["streams"][-1]["seconds"], layout["rate"]))


def cmd_retone_build(a):
    import json, os
    from . import retone
    if os.path.exists(a.out):
        raise SystemExit("%s already exists; nothing is overwritten" % a.out)
    d = open(a.instrument, "rb").read()
    layout = json.load(open(a.layout))
    x, rate = retone.read_wav(a.render)
    gain = a.gain if a.gain in ("match", "none") else float(a.gain)
    try:
        out, rep = retone.build_from_render(d, x, rate, layout, gain=gain, title=a.title, new_guid=a.new_guid)
    except retone.RetoneError as e:
        raise SystemExit("not built: %s" % e)
    open(a.out, "wb").write(out)
    print("%s  %d bytes (original %d, slot %d)" % (a.out, rep["bytes"], rep["original_bytes"], rep["slot_bytes"]))
    print("gain %+.1f dB (%s)%s; lowest 4-bit signal-to-noise %.1f dB" % (rep["gain_db"], rep["gain_mode"], ", limited to avoid clipping" if rep["limited"] else "", rep["min_adpcm_snr_db"]))
    print("sound   rms dB (was)     peak dB   tail dB")
    for s in rep["streams"]:
        print("%5d  %7.1f (%6.1f)  %8.1f  %8.1f" % (s["index"], s["rms_db"] + s["gain_db"], s["orig_rms_db"], s["peak_db"] + s["gain_db"], s["tail_db"] + s["gain_db"]))
    for w in rep["warnings"]:
        print("WARNING:", w)
    print("Nothing was sent to any unit.")


def cmd_retone_dir(a):
    import os
    from . import retone
    if os.path.exists(a.out):
        raise SystemExit("%s already exists; nothing is overwritten" % a.out)
    d = open(a.instrument, "rb").read()
    try:
        gain = a.gain if a.gain in ("match", "none") else float(a.gain)
        out, rep = retone.build_from_dir(d, a.folder, title=a.title, new_guid=a.new_guid, gain=gain)
    except retone.RetoneError as e:
        raise SystemExit("not built: %s" % e)
    open(a.out, "wb").write(out)
    print("%s  %d bytes (original %d, slot %d)" % (a.out, rep["bytes"], rep["original_bytes"], rep["slot_bytes"]))
    print("replaced %d sounds; kept %d as they were (including the clicks)" % (len(rep["replaced"]), len(rep["kept"])))
    print("gain %+.1f dB (%s)" % (rep["gain_db"], rep["gain_mode"]))
    for p in rep["replaced"]:
        print("%5d  %-32s %5.2f s (was %5.2f)  rms %6.1f dB (was %6.1f)  peak %6.1f dB  4-bit SNR %5.1f dB" % (p["index"], p["file"], p["seconds"], p["was_seconds"], p["rms_db"], p["was_rms_db"], p["peak_db"], p["adpcm_snr_db"]))
    for w in rep["warnings"]:
        print("WARNING:", w)
    print("Nothing was sent to any unit.")


def cmd_verify(a):
    bad = 0
    files = _files(a.paths)
    for f in files:
        ok = api.verify(open(f, "rb").read())
        bad += not ok
        print("%s  %s" % ("OK  " if ok else "FAIL", f))
    print("%d/%d rebuilt byte-for-byte" % (len(files) - bad, len(files)))
    return 1 if bad else 0


def cmd_render_song(a):
    from . import sim
    sim.render_perfect_play(a.song, a.instrument, a.out, with_backing=not a.no_backing)
    print(a.out)


def cmd_render_kit(a):
    from . import sim
    sim.render_kit_grooves(a.kit, a.out, bpm=a.bpm)
    print(a.out)


def cmd_export_sfz(a):
    from . import sfz
    for p in (f for f in _files(a.paths) if f.lower().endswith(".pji")):
        sfz_path, regions, nsamples = sfz.export_sfz(p, a.out, mono=not a.poly, hat_choke=not a.no_hat_choke,
                                                  release=a.release, flat_notes=a.flat_notes, samples=not a.no_samples)
        print("%s: %d regions, %d samples" % (sfz_path, regions, nsamples))


def cmd_export_all(a):
    from . import export
    for line in export.export_all(a.paths, a.out, progress=lambda m: print(m, file=sys.stderr), samples=not a.no_samples,
                                  songs=not a.no_songs, instruments=not a.no_instruments, song_midi=not a.no_midi,
                                  song_audio=a.song_audio, mono=not a.poly, hat_choke=not a.no_hat_choke,
                                  release=a.release, flat_notes=a.flat_notes):
        print(line)
    print("Done: %s" % a.out)


def cmd_gui(a):
    from . import gui
    gui.main(a.paths)


def cmd_play(a):
    from . import live
    return live.run_cli(a)


def cmd_play_gui(a):
    try:
        from . import playgui
    except ImportError as e:
        raise SystemExit("the player window needs numpy and wxPython (pip install numpy wxPython): %s" % e)
    playgui.main(a.data or "")


def cmd_build_gui(a):
    try:
        from . import buildgui
    except ImportError as e:
        raise SystemExit("the builder window needs numpy and wxPython (pip install numpy wxPython): %s" % e)
    buildgui.main(a.audio or "", a.midi or "")


def cmd_editor(a):
    try:
        from . import builder, editorgui
    except ImportError as e:
        raise SystemExit("the editor needs numpy and wxPython (pip install numpy wxPython): %s" % e)
    o = None
    if a.midi or a.chart or a.beats or a.bpm:
        o = builder.Options(role=a.role, midi=a.midi, chart=a.chart, beats=a.beats, bpm=a.bpm, audio=[a.audio] if a.audio else None,
                            edit=a.edit, instrument=a.instrument)
    editorgui.main(o)


def _read_beats(path):
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        for tok in line.replace(",", " ").split()[:1]:
            try:
                out.append(float(tok))
            except ValueError:
                pass
    return out


def _compose_error(e):
    print("error: %s" % e, file=sys.stderr)
    return 2


def cmd_compose_tracks(a):
    from . import compose, smf
    try:
        m = smf.read(open(a.midi, "rb").read())
    except (smf.SmfError, OSError) as e:
        return _compose_error(e)
    print("%s: format %d, %d tracks, %s" % (os.path.basename(a.midi), m.format, len(m.tracks),
          ("%d ticks per quarter note" % m.division) if m.division > 0 else "SMPTE time"))
    tm = m.tempo_map()
    print("tempo: %s" % ", ".join("%.1f BPM at %.1f s" % (60e6 / us, tm.seconds(t)) for t, us in tm.changes))
    for r in compose.list_tracks(m):
        print("track %d: %s | channels %s | %d notes%s | simultaneous notes %.1f | %s" % (
            r["track"], r["name"] or "(no name)", ",".join(map(str, r["channels"])) or "none", r["notes"],
            "" if r["low"] is None else ", %s to %s" % (compose.NOTE_NAME(r["low"]), compose.NOTE_NAME(r["high"])),
            r["polyphony"], r["job"]))
    from . import rbchart
    if rbchart.is_chart(m):
        print("This is a Rock Band style chart. Its parts:")
        for n, name, kind, detail in rbchart.summary(m):
            print("  track %d: %s - %s%s" % (n, name, kind, (" - " + detail) if detail else ""))
        print("Strum cues: --cues rb --rb-track \"PART GUITAR\" --difficulty expert. Chords: --chords pro (Pro Guitar pitches) or --chords text.")
    for w in m.warnings:
        print("warning:", w)
    return 0


def _make_score(a):
    from . import compose, smf
    if a.midi:
        m = smf.read(open(a.midi, "rb").read())
        src = lambda t: [compose.parse_source(x) for x in t] if t else None
        ch = a.chords[0] if a.chords in (["text"], ["pro"]) else src(a.chords)
        sc = compose.score_from_smf(m, a.role, chords=ch, rhythm=src(a.rhythm), key=a.key, cues=a.cues,
                                    chord_step=a.step, min_cells=a.min_cells, cue_every=a.cue_every,
                                    rb_track=a.rb_track, rb_difficulty=a.difficulty, rb_which=a.rb_which, offset=a.offset)
    elif a.chart:
        sc = compose.score_from_chart(open(a.chart, encoding="utf-8-sig").read(), bpm=a.bpm or 120.0, key=a.key,
                                      cue_every=None if a.cues == "none" else a.cue_every, role=a.role)
    elif a.beats:
        sc = compose.score_from_beats(_read_beats(a.beats), role=a.role, key=a.key if a.key != "auto" else "none")
    elif a.bpm:
        sc = compose.score_from_bpm(a.bpm, 0, a.role, key=a.key if a.key != "auto" else "none")
    else:
        raise compose.ComposeError("give --midi, --chart, --beats or --bpm")
    if a.offset and not a.midi:                      # the MIDI reader applies --offset itself; the other sources did not
        compose.apply_offset(sc, a.offset)
    return sc


def cmd_compose_make(a):
    from . import audioin, compose, pjs, preview, smf
    try:
        sc = _make_score(a)
        pcm = rate = None
        gpcm = None
        play = []
        if a.edit:
            play = compose.apply_edit_text(sc, open(a.edit, encoding="utf-8-sig").read())
        if a.audio:
            rate = a.rate or (9375 if a.guitar_audio else audioin.RATE)
            if not a.guitar_audio and len(a.audio) == 1 and not play:
                pcm = audioin.load(compose.parse_stem_spec(a.audio[0])[0], rate, offset=a.audio_offset)
            else:
                if not a.guitar_audio:
                    raise compose.ComposeError("several --audio files, play stretches or stem ranges need --guitar-audio")
                bk = []
                for s in a.audio:
                    path, rg, db = compose.parse_stem_spec(s)
                    if rg:
                        raise compose.ComposeError("--audio takes no @ranges (those belong to --guitar-audio stems)")
                    bk.append((audioin.load(path, rate, offset=a.audio_offset), db))
                gt = []
                for s in a.guitar_audio:
                    path, rg, db = compose.parse_stem_spec(s)
                    gt.append((audioin.load(path, rate, offset=a.audio_offset), rg, db))
                pcm, gpcm, mnotes = compose.mix_stems(bk, gt, play, rate)
                sc.notes.extend(mnotes)
                sc.notes.append("mixed %d backing and %d guitar stems" % (len(bk), len(gt)))
            compose.fit_to_length(sc, len(pcm) / rate)
        if a.save_edit:
            open(a.save_edit, "w", encoding="utf-8").write(compose.edit_text(sc, play))
            print("wrote %s: edit the chords, cues and play stretches there, then run again with --edit %s" % (a.save_edit, a.save_edit))
        print(compose.describe(sc))
        ev = compose.events_from_score(sc)
        bad = compose.verify_events(ev, sc)
        for b in bad:
            print("PROBLEM:", b)
        if a.role == "guitar":
            pv = preview.preview_guitar(ev, a.strum)
            print()
            print(preview.guitar_report(pv, limit=a.lines))
            if a.instrument and a.wav:
                print("wrote %s (%.1f s)" % (a.wav, preview.render_guitar(pv, a.instrument, a.wav)))
        else:
            print()
            print(preview.drum_report(ev))
            if a.instrument and a.wav:
                print("wrote %s (%.1f s)" % (a.wav, preview.render_drums(ev, a.instrument, a.wav, metronome=a.metronome)))
        if a.out:
            if not a.audio:
                raise compose.ComposeError("--audio is needed to write a .pjs")
            title = a.title or os.path.splitext(os.path.basename(compose.parse_stem_spec(a.audio[0])[0]))[0]
            data = compose.build_song(sc, pcm, rate, title, a.artist or "", guitar_pcm=gpcm)
            print(sc.notes[-1])
            open(a.out, "wb").write(data)
            print("\nwrote %s (%d bytes). Built here, not tested on hardware." % (a.out, len(data)))
        return 0 if not bad else 1
    except (compose.ComposeError, smf.SmfError, audioin.AudioError, OSError) as e:
        return _compose_error(e)


def cmd_compose_preview(a):
    from . import preview, pjs
    try:
        song = pjs.parse(open(a.song, "rb").read())
    except (OSError, ValueError, KeyError, struct.error) as e:
        return _compose_error("%s: %s" % (a.song, e))
    ev = song["events"][0][1] if song["events"] else []
    if song["sig"] == "PJSG":
        pv = preview.preview_guitar(ev, a.strum, has_guitar_track=len(song["streams"]) == 2)
        print(preview.guitar_report(pv, limit=a.lines))
        if a.instrument and a.wav:
            print("wrote %s (%.1f s)" % (a.wav, preview.render_guitar(pv, a.instrument, a.wav)))
    elif song["sig"] == "PJSD":
        print(preview.drum_report(ev))
        if a.instrument and a.wav:
            print("wrote %s (%.1f s)" % (a.wav, preview.render_drums(ev, a.instrument, a.wav, metronome=a.metronome)))
    else:
        return _compose_error("only guitar and drum songs can be previewed")
    return 0


def cmd_appfix(a):
    from . import appfix
    try:
        inst = appfix.find_install(a.install)
        if a.restore:
            done = appfix.restore(inst)
            print("restored %d page(s)" % len(done) if done else "nothing to restore: no .orig backups found")
            return 0
        vals = dict(gender=a.gender, country=a.country, language=a.language, year=a.year, month=a.month, day=a.day)
        done = appfix.register(inst, vals, unhide=a.unhide, dry_run=a.dry_run)
        for d in done:
            print(("would patch " if a.dry_run else "patched ") + d)
        given = {k: v for k, v in vals.items() if v}
        print("pre-selected: %s; drop-downs %s" % (", ".join("%s=%s" % kv for kv in given.items()) or "nothing",
                                                    "made visible" if a.unhide else "left as they were"))
        if not a.dry_run:
            print("Close the app, start it again, and the registration page opens with these answers chosen. Undo with: appfix --restore")
        return 0
    except (appfix.FixError, OSError, ValueError) as e:
        return _compose_error(e)


def cmd_dump(a):
    from . import rawdump, source
    try:
        if a.flash:
            man = rawdump.dump_flash(a.flash, a.out)
            for r in man["regions"]:
                print("%-22s 0x%06X  %8d bytes" % (r["file"], r["offset"], r["length"]))
            for n in man["notes"]:
                print("note:", n)
            return 0
        if not a.paths:
            raise rawdump.DumpError("give files, folders or an installer, or --flash IMAGE")
        res = source.resolve(a.paths)
        n = 0
        try:
            for f in res.files:
                if f.lower().endswith((".pjs", ".pji")):
                    man = rawdump.dump_file(f, a.out)
                    n += 1
                    print("%s: %d pieces" % (man["source"], len(man["pieces"])))
        finally:
            res.cleanup() if hasattr(res, "cleanup") else None
        print("dumped %d file(s) to %s (each folder has manifest.json; join the pieces in order to get the original)" % (n, a.out))
        return 0
    except (rawdump.DumpError, source.SourceError, OSError) as e:
        return _compose_error(e)


def cmd_fetch_app(a):
    from . import fetchapp
    try:
        r = fetchapp.fetch(a.out, version=a.version, local=a.source, extract=not a.no_unpack)
        print("file:   %s\nsize:   %d\nSHA-256 %s" % (r["file"], r["size"], r["sha256"]))
        if r["unpacked"]:
            print("unpacked to %s: PaperJamzPro.exe %s, %d songs, %d instruments" % (
                r["unpacked"], "found" if r["exe"] else "NOT found", r["songs"], r["instruments"]))
        return 0
    except (fetchapp.FetchError, OSError) as e:
        return _compose_error(e)


def cmd_probe(a):
    """Dictionary search of the old bucket: HEAD requests only, nothing is downloaded."""
    from . import probe
    prefixes = a.prefix or None
    if a.tier == "known":
        keys = probe.known_keys()
    elif a.tier == "ids":
        keys = probe.id_keys(a.ids, prefixes)
    else:
        if not a.titles:
            return _compose_error(ValueError("--tier names needs --titles FILE (one song title per line)"))
        with open(a.titles, encoding="utf-8") as f:
            titles = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        keys = probe.name_keys(titles, prefixes)
    keys = list(keys)
    print("%d names to try on %s (about %.0f minutes at %.1f requests a second)" % (
        len(keys), a.host, len(keys) / max(a.rate, 0.1) / 60, a.rate))
    if not a.go:
        for k in keys[:8]:
            print("  e.g. %s" % k)
        print("nothing was sent.  Add --go to run it (HEAD requests only, nothing is downloaded).")
        return 0
    r = probe.run(keys, host=a.host, rate=a.rate, log_path=a.log, max_requests=a.max)
    print("tried %d, found %d%s" % (r["tried"], len(r["found"]), ("; stopped: " + r["stopped"]) if r["stopped"] else ""))
    return 0


def cmd_catalog(a):
    """Read a saved copy of the old song catalog; list its links; optionally test them or save the files."""
    from . import catalog, fetchapp, probe
    try:
        import glob
        files = []
        for pat in a.file:
            hit = sorted(glob.glob(pat)) if any(ch in pat for ch in "*?[") else [pat]     # cmd does not expand wildcards for us
            files += hit
        if not files:
            return _compose_error(ValueError("no file matches %s" % " ".join(a.file)))
        lists = []
        for fn in files:
            with open(fn, encoding="utf-8", errors="replace") as f:
                lists.append(catalog.songs(catalog.parse(f.read())))
        if len(files) > 1:
            print("%d catalogs read (%s), oldest first; %d songs in all after merging by song id" % (
                len(files), ", ".join(os.path.basename(n) for n in files), len(catalog.merge(lists))))
        sl = catalog.merge(lists) if len(files) > 1 else lists[0]
        if a.diff and len(files) != 1:
            return _compose_error(ValueError("--diff compares exactly two catalogs: give one file, and the other after --diff"))
        if a.diff:
            with open(a.diff, encoding="utf-8", errors="replace") as f:
                other = catalog.songs(catalog.parse(f.read()))
            d = catalog.diff(sl, other)
            print("%s: %d songs   %s: %d songs" % (files[0], len(sl), a.diff, len(other)))
            print("in the second only: %d   in the first only: %d   changed: %d" % (len(d["added"]), len(d["removed"]), len(d["changed"])))
            for label, rows in (("only in the second", d["added"]), ("only in the first", d["removed"])):
                for s in rows[:20]:
                    print("  %s: %s - %s" % (label, s.get("artist"), s.get("title")))
                if len(rows) > 20:
                    print("  ... and %d more %s" % (len(rows) - 20, label))
            for o_, n_, fields in d["changed"][:20]:
                print("  changed (%s): %s - %s" % (", ".join(fields), o_.get("artist"), o_.get("title")))
            if len(d["changed"]) > 20:
                print("  ... and %d more changed" % (len(d["changed"]) - 20))
            return 0
        info = catalog.summary(sl)
        print("%(songs)d songs, %(with_data_link)d with a data link, %(with_lyrics)d with a lyrics link, languages %(languages)s" % info)
        ls = catalog.links(sl)
        if a.index:
            import csv
            with open(a.index, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(catalog.index_rows(sl))
            print("wrote %s (%d songs)" % (a.index, len(sl)))
        if not (a.quiet or a.check or a.save):
            for t, ar, orig, url in ls:
                print("%s - %s\n    %s" % (ar, t, url))
        if a.check or a.save:
            print("testing %d links (HEAD only, %.1f a second)" % (len(ls), a.rate))
            import time
            def slow(u):
                time.sleep(1.0 / max(a.rate, 0.1)); return probe.head(u)
            res = catalog.check(ls, slow, force=a.force)
            if a.log:
                import datetime
                os.makedirs(os.path.dirname(os.path.abspath(a.log)), exist_ok=True)
                now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                with open(a.log, "a", encoding="utf-8") as lf:
                    for t_, u_, c_, n_ in res:
                        lf.write(json.dumps(dict(url=u_, status=c_, length=n_, checked=now)) + "\n")
                print("recorded %d answers in %s" % (len(res), a.log))
            ok = [r for r in res if r[2] == 200]
            print("%d of %d answered 200, %.1f MB in total (%d without a size)" % (
                len(ok), len(res), sum(r[3] or 0 for r in ok) / 1e6, sum(1 for r in ok if r[3] is None)))
            ls = [l for l, r in zip(ls, res) if r[2] == 200]
        if a.save:
            catalog.save_all(ls, a.save, fetchapp.download)
        elif a.check is False and not ls:
            print("no data links in this catalog")
        return 0
    except (catalog.CatalogError, OSError) as e:
        return _compose_error(e)


def cmd_fetch_catalog(a):
    """Find the newest good capture of the old song catalog in the Wayback Machine and save it."""
    from . import wayback
    years = range(a.first_year, a.last_year + 1) if a.first_year else None
    res = wayback.find_catalog(a.out, langs=a.lang or ["en"], years=years, base=a.base, keep_all=a.keep_all,
                               max_fetch=a.max_fetch, pause=a.pause, tries=a.tries, refresh=a.refresh)
    bad = 0
    for lang, r in res.items():
        if r["best"]:
            print("%s: newest good capture %s (%s); saved %s" % (lang, r["best"]["timestamp"], r["best"]["detail"], ", ".join(r["saved"])))
        else:
            bad += 1
            print("%s: no good capture found (%d tried%s).  See captures_%s.json in %s" % (
                lang, len(r["tried"]), ("; index failed for years " + ", ".join(map(str, r["failed_years"]))) if r["failed_years"] else "",
                lang, a.out))
    return 1 if bad == len(res) else 0


def _catalogs_repo(a):
    return os.path.abspath(a.repo)


def cmd_catalogs(a):
    """The historical catalog store: ingest raw captures, build the merged catalog, verify it."""
    from . import catalogs
    repo = _catalogs_repo(a)
    try:
        if a.catalogs_cmd == "ingest":
            files = []
            for pat in a.files:
                files += sorted(glob.glob(pat)) if any(ch in pat for ch in "*?[") else [pat]
            if not files:
                raise catalogs.CatalogsError("no file matches %s" % " ".join(a.files))
            catalogs.ingest(repo, files, lang=a.lang, timestamp=a.timestamp, replace=a.replace, keep_all=a.keep_all,
                            origins=catalogs.read_origins(a.captures_report) if a.captures_report else None)
        elif a.catalogs_cmd == "dedupe":
            n = catalogs.dedupe(repo)
            print("%d file(s) dropped; run catalogs build to refresh the outputs" % n)
        elif a.catalogs_cmd == "failure":
            catalogs.record_failure(repo, a.lang, a.timestamp, a.reason)
            print("recorded: %s-%s could not be retrieved (%s); it will not count as an empty catalog" % (a.lang, a.timestamp, a.reason))
        elif a.catalogs_cmd == "build":
            catalogs.build(repo)
        elif a.catalogs_cmd == "verify":
            problems = catalogs.verify(repo)
            for p in problems:
                print("PROBLEM:", p)
            print("the stored catalog is exactly what the raw captures produce" if not problems else "%d problem(s)" % len(problems))
            return 1 if problems else 0
        elif a.catalogs_cmd == "status":
            src = catalogs.load_sources(repo)
            for s in src["snapshots"]:
                print("%-18s %-14s %4d songs  %s%s%s" % (s["id"], s["status"], s["songs"], s["sha256"][:12],
                                                     ("  (bytes not kept: same songs as %s)" % s["duplicate_of"]) if s.get("duplicate_of") else "",
                                                     ("  warnings: " + "; ".join(s["warnings"])) if s["warnings"] else ""))
            for f in src["failed_retrievals"]:
                print("%-18s fetch_failed    %s" % ("%s-%s" % (f["lang"], f["archive_timestamp"]), f["reason"]))
        return 0
    except (catalogs.CatalogsError, OSError) as e:
        return _compose_error(e)


def cmd_align(a):
    """Measure how much later (or earlier) the same music starts in one recording than in another."""
    from . import align, audioin
    try:
        r = align.estimate(a.reference, a.recording, max_shift=a.max_shift, window=a.window)
        print(align.report(r, a.reference, a.recording))
        return 0 if r["reliable"] else 1
    except (align.AlignError, audioin.AudioError, OSError) as e:
        return _compose_error(e)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="paperjamz", description="Paper Jamz Pro .pjs/.pji tools")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="describe files"); p.add_argument("paths", nargs="+"); p.set_defaults(fn=cmd_info)
    p = sub.add_parser("extract", help="decode every audio stream to WAV or FLAC"); p.add_argument("paths", nargs="+")
    p.add_argument("-o", "--out", default="pj_out")
    p.add_argument("--format", choices=("wav", "flac"), default="wav", help="lossless output format (default wav)")
    p.set_defaults(fn=cmd_extract)
    p = sub.add_parser("retone-reel", help="lay every sound of a guitar .pji end to end on one WAV, to run through your own tone (needs numpy, scipy)")
    p.add_argument("instrument"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--rate", type=int, default=48000); p.add_argument("--gap", type=float, default=4.0, help="seconds of silence after each sound (room for tails)")
    p.set_defaults(fn=cmd_retone_reel)
    p = sub.add_parser("retone-build", help="rebuild a guitar .pji from the rendered reel (writes a new file; never touches a unit)")
    p.add_argument("instrument"); p.add_argument("render", help="the rendered reel, one WAV"); p.add_argument("--layout", required=True, help="the .json made by retone-reel")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--gain", default="match", help="match (same overall loudness as the original, default), none, or a number of decibels")
    p.add_argument("--title"); p.add_argument("--new-guid", action="store_true", help="give the new instrument its own identity instead of the original's")
    p.set_defaults(fn=cmd_retone_build)
    p = sub.add_parser("retone-dir", help="rebuild a guitar .pji with some sounds replaced by WAV files (one per sound, named like stream07.wav); the rest is kept")
    p.add_argument("instrument"); p.add_argument("folder"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--gain", default="none", help="none (levels as given, default), match (as loud overall as the sounds replaced), or a number of decibels")
    p.add_argument("--title"); p.add_argument("--new-guid", action="store_true")
    p.set_defaults(fn=cmd_retone_dir)
    p = sub.add_parser("verify", help="parse and rebuild; check byte-identical"); p.add_argument("paths", nargs="+")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("render-song", help="strum a guitar song's chords through a guitar .pji (needs numpy)")
    p.add_argument("song"); p.add_argument("instrument"); p.add_argument("-o", "--out", default="perfect_play.wav")
    p.add_argument("--no-backing", action="store_true"); p.set_defaults(fn=cmd_render_song)
    p = sub.add_parser("render-kit", help="play a drum kit's built-in grooves (needs numpy)")
    p.add_argument("kit"); p.add_argument("-o", "--out", default="kit_grooves.wav"); p.add_argument("--bpm", type=float, default=110)
    p.set_defaults(fn=cmd_render_kit)
    p = sub.add_parser("export-sfz", help="write instruments (.pji) as SFZ + WAV samples")
    p.add_argument("paths", nargs="+"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-samples", action="store_true", help="write only the .sfz definitions, not the WAV samples")
    p.add_argument("--poly", action="store_true", help="guitar: do not cut the previous sound (default is monophonic)")
    p.add_argument("--release", type=float, default=None, metavar="SECONDS",
                   help="guitar: notes last only while the key is held (default: they ring until cut)")
    p.add_argument("--flat-notes", action="store_true", help="guitar: notes always start at the beginning of the sample")
    p.add_argument("--no-hat-choke", action="store_true", help="drums: do not link the hi-hats")
    p.set_defaults(fn=cmd_export_sfz)
    p = sub.add_parser("export-all", help="batch: one folder per song (MIDI + FLAC/WAV audio) and per instrument (SFZ + samples); accepts an installer")
    p.add_argument("paths", nargs="+", help="folders, files, or an installer / archive (e.g. the Paper Jamz folder or paperjamzpro18_3.exe)"); p.add_argument("-o", "--out", required=True)
    p.add_argument("--no-samples", action="store_true", help="write only the .sfz definitions, not the WAV samples")
    p.add_argument("--no-instruments", action="store_true", help="skip instruments (SFZ, samples, drum grooves)")
    p.add_argument("--no-songs", action="store_true", help="skip songs entirely (MIDI and audio)")
    p.add_argument("--no-midi", action="store_true", help="songs: skip the MIDI files")
    p.add_argument("--song-audio", choices=("flac", "wav", "none"), default="flac",
                   help="songs: format for the recordings, lossless either way (default flac; none skips them)")
    p.add_argument("--poly", action="store_true"); p.add_argument("--no-hat-choke", action="store_true")
    p.add_argument("--release", type=float, default=None, metavar="SECONDS"); p.add_argument("--flat-notes", action="store_true")
    p.set_defaults(fn=cmd_export_all)
    p = sub.add_parser("gui", help="open the wxPython manager"); p.add_argument("paths", nargs="*"); p.set_defaults(fn=cmd_gui)
    p = sub.add_parser("play", help="play a guitar instrument live from a MIDI keyboard (needs numpy and sounddevice; MIDI uses mido + python-rtmidi, or the built-in Windows MIDI)")
    p.add_argument("instrument", nargs="?", default="", help="a .pji file, or a name inside --data/instruments")
    p.add_argument("--song", action="append", metavar="NAME[@SLOT]",
                   help="a guitar .pjs file, or a name such as CheckItOut inside --data/songs; repeat it for up to three "
                        "slots (a song over 4 minutes takes the slot to its right too); add @2 to choose the slot")
    p.add_argument("--hardware", help="load the songs this unit comes with (garage or jamcaster); --song adds more where there is room")
    p.add_argument("--data", help="the Paper Jamz folder (contains instruments and songs)")
    p.add_argument("--midi", help="MIDI input name or number (see --list-midi)"); p.add_argument("--list-midi", action="store_true")
    p.add_argument("--first-fret", type=int, default=53, help="MIDI note of the first fret key; must be an F (default 53 = F3)")
    p.add_argument("--rate", type=int, default=48000); p.add_argument("--block", type=int, default=256)
    p.add_argument("--device", help="audio output device number or name (see --list-devices)"); p.add_argument("--list-devices", action="store_true")
    p.set_defaults(fn=cmd_play)
    p = sub.add_parser("play-gui", help="window for trying the guitar engine with the computer keyboard or MIDI")
    p.add_argument("--data", help="the Paper Jamz folder to load at start"); p.set_defaults(fn=cmd_play_gui)
    p = sub.add_parser("build-gui", help="window for building songs: hear the chart's timing against the audio, line the audio up, build the .pjs")
    p.add_argument("--audio", help="audio file to start with"); p.add_argument("--midi", help="MIDI file to start with"); p.set_defaults(fn=cmd_build_gui)
    p = sub.add_parser("editor", help="keyboard-driven song editor: event list, playhead, menus and keys, previews, building")
    p.add_argument("--role", choices=("guitar", "drums"), default="guitar")
    p.add_argument("--midi"); p.add_argument("--chart"); p.add_argument("--beats"); p.add_argument("--bpm", type=float)
    p.add_argument("--audio"); p.add_argument("--edit"); p.add_argument("--instrument")
    p.set_defaults(fn=cmd_editor)
    p = sub.add_parser("appfix", help="make the original app's registration page usable with a screen reader (reversible)")
    p.add_argument("--install", help="the Paper Jamz Pro install folder (the one that contains html)")
    p.add_argument("--gender", choices=["m", "f"]); p.add_argument("--country", help="two letters, e.g. US")
    p.add_argument("--language", choices=["en", "es", "fr", "de", "nl", "ja", "other"])
    p.add_argument("--year", type=int); p.add_argument("--month", type=int); p.add_argument("--day", type=int)
    p.add_argument("--unhide", action="store_true", help="make the real drop-down lists visible (they are invisible by design)")
    p.add_argument("--dry-run", action="store_true"); p.add_argument("--restore", action="store_true", help="put the original pages back")
    p.set_defaults(fn=cmd_appfix)
    p = sub.add_parser("dump", help="write the ORIGINAL bytes of each component (header, metadata, events, raw ADPCM streams), not conversions")
    p.add_argument("paths", nargs="*", help="songs, instruments, folders or the installer")
    p.add_argument("--flash", help="carve a whole-flash image of a unit into its regions (the unit's ID block is never written)")
    p.add_argument("-o", "--out", default="pj_dump"); p.set_defaults(fn=cmd_dump)
    p = sub.add_parser("fetch-app", help="download the old Windows app (1.8) to your computer and unpack it, to read its songs and instruments")
    p.add_argument("--out", default="pj_app"); p.add_argument("--version", default="1.8")
    p.add_argument("--from", dest="source", help="use an installer you already have instead of downloading")
    p.add_argument("--no-unpack", action="store_true"); p.set_defaults(fn=cmd_fetch_app)
    p = sub.add_parser("fetch-catalog", help="find and save the newest good Wayback capture of the old song catalog (songs/all)")
    p.add_argument("--out", default="pj_catalog", help="folder for the saved catalog (keep it outside the repo)")
    p.add_argument("--lang", action="append", help="language folder to look for (repeatable; default en)")
    p.add_argument("--first-year", type=int, help="first year to ask the index about (default 2011)")
    p.add_argument("--last-year", type=int, default=2026)
    p.add_argument("--keep-all", action="store_true", help="save every distinct good capture, not just the newest")
    p.add_argument("--max-fetch", type=int, default=40, help="most captures to fetch and test per language")
    p.add_argument("--pause", type=float, default=1.0, help="seconds between requests")
    p.add_argument("--tries", type=int, default=5, help="attempts per request before giving up on it (the archive often answers 503 at first)")
    p.add_argument("--refresh", action="store_true", help="ignore answers saved by an earlier run and ask again")
    p.add_argument("--base", default="https://web.archive.org"); p.set_defaults(fn=cmd_fetch_catalog)
    p = sub.add_parser("align", help="measure the start offset between two recordings of the same song (for --offset / --audio-offset)")
    p.add_argument("reference", help="the recording the chart was made against (any format ffmpeg reads)")
    p.add_argument("recording", help="the recording you want to use instead (for example a FLAC)")
    p.add_argument("--max-shift", type=float, default=5.0, help="largest offset to look for, in seconds (default 5)")
    p.add_argument("--window", type=float, default=45.0, help="how many seconds from the start to compare (default 45)")
    p.set_defaults(fn=cmd_align)
    pg = sub.add_parser("catalogs", help="the historical song catalog: store raw captures, build the merged catalog, verify it")
    pg.add_argument("--repo", default=".", help="repository root (holds the catalogs folder)")
    gs = pg.add_subparsers(dest="catalogs_cmd", required=True)
    p = gs.add_parser("ingest", help="copy saved captures into catalogs/raw byte for byte and record them")
    p.add_argument("files", nargs="+", help="songs_all_<lang>_<14-digit archive timestamp>.txt (wildcards fine)")
    p.add_argument("--lang"); p.add_argument("--timestamp"); p.add_argument("--replace", action="store_true")
    p.add_argument("--keep-all", action="store_true", help="keep the bytes of captures that repeat an earlier capture's songs (by default they are only recorded)")
    p.add_argument("--captures-report", metavar="captures_en.json", help="the report fetch-catalog wrote: fills in each capture's original address and archive digest")
    p.set_defaults(fn=cmd_catalogs)
    p = gs.add_parser("failure", help="record a capture that could not be retrieved (a gap, never an empty catalog)")
    p.add_argument("--lang", required=True); p.add_argument("--timestamp", required=True); p.add_argument("--reason", required=True)
    p.set_defaults(fn=cmd_catalogs)
    p = gs.add_parser("dedupe", help="drop the bytes of captures whose songs repeat an earlier capture (they stay recorded)"); p.set_defaults(fn=cmd_catalogs)
    for name, hlp in (("build", "write the merged catalog, conflicts, chart-zip file and readable retail links"),
                      ("verify", "rebuild in memory and compare with the stored files byte for byte"),
                      ("status", "list the recorded captures")):
        p = gs.add_parser(name, help=hlp); p.set_defaults(fn=cmd_catalogs)
    p = sub.add_parser("catalog", help="read a saved copy of the old song catalog (songs/all) and list, test or save its data links")
    p.add_argument("file", nargs="+", help="one or more saved catalogs, oldest first (wildcards such as pj_catalog\\songs_all_en_*.txt are fine); several are merged")
    p.add_argument("--check", action="store_true", help="test each link with a HEAD request")
    p.add_argument("--save", metavar="FOLDER", help="save the links that answer 200 into FOLDER (outside the repo)")
    p.add_argument("--rate", type=float, default=4.0)
    p.add_argument("--diff", metavar="OTHER", help="compare with a second saved catalog (songs added, removed or changed) instead of listing")
    p.add_argument("--index", metavar="FILE.csv", help="write a plain spreadsheet of the whole catalog (no downloads)")
    p.add_argument("--log", metavar="FILE.jsonl", help="with --check: record every answer (address, status, size, UTC time); put it in catalogs/probes/ to feed chart-zips.json")
    p.add_argument("--force", action="store_true", help="with --check: keep testing even if the first few links do not answer")
    p.add_argument("--quiet", action="store_true", help="do not print every song"); p.set_defaults(fn=cmd_catalog)
    p = sub.add_parser("probe", help="search the old download bucket by trying names (HEAD only; shows the size first, runs only with --go)")
    p.add_argument("--tier", choices=("known", "ids", "names"), default="known")
    p.add_argument("--ids", type=int, default=500, help="highest number to try for --tier ids")
    p.add_argument("--titles", help="text file, one song title per line, for --tier names")
    p.add_argument("--prefix", action="append", help="folder under the bucket to try (repeatable; default: a built-in list)")
    p.add_argument("--host", default="http://wowwee.pjp.assets.s3.amazonaws.com")
    p.add_argument("--rate", type=float, default=4.0, help="requests per second (default 4)")
    p.add_argument("--max", type=int, help="stop after this many requests")
    p.add_argument("--log", default="pj_probe.jsonl", help="results log; a rerun skips names already in it")
    p.add_argument("--go", action="store_true"); p.set_defaults(fn=cmd_probe)
    pc = sub.add_parser("compose", help="make a guitar or drum song's events from MIDI, a chord chart or a beat list")
    cs = pc.add_subparsers(dest="compose_cmd", required=True)
    p = cs.add_parser("tracks", help="list the tracks of a MIDI file and what each looks like"); p.add_argument("midi")
    p.set_defaults(fn=cmd_compose_tracks)
    p = cs.add_parser("make", help="convert, read the result out, preview it through the guitar engine, optionally write a .pjs")
    p.add_argument("--role", choices=("guitar", "drums"), default="guitar")
    p.add_argument("--midi"); p.add_argument("--chart", help="text file with a chord chart"); p.add_argument("--beats", help="text file, one beat time in seconds per line (first column)")
    p.add_argument("--bpm", type=float, help="constant tempo (chart default 120; with --role drums and --audio, no other source needed)")
    p.add_argument("--chords", action="append", metavar="SRC", help="where chords come from: 2 = track 2, 2/1 = track 2 channel 1 (repeatable), the word text for chord symbols written into the file, or pro for Rock Band Pro Guitar pitches")
    p.add_argument("--rhythm", action="append", metavar="SRC", help="source whose note onsets become strum cues")
    p.add_argument("--key", default="auto", help="auto, none, or a key such as Am or F#")
    p.add_argument("--cues", default="auto", choices=("auto", "none", "grid", "onsets", "cc", "rb"), help="rb = strum cues from a Rock Band style chart")
    p.add_argument("--rb-track", help="chart track to read (name such as \"PART GUITAR\", or its number); default PART GUITAR, or PART REAL_GUITAR with --chords pro")
    p.add_argument("--difficulty", default="expert", choices=("easy", "medium", "hard", "expert"), help="chart difficulty for cues and Pro Guitar chords")
    p.add_argument("--rb-which", default="strums", choices=("strums", "gems", "chords"), help="which gems become cues: those needing a strum (default), every gem, or only chords")
    p.add_argument("--offset", type=float, default=0.0, help="seconds to move chords and cues later (negative = earlier)")
    p.add_argument("--cue-every", type=float, default=2.0, help="beats between cues for grid cues / charts")
    p.add_argument("--step", type=float, default=1.0, help="chord detection cell in quarter notes")
    p.add_argument("--min-cells", type=int, default=1)
    p.add_argument("--strum", default="auto", choices=("auto", "cues", "chords", "beats", "eighths"), help="how the preview strummer plays")
    p.add_argument("--lines", type=int, default=24, help="how many strums to list (default 24)")
    p.add_argument("--instrument", help="a guitar .pji (or a drum kit .pji for drums) to render the preview with"); p.add_argument("--wav")
    p.add_argument("--metronome", action="store_true")
    p.add_argument("--audio", action="append", help="[repeatable, PATH[#dB], summed] audio for the song (any format if ffmpeg is installed, else 16-bit WAV); with --guitar-audio this is the backing track WITHOUT guitar")
    p.add_argument("--save-edit", metavar="FILE", help="write the chords, cues and play stretches as an editable text file")
    p.add_argument("--edit", metavar="FILE", help="apply an edited text file (chords, cues, 'play A - B' stretches) on top of the source")
    p.add_argument("--guitar-audio", action="append", help="[repeatable; PATH[@A-B,C-D][#dB]: only those stretches are Perfect Play, elsewhere it goes into the backing] the guitar part alone: makes a two-stream song with Perfect Play (needs strum cues)")
    p.add_argument("--audio-offset", type=float, default=0.0, help="seconds to move ALL the audio later (negative: cut that much from its start), for a recording whose start differs from the one the chart was made against (measure it with: align OLD NEW)")
    p.add_argument("--rate", type=int, help="sample rate of the stored audio (default 9375 with --guitar-audio, else 18750)")
    p.add_argument("--title"); p.add_argument("--artist"); p.add_argument("-o", "--out", help="write a .pjs here")
    p.set_defaults(fn=cmd_compose_make)
    p = cs.add_parser("preview", help="read out / render what a .pjs (shipped or built) does through the engine"); p.add_argument("song")
    p.add_argument("--strum", default="auto", choices=("auto", "cues", "chords", "beats", "eighths")); p.add_argument("--lines", type=int, default=24)
    p.add_argument("--instrument"); p.add_argument("--wav"); p.add_argument("--metronome", action="store_true")
    p.set_defaults(fn=cmd_compose_preview)
    a = ap.parse_args(argv)
    from . import source
    try:
        return a.fn(a) or 0
    except source.SourceError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
