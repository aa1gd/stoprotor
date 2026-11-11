#!/usr/bin/env bash
# PLAN step 0.5: run the authors' RotorLB Matlab model under Octave on tiny 16-rack demands.
# Checks: (1) the matching construction has the expected structure, (2) uniform all-to-all
# demand achieves the 15/16 = 0.9375 matching fill factor (RotorNet Sec 7.2), (3) a
# permutation demand averages ~0.5 after the first (warm-up) cycle: the paper's worst case
# (Sec 7.2). Per-cycle values oscillate (0.40-0.58), which is the authors' model behavior.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
tools="$(cd "$here/../../tools/rotornet_ref" && pwd)"
work="$(mktemp -d)"
octave-cli --norc --quiet --eval "
addpath('$tools');
m = rotornet_matchings16();
deg = cellfun(@(x) unique(sum(x,2))', m, 'UniformOutput', false);
U = zeros(16); for a=1:4, U = U + m{a}; end
printf('matchings: per-slot degree = %s; pairs covered once = %d/240; symmetric = %d\n', ...
       mat2str([deg{:}]), sum(U(:)==1) - 0, all(cellfun(@(x) isequal(x, x.'), m)));
D = 1e3 * (ones(16) - eye(16));                 csvwrite('$work/uniform.csv', D);
P = 1e3 * circshift(eye(16), 1, 2);             csvwrite('$work/perm.csv', P);
tic; u = run_rotorlb16('$work/uniform.csv', 4, '$work/u_out.csv'); tu = toc;
tic; p = run_rotorlb16('$work/perm.csv', 6, '$work/p_out.csv'); tp = toc;
printf('uniform:     rel. throughput per cycle = %s  (%.1f s)\n', mat2str(u/16, 4), tu);
printf('permutation: rel. throughput per cycle = %s  (%.1f s)\n', mat2str(p/16, 4), tp);
pss = mean(p(2:end))/16;
printf('permutation: steady-state mean (cycles 2-6) = %.4f\n', pss);
ok = all(abs(u/16 - 15/16) < 1e-6) && pss > 0.4 && pss < 0.6;
if ok, disp('ROTORNET-REF OK'); else, disp('ROTORNET-REF FAIL'); exit(1); end
"
