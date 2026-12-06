We have envisioned a new idea for stoprotor:

In Opera, all of the switches cycle through let's say N random sets of pairings.
We are trying to improve the performance on traffic with many hot pairs. We
envision a system where the switches can cycle between N sets of pairings, one
of which will closely resemble the hot pairs that traffic tends to follow.

In order to be able to ensure that one of the sets of pairings can look like the
hot pairs in the system, we connect two rotor switches in series. The first
rotor switch switches between N sets of pairings. The second rotor switch
switches between however many sets of pairings needed to ensure that the sum of
permutations of rotor switch #1 and rotor switch #2 cover all possible pairings
in the system.

The idea is that given historical traffic patterns, we can set the second rotor
switch ahead of time so that rotor #1 will have one set of pairings that matches
hot traffic in its cycle. For small N, this may translate to more one-hop direct
connections, and less two-hop valiant-style routing.

With this setup, it is also possible to have multiple two-rotor switches to
connect the same hot pairs, multiplying the direct bandwidth of the system between hot pairs.

We need some algorithm to figure out what second rotor configurations should be
made given a certain traffic pattern. If all the second rotors are all set to the same
thing, then we lose guarantee that the network is fully connected (that any
traffic can go from any node to any other node via multiple hops). 

We also should have some way of assessing or quantifying the randomness of the
network once the second rotors are set.

Figure out this open ended design problem and optimize using very small tests of
the same tests we used to test the original stoprotor design. Intuition tells us
using small N and more switches will help. Simulations should take no more than 15 minutes.

In addition to assessing performance, compare the number of wires and switches used in the
original opera design with the number of wires and switches used in your design, preferably
keeping them in the same ballpark.

The vision is that this design in the worst case should be no worse than Opera.
To change between cycling through N random connections and N connections which
happens to have one "good" connection should have no negatives on performance as
long as not all the paired rotor switches go through the same combinations.
