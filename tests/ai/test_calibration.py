from liveclips.ai.calibration import Result, failures


def test_failures_flags_good_clips_below_the_cut_and_bad_ones_above():
    rs = [Result("a.mp4", "bom", 7.5, True), Result("b.mp4", "bom", 6.0, True),
          Result("c.mp4", "ruim", 3.0, True), Result("d.mp4", "ruim", 7.8, True),
          Result("e.mp4", "bom", 9.0, False)]
    assert [r.arquivo for r in failures(rs, 7.0)] == ["b.mp4", "d.mp4", "e.mp4"]


def test_bad_clip_flagged_unsafe_counts_as_correctly_rejected():
    assert failures([Result("x.mp4", "ruim", 9.0, False)], 7.0) == []
