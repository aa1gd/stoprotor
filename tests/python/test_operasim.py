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
