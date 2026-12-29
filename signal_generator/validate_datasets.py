import numpy as np
import pandas as pd
import json
from pathlib import Path

from edge_case_generator import check_faults

dataset_dir = Path(__file__).resolve().parent / "datasets"

passed = 0
failed = 0

folders = sorted(
    folder for folder in dataset_dir.iterdir()
    if folder.is_dir()
)

for folder in folders:

    try:

        # Read CSV and binary signals
        csv_data = pd.read_csv(
            folder / "signals.csv"
        )

        binary_data = np.fromfile(
            folder / "signals.bin",
            dtype="<u2"
        ).reshape(-1, 2)

        # Read ground truth
        truth = pd.read_csv(
            folder / "ground_truth.csv"
        )

        # Read metadata
        with open(folder / "metadata.json") as file:
            metadata = json.load(file)

        # Check sample count
        n = len(csv_data)

        assert n == len(binary_data), "Sample count mismatch"

        # Check ADC range
        assert np.all(binary_data <= 4095), "Invalid ADC values"

        # Check sample indices
        assert np.array_equal(
            csv_data["sample_index"],
            np.arange(n)
        ), "Invalid sample indices"

        # Compare CSV and binary files
        assert np.array_equal(
            csv_data[["impedance", "scatter"]].to_numpy(),
            binary_data
        ), "CSV and binary mismatch"

        # Check ground-truth indices
        assert truth["peak_sample"].between(
            0, n - 1
        ).all(), "Invalid peak positions"

        # Check cell count
        assert len(truth) == metadata["total_cell_records"]

        # Verify binary file size
        assert (
            folder / "signals.bin"
        ).stat().st_size == 4 * n

        # Check that the named faults are really present
        check_faults(
            metadata["case"], binary_data, truth, metadata["faults"]
        )

        # Verify burst dataset
        if metadata["case"] == "burst":
            assert n == 500000
            assert len(truth) == 2000

        print("PASS:", folder.name)

        passed += 1

    except Exception as error:

        print("FAIL:", folder.name, "-", error)

        failed += 1

print("\n----- VALIDATION SUMMARY -----")

print("Datasets found:", len(folders))
print("Passed:", passed)
print("Failed:", failed)

if passed == 51 and failed == 0:
    print("ALL 51 DATASETS VALIDATED")
    