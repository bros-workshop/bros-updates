@ SPDX-License-Identifier: MIT
@ Beacon Run. A self-contained test cartridge with an original header, pixels and sound.
.syntax unified
.cpu arm7tdmi
.arm
.global _start
_start:
    b boot
    .org 0xa0
    .ascii "BEACON RUN  "
#ifdef CLOCK_CART
    @ Use mGBA's built-in hardware profile for 1 Mbit flash and a real-time clock.
    .ascii "BPEEHB"
#else
    .ascii "BR01HB"
#endif
    .byte 0x96
    .org 0xc0
boot:
    mov r8, #0x04000000
    mov r9, #0x06000000
    mov r10, #0x0e000000
    mov r0, #0x400
    orr r0, #3
    strh r0, [r8]
    mov r0, #0x80
    strh r0, [r8, #0x84]
    ldr r0, =0x2277
    strh r0, [r8, #0x80]
    mov r0, #2
    strh r0, [r8, #0x82]
    ldr r0, =sky
    bl background
    ldrb r1, [r10]
    cmp r1, #0x42
    ldreq r0, =0x3fe0
    strheq r0, [r9]
    mov r7, #12
    ldr r0, =0x8700
    bl ping
frame:
    ldrh r0, [r8, #6]
    cmp r0, #160
    bhs frame
wait:
    ldrh r0, [r8, #6]
    cmp r0, #160
    blo wait
    @ Restore the strip behind the ship.
    mov r0, r7
    ldr r1, =sky
    mov r2, #0
    bl strip
    add r0, r8, #0x100
    ldrh r1, [r0, #0x30]
    tst r1, #32
    subeq r7, #1
    tst r1, #16
    addeq r7, #1
    cmp r7, #10
    movlt r7, #10
    cmp r7, #198
    movgt r7, #198
    cmp r7, #189
    blt draw
    tst r1, #1
    beq finish
draw:
    mov r0, r7
    ldr r1, =ship
    mov r2, #1
    bl strip
    b frame
finish:
#ifdef CLOCK_CART
    ldr r2, =0x0e005555
    ldr r3, =0x0e002aaa
    mov r0, #0xaa
    strb r0, [r2]
    mov r0, #0x55
    strb r0, [r3]
    mov r0, #0xa0
    strb r0, [r2]
#endif
    mov r0, #0x42
    strb r0, [r10]
    ldr r0, =0x8780
    bl ping
    ldr r0, =won
    bl background
stay:
    b stay
ping:
    ldr r1, =0xf280
    strh r1, [r8, #0x68]
    strh r0, [r8, #0x6c]
    bx lr
background:
    add r3, r8, #0xd4
    str r0, [r3]
    str r9, [r3, #4]
    ldr r0, =0x84004b00
    str r0, [r3, #8]
    bx lr
strip:
    add r0, r0, #0x4800
    add r0, #48                     @ row 77
    add r3, r9, r0, lsl #1
    cmp r2, #0
    addeq r1, r1, r0, lsl #1
    mov r4, #12
row:
    mov r5, #24
pixel:
    ldrh r6, [r1], #2
    cmp r6, #0
    strhne r6, [r3]
    add r3, #2
    subs r5, #1
    bne pixel
    add r3, #432
    cmp r2, #0
    addeq r1, #432
    subs r4, #1
    bne row
    bx lr
.ltorg
.balign 4
sky: .incbin "sky.bin"
ship: .incbin "ship.bin"
won: .incbin "won.bin"
.org 524287
.byte 0
