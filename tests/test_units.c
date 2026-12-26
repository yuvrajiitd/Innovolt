/* Small tests with known answers. Built with the address and undefined-behaviour
 * checkers on, so a bad index or an overflow also fails the run. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "dma_buffer.h"

#define CHECK(x) do { if (!(x)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #x); exit(1); } } while (0)

static pulse_queue_t q;
static capture_t cap;
static dma_buffer_t dma;

static uint32_t pair(uint32_t ch1, uint32_t ch2) { return ch1 | ch2 << 16; }

/* A flat-topped pulse on a perfectly quiet baseline, worked out by hand */
static void test_known_pulse(void) {
    static uint32_t s[256];
    for (int i = 0; i < 256; i++) s[i] = pair(200, 300);
    for (int i = 100; i < 110; i++) s[i] = pair(1200, 900);   /* +1000 and +600 for 10 samples */
    pulse_queue_init(&q); capture_init(&cap, &q);
    capture_block(&cap, s, 256);
    pulse_t p;
    CHECK(pulse_queue_pop(&q, &p));
    CHECK(p.start == 100);
    /* The filter gives +250, 500, 750, 1000 x 7, 750, 500, 250: 13 samples */
    CHECK(p.width == 13);
    CHECK(p.peak_at == 3);
    CHECK(p.height1 == 1000 * 16 && p.height2 == 600 * 16);
    CHECK(p.area1 == 10 * 1000 * 16 && p.area2 == 10 * 600 * 16);
    CHECK(p.peaks == 1 && p.valley == 0 && p.flags == 0);
    CHECK(!pulse_queue_pop(&q, &p));
}

static void test_two_peaks(void) {
    static uint32_t s[256];
    for (int i = 0; i < 256; i++) s[i] = pair(200, 300);
    for (int i = 100; i < 120; i++) s[i] = pair(1200, 900);
    for (int i = 107; i < 113; i++) s[i] = pair(700, 600);    /* dip to +500 */
    pulse_queue_init(&q); capture_init(&cap, &q);
    capture_block(&cap, s, 256);
    pulse_t p;
    CHECK(pulse_queue_pop(&q, &p));
    CHECK(p.peaks == 2 && p.valley == 500 * 16);
}

static void test_saturation_and_jump(void) {
    static uint32_t s[1024];
    for (int i = 0; i < 1024; i++) s[i] = pair(200, 300);
    for (int i = 100; i < 110; i++) s[i] = pair(4095, 900);
    for (int i = 400; i < 1024; i++) s[i] = pair(500, 300);   /* the level moves for good */
    for (int i = 900; i < 910; i++) s[i] = pair(1500, 900);   /* a pulse on the new level */
    pulse_queue_init(&q); capture_init(&cap, &q);
    capture_block(&cap, s, 1024);
    pulse_t p;
    CHECK(pulse_queue_pop(&q, &p) && p.flags == PULSE_SAT_IMPEDANCE);
    CHECK(pulse_queue_pop(&q, &p) && p.flags == PULSE_TIMEOUT && p.width == MAX_WIDTH);
    CHECK(pulse_queue_pop(&q, &p) && p.flags == 0 && p.start == 900 && p.height1 == 1000 * 16);
    CHECK(!pulse_queue_pop(&q, &p));
}

/* Largest possible values must not overflow */
static void test_extremes(void) {
    static uint32_t s[4096];
    for (int i = 0; i < 4096; i++) s[i] = (i / 300) & 1 ? pair(4095, 4095) : pair(0, 0);
    pulse_queue_init(&q); capture_init(&cap, &q);
    capture_block(&cap, s, 4096);
    pulse_t p;
    CHECK(pulse_queue_pop(&q, &p) && p.area1 > 0);
    srand(1);
    for (int i = 0; i < 4096; i++) s[i] = pair((uint32_t)rand() & 4095, (uint32_t)rand() & 4095);
    capture_block(&cap, s, 4096);
}

/* The answer must not depend on where the buffer halves happen to fall */
static void test_block_size(void) {
    static uint32_t s[8192];
    static pulse_t a[256], b[256];
    srand(2);
    for (int i = 0; i < 8192; i++) s[i] = pair(200u + (uint32_t)rand() % 9, 300u + (uint32_t)rand() % 9);
    for (int k = 50; k < 8100; k += 97)
        for (int i = 0; i < 15; i++) s[k + i] += pair(40u * (uint32_t)(k % 40), 20u * (uint32_t)(k % 40));
    uint32_t na = 0, nb = 0;
    memset(a, 0, sizeof a); memset(b, 0, sizeof b);
    pulse_queue_init(&q); capture_init(&cap, &q);
    capture_block(&cap, s, 8192);
    while (pulse_queue_pop(&q, &a[na])) na++;
    CHECK(na > 50);
    for (uint32_t n = FILTER_TAPS; n <= 256; n *= 2) {
        nb = 0;
        pulse_queue_init(&q); capture_init(&cap, &q);
        for (uint32_t i = 0; i < 8192; i += n) capture_block(&cap, s + i, n);
        while (pulse_queue_pop(&q, &b[nb])) nb++;
        CHECK(na == nb && memcmp(a, b, sizeof a) == 0);
    }
}

static void test_queue_full(void) {
    pulse_t p = {0};
    pulse_queue_init(&q);
    for (uint32_t i = 0; i < PULSE_QUEUE_LEN; i++) { p.start = i; CHECK(pulse_queue_push(&q, &p)); }
    CHECK(!pulse_queue_push(&q, &p));
    CHECK(q.dropped == 1 && q.high_water == PULSE_QUEUE_LEN);
    for (uint32_t i = 0; i < PULSE_QUEUE_LEN; i++) CHECK(pulse_queue_pop(&q, &p) && p.start == i);
    CHECK(!pulse_queue_pop(&q, &p));
}

static void test_dma_overrun(void) {
    dma_init(&dma); pulse_queue_init(&q); capture_init(&cap, &q);
    for (uint32_t i = 0; i < 2 * HALF_PAIRS; i++) dma.half[i / HALF_PAIRS][i % HALF_PAIRS] = pair(200, 300);
    dma_half_done_isr(&dma); dma_process(&dma, &cap);
    CHECK(dma.overruns == 0 && dma.done == 1);
    dma_half_done_isr(&dma); dma_half_done_isr(&dma); dma_half_done_isr(&dma);
    dma_process(&dma, &cap);                          /* 3 arrived, only 1 was readable */
    CHECK(dma.overruns == 2 && dma.done == 4);
}

int main(void) {
    test_known_pulse();
    test_two_peaks();
    test_saturation_and_jump();
    test_extremes();
    test_block_size();
    test_queue_full();
    test_dma_overrun();
    puts("unit tests: 7 passed");
    return 0;
}
