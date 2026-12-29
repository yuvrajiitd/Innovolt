import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import json
from pathlib import Path

# ==========================================
# 1. CONFIGURATION
# ==========================================

FS = 5_000_000
ADC_MAX = 4095

BASELINE_IMPEDANCE = 200
BASELINE_SCATTER = 100

NOISE_LEVELS = {
    "low": 5,
    "medium": 20,
    "high": 50
}

OUTPUT_DIR = Path(__file__).resolve().parent / "datasets"
OUTPUT_DIR.mkdir(exist_ok=True)

SAVE_CSV = True

# ==========================================
# 2. OPTIMIZED GAUSSIAN PULSE GENERATION
# ==========================================

def add_pulse(signal, t0, amplitude, sigma):

    start = max(0, int(np.floor((t0 - 5 * sigma) * FS)))

    end = min(
        len(signal),
        int(np.ceil((t0 + 5 * sigma) * FS)) + 1
    )

    if start >= end:
        return

    local_t = np.arange(start, end) / FS

    pulse = amplitude * np.exp(
        -0.5 * ((local_t - t0) / sigma) ** 2
    )

    signal[start:end] += pulse

# ==========================================
# 3. ADD ONE CELL
# ==========================================

def add_cell(
    impedance,
    scatter,
    labels,
    t0,
    cell_type,
    volume,
    sigma,
    condition="normal"
):

    impedance_gain = 20

    if cell_type in ["Platelet", "Giant_platelet"]:
        scatter_gain = 8
    else:
        scatter_gain = 12

    extra_width = 0

    # Off-axis M-shaped pulse
    if condition == "off_axis":

        separation = 1.6e-6
        extra_width = separation / 2

        add_pulse(
            impedance,
            t0 - separation / 2,
            0.7 * volume * impedance_gain,
            sigma
        )

        add_pulse(
            impedance,
            t0 + separation / 2,
            0.7 * volume * impedance_gain,
            sigma
        )

    else:

        add_pulse(
            impedance,
            t0,
            volume * impedance_gain,
            sigma
        )

    # Forward scatter response

    scatter_sigma = (
        0.65e-6 if condition == "off_axis" else sigma
    )

    add_pulse(
        scatter,
        t0,
        volume * scatter_gain,
        scatter_sigma
    )

    # Ground truth

    peak_sample = min(
        len(impedance) - 1,
        int(round(t0 * FS))
    )

    half_width = max(
        5 * sigma + extra_width,
        5 * scatter_sigma
    )

    labels.append({
        "cell_type": cell_type,
        "volume": float(volume),
        "peak_sample": peak_sample,
        "start_sample": max(
            0,
            int(np.floor((t0 - half_width) * FS))
        ),
        "end_sample": min(
            len(impedance),
            int(np.ceil((t0 + half_width) * FS)) + 1
        ),
        "condition": condition,
        "overlap": False
    })

# ==========================================
# 4. DATASET GENERATOR
# ==========================================

def generate_dataset(case, noise_std, seed=42):

    rng = np.random.default_rng(seed)

    duration = 0.01
    rate = 10_000

    if case in ["high_concentration","combined_3"]:
        rate = 30_000

    if case == "burst":
        rate = 20_000
        duration = 0.1

    n_samples = int(FS * duration)

    t = np.arange(n_samples) / FS

    impedance = np.full(
        n_samples,
        BASELINE_IMPEDANCE,
        dtype=float
    )

    scatter = np.full(
        n_samples,
        BASELINE_SCATTER,
        dtype=float
    )

    labels = []
    faults = []
    special_cells = []

    # ======================================
    # 5. SPECIAL CELL EVENTS
    # ======================================

    if case in ["coincidence", "combined_1"]:

        special_cells = [

            # RBC + RBC
            (2.5e-3, "RBC", 90, 0.65e-6, "coincidence"),
            (2.5e-3 + 0.8e-6, "RBC", 90, 0.65e-6, "coincidence"),

            # RBC + Platelet
            (5e-3, "RBC", 90, 0.65e-6, "coincidence"),
            (5e-3 + 0.4e-6, "Platelet", 8, 0.3e-6, "coincidence"),

            # Platelet + Platelet
            (7.5e-3, "Platelet", 8, 0.3e-6, "coincidence"),
            (7.5e-3 + 0.4e-6, "Platelet", 10, 0.3e-6, "coincidence")
        ]

    elif case == "off_axis":

        special_cells = [
            (4e-3, "RBC", 90, 0.45e-6, "off_axis")
        ]

    elif case == "ambiguous":

        special_cells = [
            (4e-3, "Giant_platelet", 30, 0.5e-6, "giant_platelet"),
            (6e-3, "RBC_fragment", 30, 0.5e-6, "fragment")
        ]

    # ======================================
    # 6. RANDOM CELL ARRIVALS
    # ======================================

    if case == "burst":
        num_cells = int(rate * duration)
    else:
        num_cells = rng.poisson(rate * duration)

    arrival_times = np.sort(
        rng.uniform(
            10e-6,
            duration - 10e-6,
            num_cells
        )
    )

    for t0 in arrival_times:

        # Keep the intentionally injected events
        # separate from random cells.

        if any(
            abs(t0 - event[0]) < 10e-6
            for event in special_cells
        ):
            continue

        # Partial clog: reduced arrival rate

        clogged = (
            case in ["clog","combined_3"]
            and 3e-3 <= t0 <= 7e-3
        )

        if clogged and rng.random() < 0.7:
            continue

        cell_type = rng.choice(
            ["RBC", "Platelet"],
            p=[0.95, 0.05]
        )

        condition = "normal"

        if cell_type == "RBC":

            mean = 90
            std = 10

            if case == "small_rbc":
                mean = 55
                std = 5
                condition = "small_rbc"

            elif case == "large_rbc":
                mean = 130
                std = 10
                condition = "large_rbc"

            elif case == "varied_rbc":
                std = 25
                condition = "varied_rbc"

            volume = np.clip(
                rng.normal(mean, std),
                30,
                180
            )

            sigma = 0.65e-6

        else:

            volume = np.clip(
                rng.normal(8, 2),
                2,
                20
            )

            sigma = 0.3e-6

        # Partial clog causes wider pulses

        if clogged:
            sigma *= 2.5
            condition = "clog"

        add_cell(
            impedance,
            scatter,
            labels,
            t0,
            str(cell_type),
            volume,
            sigma,
            condition
        )

    # Add intentional abnormal cells

    for event in special_cells:

        add_cell(
            impedance,
            scatter,
            labels,
            *event
        )

    # ======================================
    # 7. BUBBLE AND CLOG
    # ======================================

    if case == "bubble":

        bubble_time = 5e-3

        add_pulse(
            impedance,
            bubble_time,
            2500,
            15e-6
        )

        add_pulse(
            scatter,
            bubble_time,
            1500,
            15e-6
        )

        faults.append({
            "type": "bubble",
            "centre_time_s": bubble_time
        })

    if case in ["clog","combined_3"]:

        faults.append({
            "type": "partial_clog",
            "start_time_s": 3e-3,
            "end_time_s": 7e-3
        })

    # ======================================
    # 8. GAUSSIAN NOISE
    # ======================================

    noise_rng = np.random.default_rng(seed + 1)

    impedance += noise_rng.normal(
        0,
        noise_std,
        n_samples
    )

    scatter += noise_rng.normal(
        0,
        noise_std,
        n_samples
    )

    # ======================================
    # 9. BASELINE DRIFT
    # ======================================

    if case in ["drift","combined_1"]:

        linear_drift = 100 * t / duration

        sinusoidal_drift = 50 * np.sin(
            2 * np.pi * 100 * t
        )

        impedance += (
            linear_drift + sinusoidal_drift
        )

        scatter += (
            0.5 * linear_drift
            + 0.6 * sinusoidal_drift
        )

    # ======================================
    # 10. ADC SATURATION
    # ======================================

    if case in ["saturation","combined_2"]:

        mask = (t >= 4e-3) & (t < 5e-3)

        impedance[mask] += 5000

        faults.append({
            "type": "saturation",
            "channel": "impedance",
            "start_time_s": 4e-3,
            "end_time_s": 5e-3
        })

    # ======================================
    # 11. DEAD SENSOR CHANNEL
    # ======================================

    if case in ["dead_channel","combined_2"]:

        mask = (t >= 4e-3) & (t < 7e-3)

        scatter[mask] = 0

        faults.append({
            "type": "dead_channel",
            "channel": "scatter",
            "start_time_s": 4e-3,
            "end_time_s": 7e-3
        })

    # ======================================
    # 12. ADC CONVERSION
    # ======================================

    impedance = np.clip(
        np.round(impedance),
        0,
        ADC_MAX
    ).astype(np.uint16)

    scatter = np.clip(
        np.round(scatter),
        0,
        ADC_MAX
    ).astype(np.uint16)

    # ======================================
    # 13. GROUND-TRUTH OVERLAP LABELLING
    # ======================================

    labels.sort(key=lambda x: x["start_sample"])

    active = []

    for label in labels:

        active = [
            previous for previous in active
            if previous["end_sample"] > label["start_sample"]
        ]

        for previous in active:
            previous["overlap"] = True
            label["overlap"] = True

        active.append(label)

    labels.sort(key=lambda x: x["peak_sample"])

    return t, impedance, scatter, labels, faults

# ==========================================
# 14. EXPORT DATASET
# ==========================================

def export_dataset(case, noise_level, seed=42):

    noise_std = NOISE_LEVELS[noise_level]

    t, impedance, scatter, labels, faults = (
        generate_dataset(case, noise_std, seed)
    )

    folder = OUTPUT_DIR / f"{case}_{noise_level}"

    folder.mkdir(exist_ok=True)

    # Validate data

    assert len(impedance) == len(scatter)
    assert impedance.max() <= ADC_MAX
    assert scatter.max() <= ADC_MAX

    assert all(
        0 <= label["peak_sample"] < len(t)
        for label in labels
    )

    # CSV signal file

    if SAVE_CSV:

        pd.DataFrame({
            "sample_index": np.arange(len(t)),
            "impedance": impedance,
            "scatter": scatter
        }).to_csv(
            folder / "signals.csv",
            index=False
        )

    # Binary signal file

    combined = np.column_stack(
        (impedance, scatter)
    ).astype("<u2")

    combined.tofile(folder / "signals.bin")

    # Verify binary file size

    assert (
        (folder / "signals.bin").stat().st_size
        == 4 * len(t)
    )

    # Ground truth

    pd.DataFrame(labels).to_csv(
        folder / "ground_truth.csv",
        index=False
    )

    # Metadata

    metadata = {
        "case": case,
        "seed": seed,
        "sampling_frequency": FS,
        "duration_seconds": len(t) / FS,
        "adc_bits": 12,
        "noise_std": noise_std,
        "total_cell_records": len(labels),
        "faults": faults
    }

    with open(
        folder / "metadata.json",
        "w"
    ) as file:

        json.dump(metadata, file, indent=4)

    print(
        f"{case} | {noise_level} | "
        f"{len(labels)} cell records | "
        f"{len(t)} sample pairs | Exported"
    )

    return t, impedance, scatter

# ==========================================
# 15. VISUALIZATION
# ==========================================

def plot_signals(t, impedance, scatter, case):

    fig, ax = plt.subplots(
        2, 1,
        figsize=(12, 6),
        sharex=True
    )

    ax[0].plot(
        t * 1000,
        impedance,
        color="deeppink"
    )

    ax[0].set_title("Impedance Channel")
    ax[0].set_ylabel("ADC counts")

    ax[1].plot(
        t * 1000,
        scatter,
        color="purple"
    )

    ax[1].set_title("Forward Scatter Channel")
    ax[1].set_ylabel("ADC counts")
    ax[1].set_xlabel("Time (ms)")

    for axis in ax:
        axis.grid()

    fig.suptitle(case)
    plt.tight_layout()
    plt.show()

# ==========================================
# 16. RUN ALL TEST CONDITIONS
# ==========================================

if __name__ == "__main__":

    cases = [
        "normal",
        "drift",
        "coincidence",
        "off_axis",
        "ambiguous",
        "small_rbc",
        "large_rbc",
        "varied_rbc",
        "clog",
        "bubble",
        "saturation",
        "dead_channel",
        "high_concentration",
        "burst",
        "combined_1",
        "combined_2",
        "combined_3"
        ]

    for case in cases:

        for noise_level in NOISE_LEVELS:

            export_dataset(
                case,
                noise_level
            )

    print("\nAll datasets generated successfully!")

    # Display one example

    t, impedance, scatter, labels, faults = (
        generate_dataset("drift", 20)
    )

    plot_signals(
        t,
        impedance,
        scatter,
        "Baseline Drift with Noise"
    )