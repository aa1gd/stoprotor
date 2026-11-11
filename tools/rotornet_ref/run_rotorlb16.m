function bw = run_rotorlb16(demand_csv, ncycles, out_csv)
% Run the authors' unmodified RotorLB fluid model (RotorNet SIGCOMM '17, Fig 8a code) on one
% 16x16 demand matrix and write the bandwidth served in each matching cycle.
%   demand_csv : 16x16 matrix, D(i,j) = demand from rack i to rack j (diag ignored).
%                Units: link-capacity x one timeslot of one rack's total uplink; the authors
%                use 1e3 x a 0/1 matrix so demand never runs out ("saturated" traffic).
%   ncycles    : number of full matching cycles (4 timeslots each) to simulate.
%   out_csv    : one row per cycle: cycle, BWserved, BWserved/16 (relative to an ideal
%                16-port packet switch with uniform traffic; RotorNet Fig 8 y-axis).
% Usage (inside the container):
%   octave-cli --eval "addpath('/work/tools/rotornet_ref'); run_rotorlb16('D.csv', 4, 'out.csv')"
ref = getenv('ROTORNET_REF'); if isempty(ref), ref = '/opt/rotornet'; end
addpath(fullfile(ref, 'Figure8a_throughput16racks', 'RotorNet_model'));  % RotorLB.m, fairshare1.m
N = 16; Nmatch = 4; NS = 4;
D = csvread(demand_csv);
assert(isequal(size(D), [N N]), 'demand matrix must be 16x16');
D(logical(eye(N))) = 0;
m = rotornet_matchings16();
bw = RotorLB(N, Nmatch, NS, m, D, ncycles);
csvwrite(out_csv, [(1:ncycles)' bw(:) bw(:)/N]);
end
