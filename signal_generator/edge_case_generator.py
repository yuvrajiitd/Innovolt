"""HemoPulse: extend the original 51 datasets with 26 additional datasets.
Run from any working directory. Existing dataset folders are never replaced.
All parameters are synthetic engineering assumptions, not clinical measurements.
"""
from pathlib import Path
import argparse
import json
import numpy as np
import pandas as pd

FS = 5_000_000
ADC_MAX = 4095
DMA_BLOCK = 128
NOISE = {"low": 5, "medium": 20, "high": 50}
BASE_SEED = 42
UNSEEN_SEEDS = (123, 999)
ROOT = Path(__file__).resolve().parent
BASE_CASES = (
    "normal", "drift", "coincidence", "off_axis", "ambiguous",
    "small_rbc", "large_rbc", "varied_rbc", "clog", "bubble",
    "saturation", "dead_channel", "high_concentration", "burst",
    "combined_1", "combined_2", "combined_3",
)
EDGE_CASES = (
    "triple_overlap", "dead_impedance", "variable_sensor",
    "dma_boundary", "noise_only", "continuous_burst",
)
UNSEEN_CASES = ("normal", "variable_sensor", "dead_impedance", "continuous_burst")
LABEL_COLUMNS = [
    "cell_type", "volume", "peak_sample", "start_sample", "end_sample",
    "condition", "overlap", "centre_time_s", "sigma_s", "impedance_gain",
    "scatter_gain", "phase",
]


def add_pulse(signal, centre, sigma, amplitude):
    start = max(0, int(np.floor((centre - 5*sigma)*FS)))
    end = min(len(signal), int(np.ceil((centre + 5*sigma)*FS))+1)
    t = np.arange(start, end) / FS
    signal[start:end] += amplitude * np.exp(-0.5*((t-centre)/sigma)**2)
    return start, end


def add_cell(impedance, scatter, labels, centre, cell_type, volume,
             sigma, gain1=20., gain2=None, condition="normal", phase="normal"):
    if gain2 is None:
        gain2 = 8. if cell_type == "Platelet" else 12.
    start, end = add_pulse(impedance, centre, sigma, volume*gain1)
    add_pulse(scatter, centre, sigma, volume*gain2)
    labels.append(dict(cell_type=cell_type, volume=float(volume),
                       peak_sample=min(len(impedance)-1, int(round(centre*FS))),
                       start_sample=start, end_sample=end, condition=condition,
                       overlap=False, centre_time_s=float(centre), sigma_s=float(sigma),
                       impedance_gain=float(gain1), scatter_gain=float(gain2), phase=phase))


def mark_overlaps(labels):
    labels.sort(key=lambda x: x["start_sample"])
    active = []
    for current in labels:
        active = [x for x in active if x["end_sample"] > current["start_sample"]]
        for previous in active:
            previous["overlap"] = current["overlap"] = True
        active.append(current)
    labels.sort(key=lambda x: x["peak_sample"])


def simulate(case, noise_std, seed):
    rng = np.random.default_rng(seed)
    noise_rng = np.random.default_rng(seed+1)
    nominal_duration = 0.12 if case == "continuous_burst" else 0.01
    requested = int(round(FS*nominal_duration))
    # Pad only the new streams to full DMA blocks. No new cells in the padding.
    n = ((requested + DMA_BLOCK - 1)//DMA_BLOCK)*DMA_BLOCK
    impedance = np.full(n, 200.0)
    scatter = np.full(n, 100.0)
    labels, faults = [], []
    # Random stream-wide and per-cell gain variability for this case.
    gain_scale1 = float(rng.uniform(.85, 1.15)) if case == "variable_sensor" else 1.
    gain_scale2 = float(rng.uniform(.85, 1.15)) if case == "variable_sensor" else 1.

    def add_random_cells(times, phase="normal"):
        for centre in times:
            cell_type = "Platelet" if rng.random() < .05 else "RBC"
            if cell_type == "Platelet":
                volume = np.clip(rng.normal(8, 2), 2, 20)
                sigma, gain2 = .3e-6, 8.
            else:
                volume = np.clip(rng.normal(90, 10), 60, 120)
                sigma, gain2 = .65e-6, 12.
            gain1 = 20.
            condition = "normal"
            if case == "variable_sensor":
                sigma *= rng.uniform(.7, 1.4)
                gain1 *= gain_scale1*rng.uniform(.9, 1.1)
                gain2 *= gain_scale2*rng.uniform(.9, 1.1)
                condition = "variable_sensor"
            add_cell(impedance, scatter, labels, centre, cell_type, volume,
                     sigma, gain1, gain2, condition, phase)

    if case == "noise_only":
        pass  # Zero physical cells; the CSV still contains headers.
    elif case == "triple_overlap":
        # Three isolated groups, each containing exactly three physical cells.
        groups = [
            (2.5e-3, [("RBC", 65, .65e-6), ("RBC", 65, .65e-6), ("RBC", 65, .65e-6)]),
            (5e-3, [("RBC", 80, .65e-6), ("Platelet", 8, .3e-6), ("RBC", 75, .65e-6)]),
            (7.5e-3, [("Platelet", 8, .3e-6), ("Platelet", 10, .3e-6), ("Platelet", 9, .3e-6)]),
        ]
        for group_id, (centre, cells) in enumerate(groups, start=1):
            for offset, (kind, volume, sigma) in zip((-.4e-6, 0., .4e-6), cells):
                add_cell(impedance, scatter, labels, centre+offset, kind,
                         volume, sigma, condition="triple_overlap", phase=f"group_{group_id}")
    elif case == "dma_boundary":
        # Each nominated centre lies on a 128-sample boundary.
        for j, sample in enumerate((1280, 12800, 25600, 38400, 49920)):
            kind = "RBC" if j % 2 == 0 else "Platelet"
            volume, sigma = (90., .65e-6) if kind == "RBC" else (8., .3e-6)
            add_cell(impedance, scatter, labels, sample/FS, kind,
                     volume, sigma, condition="dma_boundary")
    elif case == "continuous_burst":
        # 10 ms normal -> exactly 2000 cells in 100 ms -> 10 ms normal.
        pre = np.sort(rng.uniform(10e-6, .01, rng.poisson(100)))
        burst = np.sort(rng.uniform(.01, .11, 2000))
        post = np.sort(rng.uniform(.11, .12-10e-6, rng.poisson(100)))
        add_random_cells(pre, "before_burst")
        add_random_cells(burst, "burst")
        add_random_cells(post, "after_burst")
        faults.append(dict(type="burst", start_time_s=.01, end_time_s=.11,
                           target_rate_per_s=20000, true_cell_count=2000))
    elif case in ("normal", "variable_sensor", "dead_impedance"):
        times = np.sort(rng.uniform(10e-6, nominal_duration-10e-6,
                                    rng.poisson(10000*nominal_duration)))
        add_random_cells(times)
    else:
        raise ValueError(f"Unknown edge case: {case}")

    impedance += noise_rng.normal(0, noise_std, n)
    scatter += noise_rng.normal(0, noise_std, n)
    if case == "dead_impedance":
        impedance[20000:35000] = 0
        faults.append(dict(type="dead_channel", channel="impedance",
                           start_time_s=.004, end_time_s=.007))
    impedance = np.clip(np.rint(impedance), 0, ADC_MAX).astype(np.uint16)
    scatter = np.clip(np.rint(scatter), 0, ADC_MAX).astype(np.uint16)
    mark_overlaps(labels)
    metadata = dict(case=case, seed=seed, sampling_frequency=FS,
                    duration_seconds=n/FS, nominal_duration_seconds=nominal_duration,
                    padding_samples=n-requested, dma_block_samples=DMA_BLOCK,
                    adc_bits=12, noise_std=noise_std, total_cell_records=len(labels),
                    impedance_baseline=200, scatter_baseline=100,
                    faults=faults, modelling_note="Synthetic test assumptions; not clinical data.")
    return impedance, scatter, labels, metadata


def folder_name(case, level, seed):
    suffix = "" if seed == BASE_SEED else f"_seed{seed}"
    return f"{case}_{level}{suffix}"


def write_dataset(root, case, level, seed):
    folder = root / folder_name(case, level, seed)
    if folder.exists():
        print(f"EXISTS (left unchanged): {folder.name}")
        return
    impedance, scatter, labels, metadata = simulate(case, NOISE[level], seed)
    folder.mkdir(parents=True, exist_ok=False)
    pd.DataFrame({"sample_index": np.arange(len(impedance)), "impedance": impedance,
                  "scatter": scatter}).to_csv(folder/"signals.csv", index=False)
    np.column_stack((impedance, scatter)).astype("<u2").tofile(folder/"signals.bin")
    pd.DataFrame(labels, columns=LABEL_COLUMNS).to_csv(folder/"ground_truth.csv", index=False)
    (folder/"metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print(f"GENERATED: {folder.name} | {len(labels)} cells")


def check_faults(case, pairs, truth, faults):
    """Check that a base dataset really contains the faults its name promises."""
    n = len(pairs)
    t = np.arange(n)/FS
    recorded = {(f["type"], f.get("channel")) for f in faults}
    if case in ("drift", "combined_1"):
        tenth = n//10
        rise = np.median(pairs[-tenth:].astype(float), axis=0) - np.median(pairs[:tenth].astype(float), axis=0)
        assert (rise > (30, 10)).all(), "Baseline drift missing"
    if case in ("coincidence", "combined_1"):
        cells = truth[truth["condition"] == "coincidence"]
        assert len(cells) == 6 and cells["overlap"].all(), "Coincident cells missing"
    if case in ("saturation", "combined_2"):
        window = (t >= 4.01e-3) & (t < 4.99e-3)
        assert np.all(pairs[window, 0] == ADC_MAX), "Impedance not saturated"
        assert ("saturation", "impedance") in recorded, "Saturation not in metadata"
    if case in ("dead_channel", "combined_2"):
        window = (t >= 4.01e-3) & (t < 6.99e-3)
        assert np.all(pairs[window, 1] == 0), "Scatter channel not dead"
        assert ("dead_channel", "scatter") in recorded, "Dead channel not in metadata"
    if case in ("clog", "combined_3"):
        assert (truth["condition"] == "clog").any(), "Clogged cells missing"
        assert ("partial_clog", None) in recorded, "Clog not in metadata"
    if case in ("high_concentration", "combined_3"):
        # Rate outside the 3-7 ms clog window: 30,000 cells/s, not the usual 10,000.
        times = truth["peak_sample"]/FS
        rate = ((times < 3e-3) | (times > 7e-3)).sum()/6e-3
        assert rate > 20000, "Cell rate too low"


def validate(folder):
    metadata = json.loads((folder/"metadata.json").read_text(encoding="utf-8"))
    samples = pd.read_csv(folder/"signals.csv")
    truth = pd.read_csv(folder/"ground_truth.csv")
    n = len(samples)
    assert n > 0, "Empty signal file"
    assert metadata["sampling_frequency"] == FS and metadata["adc_bits"] == 12, "Wrong ADC specification"
    assert np.isclose(metadata["duration_seconds"]*FS, n), "Incorrect recorded duration"
    assert (folder/"signals.bin").stat().st_size == 4*n, "Wrong binary file size"
    pairs = np.fromfile(folder/"signals.bin", dtype="<u2").reshape(-1, 2)
    assert np.all(pairs <= ADC_MAX), "ADC value out of range"
    assert np.array_equal(samples["sample_index"].to_numpy(), np.arange(n)), "Wrong sample indices"
    assert np.array_equal(samples[["impedance", "scatter"]].to_numpy(), pairs), "CSV/binary mismatch"
    assert len(truth) == metadata["total_cell_records"], "Wrong cell count"
    assert (truth["volume"] > 0).all(), "Non-positive volume"
    assert truth["peak_sample"].between(0, n-1).all(), "Invalid centre index"
    assert (truth["start_sample"] >= 0).all() and (truth["end_sample"] <= n).all(), "Invalid window bounds"
    assert ((truth["start_sample"] <= truth["peak_sample"]) &
            (truth["peak_sample"] < truth["end_sample"])).all(), "Centre outside model window"
    case = metadata["case"]
    check_faults(case, pairs, truth, metadata["faults"])
    if "dma_block_samples" in metadata:
        assert n % DMA_BLOCK == 0, "New stream is not DMA-block aligned"
    if case == "burst":
        assert n == 500000 and len(truth) == 2000, "Original burst count/size incorrect"
    elif case == "noise_only":
        assert len(truth) == 0, "Noise-only stream contains cells"
    elif case == "triple_overlap":
        assert len(truth) == 9 and truth["overlap"].all(), "Triple overlap missing"
        assert (truth.groupby("phase").size() == 3).all(), "Expected three cells per group"
    elif case == "dma_boundary":
        assert len(truth) == 5 and (truth["peak_sample"] % DMA_BLOCK == 0).all(), "Misaligned test centres"
        assert ((truth["start_sample"] < truth["peak_sample"]) & (truth["end_sample"] > truth["peak_sample"])).all(), "Pulse does not straddle boundary"
    elif case == "dead_impedance":
        assert np.all(pairs[20000:35000, 0] == 0), "Dead impedance region not flat"
        assert np.any(pairs[20000:35000, 1] > 0), "Scatter incorrectly dead"
    elif case == "variable_sensor":
        assert truth["impedance_gain"].nunique() > 1 and truth["scatter_gain"].nunique() > 1, "No gain variation"
        assert truth["sigma_s"].nunique() > 1, "No pulse width variation"
    elif case == "continuous_burst":
        burst = truth[truth["phase"] == "burst"]
        assert len(burst) == 2000, "Burst must contain exactly 2000 cells"
        assert ((burst["centre_time_s"] >= .01) & (burst["centre_time_s"] < .11)).all(), "Burst centres outside 100ms interval"
        assert {"before_burst", "after_burst"}.issubset(set(truth["phase"])), "Missing normal intervals"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"datasets")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--edge-only", action="store_true", help="Validate only the 26 new datasets")
    args = parser.parse_args()
    root = args.output
    new_specs = [(c, level, BASE_SEED) for c in EDGE_CASES for level in NOISE]
    new_specs += [(c, "medium", seed) for c in UNSEEN_CASES for seed in UNSEEN_SEEDS]
    base_specs = [(c, level, BASE_SEED) for c in BASE_CASES for level in NOISE]
    if not args.validate_only:
        for spec in new_specs:
            write_dataset(root, *spec)
    specs = new_specs if args.edge_only else base_specs + new_specs
    passed = 0
    print("\n----- VALIDATION -----")
    for case, level, seed in specs:
        name = folder_name(case, level, seed)
        try:
            folder = root/name
            validate(folder)
            m = json.loads((folder/"metadata.json").read_text(encoding="utf-8"))
            assert (m["case"], m["noise_std"], m["seed"]) == (case, NOISE[level], seed), "Folder metadata mismatch"
            print("PASS:", name)
            passed += 1
        except Exception as exc:
            print("FAIL:", name, "-", exc)
    missing_or_failed = len(specs)-passed
    print(f"\nPassed: {passed}/{len(specs)}\nMissing or failed: {missing_or_failed}")
    if missing_or_failed == 0:
        print(f"ALL {len(specs)} DATASETS VALIDATED")
    return 0 if missing_or_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
