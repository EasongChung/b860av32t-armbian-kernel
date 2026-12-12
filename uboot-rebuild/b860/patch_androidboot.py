#!/usr/bin/env python3
"""B860AV3.2-T: build hook for the bootandroid command and AArch32 boot fix.

1) cmd/Makefile: build cmd/b860_android.o.
   Top-level Makefile: report version 2026.12 instead of 2020.07.
2) arch/arm/cpu/armv8/transition.S: replace U-Boot's WEAK no-op
   armv8_el2_to_aarch32 (a bare 'ret') with the Amlogic vendor sequence from
   android-tv-11.0.0_r1 a32_kernel_pre_entry.S.  The stock boot_jump_linux()
   #else branch passes x0=0 / x1=machid / x2=fdt / x4=kernel entry and calls
   bl armv8_el2_to_aarch32; we save the three arguments, reproduce the vendor
   EL2/EL1 setup, set SPSR_EL2=0x1d3 (AArch32 SVC + DAIF) and eret straight
   into the kernel.  Never return: the following "br x4" would run in AArch64.

CONFIG_ARMV8_SWITCH_TO_EL1 is deliberately NOT enabled: that route replaces
the kernel entry with the switch_to_el1 trampoline and drops arm64 kernels
to EL1.  Stock bootm.c is left untouched.

Idempotent.
"""
from pathlib import Path
import sys

MAKEFILE = Path('cmd/Makefile')
TRANS = Path('arch/arm/cpu/armv8/transition.S')
TOPMK = Path('Makefile')
MARK = 'B860 AArch32 HYP entry'

# U-Boot builds UBOOTVERSION as VERSION.PATCHLEVEL[.SUBLEVEL]; a non-empty
# SUBLEVEL (even 0) would print 2026.12.0, so keep it empty for 2026.12.
VER_OLD = 'VERSION = 2020\nPATCHLEVEL = 07\nSUBLEVEL =\nEXTRAVERSION =\n'
VER_NEW = 'VERSION = 2026\nPATCHLEVEL = 12\nSUBLEVEL =\nEXTRAVERSION =\n'

MK_OLD = 'obj-y += boot.o\n'
MK_NEW = 'obj-y += boot.o\nobj-y += b860_android.o\n'

TRANS_OLD = ('.pushsection .text.armv8_el2_to_aarch32, "ax"\n'
             'WEAK(armv8_el2_to_aarch32)\n'
             '\tret\n'
             'ENDPROC(armv8_el2_to_aarch32)\n'
             '.popsection\n')

TRANS_NEW = (
    '.pushsection .text.armv8_el2_to_aarch32, "ax"\n'
    '/* B860 AArch32 HYP entry: Amlogic vendor sequence, never returns */\n'
    'ENTRY(armv8_el2_to_aarch32)\n'
    '\tmov\tx20, x4\t\t\t/* kernel entry */\n'
    '\tmov\tx21, x1\t\t\t/* machid */\n'
    '\tmov\tx22, x2\t\t\t/* dtb */\n'
    '\tmrs\tx0, sctlr_el2\n'
    '\tbic\tx0, x0, #(1 << 25)\n'
    '\tmsr\tsctlr_el2, x0\n'
    '\tmov\tx0, #0x0878\n'
    '\tmovk\tx0, #0x00c5, lsl #16\n'
    '\tmsr\tsctlr_el1, x0\n'
    '\tmrs\tx0, cnthctl_el2\n'
    '\torr\tx0, x0, #3\n'
    '\tmsr\tcnthctl_el2, x0\n'
    '\tmsr\tcntvoff_el2, xzr\n'
    '\tmov\tx0, #0\t\t\t/* HCR_EL2.RW = 0 */\n'
    '\tmsr\thcr_el2, x0\n'
    '\tisb\n'
    '\tmov\tx0, #0x1d3\t\t\t/* AArch32 SVC + DAIF */\n'
    '\tmsr\tspsr_el2, x0\n'
    '\tmsr\telr_el2, x20\n'
    '\tmov\tx0, #0\n'
    '\tmov\tx1, x21\n'
    '\tmov\tx2, x22\n'
    '\teret\n'
    'ENDPROC(armv8_el2_to_aarch32)\n'
    '.popsection\n'
)


def main():
    for p in (MAKEFILE, TRANS, TOPMK):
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

    top = TOPMK.read_text()
    if 'VERSION = 2026' in top:
        print('Makefile: version already 2026.12')
    else:
        if VER_OLD not in top:
            print('ERROR: top-level Makefile version block not found', file=sys.stderr)
            return 1
        TOPMK.write_text(top.replace(VER_OLD, VER_NEW, 1))
        print('Makefile: version set to 2026.12')
    return 0


if __name__ == '__main__':
    sys.exit(main())
