# b860av32t-armbian-kernel

给 **中兴 B860AV3.2-T**（Amlogic **S905L3SB**，平台代号 GXLX3）编译的 Armbian 内核
（**6.12.120-ophub**，arm64），内含板载 RMII 百兆网卡修复补丁。

## 背景：为什么需要这个补丁

主线 `dwmac-meson8b.c` 在 RMII 模式下只写 `PRG_ETH0` 的 **bit11**（INVERTED_RMII_CLK）
和 **bit12**（TX_AND_PHY_REF_CLK），完全不碰：

| 位 | 含义 | 主线 | 厂商 | U-Boot 遗留值 |
|---|---|---|---|---|
| `bits[9:7]` | m250 分频 | 不写 | 4 | 0 |
| `bit10` | 该路 REF 时钟输出使能 | 不写 | 1 | 0 |
| `bits[24:13]` | ADJ 延迟块（ENABLE/DELAY/SKEW） | 不写 | 0x25F0 段 | 0 |

结果：MAC 能完成 DMA 软复位、`ip link up` 也返回成功，但 **DMA 从不搬数据**
（MMC 计数器全 0，约 5 秒后 TX watchdog 超时）。把 `PRG_ETH0` 写成厂商完整值
**`0x4BE04`** 后网卡完全正常（ping 15/15、1400B×30 零丢包、29 秒无 watchdog）。

> 实测运行时读回的是 **`0x4BA04`**，不是 `0x4BE04`：驱动写入后，clk 框架会把
> **bit10（REF 输出使能）清掉**，实际生效的是 `m250 div=4 + ADJ 延迟块`。
> 也就是说 **bit10 并不是必需的**——这也解释了早期只写 `0x1E04`（div4+bit10、无 ADJ）
> 为什么仍然不通。

## 补丁

`patches/0001-net-stmmac-dwmac-meson8b-rmii-mc-val.patch`（+25 行，4 个 hunk）：

- 新增 **opt-in** DT 属性 `amlogic,rmii-mc-val`；缺省为 0 时整段跳过，
  **不影响任何其他板子**；
- 写入点在 `stmmac_dvr_probe()` **成功返回之后**。原因：驱动把 `bit10` 与 ADJ 块
  注册成了 clk 框架的 gate/divider，probe 期间会按 RMII 配置重写 PRG；只有在
  probe 返回后再写一次，值才能稳定保留到 open/down/up 全过程。
  注意 probe 之后 clk 框架仍会把 bit10 清掉，**读回 `0x4ba04` 是正常的**，
  div=4 与 ADJ 块保留即可正常工作。

板级 DTS 需要加一行：

```dts
&ethmac {
	amlogic,rmii-mc-val = <0x4be04>;
};
```

补丁对 v6.12.120 的 `drivers/net/ethernet/stmicro/stmmac/dwmac-meson8b.c` 生成，
CI 里用 `patch -p1 --dry-run --fuzz=0` 严格校验，版本漂移会直接失败而不是被 fuzz 掩盖。

## 目录结构

```
b860av32t-armbian-kernel/
├── .github/workflows/build.yml     # arm64 原生 runner 内核构建（workflow_dispatch + push）
├── config-6.12.120-ophub           # 与设备现网一致的 ophub .config（10134 行）
├── patches/                        # 内核补丁（ethfix）
├── README.md                       # 本文件
├── board-artifacts/                # 板级成品件（DTB、二级 U-Boot、校验和）
└── uboot-rebuild/                  # 二级 U-Boot 2020.07 的构建脚本与板级改动
```

### board-artifacts/

| 文件 | 说明 |
|---|---|
| `u-boot-b860-gxlx.bin` | 已编译的二级 U-Boot（GXLX 变体） |
| `u-boot-b860-gxlx.config` | 该 U-Boot 的构建配置 |
| `meson-gxl-s905l3b-b860.dtb` | 板级 DTB |
| `SHA256SUMS.txt` | 上述文件的校验和 |

### uboot-rebuild/

二级 U-Boot 2020.07 的完整重建材料：`Dockerfile`、GitHub Actions workflow、
`b860/` 下的 defconfig、DTS/DTSI、内核补丁与打补丁脚本、镜像校验脚本，以及
`mht-arm32/64-install.sh`。

> 说明：该目录中的 `tv.m3u`、`tv2.m3u`、`tv.txt` 是原分支自带的内容，
> 与本项目的 U-Boot / 内核构建无关，迁移时按原样保留。

## 如何触发构建

1. 打开 <https://github.com/EasongChung/b860av32t-armbian-kernel/actions>；
2. 选择 **build-kernel-6.12.120-ophub-ethfix** → **Run workflow**；
3. 也可以直接 push 到 `main`（推送即触发）。

构建流程：下载 vanilla `linux-6.12.120` → 套用 `config-6.12.120-ophub` →
只关闭 `DEBUG_INFO_BTF` / `DEBUG_INFO_BTF_MODULES` 提速（`CONFIG_MODULES`、
`STMMAC`、`DWMAC_MESON`、`MESON` 全程打印 diff 供核查）→ 严格应用补丁 →
`make Image modules LOCALVERSION=-ophub` → 上传产物。

## 产物清单

每次 run 产出两个 artifact（同一次构建，内容不会不一致）：

| artifact | 内容 | 体积 |
|---|---|---|
| `...-image` | `vmlinuz-6.12.120-ophub` | 约 14 MB（zip），解压 **38,652,416 字节** |
| `...-full` | Image + `config-*` + `System.map-*` + `modules-*.tar.gz` | 约 852 MB |

**关于体积**：`modules.tar.gz` 约 845 MB，原因是 `modules_install` 未加
`INSTALL_MOD_STRIP=1`，`.ko` 里带着完整 DWARF 调试信息；Image 本身只有 37 MB 左右，
与 `CONFIG_DEBUG_INFO` 无关。设备空间紧张时只取 `-image` 即可——补丁改的是**内建**
驱动（`CONFIG_DWMAC_MESON=y`），不涉及导出符号，旧 modules 的 vermagic 不受影响。

## 实测验证结果

以下为新内核在这块板上的实测记录（原样保留）：

| 项 | 结果 |
|---|---|
| `uname -r` | `6.12.120-ophub` |
| dmesg `reset the dma` | **0 次** |
| `PRG_ETH0` 读回 | **`0x4ba04`** |
| eth0 | UP，DHCP `192.168.123.174/24` |
| ping 网关 1400B×30 | 30/30，0% 丢包 |
| ping 223.5.5.5 | 3/3，5.9 ms |
| DNS | 正常 |
| down/up 后再测 | 仍正常，PRG 仍 `0x4ba04` |
| systemd 服务 | `disabled`（已彻底移除依赖） |

## 部署到设备

> 以下操作在设备上手动执行。推荐方式不会改动原内核，回滚成本最低。

### 推荐：旁路内核，原内核完全不动

把新内核放到独立目录，用 `/boot/uEnv.txt` 的 `LINUX=` 指向它：

```sh
mkdir -p /boot/ethfix
cp vmlinuz-6.12.120-ophub /boot/ethfix/vmlinuz-ethfix
sync
```

编辑 `/boot/uEnv.txt`，把 `LINUX=` 指向新文件：

```ini
LINUX=/ethfix/vmlinuz-ethfix
```

重启生效。**回滚只需把 `LINUX=` 改回 `/vmlinuz-6.12.120-ophub`**：原内核与
`/usr/lib/modules/6.12.120-ophub` 一个字节都没动；U 盘拔下来插到 PC 上就能改。

### 备选：直接覆盖原内核

```sh
cp /boot/vmlinuz-6.12.120-ophub /boot/vmlinuz-6.12.120-ophub.bak
cp vmlinuz-6.12.120-ophub /boot/vmlinuz-6.12.120-ophub
sync
```

失败时用 `.bak` 覆盖回去。

### 部署后确认

先移除之前的临时绕过手段（`fixed-link` DTB 覆盖、写 `PRG_ETH0` 的 systemd oneshot），
冷启动后确认：

```sh
devmem 0xc8834540 32          # 期望 0x4ba04（驱动写 0x4be04，bit10 被 clk 框架清掉）
ip -br addr show eth0          # 期望拿到 DHCP 地址
ping -c 3 223.5.5.5
```

`0x4ba04` 属正常状态：div=4 与 ADJ 延迟块保留，bit10 被清不影响功能，实测网卡工作正常。

## 迁移说明

`board-artifacts/` 与 `uboot-rebuild/` 两个目录于 **2026-12-06** 从
`EasongChung/cdn` 仓库迁移而来，原地址：

- `board-artifacts/` ← <https://github.com/EasongChung/cdn/tree/b860-artifacts>
- `uboot-rebuild/` ← <https://github.com/EasongChung/cdn/tree/b860-uboot-rebuild>

迁移时两个分支合计约 **0.84 MB / 23 个文件**（最大单文件 630 KB，远低于 GitHub
单文件 100 MB 限制），内容原样保留，未做任何改写。原 `cdn` 分支保留不动。

## 许可与风险提示

- 内核补丁按上游 `dwmac-meson8b.c` 的风格编写，但 `amlogic,rmii-mc-val` 是板级
  vendor 属性，**未提交上游**；
- `0x4BE04` 是这块板的厂商值，运行时实际生效为 `0x4ba04`（bit10 被 clk 框架清掉），
  其它板子不应盲目复用；
- 本项目只做编译与打包，刷机风险由使用者自行承担，务必保留可回滚的备份。
