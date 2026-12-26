/* Layer 1: pulse capture. Turns raw sample pairs into one record per pulse.
 * Integer-only, no heap, no hardware access, so the same file runs on a
 * laptop, in QEMU and on a real chip. */
#ifndef CAPTURE_H
#define CAPTURE_H

#include <stdint.h>
#include "pulse_queue.h"

/* One sample pair is one 32-bit word: impedance in the low 16 bits, scatter in
 * the high 16 bits. This is the byte order of the sample file on a
 * little-endian chip, and it lets one load fetch both channels. */

/* ---- Tuning. Times are in samples: 1 sample = 200 ns. ---- */
#define FILTER_TAPS      4u    /* moving average length; the code assumes 4 */
#define TICK_SAMPLES     32u   /* baseline is updated once per 32 quiet samples */
#define BASE_SHIFT       3     /* moves 1/8 of the error: time constant 256 samples, 51 us */
#define NOISE_SHIFT      4     /* the noise estimate moves 1/16 of the way per update */
#define START_NOISE_SHIFT 3    /* start threshold = 8 x average noise, about 6.4 sigma */
#define MIN_START_COUNTS 16    /* but never below 16 ADC counts */
#define MAX_START_COUNTS 128   /* and never above 128 */
#define FIRST_START_COUNTS 64  /* cautious start, until the real noise has been measured */
#define LOW_TICKS        2u    /* signal far below baseline this many ticks: jump to it */
#define MAX_WIDTH        255u  /* 51 us: longer is not a cell. Also keeps area in 32 bits */

typedef struct {
    /* Carried from one buffer half to the next */
    uint32_t hist[FILTER_TAPS]; /* the last 4 input words */
    uint32_t sum;               /* moving sum of 4, both channels packed */
    uint32_t t;                 /* sample pairs processed so far */
    uint32_t started;           /* 0 until the first sample seeds the baseline */

    /* Baseline and thresholds. Q16.16, 1.0 = one ADC count */
    int32_t  base1, base2;
    int32_t  noise;             /* average distance of quiet samples from base1 */
    uint32_t on_level;          /* start and stop levels, in moving-sum units */
    uint32_t off_level;
    uint32_t tick;              /* quiet samples left until the next update */
    uint32_t low_ticks;

    /* The pulse being measured. Moving-sum units (4 per ADC count) */
    uint32_t in_pulse;
    uint32_t start, width, peak_at;
    uint32_t max1, max2, area1, area2;
    uint32_t saturated;
    uint32_t falling, turn;     /* turn = highest point if rising, lowest if falling */
    uint32_t peaks, valley, step;

    pulse_queue_t *out;
} capture_t;

void capture_init(capture_t *c, pulse_queue_t *out);

/* Process n sample pairs. n must be at least FILTER_TAPS. */
void capture_block(capture_t *c, const uint32_t *pairs, uint32_t n);

#endif
