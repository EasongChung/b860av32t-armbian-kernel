#!/usr/bin/env python3
"""B860AV3.2-T: build hook for the bootandroid command and AArch32 boot fix.

1) cmd/Makefile: build cmd/b860_android.o.
2) arch/arm/cpu/armv8/transition.S: replace U-Boot's WEAK no-op
   armv8_el2_to_aarch32 (a bare 'ret') with a real, non-returning transition
   to AArch32 HYP mode.  The stock boot_jump_linux() #else branch already
   passes r0=0 / r1=machid / r2=fdt and x4=kernel entry; we must not touch
   x0-x2, and we must never return into 'br x4' in AArch64.

CONFIG_ARMV8_SWITCH_TO_EL1 is deliberately NOT enabled: that route replaces
the kernel entry with the switch_to_el1 trampoline and drops arm64 kernels
to EL1.  Stock bootm.c is left untouched.

Idempotent.
"""
from pathlib import Path
import sys

MAKEFILE = Path('cmd/Makefile')
TRANS = Path('arch/arm/cpu/armv8/transition.S')
MARK = 'B860 AArch32 HYP entry'

MK_OLD = 'obj-y += boot.o\n'
MK_NEW = 'obj-y += boot.o\nobj-y += b860_android.o\n'

TRANS_OLD = ('.pushsection .text.armv8_el2_to_aarch32, "ax"\n'
             'WEAK(armv8_el2_to_aarch32)\n'
             '\tret\n'
             'ENDPROC(armv8_el2_to_aarch32)\n'
             '.popsection\n')

TRANS_NEW = (
    '.pushsection .text.armv8_el2_to_aarch32, "ax"\n'
    '/* B860 AArch32 HYP entry: never returns, r0/r1/r2 untouched */\n'
    'ENTRY(armv8_el2_to_aarch32)\n'
    '\tmov\tx6, x4\n'
    '\tldr\tx4, =(SPSR_EL_END_LE | SPSR_EL_ASYN_MASK | SPSR_EL_IRQ_MASK | SPSR_EL_FIQ_MASK | SPSR_EL_T_A32 | SPSR_EL_M_AARCH32 | SPSR_EL_M_HYP)\n'
    '\tmsr\tspsr_el2, x4\n'
    '\tmsr\telr_el2, x6\n'
    '\tmsr\thcr_el2, xzr\t\t/* RW=0: lower levels are AArch32 */\n'
    '\tdsb\tsy\n'
    '\tisb\n'
    '\teret\n'
    'ENDPROC(armv8_el2_to_aarch32)\n'
    '.popsection\n'
)


def main():
    for p in (MAKEFILE, TRANS):
        if not p.exists():
            print('ERROR: %s not found' % p, file=sys.stderr)
            return 1

    mk = MAKEFILE.read_text()
    if 'b860_android.o' in mk:
        print('cmd/Makefile: bootandroid already present')
    else:
        if MK_OLD not in mk:
            print('ERROR: cmd/Makefile anchor not found', file=sys.stderr)
            return 1
        MAKEFILE.write_text(mk.replace(MK_OLD, MK_NEW, 1))
        print('cmd/Makefile: added b860_android.o')

    tr = TRANS.read_text()
    if MARK in tr:
        print('transition.S: AArch32 HYP entry already present')
    else:
        if TRANS_OLD not in tr:
            print('ERROR: transition.S WEAK block not found', file=sys.stderr)
            return 1
        TRANS.write_text(tr.replace(TRANS_OLD, TRANS_NEW, 1))
        print('transition.S: installed strong AArch32 HYP entry')
    return 0


if __name__ == '__main__':
    sys.exit(main())
