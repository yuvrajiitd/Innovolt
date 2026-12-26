"""End-to-end tests: stream in, pulse list out, compared with the truth.
Run with "make test"."""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import streams

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOST = os.path.join(ROOT, "build", "capture_host")
ELF = os.path.join(ROOT, "build", "capture_m4.elf")
START, WIDTH, HEIGHT1 = 0, 1, 3


def run_host(folder):
    r = subprocess.run([HOST, "stream.bin"], cwd=folder, capture_output=True, text=True, check=True)
    return r.stdout, r.stderr.strip()


def run_qemu(folder):
    r = subprocess.run(["qemu-system-arm", "-M", "mps2-an386", "-nographic", "-monitor", "none",
                        "-serial", "none", "-icount", "shift=0,sleep=off",
                        "-semihosting-config", "enable=on,target=native", "-kernel", ELF],
                       cwd=folder, capture_output=True, text=True, timeout=110)
    assert r.returncode == 0, r.stderr
    return open(os.path.join(folder, "pulses.csv")).read(), (r.stdout + r.stderr).strip()


def table(csv):
    rows = [list(map(int, line.split(","))) for line in csv.split("\n")[1:] if line]
    return np.array(rows, dtype=np.int64).reshape(-1, 10)


def compare(p, truth):
    """Missed cells, false pulses, and pulses holding more than one cell."""
    lo, hi = p[:, START] - 4, p[:, START] + p[:, WIDTH] + 4
    k = np.searchsorted(lo, truth[:, 0], side="right") - 1
    found = (k >= 0) & (truth[:, 0] <= hi[np.maximum(k, 0)])
    cells = np.bincount(k[found], minlength=len(p))
    return int((~found).sum()), int((cells == 0).sum()), int((cells > 1).sum()), k, cells


# name, stream settings, most missed cells allowed, most false pulses allowed
CASES = [
    ("clean",            dict(seconds=.1, rate=2000, seed=1, noise=1, min_gap=60), 0, 0),
    ("normal, 10k/s",    dict(seconds=.1, rate=10000, seed=2), 0, 0),
    ("burst, 20k/s",     dict(seconds=.1, rate=20000, seed=3), 0, 0),
    ("burst, even",      dict(seconds=.1, rate=20000, seed=4, evenly=True), 0, 0),
    ("noise x2",         dict(seconds=.1, rate=10000, seed=5, noise=8), 0, 0),
    ("noise x3",         dict(seconds=.1, rate=10000, seed=6, noise=12), 5, 0),
    ("drift",            dict(seconds=.1, rate=10000, seed=7, drift=150), 0, 0),
    ("mostly platelets", dict(seconds=.1, rate=10000, seed=8, plt_share=.9), 0, 0),
    ("no cells",         dict(seconds=.1, rate=1, seed=9), 0, 0),
]


def one_case(case):
    name, settings, max_missed, max_false = case
    pairs, truth = streams.make(**settings)
    folder = tempfile.mkdtemp()
    try:
        pairs.astype("<u4").tofile(os.path.join(folder, "stream.bin"))
        host_csv, host_log = run_host(folder)
        qemu_csv, qemu_log = run_qemu(folder)
    finally:
        shutil.rmtree(folder)
    p = table(host_csv)
    missed, false, merged, k, cells = compare(p, truth) if len(p) else (len(truth), 0, 0, None, None)
    err = ""
    if len(p):
        lone = [i for i in range(len(truth)) if k[i] >= 0 and cells[k[i]] == 1]
        ratio = p[k[lone], HEIGHT1] / 16 / streams.GAIN1 / truth[lone, 2]
        err = f"{100 * (ratio.mean() - 1):+.1f}%"
    ok = (host_csv == qemu_csv and missed <= max_missed and false <= max_false
          and "dropped=0 overruns=0" in host_log and "dropped=0 overruns=0" in qemu_log)
    avg, worst = map(int, re.search(r"instr_avg=(\d+) instr_worst=(\d+)", qemu_log).groups())
    return (f"{name:17}{len(truth):6}{len(p):8}{missed:8}{false:7}{merged:8}{err:>8}"
            f"{'yes' if host_csv == qemu_csv else 'NO':>9}{avg / 128:8.1f}{worst / 128:8.1f}   "
            f"{'ok' if ok else 'FAIL'}"), ok


def no_float():
    """No floating-point instructions or helper functions in the chip build."""
    names = subprocess.run(["arm-none-eabi-nm", ELF], capture_output=True, text=True, check=True).stdout
    code = subprocess.run(["arm-none-eabi-objdump", "-d", ELF], capture_output=True, text=True, check=True).stdout
    return not re.search(r"__aeabi_[fd]|__\w+[sd]f\d?\b", names) and not re.search(r"\tv[a-z]+[.\w]*\s", code)


if __name__ == "__main__":
    print(f"{'':17}{'':6}{'pulses':>8}{'':8}{'false':>7}{'2+ cells':>9}{'height':>7}{'laptop':>9}{'instr per pair':>17}")
    print(f"{'stream':17}{'cells':>6}{'found':>8}{'missed':>8}{'pulses':>7}{'merged':>8}{'error':>8}{'= QEMU':>9}{'avg':>8}{'worst':>8}")
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        results = list(pool.map(one_case, CASES))
    for line, _ in results:
        print(line)
    clean = no_float()
    print("no floating point in the chip build:", "ok" if clean else "FAIL")
    sys.exit(0 if clean and all(ok for _, ok in results) else 1)
