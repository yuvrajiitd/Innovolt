# make          laptop build
# make qemu     Cortex-M4 build
# make test     build both, run every test
B      := build
SRC    := firmware/src/capture.c firmware/src/pulse_queue.c firmware/src/dma_buffer.c
HDR    := $(wildcard firmware/include/*.h)
WARN   := -std=c11 -Wall -Wextra -Werror -Ifirmware/include
ARM    := arm-none-eabi-gcc -mcpu=cortex-m4 -mthumb -mfloat-abi=soft -ffreestanding -fno-tree-loop-distribute-patterns
OPT    := -O2

all: $(B)/capture_host
qemu: $(B)/capture_m4.elf

$(B):
	mkdir -p $@
$(B)/capture_host: $(SRC) firmware/host/main.c $(HDR) | $(B)
	$(CC) $(OPT) -g $(WARN) $(SRC) firmware/host/main.c -o $@
$(B)/test_units: $(SRC) tests/test_units.c $(HDR) | $(B)
	$(CC) -O1 -g -fsanitize=address,undefined $(WARN) $(SRC) tests/test_units.c -o $@
$(B)/capture_m4.elf: $(SRC) firmware/qemu/main.c firmware/qemu/mps2.ld $(HDR) | $(B)
	$(ARM) $(OPT) $(WARN) -nostdlib -T firmware/qemu/mps2.ld $(SRC) firmware/qemu/main.c -lgcc -Wl,-Map=$(B)/capture_m4.map -o $@
	arm-none-eabi-size $@

test: $(B)/capture_host $(B)/test_units $(B)/capture_m4.elf
	$(B)/test_units
	python3 tests/test_capture.py

clean:
	rm -rf $(B)
.PHONY: all qemu test clean
