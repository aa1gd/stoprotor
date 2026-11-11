function run_rotorlb16_batch(dir, ncycles)
% Run the authors' RotorLB.m (via run_rotorlb16) on every <dir>/demand_*.csv and write
% <dir>/ref_*.csv (one Octave start-up for many cases; used by tests/python).
files = dir_list(fullfile(dir, 'demand_*.csv'));
for k = 1:numel(files)
  name = files{k};
  out = strrep(name, 'demand_', 'ref_');
  run_rotorlb16(fullfile(dir, name), ncycles, fullfile(dir, out));
end
end

function names = dir_list(pattern)
d = dir(pattern);
names = {d.name};
end
