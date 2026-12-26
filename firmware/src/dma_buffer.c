#include "dma_buffer.h"

void dma_init(dma_buffer_t *d) {
    atomic_init(&d->filled, 0u);
    d->done = 0;
    d->overruns = 0;
}

void dma_half_done_isr(dma_buffer_t *d) {
    uint32_t n = atomic_load_explicit(&d->filled, memory_order_relaxed);
    atomic_store_explicit(&d->filled, n + 1u, memory_order_release);
}

/* With two halves, only the newest finished half is safe to read: the DMA is
 * already writing the other one. So if more than one is waiting, the older
 * ones are lost. We count them instead of hiding it. */
void dma_process(dma_buffer_t *d, capture_t *c) {
    uint32_t waiting;
    while ((waiting = atomic_load_explicit(&d->filled, memory_order_acquire) - d->done) != 0) {
        if (waiting > 1u) {
            d->overruns += waiting - 1u;
            d->done += waiting - 1u;
        }
        uint32_t reading = d->done;
        capture_block(c, d->half[reading & 1u], HALF_PAIRS);
        d->done = reading + 1u;
        /* If the other half also finished while we were reading, the DMA has
         * already started writing over this one. We were too slow. */
        if (atomic_load_explicit(&d->filled, memory_order_acquire) - reading > 1u)
            d->overruns++;
    }
}
