#include "pulse_queue.h"

void pulse_queue_init(pulse_queue_t *q) {
    atomic_init(&q->head, 0u);
    atomic_init(&q->tail, 0u);
    q->dropped = 0;
    q->high_water = 0;
}

int pulse_queue_push(pulse_queue_t *q, const pulse_t *p) {
    uint32_t head = atomic_load_explicit(&q->head, memory_order_relaxed);
    uint32_t used = head - atomic_load_explicit(&q->tail, memory_order_acquire);
    if (used >= PULSE_QUEUE_LEN) {
        q->dropped++;          /* never wait and never overwrite: count it */
        return 0;
    }
    q->slot[head & (PULSE_QUEUE_LEN - 1u)] = *p;
    /* "release": the record is in memory before the reader can see the new head */
    atomic_store_explicit(&q->head, head + 1u, memory_order_release);
    if (used + 1u > q->high_water) q->high_water = used + 1u;
    return 1;
}

int pulse_queue_pop(pulse_queue_t *q, pulse_t *p) {
    uint32_t tail = atomic_load_explicit(&q->tail, memory_order_relaxed);
    if (tail == atomic_load_explicit(&q->head, memory_order_acquire)) return 0;
    *p = q->slot[tail & (PULSE_QUEUE_LEN - 1u)];
    atomic_store_explicit(&q->tail, tail + 1u, memory_order_release);
    return 1;
}
