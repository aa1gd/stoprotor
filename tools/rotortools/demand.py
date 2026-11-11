"""Rack-to-rack demand matrices for fluid-mode RotorNet runs (RotorNet Sec 7.1.1).

All matrices are N x N with a zero diagonal; entry [i, j] is the demand from rack i to rack j
in bytes. "Saturated" demand uses a value large enough never to run out during a run, as the
authors do (`D = 1e3 * D` in Main_RotorLB_16.m).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

SATURATED_BYTES = 1e15  # never drains within any run we do


def uniform(n: int, bytes_per_pair: float = SATURATED_BYTES) -> np.ndarray:
    d = np.full((n, n), float(bytes_per_pair))
    np.fill_diagonal(d, 0.0)
    return d


def permutation(n: int, shift: int = 1, bytes_per_pair: float = SATURATED_BYTES) -> np.ndarray:
    """Rack i sends only to rack (i + shift) mod n: the worst case for one-hop (Sec 3.2)."""
    if shift % n == 0:
        raise ValueError("shift must not map a rack to itself")
    d = np.zeros((n, n))
    for i in range(n):
        d[i, (i + shift) % n] = bytes_per_pair
    return d


def random_binary(n: int, n_flows: int, seed: int, bytes_per_pair: float = SATURATED_BYTES) -> np.ndarray:
    """Exactly `n_flows` heavy rack pairs chosen uniformly among the n(n-1) off-diagonal
    entries; traffic density = n_flows / (n(n-1)) (RotorNet Sec 6.2, 7.1.1)."""
    if not 0 <= n_flows <= n * (n - 1):
        raise ValueError("n_flows out of range")
    rng = np.random.default_rng(seed)
    off = np.flatnonzero(~np.eye(n, dtype=bool))
    d = np.zeros(n * n)
    d[rng.choice(off, size=n_flows, replace=False)] = bytes_per_pair
    return d.reshape(n, n)


def write_csv(d: np.ndarray, path: str | Path) -> None:
    np.savetxt(path, d, delimiter=",", fmt="%.17g")
