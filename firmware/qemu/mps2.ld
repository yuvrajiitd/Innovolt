/* QEMU's MPS2-AN386 board has megabytes of RAM. We declare only 32 KB, so the
 * link fails if we ever exceed the problem statement's limit. */
ENTRY(reset)
STACK_SIZE = 1K;
MEMORY {
    FLASH (rx)  : ORIGIN = 0x00000000, LENGTH = 256K
    RAM   (rwx) : ORIGIN = 0x20000000, LENGTH = 32K
}
SECTIONS {
    .text : { KEEP(*(.vectors)) *(.text*) *(.rodata*) . = ALIGN(4); } > FLASH
    .data : { _data = .; *(.data*) . = ALIGN(4); _edata = .; } > RAM AT > FLASH
    _load = LOADADDR(.data);
    .bss (NOLOAD) : { _bss = .; *(.bss*) *(COMMON) . = ALIGN(8); _ebss = .; } > RAM
    .stack (NOLOAD) : { . = . + STACK_SIZE; . = ALIGN(8); _stack_top = .; } > RAM
}
