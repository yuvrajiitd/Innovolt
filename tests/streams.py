"""Test streams for the capture layer, with the true answer for every cell.

A stand-in until the team's real pulse generator exists. The scale (20 counts
per fL, resting levels 200 and 300) follows the setup demo and is an example.
"""
import numpy as np

FS = 5_000_000            # samples per second
GAIN1, GAIN2 = 20, 12     # ADC counts per fL: impedance, scatter


def make(seconds, rate, seed, noise=4.0, plt_share=0.1, drift=0.0, drift_hz=20.0,
         evenly=False, min_gap=0):
    """Return (pairs as uint32, truth). truth columns: centre sample, length, volume in fL."""
    rng = np.random.default_rng(seed)
    n = int(seconds * FS) // 128 * 128
    if evenly:
        starts = np.arange(300, n - 300, FS / rate).astype(int)
    else:                                  # random arrivals, as in a real aperture
        gaps = rng.exponential(FS / rate, int(seconds * rate * 1.5) + 50) + min_gap
        starts = (300 + np.cumsum(gaps)).astype(int)
        starts = starts[starts < n - 300]
    is_plt = rng.random(len(starts)) < plt_share
    volume = np.where(is_plt, np.clip(rng.lognormal(np.log(8), 0.4, len(starts)), 3, 20),
                      np.clip(rng.normal(90, 12, len(starts)), 50, 140))
    length = np.where(is_plt, 14, 20)

    t = np.arange(n) / FS
    ch1 = 200 + drift * (1 - np.cos(2 * np.pi * drift_hz * t))
    ch2 = np.full(n, 300.0)
    for s, v, w in zip(starts, volume, length):
        bump = np.sin(np.pi * (np.arange(w) + 0.5) / w) ** 2
        ch1[s:s + w] += GAIN1 * v * bump
        ch2[s:s + w] += GAIN2 * v * bump
    ch1 += rng.normal(0, noise, n)
    ch2 += rng.normal(0, noise, n)
    a = np.clip(np.rint(ch1), 0, 4095).astype(np.uint32)
    b = np.clip(np.rint(ch2), 0, 4095).astype(np.uint32)
    return a | b << 16, np.column_stack([starts + length / 2, length, volume])
