"""rotortools.operasim: command lines mirror the authors' run scripts; FCT lines parse (PLAN 3.5)."""

from rotortools import operasim


def test_parse_fct_lines_only():
    out = "Total RTOs: 0\nFCT 310 558 620119 0.526456 0.248509\nnoise\nFCT 1 2 1500 0.00123 3.000000\n"
    df = operasim.parse_fct(out)
    assert df.to_dict("list") == {"src": [310, 1], "dst": [558, 2], "bytes": [620119, 1500],
                                  "fct_ms": [0.526456, 0.00123], "start_ms": [0.248509, 3.0]}


def test_opera_command_matches_the_authors_settings(tmp_path):
    cmd = operasim.command("opera", tmp_path / "f.htsim", 0.1)
    flags = dict(zip(cmd[1::2], cmd[2::2]))
    assert cmd[0].endswith("htsim_ndp_dynexpTopology")
    assert flags["-cutoff"] == "15000000" and flags["-cwnd"] == "20" and flags["-q"] == "8"
    assert flags["-topfile"].endswith("dynexp_N=108_k=12_1path.txt")
    assert operasim.command("clos", tmp_path / "f", 1)[0].endswith("htsim_ndp_fatTree_3to1_k12")


def test_parse_util_lines():
    df = operasim.parse_util("Util 0.622228 1.000000\nFCT 1 2 3 4 5\nUtil 0.5 2.000000\n")
    assert df.to_dict("list") == {"util": [0.622228, 0.5], "t_ms": [1.0, 2.0]}


def test_matlab_percentile_and_per_size():
    import pandas as pd
    from rotortools.fctstats import matlab_percentile, per_size
    assert matlab_percentile(range(1, 101), 0.99) == 99          # temp(round(.99*100)) = temp(99)
    assert matlab_percentile([5.0], 0.99) == 5.0
    df = pd.DataFrame({"bytes": [10, 10, 20], "fct_ms": [1.0, 3.0, 7.0]})
    r = per_size(df, [10, 20, 30])
    assert r.n.tolist() == [2, 1, 0] and r.mean_ms.tolist()[:2] == [2.0, 7.0] and r.p_ms.tolist()[:2] == [3.0, 7.0]
