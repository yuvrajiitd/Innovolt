#include "capture.h"

#define LOW16 0xFFFFu
#define COUNTS(n) ((int32_t)(n) << 16)          /* ADC counts to Q16.16 */

/* The filter keeps the SUM of 4 samples, not the average, so nothing is
 * rounded away. sum / 4 is in counts, so sum << 14 is counts in Q16.16. */
static int32_t sum_to_q16(uint32_t s) { return (int32_t)(s << 14); }

static void set_levels(capture_t *c) {
    int32_t start = c->noise << START_NOISE_SHIFT;
    if (start < COUNTS(MIN_START_COUNTS)) start = COUNTS(MIN_START_COUNTS);
    if (start > COUNTS(MAX_START_COUNTS)) start = COUNTS(MAX_START_COUNTS);
    c->on_level  = (uint32_t)(c->base1 + start) >> 14;
    c->off_level = (uint32_t)(c->base1 + (start >> 1)) >> 14;
    c->step      = (uint32_t)start >> 14;
}

static void jump_baseline(capture_t *c, uint32_t sum) {
    c->base1 = sum_to_q16(sum & LOW16);
    c->base2 = sum_to_q16(sum >> 16);
    c->low_ticks = 0;
    set_levels(c);
}

/* Called once per TICK_SAMPLES quiet samples. */
static void update_baseline(capture_t *c, uint32_t sum) {
    int32_t e1 = sum_to_q16(sum & LOW16) - c->base1;
    int32_t e2 = sum_to_q16(sum >> 16) - c->base2;
    int32_t dist = e1 < 0 ? -e1 : e1;

    if (dist > (int32_t)(c->step << 14)) {
        /* We are not in a pulse, so this means far BELOW the baseline. One
         * tick could be a glitch. Two in a row means the level really moved. */
        if (++c->low_ticks >= LOW_TICKS) jump_baseline(c, sum);
        return;
    }
    c->low_ticks = 0;
    c->base1 += e1 >> BASE_SHIFT;
    c->base2 += e2 >> BASE_SHIFT;
    c->noise += (dist - c->noise) >> NOISE_SHIFT;
    set_levels(c);
}

static void begin_pulse(capture_t *c, uint32_t t) {
    c->in_pulse = 1;
    c->start = t;
    c->width = c->peak_at = 0;
    c->max1 = c->max2 = c->area1 = c->area2 = 0;
    c->saturated = 0;
    c->falling = c->turn = 0;
    c->peaks = 1;
    c->valley = LOW16;
}

/* The baseline is frozen during a pulse, so we add up raw values in the loop
 * and subtract the baseline once, here. */
static void end_pulse(capture_t *c, uint32_t flags) {
    int32_t b1 = c->base1 >> 12;     /* counts to Q16.16 of full scale (4096) */
    int32_t b2 = c->base2 >> 12;
    int32_t w = (int32_t)c->width;
    pulse_t p;
    p.start   = c->start;
    p.width   = (uint16_t)c->width;
    p.peak_at = (uint16_t)c->peak_at;
    p.height1 = (int32_t)(c->max1 << 2) - b1;
    p.height2 = (int32_t)(c->max2 << 2) - b2;
    p.area1   = (int32_t)(c->area1 << 2) - w * b1;
    p.area2   = (int32_t)(c->area2 << 2) - w * b2;
    p.valley  = c->peaks > 1u ? (int32_t)(c->valley << 2) - b1 : 0;
    p.peaks   = (uint8_t)c->peaks;
    p.flags   = (uint8_t)(flags
              | ((c->saturated & 0x1000u) ? PULSE_SAT_IMPEDANCE : 0u)
              | ((c->saturated & 0x10000000u) ? PULSE_SAT_SCATTER : 0u));
    p.reserved = 0;
    pulse_queue_push(c->out, &p);
    c->in_pulse = 0;
    c->tick = TICK_SAMPLES;          /* let the pulse's tail pass first */
}

/* Moving sum of both channels in one step: add the new pair, take away the
 * pair from 4 samples ago. Each 16-bit lane stays between 0 and 4 x 4095, so
 * the lanes never disturb each other. */
#define NEXT_SUM() (sum += *in++ - *old++)

/* Read and write positions shared by the two loops below */
typedef struct { const uint32_t *in, *old, *end; uint32_t sum; } cursor_t;

/* Quiet: runs most of the time, so it does as little as possible.
 * Returns 1 if a sample crossed the start level. */
static int run_quiet(capture_t *c, cursor_t *k) {
    const uint32_t *in = k->in, *old = k->old;
    const uint32_t left = (uint32_t)(k->end - in);
    const uint32_t todo = left < c->tick ? left : c->tick;
    const uint32_t *const stop = in + todo;
    const uint32_t on = c->on_level;
    uint32_t sum = k->sum, x;
    do {
        NEXT_SUM();
        x = sum & LOW16;
    } while (x <= on && in != stop);
    k->in = in; k->old = old; k->sum = sum;
    if (x > on) return 1;
    c->tick -= todo;
    if (c->tick == 0) {
        update_baseline(c, sum);
        c->tick = TICK_SAMPLES;
    }
    return 0;
}

/* Inside a pulse: measure it until it falls below the stop level.
 * Local copies keep the running values in registers, which is faster. */
static void run_pulse(capture_t *c, cursor_t *k, int have_sample) {
    const uint32_t *in = k->in, *old = k->old, *const end = k->end;
    uint32_t sum = k->sum;
    uint32_t width = c->width, area1 = c->area1, area2 = c->area2;
    uint32_t max2 = c->max2, sat = c->saturated, turn = c->turn;
    uint32_t falling = c->falling;
    const uint32_t off = c->off_level, step = c->step;
    int over = 0;

    while (have_sample || in != end) {
        if (have_sample) have_sample = 0;     /* the sample that crossed the start level */
        else NEXT_SUM();
        const uint32_t x1 = sum & LOW16, x2 = sum >> 16;
        if (x1 < off) { over = 1; break; }
        area1 += x1;
        area2 += x2;
        if (x2 > max2) max2 = x2;
        sat |= in[-1] + 0x00010001u;          /* 4095 + 1 sets bit 12 of that half */

        /* Count peaks. A turn only counts if the signal moves back by more than
         * the start threshold, so noise near the top is not a second peak. */
        if (!falling) {
            if (x1 > turn) {
                turn = x1;
                if (x1 > c->max1) { c->max1 = x1; c->peak_at = width; }
            } else if (x1 + step < turn) { falling = 1; turn = x1; }
        } else if (x1 < turn) {
            turn = x1;
        } else if (x1 > turn + step) {
            if (turn < c->valley) c->valley = turn;
            c->peaks++;
            falling = 0;
            turn = x1;
            if (x1 > c->max1) { c->max1 = x1; c->peak_at = width; }
        }
        if (++width == MAX_WIDTH) { over = 1; break; }
    }
    c->width = width; c->area1 = area1; c->area2 = area2;
    c->max2 = max2; c->saturated = sat; c->turn = turn; c->falling = falling;
    k->in = in; k->old = old; k->sum = sum;

    if (over && width == MAX_WIDTH) {
        end_pulse(c, PULSE_TIMEOUT);
        jump_baseline(c, sum);                /* the level itself has moved */
    } else if (over) {
        end_pulse(c, 0);
    }
}

static void run(capture_t *c, const uint32_t *in, const uint32_t *old, uint32_t n) {
    cursor_t k = { in, old, in + n, c->sum };
    while (k.in != k.end) {
        if (c->in_pulse) {
            run_pulse(c, &k, 0);
        } else if (run_quiet(c, &k)) {
            begin_pulse(c, c->t + (uint32_t)(k.in - in) - 1u);
            run_pulse(c, &k, 1);
        }
    }
    c->sum = k.sum;
    c->t += n;
}

void capture_init(capture_t *c, pulse_queue_t *out) {
    *c = (capture_t){0};
    c->out = out;
    c->tick = TICK_SAMPLES;
    c->noise = COUNTS(FIRST_START_COUNTS) >> START_NOISE_SHIFT;
}

void capture_block(capture_t *c, const uint32_t *pairs, uint32_t n) {
    if (!c->started) {
        for (uint32_t i = 0; i < FILTER_TAPS; i++) c->hist[i] = pairs[0];
        c->sum = pairs[0] * FILTER_TAPS;
        jump_baseline(c, c->sum);
        c->started = 1;
    }
    run(c, pairs, c->hist, FILTER_TAPS);                       /* old samples: previous half */
    run(c, pairs + FILTER_TAPS, pairs, n - FILTER_TAPS);       /* old samples: this half */
    for (uint32_t i = 0; i < FILTER_TAPS; i++) c->hist[i] = pairs[n - FILTER_TAPS + i];
}
