#!/usr/bin/env python3
"""Compile Ath12kWifi (Linux 7.0 ath12k + MHI + QRTR + mac80211 + cfg80211) on Linux/WSL2
for OnePlus Pad 3 Pro (OPD2513 / SM8850P) Peach WCN786x (0x110e) -> libAth12kWifi.a.
"""
import hashlib
import json
import shlex
import shutil
import subprocess
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

def _find_tool(name: str, *fallbacks: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    for fb in fallbacks:
        if Path(fb).is_file():
            return fb
    raise SystemExit(f'FATAL: missing required tool {name}')

CLANG = (os.environ.get('CROSS_CLANG') if os.environ.get('CROSS_CLANG') and Path(os.environ['CROSS_CLANG']).is_file() else '/opt/unixnu-linux/llvm/bin/clang' if Path('/opt/unixnu-linux/llvm/bin/clang').is_file() else _find_tool('clang'))
LLVM_NM = _find_tool('llvm-nm', '/usr/bin/llvm-nm', '/opt/unixnu-linux/llvm/bin/llvm-nm')
LLVM_OBJCOPY = _find_tool('llvm-objcopy', '/usr/bin/llvm-objcopy', '/opt/unixnu-linux/llvm/bin/llvm-objcopy')
AR = _find_tool('ar', '/opt/unixnu-linux/CommandLineTools/usr/bin/ar')



def patch_peach_pci(MODULE: Path, WORK: Path):
    """Patch generated out/ath12k-src/wifi7/pci.c (never deps/linux!) to match Peach 0x110e as QCC2072_HW10."""
    # reg.c: on WCN7860 Peach firmware sends reg info events for phy_id 0 and phy_id 1 while num_radios=1
    # and num_rxdma_per_pdev=1; upstream returns FALLBACK for pdev_idx=1 which triggers WARN_ON and a
    # firmware reg-domain fallback. Return DROP for non-primary pdev so phy0 default regd stays intact.
    reg_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/reg.c'
    reg_dst = WORK / 'ath12k-src/reg.c'
    rs = reg_orig.read_text()
    if 'peach phy1 reg DROP' not in rs:
        old_reg_fb = "\t\tif (ab->hw_params->single_pdev_only &&\n\t\t    pdev_idx < ab->hw_params->num_rxdma_per_pdev)\n\t\t\treturn ATH12K_REG_STATUS_DROP;\n\t\telse\n\t\t\treturn ATH12K_REG_STATUS_FALLBACK;"
        new_reg_fb = "\t\tif (ab->hw_params->single_pdev_only &&\n\t\t    pdev_idx < ab->hw_params->num_rxdma_per_pdev)\n\t\t\treturn ATH12K_REG_STATUS_DROP;\n\t\telse { /* peach phy1 reg DROP: ignore non-primary phy in single-pdev mode */\n\t\t\treturn ATH12K_REG_STATUS_DROP;\n\t\t}"
        assert rs.count(old_reg_fb) == 1, f'reg.c anchor count={rs.count(old_reg_fb)}'
        rs = rs.replace(old_reg_fb, new_reg_fb, 1)
        if reg_dst.is_symlink() or reg_dst.exists():
            reg_dst.unlink()
        reg_dst.write_text(rs)
        print('Applied Peach phy1 regulatory DROP fix to reg.c', flush=True)
    orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/wifi7/pci.c'
    dst = WORK / 'ath12k-src/wifi7/pci.c'
    s = orig.read_text()
    if 'PEACH_DEVICE_ID' not in s:
        s = s.replace(
            '#define QCC2072_DEVICE_ID\t\t0x1112',
            '#define QCC2072_DEVICE_ID\t\t0x1112\n#define PEACH_DEVICE_ID\t\t\t0x110e',
            1,
        )
        s = s.replace(
            '{ PCI_VDEVICE(QCOM, QCC2072_DEVICE_ID) },',
            '{ PCI_VDEVICE(QCOM, QCC2072_DEVICE_ID) },\n\t{ PCI_VDEVICE(QCOM, PEACH_DEVICE_ID) },',
            1,
        )
        s = s.replace(
            'case QCC2072_DEVICE_ID:',
            'case QCC2072_DEVICE_ID:\n\tcase PEACH_DEVICE_ID:',
            1,
        )
    if dst.is_symlink() or dst.exists():
        dst.unlink()
    dst.write_text(s)
    # Also ensure qcc2072_hw_params has rfkill_pin=0 and idle_ps=false (never mutate deps/linux!)
    hw_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/wifi7/hw.c'
    hw_dst = WORK / 'ath12k-src/wifi7/hw.c'
    hw_s = hw_orig.read_text()
    hw_s = hw_s.replace('.rfkill_pin = 48,', '.rfkill_pin = 0,')
    idx_qcc = hw_s.find('"qcc2072 hw1.0"')
    if idx_qcc > 0:
        qcc_tail = hw_s[idx_qcc:]
        qcc_tail = qcc_tail.replace('.idle_ps = true,', '.idle_ps = false,', 1)
        qcc_tail = qcc_tail.replace('.supports_suspend = true,', '.supports_suspend = false,', 1)
        qcc_tail = qcc_tail.replace('.supports_sta_ps = true,', '.supports_sta_ps = false,', 1)
        qcc_tail = qcc_tail.replace('.supports_aspm = true,', '.supports_aspm = false,', 1)
        qcc_tail = qcc_tail.replace('.num_rxdma_per_pdev = 2,', '.num_rxdma_per_pdev = 1,', 1)
        qcc_tail = qcc_tail.replace('.iova_mask = 0,', '.iova_mask = ATH12K_PCIE_MAX_PAYLOAD_SIZE - 1,', 1)
        hw_s = hw_s[:idx_qcc] + qcc_tail
    if hw_dst.is_symlink() or hw_dst.exists():
        hw_dst.unlink()
    hw_dst.write_text(hw_s)

    # Patch out/ath12k-src/pci.c: on cold-booted Peach (0x110e), cnss2.ko never executes
    # ath12k_pci_sw_reset() (0x1e081b0 / 0x1e65304 / 0x3008 hang the PCIe0 MMIO bus on Peach).
    # Also add probe/power_up step breadcrumbs so real-silicon bring-up progress is 100% visible.
    pci_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/pci.c'
    pci_dst = WORK / 'ath12k-src/pci.c'
    ps = pci_orig.read_text()
    ps = ps.replace(
        '\tab_pci->register_window = 0;\n\tclear_bit(ATH12K_PCI_FLAG_INIT_DONE, &ab_pci->flags);\n\tath12k_pci_sw_reset(ab_pci->ab, true);',
        '\tab_pci->register_window = 0;\n\tclear_bit(ATH12K_PCI_FLAG_INIT_DONE, &ab_pci->flags);\n\tath12k_info(ab, "peach power_up: dev=0x%x win=0x%x\\n", ab_pci->dev_id, ab_pci->window_reg_addr);\n\tif (ab_pci->dev_id != 0x110e)\n\t\tath12k_pci_sw_reset(ab_pci->ab, true);',
        1,
    )
    ps = ps.replace(
        '\tret = ath12k_mhi_start(ab_pci);',
        '\tath12k_info(ab, "peach power_up: starting MHI\\n");\n\tret = ath12k_mhi_start(ab_pci);\n\tath12k_info(ab, "peach power_up: MHI start ret=%d\\n", ret);',
        1,
    )
    ps = ps.replace(
        '\tif (window != ab_pci->register_window) {\n\t\tiowrite32(WINDOW_ENABLE_BIT | window,\n\t\t\t  ab->mem + ab_pci->window_reg_addr);\n\t\tioread32(ab->mem + ab_pci->window_reg_addr);\n\t\tab_pci->register_window = window;\n\t}',
        '\tiowrite32(WINDOW_ENABLE_BIT | window, ab->mem + ab_pci->window_reg_addr);\n\tioread32(ab->mem + ab_pci->window_reg_addr);\n\tab_pci->register_window = window;',
        1,
    )
    ps = ps.replace(
        '\tset_bit(ATH12K_PCI_FLAG_INIT_DONE, &ab_pci->flags);',
        '\tset_bit(ATH12K_PCI_FLAG_INIT_DONE, &ab_pci->flags);\n\tif (ab_pci->dev_id == 0x110e && ab_pci->mhi_ctrl && ab_pci->mhi_ctrl->mhi_dev) {\n\t\tint wkrc = mhi_device_get_sync(ab_pci->mhi_ctrl->mhi_dev);\n\t\tiowrite32(1, ab->mem + PCIE_SOC_WAKE_PCIE_LOCAL_REG);\n\t\tu32 soc_st = 0;\n\t\tfor (int wi = 0; wi < 40; wi++) {\n\t\t\tsoc_st = ath12k_pci_read32(ab, 0x01e04040);\n\t\t\tif (soc_st == 2) break;\n\t\t\tudelay(500);\n\t\t}\n\t\tunsigned long wdb_off = (unsigned long)ab_pci->mhi_ctrl->wake_db - (unsigned long)ab_pci->mhi_ctrl->regs;\n\t\tath12k_info(ab, "peach pci_start: hold wake rc=%d wk=0x%x soc_st=0x%x dev_wake=%d wake_set=%d wdb=0x%lx\\n", wkrc, ioread32(ab->mem + PCIE_SOC_WAKE_PCIE_LOCAL_REG), soc_st, atomic_read(&ab_pci->mhi_ctrl->dev_wake), ab_pci->mhi_ctrl->wake_set, wdb_off);\n\t}',
        1,
    )
    ps = ps.replace(
        '\tret = ath12k_core_init(ab);',
        '\tath12k_info(ab, "peach probe: calling ath12k_core_init\\n");\n\tret = ath12k_core_init(ab);\n\tath12k_info(ab, "peach probe: ath12k_core_init ret=%d\\n", ret);',
        1,
    )
    diag_helper = r'''
void peach_check_ce3_state(struct ath12k_base *ab, const char *tag)
{
	struct ath12k_pci *ab_pci = ath12k_pci_priv(ab);
	u32 wk = ioread32(ab->mem + 0x3004);
	u32 win0 = ioread32(ab->mem + ab_pci->window_reg_addr);
	u32 mhi = ioread32(ab->mem + 0x48);
	u32 soc = ath12k_pci_read32(ab, 0x01e04040);
	struct ath12k_ce_pipe *p3 = &ab->ce.ce_pipe[3];
	if (p3->src_ring) {
		struct hal_srng *s = &ab->hal.srng_list[p3->src_ring->hal_ring_id];
		unsigned long hp_off = (unsigned long)s->u.src_ring.hp_addr - (unsigned long)ab->mem;
		u32 sh_val = (hp_off < 0x10000) ? ioread32(s->u.src_ring.hp_addr) : 0xbad00000;
		u32 base = ath12k_pci_read32(ab, s->hwreg_base[HAL_SRNG_REG_GRP_R0]);
		u32 hp = ath12k_pci_read32(ab, s->hwreg_base[HAL_SRNG_REG_GRP_R2]);
		u32 tp = ath12k_pci_read32(ab, s->hwreg_base[HAL_SRNG_REG_GRP_R2] + 4);
		u32 mem_tp = s->u.src_ring.tp_addr ? *(volatile u32 *)s->u.src_ring.tp_addr : 0xffffffff;
		ath12k_info(ab, "peach ce3[%s]: wk=0x%x win=0x%x soc=0x%x mhi=0x%x sh=0x%x base=0x%x hw_hp=%u hw_tp=%u sw_hp=%u mem_tp=%u\n",
			    tag, wk, win0, soc, mhi, sh_val, base, hp, tp, s->u.src_ring.hp, mem_tp);
	}
}

void peach_watch_alive(struct ath12k_base *ab, const char *tag, int total_ms)
{
	struct ath12k_pci *ab_pci = ath12k_pci_priv(ab);
	struct ath12k_ce_pipe *p3 = &ab->ce.ce_pipe[3];
	struct hal_srng *s = p3->src_ring ? &ab->hal.srng_list[p3->src_ring->hal_ring_id] : NULL;
	unsigned long hp_off = s ? ((unsigned long)s->u.src_ring.hp_addr - (unsigned long)ab->mem) : 0x20000;
	struct completion dummy;
	init_completion(&dummy);
	for (int elapsed = 50; elapsed <= total_ms; elapsed += 50) {
		wait_for_completion_timeout(&dummy, msecs_to_jiffies(50));
		u32 wk = ioread32(ab->mem + 0x3004);
		u32 win0 = ioread32(ab->mem + ab_pci->window_reg_addr);
		u32 sh_val = (s && hp_off < 0x10000) ? ioread32(s->u.src_ring.hp_addr) : 0;
		if (wk == 0 || win0 == 0x40000000 || sh_val > 0x1000) {
			ath12k_err(ab, "peach WATCH DROP[%s +%dms]: wk=0x%x win=0x%x sh=0x%x\n",
				   tag, elapsed, wk, win0, sh_val);
			peach_check_ce3_state(ab, tag);
			return;
		}
	}
	peach_check_ce3_state(ab, tag);
}

void peach_wmi_timeout_diag(struct ath12k_base *ab, u32 cmd_id)
{
	struct ath12k_pci *ab_pci = ath12k_pci_priv(ab);
	struct mhi_controller *mhi = ab_pci->mhi_ctrl;
	u32 mhistat = (mhi && mhi->regs) ? ioread32(mhi->regs + 0x48) : 0xdeadbeef;
	u32 mhictrl = (mhi && mhi->regs) ? ioread32(mhi->regs + 0x38) : 0xdeadbeef;
	u32 bhi_ee  = (mhi && mhi->bhi)  ? ioread32(mhi->bhi  + 0x28) : 0xdeadbeef;
	u32 bhi_err = (mhi && mhi->bhi)  ? ioread32(mhi->bhi  + 0x30) : 0xdeadbeef;
	u32 bhi_d1  = (mhi && mhi->bhi)  ? ioread32(mhi->bhi  + 0x34) : 0xdeadbeef;
	u32 bhi_d2  = (mhi && mhi->bhi)  ? ioread32(mhi->bhi  + 0x38) : 0xdeadbeef;
	u32 bhi_d3  = (mhi && mhi->bhi)  ? ioread32(mhi->bhi  + 0x3c) : 0xdeadbeef;
	u32 soc_wk  = ioread32(ab->mem + 0x3004);
	u32 win_reg = ioread32(ab->mem + ab_pci->window_reg_addr);
	u32 soc_st  = ath12k_pci_read32(ab, 0x01e04040);
	ath12k_err(ab, "peach diag1: cmd=0x%x mhistat=0x%x mhictrl=0x%x ee=%u(sw=%u) err=0x%x d=(%x,%x,%x) wk=0x%x soc_st=0x%x win=0x%x\n",
		   cmd_id, mhistat, mhictrl, bhi_ee, mhi ? mhi->ee : 99, bhi_err, bhi_d1, bhi_d2, bhi_d3, soc_wk, soc_st, win_reg);
	struct ath12k_ce_pipe *p3 = &ab->ce.ce_pipe[3];
	if (p3->src_ring) {
		struct hal_srng *s = &ab->hal.srng_list[p3->src_ring->hal_ring_id];
		unsigned long hp_off = (unsigned long)s->u.src_ring.hp_addr - (unsigned long)ab->mem;
		u32 sh_val = (hp_off < 0x10000) ? ioread32(s->u.src_ring.hp_addr) : 0xbad00000;
		u32 hwreg = s->hwreg_base[HAL_SRNG_REG_GRP_R2];
		u32 base_lsb = ath12k_pci_read32(ab, s->hwreg_base[HAL_SRNG_REG_GRP_R0]);
		u32 hw_hp = ath12k_pci_read32(ab, hwreg);
		u32 hw_tp = ath12k_pci_read32(ab, hwreg + 4);
		u32 win_after = ioread32(ab->mem + ab_pci->window_reg_addr);
		u32 mem_tp = s->u.src_ring.tp_addr ? *(volatile u32 *)s->u.src_ring.tp_addr : 0xffffffff;
		ath12k_err(ab, "peach diag2: ce3 sh_off=0x%lx sh_val=%u sw_hp=%u base=0x%x hw_hp=%u hw_tp=%u mem_tp=%u win2=0x%x\n",
			   hp_off, sh_val, s->u.src_ring.hp, base_lsb, hw_hp, hw_tp, mem_tp, win_after);
	}
}

int peach_mhi_cold_reload(struct ath12k_base *ab)
{
	struct ath12k_pci *ab_pci = ath12k_pci_priv(ab);
	int ret;

	ath12k_info(ab, "peach cold_reload: 1 mhi_stop + sw_reset (mhi_state=0x%lx)\n", ab_pci->mhi_state);
	ath12k_pci_force_wake(ab);
	ath12k_pci_msi_disable(ab_pci);
	ath12k_mhi_stop(ab_pci, false);
	clear_bit(ATH12K_PCI_FLAG_INIT_DONE, &ab_pci->flags);
	ath12k_pci_sw_reset(ab, false);
	ath12k_info(ab, "peach cold_reload: 2 ath12k_pci_power_up (mhi_state=0x%lx)\n", ab_pci->mhi_state);
	ret = ath12k_pci_power_up(ab);
	ath12k_info(ab, "peach cold_reload: 3 power_up ret=%d\n", ret);
	return ret;
}
'''
    ps = ps.replace(
        'static void ath12k_pci_aspm_restore(struct ath12k_pci *ab_pci)\n{',
        'static void ath12k_pci_aspm_restore(struct ath12k_pci *ab_pci)\n{\n\tif (ab_pci->dev_id == 0x110e)\n\t\treturn;',
        1,
    )
    ps = ps + '\n' + diag_helper
    if pci_dst.is_symlink() or pci_dst.exists():
        pci_dst.unlink()
    pci_dst.write_text(ps)

    # Patch out/mhi-src/pm.c: FIX MHI M1->M2 deadlock when dev_wake >= 1 and wake_set was already true!
    # In upstream pm.c, mhi_pm_m1_transition() writes MHICTRL=MHI_STATE_M2 (collapsing Peach CXPC/win),
    # then calls wake_get(force=true) to exit M2 immediately — EXCEPT mhi_assert_dev_wake() skips
    # mhi_write_db(wake_db, 1) when mhi_cntrl->wake_set is already true, deadlocking Peach in M2 forever!
    mhi_pm_orig = MODULE / 'deps/linux/drivers/bus/mhi/host/pm.c'
    mhi_pm_dst = WORK / 'mhi-src/pm.c'
    pms = mhi_pm_orig.read_text()
    assert '\tmhi_cntrl->M0++;' in pms
    pms = pms.replace(
        '\tmhi_cntrl->M0++;',
        '\tmhi_cntrl->M0++;\n'
        '\tdev_info(dev, "peach M0 transition: M0=%u M2=%u dev_wake=%d wake_set=%d\\n",\n'
        '\t\t mhi_cntrl->M0, mhi_cntrl->M2, atomic_read(&mhi_cntrl->dev_wake), mhi_cntrl->wake_set);\n'
        '\tif (mhi_cntrl->M2 > 0 && mhi_cntrl->regs && mhi_cntrl->reg_len >= 0x4000)\n'
        '\t\twritel(1, mhi_cntrl->regs + 0x3004);',
        1,
    )
    assert '\t\tmhi_cntrl->M2++;\n\t\twake_up_all(&mhi_cntrl->state_event);' in pms
    pms = pms.replace(
        '\t\tmhi_cntrl->M2++;\n\t\twake_up_all(&mhi_cntrl->state_event);',
        '\t\tmhi_cntrl->M2++;\n\t\twake_up_all(&mhi_cntrl->state_event);\n'
        '\t\tdev_info(dev, "peach M1->M2: M2=%u dev_wake=%d pending=%d wake_set=%d\\n",\n'
        '\t\t\t mhi_cntrl->M2, atomic_read(&mhi_cntrl->dev_wake),\n'
        '\t\t\t atomic_read(&mhi_cntrl->pending_pkts), mhi_cntrl->wake_set);\n'
        '\t\t{\n'
        '\t\t\tunsigned long wflags;\n'
        '\t\t\tspin_lock_irqsave(&mhi_cntrl->wlock, wflags);\n'
        '\t\t\tmhi_cntrl->wake_set = false;\n'
        '\t\t\tspin_unlock_irqrestore(&mhi_cntrl->wlock, wflags);\n'
        '\t\t}',
        1,
    )
    assert '\t\tif (MHI_WAKE_DB_FORCE_SET_VALID(mhi_cntrl->pm_state) &&\n\t\t    !mhi_cntrl->wake_set) {' in pms
    pms = pms.replace(
        '\t\tif (MHI_WAKE_DB_FORCE_SET_VALID(mhi_cntrl->pm_state) &&\n\t\t    !mhi_cntrl->wake_set) {',
        '\t\tif (MHI_WAKE_DB_FORCE_SET_VALID(mhi_cntrl->pm_state) &&\n\t\t    (!mhi_cntrl->wake_set || mhi_cntrl->pm_state == MHI_PM_M2)) {',
        1,
    )
    assert '\t    MHI_WAKE_DB_CLEAR_VALID(mhi_cntrl->pm_state) && !override &&\n\t    mhi_cntrl->wake_set) {' in pms
    pms = pms.replace(
        '\t    MHI_WAKE_DB_CLEAR_VALID(mhi_cntrl->pm_state) && !override &&\n\t    mhi_cntrl->wake_set) {',
        '\t    MHI_WAKE_DB_CLEAR_VALID(mhi_cntrl->pm_state) && !override &&\n\t    mhi_cntrl->wake_set && !MHI_IN_MISSION_MODE(mhi_cntrl->ee)) {',
        1,
    )
    if mhi_pm_dst.is_symlink() or mhi_pm_dst.exists():
        mhi_pm_dst.unlink()
    mhi_pm_dst.write_text(pms)

    # Clean out/mhi-src/init.c (generated copy!) keeping UniXNU-sheng's LX_WQ_IO_COMPLETION patch
    mhi_init_orig = MODULE / 'deps/linux/drivers/bus/mhi/host/init.c'
    mhi_init_dst = WORK / 'mhi-src/init.c'
    ms = mhi_init_orig.read_text()
    ms = ms.replace(
        'mhi_cntrl->hiprio_wq = alloc_ordered_workqueue("mhi_hiprio_wq", WQ_HIGHPRI);',
        'mhi_cntrl->hiprio_wq = alloc_ordered_workqueue("mhi_hiprio_wq", WQ_HIGHPRI | LX_WQ_IO_COMPLETION);',
    )
    if mhi_init_dst.is_symlink() or mhi_init_dst.exists():
        mhi_init_dst.unlink()
    mhi_init_dst.write_text(ms)

    # Patch generated out/ath12k-src/qmi.c (never deps/linux!) for Peach WCN786x (0x110e) on SM8850P:
    # Match cnss2.ko host_cap on SM8850P Peach (0x110e) field-for-field:
    # - nm_modem = SLEEP_CLOCK_SELECT_INTERNAL_BIT (0x2) only (Qualcomm SoC, not non-QCOM).
    # - host_build_type = QMI_WLANFW_HOST_BUILD_TYPE_SECONDARY_V01 (2), matching cnss2.ko 0x3a928.
    # - mem_cfg_mode_valid = 0 (cnss2.ko does not send TLV 0x1C).
    # - mlo_group_id = 0 (NOT 255 / ATH12K_INVALID_GROUP_ID!), mlo_chip_info[0] = {chip_id=0, num_local_links=2, {0,1}, {1,1}}.
    # - feature_list = BIT(CNSS_QDSS_CFG_MISS_V01) | BIT(CNSS_AUX_UC_SUPPORT_V01) (0x48).
    # - Only send nw_on_demand_mem TLV 0x33 when firmware advertised it in phy_cap.
    # - Flush DMA cache (dc civac) after memcpy in m3_load and aux_uc_load, and log first ELF word + MHI callbacks.
    qmi_dst = WORK / 'ath12k-src/qmi.c'
    qs = qmi_dst.read_text()
    if 'peach host_cap v4:' not in qs:
        qs = qs.replace(
            '\treq.feature_list_valid = 1;\n'
            '\treq.feature_list = BIT(CNSS_QDSS_CFG_MISS_V01) | BIT(CNSS_AUX_UC_SUPPORT_V01);',
            '\treq.feature_list_valid = 1;\n'
            '\treq.feature_list = 0;\n'
            '\treq.platform_name_valid = 1;\n'
            '\tstrscpy(req.platform_name, "Qualcomm Technologies, Inc. Canoe MTP,iceland-O", sizeof(req.platform_name));',
            1,
        )
        qs = qs.replace(
            '\tath12k_info(ab, "peach host_cap v3: nm=0x%x feat=0x%llx bld=%d ondem=%u mlo=(%u,id=%u,grp=%u,chips=%u,links=%u)\\n",',
            '\tath12k_info(ab, "peach host_cap v4: nm=0x%x feat=0x%llx bld=%d ondem=%u mlo=(%u,id=%u,grp=%u,chips=%u,links=%u)\\n",',
            1,
        )
        qs = qs.replace(
            '\t\t\t       QMI_WLANFW_HOST_CAP_REQ_V01,\n'
            '\t\t\t       QMI_WLANFW_HOST_CAP_REQ_MSG_V01_MAX_LEN,',
            '\t\t\t       QMI_WLANFW_HOST_CAP_REQ_V01,\n'
            '\t\t\t       QMI_WLANFW_HOST_CAP_REQ_MSG_V01_MAX_LEN + 256,',
            1,
        )
        qs = qs.replace(
            '\tif (resp.resp.result != QMI_RESULT_SUCCESS_V01) {\n'
            '\t\tath12k_warn(ab, "qmi M3 info request failed, result: %d, err: %d\\n",',
            '\tath12k_info(ab, "peach m3_info resp: res=%d err=%d\\n", resp.resp.result, resp.resp.error);\n'
            '\tif (resp.resp.result != QMI_RESULT_SUCCESS_V01) {\n'
            '\t\tath12k_warn(ab, "qmi M3 info request failed, result: %d, err: %d\\n",',
            1,
        )
        qdss_helper = '''
struct peach_qdss_cfg_req_v01 {
\tu8 total_size_valid;
\tu32 total_size;
\tu8 seg_id_valid;
\tu32 seg_id;
\tu8 data_valid;
\tu32 data_len;
\tu8 data[QMI_WLANFW_MAX_DATA_SIZE_V01];
\tu8 end_valid;
\tu8 end;
};

struct peach_qdss_cfg_resp_v01 {
\tstruct qmi_response_type_v01 resp;
};

static const struct qmi_elem_info peach_qdss_cfg_req_v01_ei[] = {
\t{ .data_type = QMI_OPT_FLAG, .elem_len = 1, .elem_size = sizeof(u8), .array_type = NO_ARRAY, .tlv_type = 0x10, .offset = offsetof(struct peach_qdss_cfg_req_v01, total_size_valid) },
\t{ .data_type = QMI_UNSIGNED_4_BYTE, .elem_len = 1, .elem_size = sizeof(u32), .array_type = NO_ARRAY, .tlv_type = 0x10, .offset = offsetof(struct peach_qdss_cfg_req_v01, total_size) },
\t{ .data_type = QMI_OPT_FLAG, .elem_len = 1, .elem_size = sizeof(u8), .array_type = NO_ARRAY, .tlv_type = 0x11, .offset = offsetof(struct peach_qdss_cfg_req_v01, seg_id_valid) },
\t{ .data_type = QMI_UNSIGNED_4_BYTE, .elem_len = 1, .elem_size = sizeof(u32), .array_type = NO_ARRAY, .tlv_type = 0x11, .offset = offsetof(struct peach_qdss_cfg_req_v01, seg_id) },
\t{ .data_type = QMI_OPT_FLAG, .elem_len = 1, .elem_size = sizeof(u8), .array_type = NO_ARRAY, .tlv_type = 0x12, .offset = offsetof(struct peach_qdss_cfg_req_v01, data_valid) },
\t{ .data_type = QMI_DATA_LEN, .elem_len = 1, .elem_size = sizeof(u16), .array_type = NO_ARRAY, .tlv_type = 0x12, .offset = offsetof(struct peach_qdss_cfg_req_v01, data_len) },
\t{ .data_type = QMI_UNSIGNED_1_BYTE, .elem_len = QMI_WLANFW_MAX_DATA_SIZE_V01, .elem_size = sizeof(u8), .array_type = VAR_LEN_ARRAY, .tlv_type = 0x12, .offset = offsetof(struct peach_qdss_cfg_req_v01, data) },
\t{ .data_type = QMI_OPT_FLAG, .elem_len = 1, .elem_size = sizeof(u8), .array_type = NO_ARRAY, .tlv_type = 0x13, .offset = offsetof(struct peach_qdss_cfg_req_v01, end_valid) },
\t{ .data_type = QMI_UNSIGNED_1_BYTE, .elem_len = 1, .elem_size = sizeof(u8), .array_type = NO_ARRAY, .tlv_type = 0x13, .offset = offsetof(struct peach_qdss_cfg_req_v01, end) },
\t{ .data_type = QMI_EOTI, .array_type = NO_ARRAY, .tlv_type = QMI_COMMON_TLV_TYPE },
};

static const struct qmi_elem_info peach_qdss_cfg_resp_v01_ei[] = {
\t{ .data_type = QMI_STRUCT, .elem_len = 1, .elem_size = sizeof(struct qmi_response_type_v01), .array_type = NO_ARRAY, .tlv_type = 0x02, .offset = offsetof(struct peach_qdss_cfg_resp_v01, resp), .ei_array = qmi_response_type_v01_ei },
\t{ .data_type = QMI_EOTI, .array_type = NO_ARRAY, .tlv_type = QMI_COMMON_TLV_TYPE },
};

static noinline_for_stack int peach_qmi_qdss_cfg_download(struct ath12k_base *ab)
{
\tconst struct firmware *fw;
\tstruct peach_qdss_cfg_req_v01 *req;
\tstruct peach_qdss_cfg_resp_v01 resp = {};
\tstruct qmi_txn txn;
\tconst u8 *cur;
\tu32 remaining, seg_id = 0;
\tint ret = 0;

\tfw = ath12k_core_firmware_request(ab, "qdss_trace_config.cfg");
\tif (IS_ERR(fw)) {
\t\tath12k_warn(ab, "peach qdss cfg missing: %ld\\n", PTR_ERR(fw));
\t\treturn 0;
\t}
\treq = kzalloc(sizeof(*req), GFP_KERNEL);
\tif (!req) { release_firmware(fw); return -ENOMEM; }
\tcur = fw->data;
\tremaining = fw->size;
\twhile (remaining) {
\t\tmemset(req, 0, sizeof(*req));
\t\treq->total_size_valid = 1;
\t\treq->total_size = remaining;
\t\treq->seg_id_valid = 1;
\t\treq->seg_id = seg_id;
\t\treq->data_valid = 1;
\t\treq->end_valid = 1;
\t\tif (remaining > QMI_WLANFW_MAX_DATA_SIZE_V01) {
\t\t\treq->data_len = QMI_WLANFW_MAX_DATA_SIZE_V01;
\t\t\treq->end = 0;
\t\t} else {
\t\t\treq->data_len = remaining;
\t\t\treq->end = 1;
\t\t}
\t\tmemcpy(req->data, cur, req->data_len);
\t\tmemset(&resp, 0, sizeof(resp));
\t\tret = qmi_txn_init(&ab->qmi.handle, &txn, peach_qdss_cfg_resp_v01_ei, &resp);
\t\tif (ret < 0) break;
\t\tret = qmi_send_request(&ab->qmi.handle, NULL, &txn, 0x0044, 6167, peach_qdss_cfg_req_v01_ei, req);
\t\tif (ret < 0) { qmi_txn_cancel(&txn); break; }
\t\tret = qmi_txn_wait(&txn, msecs_to_jiffies(ATH12K_QMI_WLANFW_TIMEOUT_MS));
\t\tif (ret < 0) break;
\t\tif (resp.resp.result != QMI_RESULT_SUCCESS_V01) {
\t\t\tath12k_warn(ab, "peach qdss cfg seg %u failed: res=%d err=%d\\n", seg_id, resp.resp.result, resp.resp.error);
\t\t\tret = -EINVAL;
\t\t\tbreak;
\t\t}
\t\tremaining -= req->data_len;
\t\tcur += req->data_len;
\t\tseg_id++;
\t}
\tath12k_info(ab, "peach qdss cfg download done: segs=%u ret=%d\\n", seg_id, ret);
\tkfree(req);
\trelease_firmware(fw);
\treturn ret;
}

static int ath12k_qmi_wlanfw_mode_send'''
        qs = qs.replace('static int ath12k_qmi_wlanfw_mode_send', qdss_helper, 1)
        qs = qs.replace(
            '\tif (hw_params->fw.download_aux_ucode) {\n'
            '\t\tret = ath12k_qmi_wlanfw_aux_uc_info_send(ab);\n'
            '\t\tif (ret < 0) {\n'
            '\t\t\tath12k_warn(ab, "qmi failed to send aux_uc info req: %d\\n", ret);\n'
            '\t\t\treturn ret;\n'
            '\t\t}\n'
            '\t}\n\n'
            '\treturn ret;',
            '\tif (hw_params->fw.download_aux_ucode) {\n'
            '\t\tret = ath12k_qmi_wlanfw_aux_uc_info_send(ab);\n'
            '\t\tif (ret < 0) {\n'
            '\t\t\tath12k_warn(ab, "qmi failed to send aux_uc info req: %d\\n", ret);\n'
            '\t\t\treturn ret;\n'
            '\t\t}\n'
            '\t}\n\n'
            '\tpeach_qmi_qdss_cfg_download(ab);\n'
            '\tath12k_info(ab, "peach load_bdf complete -> waiting FW_READY\\n");\n'
            '\treturn ret;',
            1,
        )
        qs = qs.replace(
            '\tath12k_dbg(ab, ATH12K_DBG_QMI, "qmi firmware ready\\n");',
            '\tath12k_info(ab, "peach FW_READY_IND received!\\n");',
            1,
        )
        qmi_dst.write_text(qs)
    # v5: fix v7.0.14 host_cap strings that silently missed in the older v4 replacements above.
    # Align Peach (0x110e) host_cap with SM8850P cnss2.ko so firmware does not enter AUX_UC and RDDM.
    if 'peach host_cap v5:' not in qs:
        old_feat_v5 = (
            '\tif (ab->hw_params->qmi_cnss_feature_bitmap) {\n'
            '\t\treq.feature_list_valid = 1;\n'
            '\t\treq.feature_list = ab->hw_params->qmi_cnss_feature_bitmap;\n'
            '\t}'
        )
        new_feat_v5 = (
            '\t/* IcelandWifi qmi.c is dedicated to Peach WCN7860 (0x110e) on OPD2513: force cnss2.ko Peach host_cap. */\n'
            '\treq.feature_list_valid = 1;\n'
            '\treq.feature_list = 0;\n'
            '\treq.platform_name_valid = 1;\n'
            '\tstrscpy(req.platform_name, "Qualcomm Technologies, Inc. Canoe MTP,iceland-O", sizeof(req.platform_name));'
        )
        old_nm_v5 = (
            '\tif (ab->hw_params->internal_sleep_clock) {\n'
            '\t\treq.nm_modem_valid = 1;\n'
            '\n'
            '\t\t/* Notify firmware that this is non-qualcomm platform. */\n'
            '\t\treq.nm_modem |= HOST_CSTATE_BIT;\n'
            '\n'
            '\t\t/* Notify firmware about the sleep clock selection,\n'
            '\t\t * nm_modem_bit[1] is used for this purpose. Host driver on\n'
            '\t\t * non-qualcomm platforms should select internal sleep\n'
            '\t\t * clock.\n'
            '\t\t */\n'
            '\t\treq.nm_modem |= SLEEP_CLOCK_SELECT_INTERNAL_BIT;\n'
            '\t\treq.nm_modem |= PLATFORM_CAP_PCIE_GLOBAL_RESET;\n'
            '\t}'
        )
        new_nm_v5 = (
            '\tif (1) {\n'
            '\t\treq.nm_modem_valid = 1;\n'
            '\t\treq.nm_modem = SLEEP_CLOCK_SELECT_INTERNAL_BIT;\n'
            '\t} else if (ab->hw_params->internal_sleep_clock) {\n'
            '\t\treq.nm_modem_valid = 1;\n'
            '\t\treq.nm_modem |= HOST_CSTATE_BIT;\n'
            '\t\treq.nm_modem |= SLEEP_CLOCK_SELECT_INTERNAL_BIT;\n'
            '\t\treq.nm_modem |= PLATFORM_CAP_PCIE_GLOBAL_RESET;\n'
            '\t}'
        )
        old_memcfg_v5 = '\treq.mem_cfg_mode_valid = 1;'
        new_memcfg_v5 = '\treq.mem_cfg_mode_valid = 0;'
        old_aux_v5 = '\tif (hw_params->fw.download_aux_ucode) {\n'
        new_aux_v5 = '\tif (0 && hw_params->fw.download_aux_ucode) {\n'
        old_mlo_call_v5 = '\tret = ath12k_host_cap_parse_mlo(ab, &req);'
        new_mlo_call_v5 = ('\tath12k_info(ab, "peach host_cap v5: feat=0x%llx nm=0x%x memcfg_v=%u plat_v=%u\\n",\n'
                           '\t    (unsigned long long)req.feature_list, req.nm_modem, req.mem_cfg_mode_valid, req.platform_name_valid);\n'
                           '\tret = ath12k_host_cap_parse_mlo(ab, &req);')
        for old_s, new_s in ((old_feat_v5, new_feat_v5), (old_nm_v5, new_nm_v5),
                             (old_memcfg_v5, new_memcfg_v5), (old_aux_v5, new_aux_v5),
                             (old_mlo_call_v5, new_mlo_call_v5)):
            assert qs.count(old_s) == 1, f'host_cap v5 anchor mismatch: {old_s[:70]!r} count={qs.count(old_s)}'
            qs = qs.replace(old_s, new_s, 1)
        qmi_dst.write_text(qs)
        print('Applied Peach host_cap v5 fixes to qmi.c', flush=True)
    if 'peach cold_boot_cal:' not in qs:
        # 1. Disable WMI FWLOG spam (enable_fwlog=0) in ath12k_qmi_wlanfw_wlan_ini_send
        qs = qs.replace(
            '\treq.enable_fwlog_valid = true;\n\treq.enable_fwlog = 1;',
            '\treq.enable_fwlog_valid = true;\n\treq.enable_fwlog = 0;',
            1,
        )
        # 2. Register QMI_WLFW_CAL_DONE_IND_V01 (0x003e) handler for Peach Cold-Boot Calibration
        cal_cb = '''
static void peach_qmi_msg_cal_done_cb(struct qmi_handle *qmi_hdl,
\t\t\t\t      struct sockaddr_qrtr *sq,
\t\t\t\t      struct qmi_txn *txn,
\t\t\t\t      const void *decoded)
{
\tstruct ath12k_qmi *qmi = container_of(qmi_hdl, struct ath12k_qmi, handle);
\tstruct ath12k_base *ab = qmi->ab;

\tath12k_info(ab, "peach cold_boot_cal: CAL_DONE_IND (0x3e) received!\\n");
\tab->qmi.cal_done = 1;
\tath12k_qmi_driver_event_post(qmi, ATH12K_QMI_EVENT_FW_READY, NULL);
}

static void ath12k_qmi_msg_fw_ready_cb'''
        qs = qs.replace('static void ath12k_qmi_msg_fw_ready_cb', cal_cb, 1)
        qs = qs.replace(
            '\t{\n'
            '\t\t.type = QMI_INDICATION,\n'
            '\t\t.msg_id = QMI_WLFW_FW_READY_IND_V01,\n'
            '\t\t.ei = qmi_wlanfw_fw_ready_ind_msg_v01_ei,\n'
            '\t\t.decoded_size = sizeof(struct qmi_wlanfw_fw_ready_ind_msg_v01),\n'
            '\t\t.fn = ath12k_qmi_msg_fw_ready_cb,\n'
            '\t},',
            '\t{\n'
            '\t\t.type = QMI_INDICATION,\n'
            '\t\t.msg_id = QMI_WLFW_FW_READY_IND_V01,\n'
            '\t\t.ei = qmi_wlanfw_fw_ready_ind_msg_v01_ei,\n'
            '\t\t.decoded_size = sizeof(struct qmi_wlanfw_fw_ready_ind_msg_v01),\n'
            '\t\t.fn = ath12k_qmi_msg_fw_ready_cb,\n'
            '\t},\n'
            '\t{\n'
            '\t\t.type = QMI_INDICATION,\n'
            '\t\t.msg_id = 0x003e,\n'
            '\t\t.ei = qmi_wlanfw_fw_ready_ind_msg_v01_ei,\n'
            '\t\t.decoded_size = sizeof(struct qmi_wlanfw_fw_ready_ind_msg_v01),\n'
            '\t\t.fn = peach_qmi_msg_cal_done_cb,\n'
            '\t},',
            1,
        )
        # 3. On first FW_READY (cal_done == 0), run QMI_WLANFW_MODE_COLD_BOOT_CALIBRATION (7)
        #    matching Android cnss2.ko (qcom,wlan-cbc-enabled in live.dts); after CAL_DONE_IND (0x3e),
        #    send mode=OFF (4) and proceed cleanly into MISSION mode (0)!
        qs = qs.replace(
            '\t\t\tclear_bit(ATH12K_FLAG_CRASH_FLUSH,\n'
            '\t\t\t\t  &ab->dev_flags);\n'
            '\t\t\tret = ath12k_core_qmi_firmware_ready(ab);',
            '\t\t\tclear_bit(ATH12K_FLAG_CRASH_FLUSH,\n'
            '\t\t\t\t  &ab->dev_flags);\n'
            '\t\t\tif (!ab->qmi.cal_done) {\n'
            '\t\t\t\tint cal_rc = ath12k_qmi_wlanfw_mode_send(ab, 7);\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: mode=7 sent ret=%d -> waiting 0x3e CAL_DONE_IND\\n", cal_rc);\n'
            '\t\t\t\tif (cal_rc >= 0)\n'
            '\t\t\t\t\tbreak;\n'
            '\t\t\t} else {\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: CAL_DONE -> trying direct MISSION (no mode=OFF)\\n");\n'
            '\t\t\t}\n'
            '\t\t\tret = ath12k_core_qmi_firmware_ready(ab);\n'
            '\t\t\tif (ret && ab->qmi.cal_done) {\n'
            '\t\t\t\tint off_rc = ath12k_qmi_wlanfw_mode_send(ab, ATH12K_FIRMWARE_MODE_OFF);\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: direct MISSION failed ret=%d -> mode=OFF ret=%d\\n", ret, off_rc);\n'
            '\t\t\t}',
            1,
        )
        qmi_dst.write_text(qs)

    # v6: proven WCN7860 Peach bring-up (baldur 0001/0003, oppo5pro 0014):
    # feature_list = PERST_NO_PULL | AUX_UC_SUPPORT (0x50, QDSS_CFG_MISS=0) -> firmware waits for QDSS config,
    # so AUX_UC is delivered BEFORE firmware init (avoids AUX_UC err=90 and immediate post-FW_READY RDDM).
    # Order in load_bdf: m3_info -> aux_uc_info -> qdss cfg -> FW_READY -> direct stock MISSION (no mode 7 detour).
    if 'peach host_cap v6:' not in qs:
        old_feat_v6 = (
            '\t/* IcelandWifi qmi.c is dedicated to Peach WCN7860 (0x110e) on OPD2513: force cnss2.ko Peach host_cap. */\n'
            '\treq.feature_list_valid = 1;\n'
            '\treq.feature_list = 0;\n'
            '\treq.platform_name_valid = 1;\n'
            '\tstrscpy(req.platform_name, "Qualcomm Technologies, Inc. Canoe MTP,iceland-O", sizeof(req.platform_name));'
        )
        new_feat_v6 = (
            '\t/* WCN7860 Peach host_cap v6: PERST_NO_PULL | AUX_UC_SUPPORT = 0x50 (QDSS_CFG_MISS=0). */\n'
            '\treq.feature_list_valid = 1;\n'
            '\treq.feature_list = BIT(CNSS_PCIE_PERST_NO_PULL_V01) | BIT(CNSS_AUX_UC_SUPPORT_V01);'
        )
        old_nm_v6 = (
            '\tif (1) {\n'
            '\t\treq.nm_modem_valid = 1;\n'
            '\t\treq.nm_modem = SLEEP_CLOCK_SELECT_INTERNAL_BIT;\n'
            '\t} else if (ab->hw_params->internal_sleep_clock) {'
        )
        new_nm_v6 = '\tif (ab->hw_params->internal_sleep_clock) {'
        old_log_v6 = (
            '\tath12k_info(ab, "peach host_cap v5: feat=0x%llx nm=0x%x memcfg_v=%u plat_v=%u\\n",\n'
            '\t    (unsigned long long)req.feature_list, req.nm_modem, req.mem_cfg_mode_valid, req.platform_name_valid);'
        )
        new_log_v6 = (
            '\tath12k_info(ab, "peach host_cap v6: feat=0x%llx nm=0x%x nm_v=%u memcfg_v=%u cal_done=%u ondem=%u/%u plat_v=%u\\n",\n'
            '\t    (unsigned long long)req.feature_list, req.nm_modem, req.nm_modem_valid, req.mem_cfg_mode_valid,\n'
            '\t    req.cal_done, req.nw_on_demand_mem, req.nw_on_demand_mem_valid, req.platform_name_valid);'
        )
        old_mlo_v6 = '\tu8 hw_link_id = 0;\n\tint i, j, ret;\n\n\tif (!ab->qmi.num_radios'
        new_mlo_v6 = (
            '\tu8 hw_link_id = 0;\n\tint i, j, ret;\n\n'
            '\tif (!ag->mlo_capable) {\n'
            '\t\tath12k_dbg(ab, ATH12K_DBG_QMI, "MLO is disabled hence skip QMI MLO cap");\n'
            '\t\treturn 0;\n\t}\n\n'
            '\tif (!ab->qmi.num_radios'
        )
        old_cal_v6 = (
            '\t\t\tif (!ab->qmi.cal_done) {\n'
            '\t\t\t\tint cal_rc = ath12k_qmi_wlanfw_mode_send(ab, 7);\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: mode=7 sent ret=%d -> waiting 0x3e CAL_DONE_IND\\n", cal_rc);\n'
            '\t\t\t\tif (cal_rc >= 0)\n'
            '\t\t\t\t\tbreak;\n'
            '\t\t\t} else {\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: CAL_DONE -> trying direct MISSION (no mode=OFF)\\n");\n'
            '\t\t\t}\n'
            '\t\t\tret = ath12k_core_qmi_firmware_ready(ab);\n'
            '\t\t\tif (ret && ab->qmi.cal_done) {\n'
            '\t\t\t\tint off_rc = ath12k_qmi_wlanfw_mode_send(ab, ATH12K_FIRMWARE_MODE_OFF);\n'
            '\t\t\t\tath12k_info(ab, "peach cold_boot_cal: direct MISSION failed ret=%d -> mode=OFF ret=%d\\n", ret, off_rc);\n'
            '\t\t\t}'
        )
        new_cal_v6 = '\t\t\tret = ath12k_core_qmi_firmware_ready(ab);'
        old_aux_resp = (
            '\tif (resp.resp.result != QMI_RESULT_SUCCESS_V01) {\n'
            '\t\tath12k_warn(ab, "qmi AUX_UC info request failed, result: %d, err: %d\\n",'
        )
        new_aux_resp = (
            '\tath12k_info(ab, "peach aux_uc_info resp: res=%d err=%d addr=0x%llx size=%u\\n",\n'
            '\t    resp.resp.result, resp.resp.error, (unsigned long long)req.addr, (unsigned)req.size);\n'
            + old_aux_resp
        )
        pairs_v6 = (
            ('\treq.mem_cfg_mode_valid = 0;', '\treq.mem_cfg_mode_valid = 1;'),
            (old_feat_v6, new_feat_v6),
            (old_nm_v6, new_nm_v6),
            ('\treq.nw_on_demand_mem = 1;\n', '\treq.nw_on_demand_mem = nw_on_demand_ddr;\n'),
            (old_log_v6, new_log_v6),
            ('\tif (0 && hw_params->fw.download_aux_ucode) {\n', '\tif (hw_params->fw.download_aux_ucode) {\n'),
            (old_mlo_v6, new_mlo_v6),
            (old_cal_v6, new_cal_v6),
            (old_aux_resp, new_aux_resp),
        )
        for old_s, new_s in pairs_v6:
            assert qs.count(old_s) == 1, f'host_cap v6 anchor mismatch: {old_s[:70]!r} count={qs.count(old_s)}'
            qs = qs.replace(old_s, new_s, 1)
        qmi_dst.write_text(qs)
        print('Applied Peach host_cap v6 fixes to qmi.c', flush=True)

    # Also log MHI status callbacks at info level in out/ath12k-src/mhi.c
    mhi_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/mhi.c'
    mhi_dst = WORK / 'ath12k-src/mhi.c'
    mhs = mhi_orig.read_text()
    mhs = mhs.replace(
        '\tath12k_dbg(ab, ATH12K_DBG_BOOT, "mhi notify status reason %s\\n",\n\t\t   ath12k_mhi_op_callback_to_str(cb));',
        '\tath12k_info(ab, "peach mhi_cb: %s (cb=%d)\\n", ath12k_mhi_op_callback_to_str(cb), cb);',
        1,
    )
    if mhi_dst.is_symlink() or mhi_dst.exists():
        mhi_dst.unlink()
    mhi_dst.write_text(mhs)

    # Also log ath12k_core_qmi_firmware_ready() stage breadcrumbs in out/ath12k-src/core.c
    core_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/core.c'
    core_dst = WORK / 'ath12k-src/core.c'
    cs = core_orig.read_text()
    cs = cs.replace(
        '\tret = ath12k_core_start_firmware(ab, ab->fw_mode);',
        '\tath12k_info(ab, "peach fw_ready: 1 start_fw\\n");\n\tret = ath12k_core_start_firmware(ab, ab->fw_mode);\n\tath12k_info(ab, "peach fw_ready: 1b start_fw ret=%d\\n", ret);',
        1,
    )
    cs = cs.replace(
        '\tret = ath12k_ce_init_pipes(ab);',
        '\tath12k_info(ab, "peach fw_ready: 2 ce_init\\n");\n\tret = ath12k_ce_init_pipes(ab);\n\t{ extern void peach_check_ce3_state(struct ath12k_base *, const char *); peach_check_ce3_state(ab, "post_ce_init"); }',
        1,
    )
    cs = cs.replace(
        '\tret = ath12k_dp_cmn_device_init(ath12k_ab_to_dp(ab));',
        '\tath12k_info(ab, "peach fw_ready: 3 dp_init\\n");\n\tret = ath12k_dp_cmn_device_init(ath12k_ab_to_dp(ab));',
        1,
    )
    cs = cs.replace(
        '\tret = ath12k_core_start(ab);',
        '\tath12k_info(ab, "peach fw_ready: 4 core_start\\n");\n\tret = ath12k_core_start(ab);\n\t{ extern void peach_check_ce3_state(struct ath12k_base *, const char *); peach_check_ce3_state(ab, "post_core_start"); }',
        1,
    )
    cs = cs.replace(
        '\t\tret = ath12k_core_hw_group_start(ag);',
        '\t\tath12k_info(ab, "peach fw_ready: 5 group_start\\n");\n\t\tret = ath12k_core_hw_group_start(ag);\n\t\tath12k_info(ab, "peach fw_ready: 6 DONE ret=%d\\n", ret);\n\t\t{ extern void peach_check_ce3_state(struct ath12k_base *, const char *); peach_check_ce3_state(ab, "post_group_start"); }',
        1,
    )
    cs = cs.replace(
        '\t/* put hardware to DBS mode */\n\tif (ab->hw_params->single_pdev_only) {\n\t\tret = ath12k_wmi_set_hw_mode(ab, WMI_HOST_HW_MODE_DBS);',
        '\tath12k_info(ab, "peach core_start: pref_hw_mode=%u sh_len=%u\\n", ab->wmi_ab.preferred_hw_mode, ab->qmi.ce_cfg.shadow_reg_v3_len);\n\t/* put hardware to preferred hw mode and WAIT for evt=0x4010 before HTT/DP SRNG setup! */\n\tif (ab->hw_params->single_pdev_only) {\n\t\textern struct completion peach_hw_mode_comp;\n\t\textern int peach_hw_mode_comp_inited;\n\t\tenum wmi_host_hw_mode_config_type hm = (ab->wmi_ab.preferred_hw_mode < WMI_HOST_HW_MODE_MAX) ? ab->wmi_ab.preferred_hw_mode : WMI_HOST_HW_MODE_DBS;\n\t\tinit_completion(&peach_hw_mode_comp);\n\t\tpeach_hw_mode_comp_inited = 1;\n\t\tret = ath12k_wmi_set_hw_mode(ab, hm);\n\t\tif (!ret) {\n\t\t\tunsigned long left = wait_for_completion_timeout(&peach_hw_mode_comp, msecs_to_jiffies(2000));\n\t\t\tath12k_info(ab, "peach wait_hw_mode(%u): left=%lu\\n", hm, left);\n\t\t}',
        1,
    )
    if core_dst.is_symlink() or core_dst.exists():
        core_dst.unlink()
    core_dst.write_text(cs)

    # Clean copy of dp_rx.c and dp_htt.c (no debug sleeps/spam)
    for rel in ('dp_rx.c', 'dp_htt.c'):
        orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k' / rel
        dst = WORK / 'ath12k-src' / rel
        if dst.is_symlink() or dst.exists():
            dst.unlink()
        dst.write_text(orig.read_text())

    # Also log WMI TX/RX & call peach_wmi_timeout_diag on timeout in out/ath12k-src/wmi.c
    wmi_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/wmi.c'
    wmi_dst = WORK / 'ath12k-src/wmi.c'
    ws = wmi_orig.read_text()
    ws = ws.replace(
        'int ath12k_wmi_cmd_send(struct ath12k_wmi_pdev *wmi, struct sk_buff *skb,',
        'struct completion peach_hw_mode_comp;\nint peach_hw_mode_comp_inited;\nextern void peach_wmi_timeout_diag(struct ath12k_base *ab, u32 cmd_id);\nextern void peach_check_ce3_state(struct ath12k_base *ab, const char *tag);\nint ath12k_wmi_cmd_send(struct ath12k_wmi_pdev *wmi, struct sk_buff *skb,',
        1,
    )
    ws = ws.replace(
        '\tmight_sleep();',
        '\tu32 pv_w0 = 0, pv_w1 = 0, pv_w2 = 0;\n'
        '\tif (skb && skb->len >= 16) {\n'
        '\t\tconst u32 *pw = (const u32 *)skb->data;\n'
        '\t\tpv_w0 = pw[1]; pv_w1 = pw[2]; pv_w2 = pw[3];\n'
        '\t}\n'
        '\tmight_sleep();',
        1,
    )
    ws = ws.replace(
        '\tif (ret == -EAGAIN)\n\t\tath12k_warn(wmi_ab->ab, "wmi command %d timeout\\n", cmd_id);',
        '\t{\n'
        '\t\tstatic int tx_cnt;\n'
        '\t\tstatic int post_vdev = -1;\n'
        '\t\tif (cmd_id == WMI_VDEV_START_REQUEST_CMDID)\n'
        '\t\t\tpost_vdev = 0;\n'
        '\t\tif (post_vdev >= 0 && post_vdev < 48) {\n'
        '\t\t\tu32 wk = wmi_ab->ab->mem ? ioread32(wmi_ab->ab->mem + 0x3004) : 0xdead;\n'
        '\t\t\tu32 wn = wmi_ab->ab->mem ? ioread32(wmi_ab->ab->mem + 0x3278) : 0xdead;\n'
        '\t\t\tath12k_info(wmi_ab->ab, "peach pv_wmi[%d]: cmd=0x%x ret=%d wk=0x%x win=0x%x w=(%x,%x,%x)\\n",\n'
        '\t\t\t\t    post_vdev++, cmd_id, ret, wk, wn, pv_w0, pv_w1, pv_w2);\n'
        '\t\t} else if (cmd_id != 0x16001 && tx_cnt < 32) {\n'
        '\t\t\tath12k_info(wmi_ab->ab, "peach wmi_tx[%d]: cmd=0x%x ret=%d cred=%d\\n", tx_cnt, cmd_id, ret, wmi_ab->ab->htc.endpoint[wmi->eid].tx_credits);\n'
        '\t\t}\n'
        '\t\tif (tx_cnt == 2) peach_check_ce3_state(wmi_ab->ab, "post_tx2");\n'
        '\t\telse if (tx_cnt == 3) peach_check_ce3_state(wmi_ab->ab, "post_tx3");\n'
        '\t\tif (cmd_id != 0x16001) tx_cnt++;\n'
        '\t}\n'
        '\tif (ret == -EAGAIN) {\n'
        '\t\tpeach_wmi_timeout_diag(wmi_ab->ab, cmd_id);\n'
        '\t\tath12k_warn(wmi_ab->ab, "wmi command %d timeout\\n", cmd_id);\n'
        '\t}',
        1,
    )
    ws = ws.replace(
        '\t\tif (mode >= WMI_HOST_HW_MODE_MAX)\n\t\t\tcontinue;',
        '\t\tath12k_info(soc, "peach hw_mode[%u]: id=%u phy_bm=0x%x\\n", i, mode, le32_to_cpu(hw_mode_caps->phy_id_map));\n\t\tif (mode >= WMI_HOST_HW_MODE_MAX)\n\t\t\tcontinue;\n\t\tif (mode != WMI_HOST_HW_MODE_SINGLE)\n\t\t\tcontinue;',
        1,
    )
    ws = ws.replace(
        '\tath12k_dbg(ab, ATH12K_DBG_WMI,\n'
        '\t\t   "scan event %s type %d reason %d freq %d req_id %d scan_id %d vdev_id %d state %s (%d)\\n",',
        '\t{ static int se_cnt; if (se_cnt++ < 20) ath12k_info(ab, "peach scan_ev[%d]: %s type=%d reason=%d freq=%d vdev=%d\\n", se_cnt, ath12k_wmi_event_scan_type_str(le32_to_cpu(scan_ev.event_type), le32_to_cpu(scan_ev.reason)), le32_to_cpu(scan_ev.event_type), le32_to_cpu(scan_ev.reason), le32_to_cpu(scan_ev.channel_freq), le32_to_cpu(scan_ev.vdev_id)); }\n'
        '\tath12k_dbg(ab, ATH12K_DBG_WMI,\n'
        '\t\t   "scan event %s type %d reason %d freq %d req_id %d scan_id %d vdev_id %d state %s (%d)\\n",',
        1,
    )
    ws = ws.replace(
        '\tath12k_dbg(ab, ATH12K_DBG_MGMT, "mgmt rx event status %08x\\n",\n'
        '\t\t   rx_ev.status);',
        '\t{ static int mr_cnt; if (mr_cnt++ < 15) ath12k_info(ab, "peach mgmt_rx[%d]: freq=%u len=%u snr=%d pdev=%u st=0x%x\\n", mr_cnt, rx_ev.chan_freq, rx_ev.buf_len, rx_ev.snr, rx_ev.pdev_id, rx_ev.status); }\n'
        '\tath12k_dbg(ab, ATH12K_DBG_MGMT, "mgmt rx event status %08x\\n",\n'
        '\t\t   rx_ev.status);',
        1,
    )
    ws = ws.replace(
        '\tswitch (id) {\n\t\t/* Process all the WMI events here */',
        '\t{\n\t\tstatic int rx_cnt;\n\t\tstatic int key_evt;\n\t\tif (rx_cnt < 24)\n\t\t\tath12k_info(ab, "peach wmi_rx[%d]: evt=0x%x len=%u\\n", rx_cnt++, id, skb->len);\n\t\telse if (key_evt < 64 && id != WMI_MGMT_RX_EVENTID && id != WMI_SCAN_EVENTID && id != 0x16001 && id != 0x16005 && id != 0x4002)\n\t\t\tath12k_info(ab, "peach wmi_ev[%d]: evt=0x%x len=%u\\n", key_evt++, id, skb->len);\n\t\tif (id == 0x4010) {\n\t\t\tu32 *w = (u32 *)skb->data;\n\t\t\tath12k_info(ab, "peach hw_mode_resp(0x4010): len=%u w0=0x%x w1=0x%x w2=0x%x w3=0x%x w4=0x%x\\n",\n\t\t\t\t    skb->len, skb->len>=4?w[0]:0, skb->len>=8?w[1]:0, skb->len>=12?w[2]:0, skb->len>=16?w[3]:0, skb->len>=20?w[4]:0);\n\t\t\tif (peach_hw_mode_comp_inited)\n\t\t\t\tcomplete(&peach_hw_mode_comp);\n\t\t}\n\t}\n\tswitch (id) {\n\t\t/* Process all the WMI events here */',
        1,
    )
    ws = ws.replace(
        'int ath12k_wmi_send_11d_scan_start_cmd(struct ath12k *ar,\n'
        '\t\t\t\t       struct wmi_11d_scan_start_arg *arg)\n{',
        'int ath12k_wmi_send_11d_scan_start_cmd(struct ath12k *ar,\n'
        '\t\t\t\t       struct wmi_11d_scan_start_arg *arg)\n{\n'
        '\t/* Android WCNSS_qcom_cfg.ini sets g11dSupportEnabled=0 on Peach */\n'
        '\tath12k_info(ar->ab, "peach 11d_scan suppressed (g11dSupportEnabled=0)\\n");\n'
        '\treturn -EOPNOTSUPP;',
        1,
    )
    ws = ws.replace(
        '\tlen = sizeof(*cmd);\n\n\tlen += TLV_HDR_SIZE;\n\tif (arg->num_chan)',
        '\t/* v114 fix: strict 2.4GHz-only scan filter for WMI_HOST_HW_MODE_SINGLE Peach (0x110e).\n'
        '\t * Never leak 5GHz/6GHz channels when n_keep==0 (sending 5180/5200/5220 on 2.4GHz vdev=0 caused instant MHI_CB_EE_RDDM!). */\n'
        '\t{\n'
        '\t\tstatic u32 scan_seq;\n'
        '\t\tu32 n_keep = 0, orig = arg->num_chan;\n'
        '\t\tscan_seq++;\n'
        '\t\tif (orig > 0) {\n'
        '\t\t\tfor (u32 k = 0; k < orig; k++) {\n'
        '\t\t\t\tu32 f = arg->chan_list[k] & 0xffff;\n'
        '\t\t\t\tif (f >= 2400 && f <= 2500)\n'
        '\t\t\t\t\targ->chan_list[n_keep++] = arg->chan_list[k];\n'
        '\t\t\t}\n'
        '\t\t\tif (n_keep > 0) {\n'
        '\t\t\t\targ->num_chan = n_keep;\n'
        '\t\t\t} else {\n'
        '\t\t\t\tu32 flags = arg->chan_list[0] & ~0xffffu;\n'
        '\t\t\t\tif (orig == 1) {\n'
        '\t\t\t\t\targ->chan_list[0] = flags | 2462u;\n'
        '\t\t\t\t\targ->num_chan = 1;\n'
        '\t\t\t\t} else {\n'
        '\t\t\t\t\targ->chan_list[0] = flags | 2412u;\n'
        '\t\t\t\t\targ->chan_list[1] = flags | 2437u;\n'
        '\t\t\t\t\targ->chan_list[2] = flags | 2462u;\n'
        '\t\t\t\t\targ->num_chan = 3;\n'
        '\t\t\t\t}\n'
        '\t\t\t}\n'
        '\t\t}\n'
        '\t\tath12k_info(ar->ab, "peach scan_filter: seq=%u orig=%u -> keep=%u (matched=%u)\\n", scan_seq - 1, orig, arg->num_chan, n_keep);\n'
        '\t}\n'
        '\tlen = sizeof(*cmd);\n\n\tlen += TLV_HDR_SIZE;\n\tif (arg->num_chan)',
        1,
    )
    ws = ws.replace(
        '\tret = ath12k_wmi_cmd_send(wmi, skb,\n\t\t\t\t  WMI_START_SCAN_CMDID);',
        '\t/* Force single-MAC non-DBS scan (bit 0 = 0x1, verified from Android qca_cld3_peach_v2.ko scm_scan_start_req) */\n'
        '\tcmd->scan_ctrl_flags_ext |= cpu_to_le32(0x1);\n'
        '\tath12k_info(ar->ab, "peach scan_start: vdev=%u nch=%u ch0=%u ch1=%u ch2=%u nssid=%u flags=0x%x ext=0x%x\\n",\n'
        '\t\t    arg->vdev_id, arg->num_chan,\n'
        '\t\t    arg->num_chan > 0 ? arg->chan_list[0] : 0,\n'
        '\t\t    arg->num_chan > 1 ? arg->chan_list[1] : 0,\n'
        '\t\t    arg->num_chan > 2 ? arg->chan_list[2] : 0,\n'
        '\t\t    arg->num_ssids, le32_to_cpu(cmd->scan_ctrl_flags), le32_to_cpu(cmd->scan_ctrl_flags_ext));\n'
        '\tret = ath12k_wmi_cmd_send(wmi, skb,\n\t\t\t\t  WMI_START_SCAN_CMDID);',
        1,
    )
    if wmi_dst.is_symlink() or wmi_dst.exists():
        wmi_dst.unlink()
    wmi_dst.write_text(ws)

    # Patch generated out/ath12k-src/mac.c (never deps/linux!):
    # Disable STA power-save (WMI_STA_PS_MODE_ENABLED / SUPPORTS_PS) on Peach (0x110e):
    # in v69, 5GHz SAE+4way association succeeded cleanly (sta=6, TQM=2), then mac80211 enabled
    # STA PS ~5s after join finished, putting Peach WCSS into CXPC sleep (wk=0, win=0x40000000, cafecace)
    # and dropping all subsequent DHCP/data frames.
    mac_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/mac.c'
    mac_dst = WORK / 'ath12k-src/mac.c'
    macs = mac_orig.read_text()
    assert '\tenable_ps = arvif->ahvif->ps;' in macs
    macs = macs.replace(
        '\tenable_ps = arvif->ahvif->ps;',
        '\tenable_ps = false; /* peach: keep WCSS awake while associated (prevents post-join CXPC drop) */',
        1,
    )
    assert '\tieee80211_hw_set(hw, SUPPORTS_PS);\n\tieee80211_hw_set(hw, SUPPORTS_DYNAMIC_PS);' in macs
    macs = macs.replace(
        '\tieee80211_hw_set(hw, SUPPORTS_PS);\n\tieee80211_hw_set(hw, SUPPORTS_DYNAMIC_PS);',
        '\t/* peach: do not advertise SUPPORTS_PS / SUPPORTS_DYNAMIC_PS (prevents post-join CXPC sleep) */',
        1,
    )
    assert '#include "mac.h"\n' in macs
    macs = macs.replace('#include "mac.h"\n', '#include "mac.h"\nvoid nw_board_mac(u8 *a);\n', 1)
    old_mac_sel = '\t\tif (i == 0)\n\t\t\tmac_addr = ar->mac_addr;\n\t\telse\n\t\t\tmac_addr = ab->mac_addr;\n'
    assert old_mac_sel in macs
    macs = macs.replace(
        old_mac_sel,
        '\t\tif (!is_valid_ether_addr(ar->mac_addr) ||\n'
        '\t\t    (!ar->mac_addr[0] && ar->mac_addr[1] == 0x03 && ar->mac_addr[2] == 0x7f)) {\n'
        '\t\t\tnw_board_mac(ar->mac_addr);\n'
        '\t\t\tar->mac_addr[4] += ar->pdev_idx;\n'
        '\t\t}\n'
        '\t\tif (!is_valid_ether_addr(ab->mac_addr) ||\n'
        '\t\t    (!ab->mac_addr[0] && ab->mac_addr[1] == 0x03 && ab->mac_addr[2] == 0x7f)) {\n'
        '\t\t\tnw_board_mac(ab->mac_addr);\n'
        '\t\t}\n' + old_mac_sel,
        1,
    )
    assert '\t\tif (vif->cfg.assoc)\n\t\t\tath12k_bss_assoc(ar, arvif, info);' in macs
    macs = macs.replace(
        '\t\tif (vif->cfg.assoc)\n\t\t\tath12k_bss_assoc(ar, arvif, info);',
        '\t\tif (vif->cfg.assoc) {\n'
        '\t\t\tath12k_bss_assoc(ar, arvif, info);\n'
        '\t\t\t{\n'
        '\t\t\t\tint ps_rc = ath12k_wmi_pdev_set_ps_mode(ar, arvif->vdev_id, WMI_STA_PS_MODE_DISABLED);\n'
        '\t\t\t\tint id_rc = ath12k_wmi_pdev_set_param(ar, WMI_PDEV_PARAM_IDLE_PS_CONFIG, 0, ar->pdev->pdev_id);\n'
        '\t\t\t\tstruct ath12k_dp_link_vif *dlv = ath12k_dp_vif_to_dp_link_vif(&ahvif->dp_vif, arvif->link_id);\n'
        '\t\t\t\tath12k_info(ar->ab, "peach assoc: vdev=%d ps_dis=%d idle_dis=%d bank=%d ast=(%u,%u) encap=%d\\n",\n'
        '\t\t\t\t\t    arvif->vdev_id, ps_rc, id_rc, dlv ? dlv->bank_id : -1,\n'
        '\t\t\t\t\t    dlv ? dlv->ast_idx : 0, dlv ? dlv->ast_hash : 0, ahvif->dp_vif.tx_encap_type);\n'
        '\t\t\t}\n'
        '\t\t}',
        1,
    )
    assert '\t/* allow device to enter IMPS */\n\tif (ab->hw_params->idle_ps) {' in macs
    macs = macs.replace(
        '\t/* allow device to enter IMPS */\n\tif (ab->hw_params->idle_ps) {',
        '\t/* peach: explicitly forbid IMPS and PCIe L1SS in firmware at pdev start */\n'
        '\t{\n'
        '\t\tint id0 = ath12k_wmi_pdev_set_param(ar, WMI_PDEV_PARAM_IDLE_PS_CONFIG, 0, pdev->pdev_id);\n'
        '\t\tint l10 = ath12k_wmi_pdev_set_param(ar, WMI_PDEV_PARAM_L1SS_ENABLE, 0, pdev->pdev_id);\n'
        '\t\tath12k_info(ab, "peach pdev_ps_off: pdev=%u idle=%d l1ss=%d\\n", pdev->pdev_id, id0, l10);\n'
        '\t}\n'
        '\t/* allow device to enter IMPS */\n\tif (ab->hw_params->idle_ps) {',
        1,
    )
    vdev_sync_anchor = (
        '\tret = ath12k_mac_vdev_setup_sync(ar);\n'
        '\tif (ret) {\n'
        '\t\tath12k_warn(ab, "failed to synchronize setup for vdev %i %s: %d\\n",\n'
        '\t\t\t    arg.vdev_id, restart ? "restart" : "start", ret);\n'
        '\t\treturn ret;\n'
        '\t}'
    )
    assert vdev_sync_anchor in macs
    macs = macs.replace(
        vdev_sync_anchor,
        vdev_sync_anchor + '\n'
        '\t{\n'
        '\t\tint pc_rc = ath12k_wmi_vdev_set_param_cmd(ar, arvif->vdev_id, WMI_VDEV_PARAM_IS_POWER_COLLAPSE_ALLOWED, 0);\n'
        '\t\tint ps_rc = ath12k_wmi_pdev_set_ps_mode(ar, arvif->vdev_id, WMI_STA_PS_MODE_DISABLED);\n'
        '\t\tath12k_info(ab, "peach vdev_start: vdev=%d freq=%u mode=%d restart=%d pc_dis=%d ps_dis=%d\\n",\n'
        '\t\t\t    arvif->vdev_id, arg.freq, arg.mode, restart ? 1 : 0, pc_rc, ps_rc);\n'
        '\t}',
        1,
    )
    if mac_dst.is_symlink() or mac_dst.exists():
        mac_dst.unlink()
    bss_auth_anchor = (
        '\t/* Authorize BSS Peer */\n'
        '\tif (is_auth) {'
    )
    assert bss_auth_anchor in macs
    macs = macs.replace(
        bss_auth_anchor,
        '\t{\n'
        '\t\tstruct ath12k_dp_link_vif *dlv = ath12k_dp_vif_to_dp_link_vif(&ahvif->dp_vif, arvif->link_id);\n'
        '\t\tint pc_rc = ath12k_wmi_vdev_set_param_cmd(ar, arvif->vdev_id, WMI_VDEV_PARAM_IS_POWER_COLLAPSE_ALLOWED, 0);\n'
        '\t\tint ps_rc = ath12k_wmi_pdev_set_ps_mode(ar, arvif->vdev_id, WMI_STA_PS_MODE_DISABLED);\n'
        '\t\tint id_rc = ath12k_wmi_pdev_set_param(ar, WMI_PDEV_PARAM_IDLE_PS_CONFIG, 0, ar->pdev->pdev_id);\n'
        '\t\tint l1_rc = ath12k_wmi_pdev_set_param(ar, WMI_PDEV_PARAM_L1SS_ENABLE, 0, ar->pdev->pdev_id);\n'
        '\t\tath12k_info(ar->ab, "peach bss_assoc: vdev=%d is_auth=%d bank=%d ast=(%u,%u) encap=%d ps=(%d,%d,%d,%d)\\n",\n'
        '\t\t\t    arvif->vdev_id, is_auth ? 1 : 0, dlv ? dlv->bank_id : -1,\n'
        '\t\t\t    dlv ? dlv->ast_idx : 0, dlv ? dlv->ast_hash : 0, ahvif->dp_vif.tx_encap_type,\n'
        '\t\t\t    pc_rc, ps_rc, id_rc, l1_rc);\n'
        '\t}\n' + bss_auth_anchor,
        1,
    )
    sta_auth_anchor = (
        '\tif (vif->type == NL80211_IFTYPE_STATION && arvif->is_up) {\n'
        '\t\tret = ath12k_wmi_set_peer_param(ar, arsta->addr,\n'
        '\t\t\t\t\t\tarvif->vdev_id,\n'
        '\t\t\t\t\t\tWMI_PEER_AUTHORIZE,\n'
        '\t\t\t\t\t\t1);'
    )
    assert sta_auth_anchor in macs
    macs = macs.replace(
        sta_auth_anchor,
        sta_auth_anchor + '\n'
        '\t\t{\n'
        '\t\t\tint pc2 = ath12k_wmi_vdev_set_param_cmd(ar, arvif->vdev_id, WMI_VDEV_PARAM_IS_POWER_COLLAPSE_ALLOWED, 0);\n'
        '\t\t\tint ps2 = ath12k_wmi_pdev_set_ps_mode(ar, arvif->vdev_id, WMI_STA_PS_MODE_DISABLED);\n'
        '\t\t\tath12k_info(ar->ab, "peach sta_auth: vdev=%d is_up=%d ret=%d pc=%d ps=%d\\n", arvif->vdev_id, arvif->is_up ? 1 : 0, ret, pc2, ps2);\n'
        '\t\t}',
        1,
    )
    mac_dst.write_text(macs)

    # Patch out/ath12k-src/wifi7/hal.c (never deps/linux!) to match Android qca_cld3_peach_v2.ko
    # hal_cookie_conversion_reg_cfg_generic_be (0x43de48-0x43de8c):
    #   - WBM_SW_COOKIE_CFG2 (0x00a34090) |= BIT(6) (0x40)
    #   - WBM + 0x7c (0x00a3407c) |= BIT(17) (0x20000)
    hal_orig = MODULE / 'deps/linux/drivers/net/wireless/ath/ath12k/wifi7/hal.c'
    hal_dst = WORK / 'ath12k-src/wifi7/hal.c'
    hals = hal_orig.read_text()
    cc_anchor = (
        '\t/* Enable Cookie conversion for WBM2SW Rings */\n'
        '\tval = ath12k_hif_read32(ab, wbm_base + HAL_WBM_SW_COOKIE_CONVERT_CFG);\n'
        '\tval |= u32_encode_bits(1, HAL_WBM_SW_COOKIE_CONV_CFG_GLOBAL_EN) |\n'
        '\t       hal->hal_params->wbm2sw_cc_enable;\n\n'
        '\tath12k_hif_write32(ab, wbm_base + HAL_WBM_SW_COOKIE_CONVERT_CFG, val);'
    )
    assert cc_anchor in hals
    hals = hals.replace(
        '\tval |= u32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_RELEASE_PATH_EN) |\n'
        '\t\tu32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_ERR_PATH_EN) |\n'
        '\t\tu32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_CONV_IND_EN);',
        '\tval |= u32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_RELEASE_PATH_EN) |\n'
        '\t\tu32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_ERR_PATH_EN) |\n'
        '\t\tu32_encode_bits(1, HAL_WBM_SW_COOKIE_CFG_CONV_IND_EN) | BIT(6);',
        1,
    )
    hals = hals.replace(
        cc_anchor,
        cc_anchor + '\n'
        '\t{\n'
        '\t\tu32 r7c = ath12k_hif_read32(ab, wbm_base + 0x7c);\n'
        '\t\tr7c |= BIT(17);\n'
        '\t\tath12k_hif_write32(ab, wbm_base + 0x7c, r7c);\n'
        '\t\tath12k_info(ab, "peach cc_cfg: cfg2=0x%x r7c=0x%x conv=0x%x\\n",\n'
        '\t\t\t    ath12k_hif_read32(ab, wbm_base + HAL_WBM_SW_COOKIE_CFG2), r7c, val);\n'
        '\t}',
        1,
    )
    hals = hals.replace(
        '\tath12k_hif_write32(ab, HAL_TCL_SW_CONFIG_BANK_ADDR + 4 * bank_id,\n\t\t\t   bank_config);',
        '\tath12k_hif_write32(ab, HAL_TCL_SW_CONFIG_BANK_ADDR + 4 * bank_id,\n\t\t\t   bank_config);\n'
        '\tath12k_info(ab, "peach bank_cfg: id=%u val=0x%x\\n", bank_id, bank_config);',
        1,
    )
    if hal_dst.is_symlink() or hal_dst.exists():
        hal_dst.unlink()
    hal_dst.write_text(hals)

    # Instrument out/ath12k-src/wifi7/dp_tx.c (preserving UniXNU-sheng's EAPOL patch!) for ring0 + TX/WBM X-ray telemetry
    dptx_dst = WORK / 'ath12k-src/wifi7/dp_tx.c'
    dptx_s = dptx_dst.read_text()
    if '#include "../hif.h"' not in dptx_s:
        dptx_s = dptx_s.replace('#include "hal_tx.h"', '#include "hal_tx.h"\n#include "../hif.h"', 1)
    if 'peach: force ring0' not in dptx_s:
        assert '\tti.ring_id = ring_selector % dp->hw_params->max_tx_ring;' in dptx_s
        dptx_s = dptx_s.replace(
            '\tti.ring_id = ring_selector % dp->hw_params->max_tx_ring;',
            '\tti.ring_id = 0; /* peach: force ring0 (TCL0 -> WBM2SW0 -> MSI bit 8, proven working in v69) */',
            1,
        )
    # Replace any debug MMIO reads inside tcl_ring->lock (which switched BAR0 window 4x/pkt during DHCP burst!)
    old_dpr = (
        '\tath12k_hal_srng_access_end(ab, tcl_ring);\n'
        '\t{\n'
        '\t\tstatic int dpr_cnt;\n'
        '\t\tif (dpr_cnt < 4) {\n'
        '\t\t\tstruct hal_srng *comp_ring = &hal->srng_list[tx_ring->tcl_comp_ring.ring_id];\n'
        '\t\t\tu32 tcl_hp = ath12k_hif_read32(ab, tcl_ring->hwreg_base[HAL_SRNG_REG_GRP_R2]);\n'
        '\t\t\tu32 tcl_tp = ath12k_hif_read32(ab, tcl_ring->hwreg_base[HAL_SRNG_REG_GRP_R2] + 4);\n'
        '\t\t\tu32 comp_hp = ath12k_hif_read32(ab, comp_ring->hwreg_base[HAL_SRNG_REG_GRP_R2]);\n'
        '\t\t\tu32 comp_tp = ath12k_hif_read32(ab, comp_ring->hwreg_base[HAL_SRNG_REG_GRP_R2] + 4);\n'
        '\t\t\tu32 tcl_mem_tp = tcl_ring->u.src_ring.tp_addr ? *(volatile u32 *)tcl_ring->u.src_ring.tp_addr : 0xffffffff;\n'
        '\t\t\tu32 comp_mem_hp = comp_ring->u.dst_ring.hp_addr ? *(volatile u32 *)comp_ring->u.dst_ring.hp_addr : 0xffffffff;\n'
        '\t\t\tath12k_info(ab, "peach dp_tx_ring[%d]: tcl(sw_hp=%u hw=%u/%u mem_tp=%u) comp(hw=%u/%u mem_hp=%u)\\n",\n'
        '\t\t\t\t    dpr_cnt++, tcl_ring->u.src_ring.hp, tcl_hp, tcl_tp, tcl_mem_tp, comp_hp, comp_tp, comp_mem_hp);\n'
        '\t\t}\n'
        '\t}\n\n'
        '\tspin_unlock_bh(&tcl_ring->lock);'
    )
    new_dpr = (
        '\tath12k_hal_srng_access_end(ab, tcl_ring);\n'
        '\tspin_unlock_bh(&tcl_ring->lock);'
    )
    if old_dpr in dptx_s:
        dptx_s = dptx_s.replace(old_dpr, new_dpr, 1)
    dptx_dst.write_text(dptx_s)


def build_ath12k_objects(*, module: Path, out: Path, triple: str = 'arm64e-apple-ios27.0.0'):
    MODULE = module.resolve()
    OUT = out.resolve()
    TRIPLE = triple
    WORK = OUT / 'src-work'
    OUT.mkdir(parents=True, exist_ok=True)
    raw = OUT / 'raw'
    raw.mkdir(exist_ok=True)
    for sub in ('ath12k-src', 'mhi-src'):
        dst_sub = WORK / sub
        if dst_sub.exists():
            shutil.rmtree(dst_sub)
        shutil.copytree(MODULE / 'out' / sub, dst_sub, symlinks=False)
    patch_peach_pci(MODULE, WORK)

    resource = subprocess.check_output([CLANG, '-print-resource-dir'], text=True).strip() + '/include'
    flags = [
        '-target', TRIPLE, '-fptrauth-function-pointer-type-discrimination', '-mkernel', '-O2', '-g0', '-ffreestanding', '-fno-builtin', '-fno-common',
        '-fno-strict-aliasing', '-fwrapv', '-fno-stack-protector', '-Wno-incompatible-pointer-types',
        '-Wno-error', '-fno-delete-null-pointer-checks', '-mgeneral-regs-only', '-momit-leaf-frame-pointer',
        '-std=gnu11', '-w',
        '-DCONFIG_ATH12K_DEBUG', '-DCONFIG_CFG80211=1', '-DCONFIG_MAC80211=1',
        '-DCONFIG_MAC80211_STA_HASH_MAX_SIZE=0', '-DCONFIG_MAC80211_RC_DEFAULT=""',
        '-nostdinc', '-isystem', str(MODULE / 'shim/libc'), '-isystem', resource, '-include', 'lx_pci.h',
        '-I', str(MODULE / 'shim/include'), '-I', str(MODULE / 'include'),
        '-I', str(MODULE / 'out/pinned'), '-I', str(MODULE / 'src'), '-I', str(MODULE / 'out'),
    ]
    trees = {
        'ath12k': ['-I', str(WORK / 'ath12k-src'), '-I', str(WORK / 'ath12k-src/wifi7')],
        'mhi': ['-I', str(WORK / 'mhi-src')],
        'qmi': ['-I', str(MODULE / 'out/os-src')],
        'mac80211': ['-I', str(MODULE / 'out/mac80211')],
        'cfg80211': ['-I', str(MODULE / 'out/cfg80211')],
        'generated': ['-I', str(MODULE / 'out/cfg80211')],
        'crypto': ['-I', str(MODULE / 'shim/crypto'), '-I', str(MODULE / 'out/crypto')],
    }

    lines = [l.strip() for l in (MODULE / 'tools/sources.txt').read_text().splitlines() if l.strip() and not l.strip().startswith('#')]
    # Ensure hal_qcc2072.c is included for Peach/QCC2072!
    if 'ath12k:wifi7/hal_qcc2072.c' not in lines:
        lines.append('ath12k:wifi7/hal_qcc2072.c')

    jobs = []
    for line in lines:
        tree, _, name = line.partition(':') if ':' in line else ('', '', line)
        if tree == 'ath12k':
            src = WORK / 'ath12k-src' / name
        elif tree == 'mhi':
            src = WORK / 'mhi-src' / name
        elif tree == 'qmi':
            src = MODULE / 'out/os-src' / name
        elif tree in ('mac80211', 'cfg80211', 'crypto'):
            src = MODULE / 'out' / tree / name
        elif tree == 'generated':
            src = MODULE / 'out' / name
        else:
            src = MODULE / name
        obj = OUT / (('w7_' if '/wifi7/' in str(src) else tree + '_' if tree else '') + src.stem + '.o')
        extra = trees.get(tree, trees['ath12k'] if name.startswith('src/') else [])
        if name.startswith('src/nw_cfg80211_'):
            extra = trees['cfg80211']
        if name == 'src/nw_fils.c':
            extra = trees['mac80211']
        if name == 'src/nw_crypto_mac80211.c':
            extra = trees['crypto'] + trees['mac80211']
        if tree == 'crypto' and name == 'aes-siv.c':
            extra = [*extra, '-Daes_siv_encrypt=nw_aes_siv_encrypt', '-Daes_siv_decrypt=nw_aes_siv_decrypt']
        jobs.append((src, obj, extra))

    def build_one(job):
        src, obj, extra = job
        raw_obj = raw / obj.name
        if raw_obj.exists() and tree not in ('ath12k', 'mhi') and raw_obj.stat().st_mtime >= src.stat().st_mtime:
            return raw_obj
        cmd = [CLANG, '-c', *extra, *flags, str(src), '-o', str(raw_obj)]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            sys.stderr.write(f'FAILED {src}:\n{r.stderr}\n')
            raise SystemExit(1)
        return raw_obj

    with ThreadPoolExecutor(8) as pool:
        raw_objs = list(pool.map(build_one, jobs))

    keep = {
        '_nw_wifi_bss_count', '_nw_wifi_bss_get', '_nw_wifi_buffer_pool_configure', '_nw_wifi_buffer_pool_trim',
        '_nw_wifi_buffer_stats_get', '_nw_wifi_connect', '_nw_wifi_control_attach', '_nw_wifi_control_detach',
        '_nw_wifi_control_receive', '_nw_wifi_control_stats_get', '_nw_wifi_control_transport_set', '_nw_wifi_control_writable',
        '_nw_wifi_disconnect', '_nw_wifi_irq_mode', '_nw_wifi_irq_pending', '_nw_wifi_link_state',
        '_nw_wifi_poll', '_nw_wifi_power', '_nw_wifi_scan', '_nw_wifi_scan_frequencies',
        '_nw_wifi_set_events', '_nw_wifi_set_platform', '_nw_wifi_start', '_nw_wifi_stats',
        '_nw_wifi_status_get', '_nw_wifi_step', '_nw_wifi_stop', '_nw_wifi_trigger_recovery',
        '_nw_wifi_tx', '_nw_wifi_tx_packet', '_nw_wifi_tx_reasons', '_nw_wifi_wait_ms',
        '_nw_wifi_where',
    }
    names = set()
    for o in raw_objs:
        out_nm = subprocess.check_output([LLVM_NM, '-g', '--defined-only', str(o)], text=True)
        for line in out_nm.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[2] not in keep:
                names.add(parts[2])
    mapping = OUT / 'rename.txt'
    mapping.write_text(''.join(f'{n} _nwk{n}\n' for n in sorted(names)))

    objs = [o for _, o, _ in jobs]
    def rename_one(pair):
        src_o, dst_o = pair
        shutil.copyfile(src_o, dst_o)
        subprocess.run([LLVM_OBJCOPY, f'--redefine-syms={mapping}', str(dst_o)], check=True)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(rename_one, zip(raw_objs, objs)))

    print(f'SUCCESS Ath12kWifi from source: {len(objs)} objects, {len(names)} renamed syms')
    return objs


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--module', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--triple', default='arm64e-apple-ios27.0.0')
    a = ap.parse_args()
    build_ath12k_objects(module=a.module, out=a.out, triple=a.triple)
