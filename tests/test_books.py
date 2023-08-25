import pytest

from simulate import UNITS, ledger_lines


def test_a_ledger_worked_by_hand(tmp_path):
    # Buy 2 units at 100, short at 101, fees of 10 bp on both legs. Funding of 1% on a mark of 110.
    # Next day spot is 110 and the perpetual 112.
    events = [f"C {1000 * UNITS}", f"T 1 0 2000000 {100 * UNITS} {101 * UNITS} 100000 100000 0 0 0 0 0", "R 1",
              f"M 1 0 {500 * UNITS}", "H 1", f"F 8 0 1000000 {110 * UNITS}", f"V 25 0 {110 * UNITS} {112 * UNITS}", "E 25"]
    row = [int(x) / 1e22 for x in ledger_lines(events, tmp_path)[0].split()[2:9]]
    fee = 0.001 * 2 * 201
    assert row == pytest.approx([1000 + 20 - 22 + 2.2 - fee, 20, -22, 2.2, -fee, 0, 0])
    fields = ledger_lines(events, tmp_path)[0].split()
    # The wallet starts with 1000 - 200 - 0.402 and loses 2 x (500 - 101). It then holds 1.598 against a floor of 50.
    assert fields[-2] == "1" and int(fields[-1]) / 1e22 == pytest.approx(50 - (1000 - 200 - fee - 798))


def test_a_broken_file_is_refused(tmp_path):
    with pytest.raises(RuntimeError, match="out of order"):
        ledger_lines([f"C {UNITS}", "E 5", "E 4"], tmp_path)
    with pytest.raises(RuntimeError, match="negative"):
        ledger_lines([f"C {UNITS}", "T 1 0 -5 1 1 0 0 0 0 0 0 0"], tmp_path)
