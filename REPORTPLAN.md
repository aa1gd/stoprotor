# Report Plan
Both Isabel and Godwin have to submit a report individually on this project.
Instructions of the assignment are below.
Some aspects of the report can be shared, and some aspects should be given more emphasis depending on who did them.
Shared and individual topics are below.
The presentation slides of the presentation we gave to the class can be found
under docs/'Stoprotor Presentation.pptx'. In the annotations for each slide, you
can see whether Isabel or Godwin presented that slide, though this does not have
exact correlation to who did what.

## Assignment Instructions
Each student writes an 8-page paper
(figures included) with emphasis on their own technical work. Paper format: problem,
design, methodology, results, limitations, related work. Simulation configurations, scripts
and raw results are submitted with the paper in a repository.

## Things both Isabel's and Godwin's report should include
- Description of the results of RotorNet and Opera (counts as related work and
  ties together with the Problem)
- Problem, namely, can we give hot pairs and long flows more direct traffic 
- Methodology which includes how SST/C++/Python/Docker were used to test our
  designs
- Workloads chosen and why (DataMining, Shuffle, Websearch, and Elephant)
- Reproduction of the key results of the RotorNet and Opera papers using our own
  simulation tools (include the reproduced graphs for both papers in an appendix)
- A description of where in the GitHub repo the simulation configurations,
  scripts, and raw results can be found.

## Things focused on in Isabel's report
- Tail analysis: implemented completion-based termination with a maximum-time safeguard and
explicit tracking of unfinished flows, supporting fair comparisons between stopping policies
between runs. Examined connectivity diagnostics for slow and incomplete cases, both including
and excluding the stopped rotors, and ruled out disconnection itself as the reason for the delays.
- Result validation: added targeted simulation cases which showed that a more conservative
waiting rule (w2) reduced the FCT across a wider range of load points relative to the original
configuration for the mixed workloads (datamining, webserach).

## Things focused on in Godwin's report
- Visualization tools used to in the first stages of this project when
  replicating the results of RotorNet and Opera, including pictures of those
  visualizations that highlight some of the bottlenecks of RotorNet and Opera
  when it comes to processing large flows.
- The approach of having two rotor switches in series, where one is set based on
  known traffic patterns, and the other one rotates as normal, to try to maximize the
  usage of available connections in a rotor switch.
  - Note the implementation of the calculation of network connectivity
    percentage as rotor connection patterns are duplicated
  - Note also the implementation of a new waiting algorithm where hot-pair
    traffic is stopped from taking a two-hop route if a better direct route is
    coming up
  - Use NEWPLAN.md (written by Godwin) as reference to see Godwin's reasoning
    when coming up with this approach

### Things Isabel and Godwin should decide attribution to:
- Weighting weight (L < wW) and Leftover-Byte Threshold (L > X) results
- Hold awareness: avoid sending traffic through a route whose second hop is delayed by a currently held switch
- Held-circuit boosting: allow host to use up to its full NIC capacity on a currently held switch
- Bumping: allow a rotor switch with a higher “stopping score” to replace a currently held switch
- Other things in PLAN.md section 5 not already covered. PLAN.md recorded our
  attempts in this project

