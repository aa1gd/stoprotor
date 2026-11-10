# SST config for the smoke test: two Pingers joined by a 10 ns link.
import sst

ROUNDS = 5

a = sst.Component("pinger0", "smoketest.Pinger")
a.addParams({"id": 0, "rounds": ROUNDS})
b = sst.Component("pinger1", "smoketest.Pinger")
b.addParams({"id": 1, "rounds": ROUNDS})

sst.Link("wire").connect((a, "port", "10ns"), (b, "port", "10ns"))
