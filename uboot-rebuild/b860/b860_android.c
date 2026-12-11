// SPDX-License-Identifier: GPL-2.0+
/*
 * B860AV3.2-T: boot the 32-bit Android kernel directly from the eMMC boot
 * partition.  No environment writes, no reset on failure.
 *
 * The Android boot partition holds a legacy uImage kernel, a raw gzip-cpio
 * ramdisk and a gzip-compressed Amlogic aml_dtb container.  We hand all three
 * to the common bootm machinery so the existing board FDT fixup (ethfix) and
 * the AArch32 EL1 transition still run.
 */
#include <common.h>
#include <command.h>
#include <env.h>
#include <image.h>
#include <bootm.h>
#include <gzip.h>
#include <blk.h>
#include <lmb.h>
#include <fdt_support.h>
#include <linux/libfdt.h>
#include <linux/string.h>
#include <asm/byteorder.h>

DECLARE_GLOBAL_DATA_PTR;

#define B860_BUF_HDR	0x2000000UL
#define B860_BUF_KER	0x2100000UL
#define B860_BUF_RD	0x4000000UL
#define B860_BUF_SEC	0x6000000UL
#define B860_BUF_DTB	0x6100000UL
#define B860_BUF_ENV	0x6200000UL
#define B860_BUF_ARGS	0x6300000UL
#define B860_BUF_FDT	0x6400000UL
#define B860_DTB_CAP	0x100000UL
#define B860_FDT_CAP	0x100000UL
#define B860_FDT_PAD	0x2000UL
#define B860_ARGS_CAP	0x2000UL
#define B860_ENV_LBA	0x1f7000UL
#define B860_ENV_BLKS	0x80UL

/* Measured bootargs from the stock vendor environment (738 bytes). */
static const char b860_default_args[] =
	"rootfstype=ramfs init=/init console=ttyS0,115200 no_console_suspend "
	"earlyprintk=aml-uart,0xc81004c0 ramoops.pstore_en=1 "
	"ramoops.record_size=0x8000 ramoops.console_size=0x4000 "
	"use_cma_first=1 androidboot.selinux=permissive cuva_enable=0 "
	"hdr_policy=1 frac_rate_policy=0 vout=576cvbs,enable "
	"hdmimode=1080p50hz cvbsmode=576cvbs hdmitx=,444,8bit cvbsdrv=0 "
	"androidboot.firstboot=0 jtag=disable androidboot.hardware=amlogic "
	"androidboot.boardid=9 defendkey=0x08300000,0x100000 COMControlFlag=0 "
	"hdcp_process=0 ui_mode=1080p CTSEnable=0 market=65,3 "
	"ProductID=DB561300004721102410D80AE6C3510F BootVideoCtrl=0 "
	"ServiceType=0 SubMarket=0 mac=D8:0A:E6:C3:51:0F loglevel=0 "
	"keyshield=1 boardtype=9 boot_revision=V856307 "
	"logo=osd0,loaded,0x3d800000,576cvbs "
	"androidboot.vbmeta.device_state=unlocked "
	"androidboot.verifiedbootstate=orange androidboot.flash.locked=0";

/* Appended to any bootargs coming from env or the on-disk env image. */
static const char b860_vbmeta_args[] =
	" androidboot.vbmeta.device_state=unlocked "
	"androidboot.verifiedbootstate=orange androidboot.flash.locked=0";

struct b860_android_hdr {
	u8 magic[8];
	u32 kernel_size;
	u32 kernel_addr;
	u32 ramdisk_size;
	u32 ramdisk_addr;
	u32 second_size;
	u32 second_addr;
	u32 tags_addr;
	u32 page_size;
};

struct b860_aml_entry {
	u8 name[48];
	u32 offset;
	u32 size;
};

static struct blk_desc *b860_desc;

static void b860_copy(char *dst, const char *src, size_t cap)
{
	size_t n = strlen(src);

	if (n >= cap)
		n = cap - 1;
	memcpy(dst, src, n);
	dst[n] = 0;
}

static ulong b860_hexenv(const char *name, ulong def)
{
	const char *s = env_get(name);

	if (!s || !*s)
		return def;
	return simple_strtoul(s, NULL, 16);
}

/* Parse bootargs/initargs/storeargs out of the on-disk vendor env image. */
static const char *b860_env_args(void)
{
	char *buf = (char *)B860_BUF_ENV;
	char *args = (char *)B860_BUF_ARGS;
	char *p, *end, *v;
	const char *a = NULL, *in = NULL, *st = NULL;
	size_t len;

	if (blk_dread(b860_desc, B860_ENV_LBA, B860_ENV_BLKS, buf) != B860_ENV_BLKS)
		return NULL;

	end = buf + (B860_ENV_BLKS * 512);
	for (p = buf + 4; p < end && *p; ) {
		v = strchr(p, '=');
		if (v) {
			if (!strncmp(p, "bootargs=", 9))
				a = v + 1;
			else if (!strncmp(p, "initargs=", 9))
				in = v + 1;
			else if (!strncmp(p, "storeargs=", 10))
				st = v + 1;
		}
		p += strlen(p) + 1;
	}

	if (a && *a) {
		b860_copy(args, a, B860_ARGS_CAP);
		return args;
	}
	len = 0;
	if (in && *in) {
		b860_copy(args, in, B860_ARGS_CAP);
		len = strlen(args);
	}
	if (st && *st && len + 2 < B860_ARGS_CAP) {
		if (len)
			args[len++] = ' ';
		b860_copy(args + len, st, B860_ARGS_CAP - len);
	}
	return len ? args : NULL;
}

#define B860_ERR(r) do { printf("B860-ANDROID-ERR %s\n", r); return CMD_RET_FAILURE; } while (0)

static int do_bootandroid(struct cmd_tbl *cmdtp, int flag, int argc,
			  char *const argv[])
{
	struct b860_android_hdr *ah = (void *)B860_BUF_HDR;
	image_header_t *ih = (void *)B860_BUF_KER;
	struct b860_aml_entry *e;
	const char *dev = env_get("android_dev");
	const char *dtname = env_get("aml_dt");
	const char *idxstr = env_get("android_dt_idx");
	const char *ba;
	void *fdt, *src;
	ulong lba, page, ksz, rsz, ssz, koff, roff, soff, kblk, rblk, sblk;
	ulong kload, kentry, idx, i, cnt, off, sz;
	unsigned long dlen = 0;
	int chosen;

	printf("B860-ANDROID-START\n");
	memset(&images, 0, sizeof(images));

	if (!dev || !*dev)
		dev = "1";
	if (blk_get_device_by_str("mmc", dev, &b860_desc) < 0)
		B860_ERR("mmc dev");
	lba = b860_hexenv("android_lba", 0x260000UL);

	if (blk_dread(b860_desc, lba, 4, ah) != 4)
		B860_ERR("header read");
	if (memcmp(ah->magic, "ANDROID!", 8))
		B860_ERR("header magic");

	page = le32_to_cpu(ah->page_size);
	ksz = le32_to_cpu(ah->kernel_size);
	rsz = le32_to_cpu(ah->ramdisk_size);
	ssz = le32_to_cpu(ah->second_size);
	if (!page || (page & 511) || !ksz || !rsz || !ssz)
		B860_ERR("bad header sizes");

	koff = page;
	roff = koff + ALIGN(ksz, page);
	soff = roff + ALIGN(rsz, page);
	kblk = ALIGN(ksz, 512) / 512;
	rblk = ALIGN(rsz, 512) / 512;
	sblk = ALIGN(ssz, 512) / 512;

	if (blk_dread(b860_desc, lba + koff / 512, kblk, (void *)B860_BUF_KER) != kblk)
		B860_ERR("kernel read");
	if (blk_dread(b860_desc, lba + roff / 512, rblk, (void *)B860_BUF_RD) != rblk)
		B860_ERR("ramdisk read");
	if (blk_dread(b860_desc, lba + soff / 512, sblk, (void *)B860_BUF_SEC) != sblk)
		B860_ERR("second read");

	if (image_get_magic(ih) != IH_MAGIC)
		B860_ERR("uImage magic");
	if (image_get_size(ih) > ksz - sizeof(image_header_t))
		B860_ERR("uImage size");
	kload = image_get_load(ih);
	kentry = image_get_ep(ih);
	memmove((void *)kload, (void *)(B860_BUF_KER + sizeof(image_header_t)),
		image_get_size(ih));

	/* gunzip() treats *lenp as the INPUT length; never pass stack garbage. */
	dlen = sblk * 512;
	if (gunzip((void *)B860_BUF_DTB, B860_DTB_CAP,
		   (unsigned char *)B860_BUF_SEC, &dlen))
		B860_ERR("second gunzip");
	{
		u8 *aml = (u8 *)B860_BUF_DTB;

		if (memcmp(aml, "AML_", 4))
			B860_ERR("AML magic");
		cnt = le32_to_cpu(*(u32 *)(aml + 8));
		if (cnt < 2 || cnt > 16)
			B860_ERR("AML count");

		idx = cnt - 2;	/* this board: idx 7 of 9 */
		if (idxstr && *idxstr)
			idx = simple_strtoul(idxstr, NULL, 16);
		else if (dtname && *dtname && !strcmp(dtname, "gxlx3_az201_2g"))
			idx = cnt - 2;
		if (idx >= cnt)
			B860_ERR("AML idx");

		e = (struct b860_aml_entry *)(aml + 12 + idx * 56);
		off = le32_to_cpu(e->offset);
		sz = le32_to_cpu(e->size);
		src = aml + off;
		if (fdt_check_header(src))
			B860_ERR("fdt:header");
		sz = fdt_totalsize(src);
		if (sz + B860_FDT_PAD > B860_FDT_CAP)
			B860_ERR("fdt:capacity");
		/* Android dtb is tightly packed (free=0); expand into a scratch
		 * buffer before adding /chosen/bootargs. */
		if (fdt_open_into(src, (void *)B860_BUF_FDT, sz + B860_FDT_PAD))
			B860_ERR("fdt:open_into");
		fdt = (void *)B860_BUF_FDT;
		sz = fdt_totalsize(fdt);
		printf("B860-ANDROID-DTB idx=%d size=%d name=%s\n",
		       (int)idx, (int)sz, e->name);
	}

	ba = env_get("bootargs");
	if (!ba || !*ba)
		ba = b860_env_args();
	if (!ba || !*ba)
		ba = b860_default_args;
	if (ba != b860_default_args) {
		char *argsbuf = (char *)B860_BUF_ARGS;

		if (strlen(ba) + strlen(b860_vbmeta_args) + 1 >= B860_ARGS_CAP)
			B860_ERR("bootargs overflow");
		if (ba == argsbuf)
			strcat(argsbuf, b860_vbmeta_args);
		else {
			strcpy(argsbuf, ba);
			strcat(argsbuf, b860_vbmeta_args);
		}
		ba = argsbuf;
	}
	chosen = fdt_path_offset(fdt, "/chosen");
	if (chosen < 0)
		chosen = fdt_add_subnode(fdt, 0, "chosen");
	if (chosen < 0)
		B860_ERR("fdt:chosen");
	if (fdt_setprop(fdt, chosen, "bootargs", ba, strlen(ba) + 1))
		B860_ERR("fdt:bootargs");
	printf("B860-ANDROID-BOOTARGS %s\n", ba);

	images.ep = kentry;
	images.os.os = IH_OS_LINUX;
	images.os.arch = IH_ARCH_ARM;
	images.os.type = IH_TYPE_KERNEL;
	images.rd_start = B860_BUF_RD;
	images.rd_end = B860_BUF_RD + rsz;
	images.initrd_start = B860_BUF_RD;
	images.initrd_end = B860_BUF_RD + rsz;
	images.ft_addr = fdt;
	images.ft_len = sz;
	images.verify = 0;
	/* Amlogic vendor machid passed as r1 to the 32-bit kernel. */
	gd->bd->bi_arch_number = 0xf81;
	/* Keep DTB and ramdisk below 256 MB and leave the ramdisk where we put it.
	 * Must precede env_get_bootm_low()/boot_ramdisk_high() below. */
	env_set("bootm_low", "0");
	env_set("bootm_mapsize", "0x10000000");
	env_set("initrd_high", "no");
	/* bootm_start() normally does this; we skip BOOTM_STATE_START so the
	 * scratch DTB relocation would otherwise have no LMB memory range. */
	lmb_init_and_reserve_range(&images.lmb,
				   (phys_addr_t)env_get_bootm_low(),
				   env_get_bootm_size(), NULL);

	return do_bootm_states(cmdtp, flag, argc, argv,
			       BOOTM_STATE_OS_PREP | BOOTM_STATE_OS_GO,
			       &images, 1);
}

U_BOOT_CMD(
	bootandroid, 1, 0, do_bootandroid,
	"boot Android from eMMC boot partition",
	""
);
