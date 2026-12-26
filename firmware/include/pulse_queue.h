/* Pulse records, and the lock-free queue that carries them from capture
 * (Layer 1, the only writer) to classification (Layer 2, the only reader). */
#ifndef PULSE_QUEUE_H
#define PULSE_QUEUE_H

#include <stdint.h>
#include <stdatomic.h>

#define PULSE_SAT_IMPEDANCE 0x01u /* channel 1 reached 4095 */
#define PULSE_SAT_SCATTER   0x02u /* channel 2 reached 4095 */
#define PULSE_TIMEOUT       0x04u /* cut off at MAX_WIDTH: baseline jump, bubble or clog */

/* Heights, areas and valley are Q16.16 with 1.0 = 4096 ADC counts, baseline
 * already removed. Example: 1797 counts is stored as 1797 * 16 = 28752. */
typedef struct {
    uint32_t start;    /* index of the first sample above the start level */
    uint16_t width;    /* samples from start level to stop level */
    uint16_t peak_at;  /* samples from start to the highest point */
    int32_t  height1;  /* impedance */
    int32_t  area1;
    int32_t  height2;  /* scatter, over the same samples */
    int32_t  area2;
    int32_t  valley;   /* lowest dip between two impedance peaks; 0 if one peak */
    uint8_t  peaks;    /* 1 = normal, 2 or more = overlap or M shape */
    uint8_t  flags;
    uint16_t reserved;
} pulse_t;

_Static_assert(sizeof(pulse_t) == 32, "pulse_t must stay 32 bytes");

#ifndef PULSE_QUEUE_LEN
#define PULSE_QUEUE_LEN 256u   /* power of two. 256 x 32 bytes = 8 KB */
#endif
_Static_assert((PULSE_QUEUE_LEN & (PULSE_QUEUE_LEN - 1u)) == 0, "must be a power of two");

typedef struct {
    pulse_t slot[PULSE_QUEUE_LEN];
    _Atomic uint32_t head;     /* total written; only capture changes it */
    _Atomic uint32_t tail;     /* total read; only the reader changes it */
    uint32_t dropped;          /* pulses lost because the queue was full; must stay 0 */
    uint32_t high_water;       /* most records ever waiting */
} pulse_queue_t;

void pulse_queue_init(pulse_queue_t *q);
int  pulse_queue_push(pulse_queue_t *q, const pulse_t *p); /* 1 = stored, 0 = full */
int  pulse_queue_pop(pulse_queue_t *q, pulse_t *p);        /* 1 = got one, 0 = empty */

#endif
