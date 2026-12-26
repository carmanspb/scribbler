/* Direct T113 Linux probe. Single non-secure CPU, no OP-TEE or bootloader. */
.syntax unified
.arm
.arch armv7-a
.arch_extension sec
adr r0,vectors
mcr p15,0,r0,c12,c0,1       /* MVBAR */
isb

/* Hand all 256 interrupts to the non-secure kernel. */
ldr r0,=0x03021080          /* GICD_IGROUPR0 */
mvn r1,#0
mov r2,#8
1: str r1,[r0],#4
subs r2,r2,#1
bne 1b
ldr r0,=0x03022004          /* GICC_PMR */
mov r1,#0xff
str r1,[r0]

cps #22                     /* monitor */
mov r0,#0xc00
mcr p15,0,r0,c1,c1,2       /* NSACR: permit VFP */
mov r0,#0x31
mcr p15,0,r0,c1,c1,0       /* SCR: NS, AW, FW */
isb
ldr lr,=0x44000000          /* zImage with appended trees */
mov r0,#0xd3                /* SVC, mask IRQ and FIQ */
msr spsr_cxsf,r0
mov r0,#0
mvn r1,#0
ldr r2,=0x40000100          /* bootloader FDT */
movs pc,lr

.balign 32
vectors:
b .
b .
/* SMC: PSCI_VERSION reports 0.2. All other calls return NOT_SUPPORTED. */
cmp r0,#0x84000000
moveq r0,#2
mvnne r0,#0
movs pc,lr
