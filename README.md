# b860av32t-ethfix-kernel

Linux **6.12.120-ophub** kernel build with a minimal `dwmac-meson8b` fix for the
ZTE B860AV3.2-T (Amlogic S905L3B / GXLX3, onboard RMII 100M PHY).

## Why

Mainline `dwmac-meson8b.c` only sets `PRG_ETH0` bit 11 / bit 12 for RMII and never
programs the m250 divider (bits 9:7), the REF output gate (bit 10) or the clock
adjustment block (bits 24:13). The vendor bootloader leaves div=0/gate=0, so the MAC
never gets a usable RMII REF clock: DMA reset passes, `ip link up` succeeds, but no
frame is ever transmitted (MMC counters stay 0, TX watchdog fires after 5 s).

Vendor value that makes the port work on this board: `PRG_ETH0 = 0x4BE04`.

## Patch

`patches/0001-net-stmmac-dwmac-meson8b-rmii-mc-val.patch` (+25 lines, 4 hunks):

- new opt-in DT property `amlogic,rmii-mc-val` (default 0 -> whole block skipped,
  no effect on any other board);
- written once **after** `stmmac_dvr_probe()` succeeded, because registering the
  m250 divider/gate in the clock framework rewrites parts of `PRG_ETH0` during probe.

Board DTS needs:

```dts
&ethmac {
    amlogic,rmii-mc-val = <0x4be04>;
};
```

## Build

Trigger manually (Actions -> build-kernel-6.12.120-ophub-ethfix -> Run workflow) or
push to `main`. Runs on GitHub's native `ubuntu-24.04-arm` runner.

Pipeline: vanilla 6.12.120 tarball -> ophub `.config` -> drop BTF only ->
`patch -p1` -> `make Image modules LOCALVERSION=-ophub`.

## Artifacts

Each run uploads, with `REL = 6.12.120-ophub`:

- `vmlinuz-$REL` (`arch/arm64/boot/Image`)
- `modules-$REL.tar.gz` (top-level dir `$REL`)
- `config-$REL`
- `System.map-$REL`

Install on the device (manual, keep a backup):

```sh
cp /boot/vmlinuz-$REL /boot/vmlinuz-$REL.bak
cp vmlinuz-$REL /boot/vmlinuz-$REL
rm -rf /usr/lib/modules/$REL.bak && mv /usr/lib/modules/$REL /usr/lib/modules/$REL.bak
tar -xzf modules-$REL.tar.gz -C /usr/lib/modules
```

Then remove the temporary boot-time workarounds (fixed-link DTB override and the
systemd oneshot writing `PRG_ETH0`) and verify on a cold boot that the driver itself
programs `0xc8834540 == 0x4be04` and eth0 gets DHCP.
