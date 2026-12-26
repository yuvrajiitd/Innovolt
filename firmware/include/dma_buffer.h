/* DMA double buffer: the hardware fills one half while we read the other. */
#ifndef DMA_BUFFER_H
#define DMA_BUFFER_H

#include <stdint.h>
#include <stdatomic.h>
#include "capture.h"

#ifndef HALF_PAIRS
#define HALF_PAIRS 128u        /* 128 pairs x 200 ns = 25.6 us to process each half */
#endif

typedef struct {
    uint32_t half[2][HALF_PAIRS];  /* 1 KB. The DMA writes here, in a circle */
    _Atomic uint32_t filled;       /* halves completed; only the interrupt changes it */
    uint32_t done;                 /* halves processed; only the capture task changes it */
    uint32_t overruns;             /* halves overwritten before we read them; must stay 0 */
} dma_buffer_t;

void dma_init(dma_buffer_t *d);

/* Call from the DMA half-transfer and full-transfer interrupts. */
void dma_half_done_isr(dma_buffer_t *d);

/* Call from Pulse_ISR_Task after the interrupt wakes it. */
void dma_process(dma_buffer_t *d, capture_t *c);

#endif
