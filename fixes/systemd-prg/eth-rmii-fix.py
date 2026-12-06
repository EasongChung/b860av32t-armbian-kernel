#!/usr/bin/env python3
# Meson GXLX3 (S905L3SB) RMII reference clock fix.
#
# Mainline dwmac-meson8b only programs PRG_ETH0 bits 11/12 in the RMII branch,
# leaving the m250 divider (bits 9:7 = 0) and the clock adjustment block
# (bits 24:13) untouched.  The vendor value used by Android/U-Boot is 0x4BE04
# (div=4 + bit10 + bit11 + bit12 + ADJ_ENABLE + ADJ_DELAY=9 + bit15/18).
# Without it the MAC can DMA-reset but never moves frames.
#
# Note: the kernel clears bit 10 later (clk framework owns that gate), so the
# value read back at runtime is 0x4BA04.  That is expected and harmless --
# what actually matters is div=4 plus the ADJ block.
#
# Registers (GXL):
#   PRG_ETH0 = 0xc8834540
import mmap
import struct
import sys

BASE = 0xC8834000
OFF = 0x540
VALUE = 0x4BE04


def main():
    try:
        with open("/dev/mem", "r+b", buffering=0) as f:
            m = mmap.mmap(f.fileno(), 0x1000, access=mmap.ACCESS_WRITE, offset=BASE)
            before = struct.unpack_from("<I", m, OFF)[0]
            if before != VALUE:
                struct.pack_into("<I", m, OFF, VALUE)
            after = struct.unpack_from("<I", m, OFF)[0]
            m.close()
    except Exception as exc:  # noqa: BLE001
        print("eth-rmii-fix: failed: %s" % exc, file=sys.stderr)
        return 1

    print("eth-rmii-fix: PRG_ETH0 %#010x -> %#010x" % (before, after))
    if after != VALUE:
        print("eth-rmii-fix: readback mismatch, expected %#010x" % VALUE, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
