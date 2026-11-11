function m = rotornet_matchings16()
% Matchings used by the authors' 16-rack RotorNet model (paper Fig 8a: N=16, Nmatch=4, NS=4).
% Returns a 1x4 cell; m{a} is the 16x16 0/1 adjacency of all circuits up during timeslot a
% (union over the NS=4 rotor switches). One self-loop per node is removed, giving the
% 15/16 = 0.9375 "matching fill factor" quoted in RotorNet Sec 7.2.
%
% Construction copied verbatim from TritonNetworking/rotornet
% Figure8a_throughput16racks/RotorNet_model/Main_RotorLB_16.m (commit 1ac89e5), which is:
%   Copyright 2017 Regents of the University of California. BSD-3-Clause (see
%   /opt/rotornet/License.txt in the container).
N = 16; Nmatch = 4;
mc = cell(1, log2(N));
for a = 1:log2(N)
  mc{a} = zeros(N);
  for b = 1:N/(2^a)
    for c = 0:(2^a-1)
      mc{a}((2^a)*b-c, (2^a)*b-((2^a-1)-c)) = 1;
    end
  end
end
C{1} = [1 2 3]; C{2} = [1 2 3 4]; C{3} = [4];
NC = numel(C);
m = cell(1, Nmatch);
for a = 1:Nmatch
  m{a} = mc{a};
  for b = 1:NC
    temp = eye(N);
    for c = 1:numel(C{b})
      temp = temp * mc{C{b}(c)};
    end
    m{a} = m{a} + temp * mc{a};
  end
  m{a}(logical(eye(N))) = 0;   % ensure main diagonal is zero
end
end
