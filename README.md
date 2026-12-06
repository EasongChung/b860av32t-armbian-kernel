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
├── fixes/systemd-prg/              # 方案 B：systemd 开机修复包（不编内核）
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

## 修复方式

本项目提供两种做法，二选一即可（共存也幂等，不会冲突）：

| 方式 | 位置 | 说明 |
|---|---|---|
| 内核补丁（推荐） | `patches/` | 驱动在 `stmmac_dvr_probe()` 之后写入 `PRG_ETH0`，无需用户态介入 |
| systemd 导入包 | `fixes/systemd-prg/` | 不编译内核，开机在任何网络服务之前写 `PRG_ETH0`；详见该目录 `README.md` |

## 许可与风险提示

- 内核补丁按上游 `dwmac-meson8b.c` 的风格编写，但 `amlogic,rmii-mc-val` 是板级
  vendor 属性，**未提交上游**；
- `0x4BE04` 是这块板的厂商值，运行时实际生效为 `0x4ba04`（bit10 被 clk 框架清掉），
  其它板子不应盲目复用；
- 本项目只做编译与打包，刷机风险由使用者自行承担，务必保留可回滚的备份。
