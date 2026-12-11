#!/usr/bin/env python3
"""B860AV3.2-T: EL1 conditional boot fix + bootandroid command build hook.

1) arch/arm/lib/bootm.c: with CONFIG_ARMV8_SWITCH_TO_EL1=y the stock code
   routes *every* image through switch_to_el1(), which also drops arm64
   kernels to EL1 (KVM lost).  Keep arm64 on the original direct-EL2 call and
   only use the EL1 trampoline for IH_ARCH_ARM images.
2) cmd/Makefile: build the new bootandroid command unconditionally.

Idempotent.
"""
from pathlib import Path
import sys

BOOTM = Path('arch/arm/lib/bootm.c')
MAKEFILE = Path('cmd/Makefile')
HEADER = Path('include/configs/meson64.h')
MARK = 'B860 EL1 conditional'

HDR_OLD = '#define CONFIG_SYS_MAXARGS\t\t32\n'
HDR_NEW = ('#define CONFIG_SYS_MAXARGS\t\t32\n'
           '#ifndef CONFIG_ARMV8_SWITCH_TO_EL1\n'
           '#define CONFIG_ARMV8_SWITCH_TO_EL1 1\n'
           '#endif\n')

OLD = ('#ifdef CONFIG_ARMV8_SWITCH_TO_EL1\n'
       '\t\tarmv8_switch_to_el2((u64)images->ft_addr, 0, 0, 0,\n'
       '\t\t\t\t    (u64)switch_to_el1, ES_TO_AARCH64);\n'
       '#else\n')

NEW = ('/* B860 EL1 conditional: arm64 must keep booting at EL2 */\n'
       '#ifdef CONFIG_ARMV8_SWITCH_TO_EL1\n'
       '\t\tif (images->os.arch == IH_ARCH_ARM)\n'
       '\t\t\tarmv8_switch_to_el2((u64)images->ft_addr, 0, 0, 0,\n'
       '\t\t\t\t\t    (u64)switch_to_el1, ES_TO_AARCH64);\n'
       '\t\telse\n'
       '\t\t\tarmv8_switch_to_el2((u64)images->ft_addr, 0, 0, 0,\n'
       '\t\t\t\t\t    images->ep, ES_TO_AARCH64);\n'
       '#else\n')

MK_OLD = 'obj-y += boot.o\n'
MK_NEW = 'obj-y += boot.o\nobj-y += b860_android.o\n'


def main():
    for p in (BOOTM, MAKEFILE, HEADER):
        if not p.exists():
            print('ERROR: %s not found' % p, file=sys.stderr)
            return 1

    text = BOOTM.read_text()
    if MARK in text:
        print('bootm.c: EL1 conditional already present')
    else:
        if OLD not in text:
            print('ERROR: bootm.c EL1 block not found', file=sys.stderr)
            return 1
        BOOTM.write_text(text.replace(OLD, NEW, 1))
        print('bootm.c: injected B860 EL1 conditional')

    mk = MAKEFILE.read_text()
    if 'b860_android.o' in mk:
        print('cmd/Makefile: bootandroid already present')
    else:
        if MK_OLD not in mk:
            print('ERROR: cmd/Makefile anchor not found', file=sys.stderr)
            return 1
        MAKEFILE.write_text(mk.replace(MK_OLD, MK_NEW, 1))
        print('cmd/Makefile: added b860_android.o')

    hdr = HEADER.read_text()
    if 'CONFIG_ARMV8_SWITCH_TO_EL1' in hdr:
        print('meson64.h: EL1 switch already defined')
    else:
        if HDR_OLD not in hdr:
            print('ERROR: meson64.h MAXARGS anchor not found', file=sys.stderr)
            return 1
        HEADER.write_text(hdr.replace(HDR_OLD, HDR_NEW, 1))
        print('meson64.h: defined CONFIG_ARMV8_SWITCH_TO_EL1')
    return 0


if __name__ == '__main__':
    sys.exit(main())
