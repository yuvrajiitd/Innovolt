# HemoPulse

Firmware that counts and sizes red blood cells and platelets from the electrical and optical pulses they make in a blood analyser.

Our team's entry for Problem Statement 01 of the **Innovolt Winter Hackathon**, hosted by EESA, IIT Indore, with Bioline India as sponsor.

> **Status: early.** Layer 1 (pulse capture) has a first working version. The other parts are not started.
>
> **Academic exercise only.** Not for clinical or diagnostic use.

## The problem

A blood analyser pulls diluted blood through a tiny hole with a current running across it. Each cell blocks part of the current for a few microseconds, which makes a voltage pulse. The taller the pulse, the larger the cell. A second channel measures the light the same cell scatters.

| Event | Typical volume | Pulse |
|---|---|---|
| Red blood cell (RBC) | 80–100 fL | Tall and wide |
| Platelet (PLT) | 2–20 fL | Small and narrow, close to the noise |
| Artifact or unknown | – | Overlapping cells, distorted pulses, bubbles, noise |

The firmware must find every pulse, measure it, label it and keep the counts right. When a pulse is unclear, it should say "unknown" rather than guess.

## How it works

```text
Pulse generator (Python)
        |   two channels, 5 million samples per second each, 12-bit
        v
1. Capture      highest priority   track baseline, detect pulses
        |   queue of pulses
        v
2. Classify     medium priority    height, area, width -> RBC / PLT / unknown
        |   counts, histograms, flags
        v
3. Telemetry    lowest priority    results over a simulated UART, with CRC
```

The three layers run as FreeRTOS tasks. Capture must keep working with no lost pulses even if the other two are delayed.

No analyser or microcontroller is needed. The generator replaces the blood and sensors, and [QEMU](https://www.qemu.org/) emulates the ARM Cortex-M chip.

## What we are building

| Part | Language | Purpose | Status |
|---|---|---|---|
| Pulse generator | Python | Creates realistic pulse streams with the correct answer for every cell | Not started |
| Firmware | C, FreeRTOS | Captures, measures, classifies and reports | Capture: first version. Rest: not started |
| Behavioural model | C++ or SystemC | Second version of the same logic; must match the firmware's output | Not started |
| Test bench | Python | Reports accuracy, latency, memory and CPU load | Not started |
| FPGA pulse detector | Verilog | Stretch goal: pulse detection in hardware | Not started |

## What it reports

- RBC and platelet counts, with a volume histogram for each
- **MCV** (average red-cell volume), **RDW** (how much red-cell volume varies) and **MPV** (average platelet volume)
- Warning flags for:
  - overlapping cells and off-axis (M-shaped) pulses
  - unusually small, large or varied red cells
  - partial clogs and bubbles
  - baseline drift, saturation or a failed channel
  - samples too concentrated to count reliably, with a recommendation to dilute
- For each flagged event: its class, a confidence value and the measurements behind the decision

## Hard limits

| Requirement | Limit |
|---|---|
| Arithmetic | 32-bit Q16.16 fixed point only; no floating point in the firmware |
| Classification time | At most 15 µs per pulse |
| Sustained rate | 10,000 events per second |
| Burst rate | At least 20,000 events per second for 100 ms |
| Dropped pulses and queue overflows | Zero |
| RAM (data, stacks and buffers) | Under 32 KB |

**Q16.16** stores a decimal number in a 32-bit integer, with 16 bits for the whole part and 16 for the fraction. To store a number, multiply it by 65,536, so 3.5 becomes 229,376.

## Getting started

Install the tools on Ubuntu 24.04. On Windows, install Ubuntu through WSL first.

```sh
sudo apt update
sudo apt install git make gcc g++ python3-numpy python3-matplotlib \
  python3-sklearn gcc-arm-none-eabi libnewlib-arm-none-eabi \
  qemu-system-arm gdb-multiarch iverilog gtkwave libsystemc-dev
```

Then clone the repository:

```sh
git clone https://github.com/yuvrajiitd/Innovolt.git
cd Innovolt
```

Build everything and run the tests (about 10 seconds):

```sh
make test
```

This runs the same capture code on the laptop and on an emulated Cortex-M4, and checks that both find every cell in nine test streams. To run it on your own sample file:

```sh
make
build/capture_host stream.bin > pulses.csv
```

A sample file holds 16-bit little-endian values: impedance, scatter, impedance, scatter, and so on.

## Layout

| Path | Contents |
|---|---|
| `firmware/include/pulse_queue.h` | The pulse record passed to the classifier, and the queue |
| `firmware/src/capture.c` | Filter, baseline tracker and pulse detector |
| `firmware/src/dma_buffer.c` | DMA double buffer |
| `firmware/host/`, `firmware/qemu/` | Laptop and Cortex-M4 programs around the same code |
| `tests/` | Unit tests, and streams checked against the true answer |
