#!/usr/bin/env python3
"""B860AV3.2-T: runtime FDT / PRG_ETH0 fix for the internal RMII PHY.

Injected into arch/arm/mach-meson/board-common.c, replacing the weak
meson_ft_board_setup() body.  ft_board_setup() in the same file is called from
common/image-fdt.c for both booti and bootm, so this fixup is applied to the
DTB actually handed to the kernel, regardless of which script loaded it.

Why each step:
  1. Strip amlogic,*-dwmac compatibles so dwmac-generic.c binds instead of
     dwmac-meson8b.c.  The Amlogic glue does read-modify-write on PRG_ETH0 at
     probe (clears ADJ bits 13/15/18), turning Android's 0x4BE04 into 0x1E04.
  2. Drop reset-names: stmmac_dvr_probe() then skips its
     reset_control_assert()/deassert() pair, which locks this SoC's DMA FSM.
  3. Keep phy-mode=rmii; U-Boot has already brought the internal PHY up.
  4. Write PRG_ETH0 = 0x4BE04 (the Android private-init value).

Idempotent: re-running on an already patched tree is a no-op.
"""
from pathlib import Path
import sys

SRC = Path('arch/arm/mach-meson/board-common.c')
MARK = 'B860 ETHFIX BEGIN'

INC_ORIG = '#include <common.h>\n'
INC_NEW = '#include <common.h>\n#include <asm/io.h>\n#include <linux/string.h>\n'

WEAK_ORIG = """__weak int meson_ft_board_setup(void *blob, bd_t *bd)
{
	return 0;
}
"""

HELPER = r'''/* --- B860 ETHFIX BEGIN --- */
/*
 * B860AV3.2-T internal PHY (PHY address 8) fixup.  Applied to the flat device
 * tree which booti/bootm will pass to the kernel.  U-Boot has already
 * programmed PRG_ETH0 and brought the PHY up; we only have to make sure the
 * kernel does not undo either.
 */
#define B860_ETH_NODE		"/soc/ethernet@c9410000"
#define B860_PRG_ETH0		0xc8834540UL
#define B860_RMII_MC_VAL	0x4BE04UL

__weak int meson_ft_board_setup(void *blob, bd_t *bd)
{
	const char *compat, *mode;
	char buf[256];
	int node, len, off, pos;

	node = fdt_path_offset(blob, B860_ETH_NODE);
	if (node < 0) {
		printf("B860-ETHFIX: ethernet node not found (%d)\n", node);
		return 0;
	}

	/* 1) Keep only snps,* compatibles: dwmac-generic.c binds and does not
	 *    touch PRG_ETH0, unlike the Amlogic glue driver. */
	compat = fdt_getprop(blob, node, "compatible", &len);
	if (compat && len > 0 && len < (int)sizeof(buf)) {
		pos = 0;
		for (off = 0; off < len; ) {
			const char *s = compat + off;
			int slen = strlen(s) + 1;

			if (strncmp(s, "amlogic,", 8) &&
			    strstr(s, "-dwmac") == NULL) {
				memcpy(buf + pos, s, slen);
				pos += slen;
			}
			off += slen;
		}
		if (pos == 0) {
			printf("B860-ETHFIX: no generic compatible left\n");
			return -EINVAL;
		}
		memset(buf + pos, 0, len - pos);
		fdt_setprop_inplace(blob, node, "compatible", buf, len);
	}

	/* 2) No reset-names -> devm_reset_control_get_optional(dev,
	 *    "stmmaceth") returns NULL -> no assert/deassert of ETH reset. */
	fdt_delprop(blob, node, "reset-names");

	/* 3) RMII is what the PHY and PRG_ETH0 are configured for. */
	mode = fdt_getprop(blob, node, "phy-mode", NULL);
	if (!mode || strcmp(mode, "rmii")) {
		if (!mode) {
			printf("B860-ETHFIX: phy-mode missing\n");
			return -EINVAL;
		}
		fdt_setprop_inplace(blob, node, "phy-mode", "rmii", 5);
	}

	/* 4) Android private init value, preserved through Linux probe. */
	writel(B860_RMII_MC_VAL, (void __iomem *)B860_PRG_ETH0);

	printf("B860-ETHFIX applied: PRG_ETH0=%08x, snps-only compatible\n",
	       (unsigned int)B860_RMII_MC_VAL);
	return 0;
}
/* --- B860 ETHFIX END --- */

'''


def main() -> int:
    if not SRC.exists():
        print('ERROR: %s not found' % SRC, file=sys.stderr)
        return 1

    text = SRC.read_text()
    if MARK in text:
        print('board-common.c: B860 ethfix already present')
        return 0

    if WEAK_ORIG not in text:
        print('ERROR: meson_ft_board_setup weak body not found', file=sys.stderr)
        return 1

    if INC_ORIG not in text:
        print('ERROR: #include <common.h> anchor not found', file=sys.stderr)
        return 1

    text = text.replace(INC_ORIG, INC_NEW, 1)
    text = text.replace(WEAK_ORIG, HELPER, 1)
    SRC.write_text(text)
    print('board-common.c: injected B860 ETHFIX')
    return 0


if __name__ == '__main__':
    sys.exit(main())
