/* Cortex-M4 build for QEMU: same capture code, no C library, 32 KB of RAM.
 * Reads stream.bin and writes pulses.csv through semihosting, which lets an
 * emulated chip open files on the laptop.
 *
 * Here main() stands in for the DMA and calls the interrupt handler itself. A
 * real timer interrupt and FreeRTOS arrive when Layer 1 joins the other layers. */
#include <stddef.h>
#include "dma_buffer.h"

extern uint32_t _data, _edata, _load, _bss, _ebss, _stack_top;
int main(void);

/* The compiler may call these for struct copies and clears */
void *memcpy(void *d, const void *s, size_t n) {
    uint8_t *a = d; const uint8_t *b = s;
    while (n--) *a++ = *b++;
    return d;
}
void *memset(void *d, int v, size_t n) {
    uint8_t *a = d;
    while (n--) *a++ = (uint8_t)v;
    return d;
}

static int32_t semihost(uint32_t op, const void *arg) {
    register uint32_t r0 __asm__("r0") = op;
    register const void *r1 __asm__("r1") = arg;
    __asm__ volatile("bkpt 0xAB" : "+r"(r0) : "r"(r1) : "memory");
    return (int32_t)r0;
}
static int32_t sh_open(const char *name, uint32_t len, uint32_t mode) {
    uint32_t a[3] = { (uint32_t)name, mode, len };
    return semihost(0x01, a);
}
static uint32_t sh_read(int32_t f, void *buf, uint32_t len) {   /* bytes actually read */
    uint32_t a[3] = { (uint32_t)f, (uint32_t)buf, len };
    return len - (uint32_t)semihost(0x06, a);
}
static void sh_write(int32_t f, const char *buf, uint32_t len) {
    uint32_t a[3] = { (uint32_t)f, (uint32_t)buf, len };
    semihost(0x05, a);
}
static void sh_close(int32_t f) { uint32_t a[1] = { (uint32_t)f }; semihost(0x02, a); }
static _Noreturn void sh_exit(int ok) {
    semihost(0x18, (const void *)(ok ? 0x20026u : 0x20024u));
    for (;;) {}
}

void reset(void) {
    uint32_t *s = &_load;
    for (uint32_t *d = &_data; d < &_edata;) *d++ = *s++;
    for (uint32_t *d = &_bss; d < &_ebss;) *d++ = 0;
    main();
    sh_exit(1);
}
static void fault(void) { sh_exit(0); }

__attribute__((section(".vectors"), used))
static void (*const vectors[16])(void) = {
    (void (*)(void))&_stack_top, reset, fault, fault, fault, fault, fault
};

static char line[128];
static uint32_t len;
static void put_char(char ch) { if (len < sizeof line) line[len++] = ch; }
static void put_int(int32_t v, char after) {
    char d[10]; uint32_t n = 0, u = v < 0 ? 0u - (uint32_t)v : (uint32_t)v;
    if (v < 0) put_char('-');
    do { d[n++] = (char)('0' + u % 10u); u /= 10u; } while (u);
    while (n) put_char(d[--n]);
    put_char(after);
}
static void put_text(const char *s) { while (*s) put_char(*s++); }
static void flush(int32_t f) { sh_write(f, line, len); len = 0; }

/* SysTick runs at 25 MHz on this board. Under "-icount shift=0" QEMU advances
 * 1 ns per instruction, so one SysTick count is 40 instructions. */
#define SYST_CSR (*(volatile uint32_t *)0xE000E010u)
#define SYST_RVR (*(volatile uint32_t *)0xE000E014u)
#define SYST_CVR (*(volatile uint32_t *)0xE000E018u)
#define INSTR_PER_TICK 40u

static dma_buffer_t dma;
static capture_t cap;
static pulse_queue_t queue;

int main(void) {
    int32_t in = sh_open("stream.bin", 10, 1);       /* mode 1 = read binary */
    int32_t out = sh_open("pulses.csv", 10, 5);      /* mode 5 = write binary */
    if (in < 0 || out < 0) sh_exit(0);
    dma_init(&dma);
    pulse_queue_init(&queue);
    capture_init(&cap, &queue);
    SYST_RVR = 0xFFFFFFu; SYST_CVR = 0; SYST_CSR = 5u;

    put_text("start,width,peak_at,height1,area1,height2,area2,valley,peaks,flags\n");
    flush(out);
    uint32_t h = 0, blocks = 0, total = 0, worst = 0;
    pulse_t p;
    while (sh_read(in, dma.half[h], sizeof dma.half[0]) == sizeof dma.half[0]) {
        uint32_t t0 = SYST_CVR;
        dma_half_done_isr(&dma);
        dma_process(&dma, &cap);
        uint32_t used = (t0 - SYST_CVR) & 0xFFFFFFu;  /* SysTick counts down */
        total += used;
        if (used > worst) worst = used;
        blocks++;
        while (pulse_queue_pop(&queue, &p)) {
            put_int((int32_t)p.start, ','); put_int(p.width, ','); put_int(p.peak_at, ',');
            put_int(p.height1, ','); put_int(p.area1, ',');
            put_int(p.height2, ','); put_int(p.area2, ',');
            put_int(p.valley, ','); put_int(p.peaks, ','); put_int(p.flags, '\n');
            flush(out);
        }
        h ^= 1u;
    }
    sh_close(out);
    /* Stats go to QEMU's console, ":tt" */
    int32_t tt = sh_open(":tt", 3, 4);
    put_text("dropped=");      put_int((int32_t)queue.dropped, ' ');
    put_text("overruns=");     put_int((int32_t)dma.overruns, ' ');
    put_text("blocks=");       put_int((int32_t)blocks, ' ');
    put_text("instr_avg=");    put_int((int32_t)(blocks ? total * INSTR_PER_TICK / blocks : 0), ' ');
    put_text("instr_worst=");  put_int((int32_t)(worst * INSTR_PER_TICK), '\n');
    flush(tt);
    return 0;
}
