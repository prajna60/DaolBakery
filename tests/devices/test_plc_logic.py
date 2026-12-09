from daol_mes.devices.plc_logic import (
    ClosedRunState, LogEvent, MarkUnclosed, OpenRun, OpenRunState,
    PlcReading, RunTracker, UpdateRun,
)


def test_first_count_opens_run_with_zero_baseline():
    t = RunTracker(None, None)
    assert t.on_reading(PlcReading(1203, 1)) == [OpenRun(1203, 0)]


def test_zero_count_with_no_run_does_nothing():
    assert RunTracker(None, None).on_reading(PlcReading(1203, 0)) == []


def test_counts_update_qty_with_pieces_per_cycle():
    t = RunTracker(OpenRunState(7, 1203, 0, 0, 2), None)
    assert t.on_reading(PlcReading(1203, 5)) == [UpdateRun(7, 5, 5, 10)]


def test_update_uses_baseline_for_cycles():
    t = RunTracker(OpenRunState(7, 1203, 50, 50, 3), None)
    assert t.on_reading(PlcReading(1203, 54)) == [UpdateRun(7, 54, 4, 12)]


def test_same_count_does_nothing():
    t = RunTracker(OpenRunState(7, 1203, 0, 5, 1), None)
    assert t.on_reading(PlcReading(1203, 5)) == []


def test_after_external_close_same_value_does_nothing_then_rise_opens_with_baseline():
    t = RunTracker(OpenRunState(7, 1203, 0, 50, 1), None)
    t.on_run_closed_externally()
    assert t.on_reading(PlcReading(1203, 50)) == []
    assert t.on_reading(PlcReading(1203, 51)) == [OpenRun(1203, 50)]


def test_closed_baseline_from_constructor():
    t = RunTracker(None, ClosedRunState(1203, 50))
    assert t.on_reading(PlcReading(1203, 50)) == []
    assert t.on_reading(PlcReading(1203, 52)) == [OpenRun(1203, 50)]


def test_closed_other_product_opens_with_zero_baseline():
    t = RunTracker(None, ClosedRunState(1203, 50))
    assert t.on_reading(PlcReading(1300, 2)) == [OpenRun(1300, 0)]


def test_closed_same_product_reset_then_count_opens_zero_baseline():
    t = RunTracker(None, ClosedRunState(1203, 50))
    assert t.on_reading(PlcReading(1203, 0)) == []
    assert t.on_reading(PlcReading(1203, 3)) == [OpenRun(1203, 0)]


def test_reset_without_end_marks_unclosed():
    t = RunTracker(OpenRunState(7, 1203, 0, 80, 1), None)
    assert t.on_reading(PlcReading(1203, 0)) == [MarkUnclosed(7)]
    assert t.on_reading(PlcReading(1203, 0)) == []


def test_product_change_without_reset_marks_unclosed_and_opens_new():
    t = RunTracker(OpenRunState(7, 1203, 0, 80, 1), None)
    assert t.on_reading(PlcReading(1300, 3)) == [MarkUnclosed(7), OpenRun(1300, 0)]


def test_decrease_not_to_zero_logs_warning():
    t = RunTracker(OpenRunState(7, 1203, 0, 80, 1), None)
    assert t.on_reading(PlcReading(1203, 10)) == [
        MarkUnclosed(7),
        LogEvent("warning", "카운트 감소 감지 (제품 1203: 80 → 10)"),
        OpenRun(1203, 0),
    ]


def test_unclosed_does_not_become_closed_baseline():
    t = RunTracker(OpenRunState(7, 1203, 0, 80, 1), ClosedRunState(1203, 5))
    t.on_reading(PlcReading(1203, 0))
    assert t.on_reading(PlcReading(1203, 3)) == [OpenRun(1203, 0)]


def test_restart_resume_same_values_no_actions():
    t = RunTracker(OpenRunState(7, 1203, 0, 120, 1), None)
    assert t.on_reading(PlcReading(1203, 120)) == []


def test_no_duplicate_open_while_pending():
    t = RunTracker(None, None)
    assert t.on_reading(PlcReading(1203, 1)) == [OpenRun(1203, 0)]
    assert t.on_reading(PlcReading(1203, 1)) == []
    assert t.on_reading(PlcReading(1203, 2)) == []


def test_after_run_opened_same_reading_yields_update():
    t = RunTracker(None, None)
    r = PlcReading(1203, 4)
    assert t.on_reading(r) == [OpenRun(1203, 0)]
    t.on_run_opened(OpenRunState(9, 1203, 0, 0, 2))
    assert t.on_reading(r) == [UpdateRun(9, 4, 4, 8)]
    assert t.on_reading(r) == []


def test_closed_externally_noop_without_open_run():
    t = RunTracker(None, None)
    t.on_run_closed_externally()
    assert t.on_reading(PlcReading(1203, 2)) == [OpenRun(1203, 0)]


def test_open_run_id_property():
    t = RunTracker(None, None)
    assert t.open_run_id is None
    t.on_run_opened(OpenRunState(9, 1203, 0, 0, 2))
    assert t.open_run_id == 9
    t.on_run_closed_externally()
    assert t.open_run_id is None
