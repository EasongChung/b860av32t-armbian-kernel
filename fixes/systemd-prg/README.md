# 方案 B：systemd 启动时修复（不编译内核）

这是本项目提供的**第二种修复方式**。它与「方案 A：内核补丁」解决同一个问题，
只是把「写 `PRG_ETH0`」这件事从内核搬到了用户态。

| | 方案 A：内核补丁 | 方案 B：本目录 |
|---|---|---|
| 需要编译内核 | 是（GitHub Actions 云编译） | **否** |
| 适用场景 | 长期使用、追求干净 | 应急、想留在 stock 内核、快速验证 |
| 依赖 | 新内核 + `board.dtb` | stock 内核 + `board.dtb` + systemd |
| 每次启动写寄存器 | 驱动在 probe 时写 | oneshot 服务在 NetworkManager 之前写 |
| 固件升级后 | 需重新指向新内核（见主 README） | uEnv/boot.scr 不变则无需改动 |

两者**可以共存**，写了同一个值，幂等，不会冲突。但从「干净」角度只需保留一种。

## 背景

主线 `dwmac-meson8b` 在 RMII 分支只写 `PRG_ETH0` 的 bit11/bit12，
没写 m250 分频（bits 9:7）、REF 输出使能（bit10）和 ADJ 延迟块，
导致 MAC 能完成 DMA 软复位、`ip link up` 也成功，但 **DMA 从不搬数据**
（MMC 计数器全 0，约 5 秒后 TX watchdog 超时）。

厂商值 `0x4BE04` 能修好它。本方案就是在开机早期把这个值写进去。

> 运行时读回通常是 `0x4BA04`：clk 框架随后会清掉 bit10，属正常现象，
> 真正起作用的是 `div=4` 与 ADJ 延迟块。

## 前提条件（重要）

1. **`/boot/ethfix/board.dtb` 必须存在，且 `boot.scr` 把 `FDT` 指向它。**
   该 DTB 做了三件事：`reset-names="none"`、删掉 `phy-handle`、加 `fixed-link{100,full-duplex}`。
   没有这一步，驱动 probe 时会先复位 MAC 并锁死 DMA，写 PRG 也救不回来。
   用 `./make-board-dtb.sh` 从镜像自带的 DTB 生成。

2. `boot.scr` 里需要有类似这一段（本项目部署的 boot.scr 已包含）：

```sh
if test -e ${devtype} ${devnum} /ethfix/board.dtb; then setenv FDT /ethfix/board.dtb; fi
```

3. root 权限，且 `/dev/mem` 可读写。

## 安装

```sh
sudo ./make-board-dtb.sh          # 生成 /boot/ethfix/board.dtb（已存在可跳过）
sudo ./install.sh                 # 装脚本 + 服务，并立即启动
```

`install.sh` 会把：

- `eth-rmii-fix.py` → `/usr/local/sbin/eth-rmii-fix.py`
- `eth-rmii-fix.service` → `/etc/systemd/system/eth-rmii-fix.service`

服务是 `oneshot` + `RemainAfterExit=yes`，并且在 `NetworkManager.service` /
`networking.service` **之前** 执行，保证网卡 up 时寄存器已经写好。

## 验证

```sh
systemctl status eth-rmii-fix.service --no-pager
journalctl -u eth-rmii-fix.service -b --no-pager
# 期望看到：eth-rmii-fix: PRG_ETH0 0x00000000 -> 0x0004be04

ip -br addr show eth0             # 期望拿到 DHCP 地址
ping -c 3 223.5.5.5
```

运行时复查寄存器（读回应为 `0x4ba04`）：

```sh
python3 - <<'EOF'
import mmap, struct
f = open('/dev/mem', 'r+b', buffering=0)
m = mmap.mmap(f.fileno(), 0x1000, access=mmap.ACCESS_WRITE, offset=0xc8834000)
print(hex(struct.unpack_from('<I', m, 0x540)[0]))
EOF
```

## 卸载

```sh
sudo ./uninstall.sh
```

会 `disable --now` 服务并删除脚本与 unit。`/boot/ethfix/board.dtb` 不会被删
（它同时被 boot.scr 引用，删之前请确认）。

## 已知限制

- 每次冷启动依赖 systemd 成功执行；如果服务被 mask 或失败，网卡会回到「能 up 但不通」的状态。
- 服务直接写 `/dev/mem`，需要内核允许（`CONFIG_STRICT_DEVMEM` 未拦截该区域；本项目实测可用）。
- 不解决 DTB 层面的 `reset-names` 问题，只是绕开；换镜像后需要重新部署 `board.dtb` 与 `boot.scr`。
- 长期方案仍是方案 A（内核补丁），把这件事做进驱动里，不再依赖用户态。
