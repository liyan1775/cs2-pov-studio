from cs2studio.pov.timeline import edit_order, subtitles


def test_highlight_moves_hook_once_and_captions_only_present_voice():
    shot = dict(video_start_sec=0, video_end_sec=100, match_start_sec=200)
    clue = dict(cue_id="c01", utt_id="u01", match_start_sec=240, match_end_sec=241)
    absent = dict(clue, cue_id="c02", utt_id="u02")
    script = dict(cues=[clue, absent], selected_hook="h1",
                  hooks=[dict(hook_id="h1", match_start_sec=239, match_end_sec=255)],
                  highlight_edit=dict(body=[(5, 25), (35, 59)], source_cues={
                      "u01": [dict(video_sec=40.2, duration_sec=.7)]}))
    order = edit_order(script, [shot], 100)
    assert order == [(39, 55), (5, 25), (35, 39), (55, 59)]
    rows = subtitles(script, [shot], order)
    assert len(rows) == 1
    a, b, cue = rows[0]
    assert abs(a-1.2) < .001 and abs(b-1.9) < .001 and cue == clue
    clue["offset_sec"] = .3
    assert abs(subtitles(script, [shot], order)[0][0]-1.5) < .001
    script["selected_hook"] = None
    assert edit_order(script, [shot], 100) == [(5, 25), (35, 59)]
