/* Laptop build: read a sample file block by block as if a DMA had delivered it,
 * and print one CSV line per pulse. Usage: capture_host stream.bin */
#include <stdio.h>
#include "dma_buffer.h"

static dma_buffer_t dma;
static capture_t cap;
static pulse_queue_t queue;

int main(int argc, char **argv) {
    FILE *f = argc > 1 ? fopen(argv[1], "rb") : NULL;
    if (!f) { fprintf(stderr, "usage: %s stream.bin\n", argv[0]); return 1; }
    dma_init(&dma);
    pulse_queue_init(&queue);
    capture_init(&cap, &queue);

    puts("start,width,peak_at,height1,area1,height2,area2,valley,peaks,flags");
    uint32_t h = 0;
    pulse_t p;
    while (fread(dma.half[h], 4, HALF_PAIRS, f) == HALF_PAIRS) { /* a short last block is ignored */
        dma_half_done_isr(&dma);
        dma_process(&dma, &cap);
        while (pulse_queue_pop(&queue, &p))
            printf("%u,%u,%u,%d,%d,%d,%d,%d,%u,%u\n", (unsigned)p.start, p.width, p.peak_at,
                   (int)p.height1, (int)p.area1, (int)p.height2, (int)p.area2, (int)p.valley,
                   p.peaks, p.flags);
        h ^= 1u;
    }
    fclose(f);
    fprintf(stderr, "dropped=%u overruns=%u high_water=%u\n", (unsigned)queue.dropped,
            (unsigned)dma.overruns, (unsigned)queue.high_water);
    return 0;
}
