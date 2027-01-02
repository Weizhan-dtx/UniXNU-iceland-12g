// SPDX-License-Identifier: BSD-2-Clause-Patent
// OnePlus Pad 3 Pro (OPD2513 / SM8850P) Oryon V3 CPU Frequency Control via ARM SCMI Protocol 0x13
// over qcom,pdp0@0x19980000 + pdp-sram@81f08000 (verified from live.dts lines 131-271 & 13427-13514).
//
// Hardware facts (live.dts):
//   - Cluster 0 (6x Oryon M cores cpu@0..500):   clocks = <pdp-scmi-perf 0> -> SCMI Perf Domain 0
//   - Cluster 1 (2x Oryon P cores cpu@10000..1): clocks = <pdp-scmi-perf 1> -> SCMI Perf Domain 1
//   - pdp-sram@81f08000: pdp_rx (scmi-shmem@0, 0x80 B) @ 0x81f08000, pdp_tx (scmi-shmem@100, 0x80 B) @ 0x81f08100
//   - qcom,pdp0@0x19980000: tx @ 0x19980000 (0x300), rx @ 0x17610000 (0x4c08), mboxes = <pdp0 0, pdp0 1>
//   - qcom-cpucp-mbox.c: APSS_CPUCP_TX_MBOX_CMD(ch) = 0x100 + ch * 8, +0x4 cmd word (0x104 for ch 0).
//
// Boot args:
//   cpufreq=1  read-only probe: query SCMI Base/Perf versions, domain OPP tables & current clocks
//   cpufreq=2  set Cluster 0 & Cluster 1 to highest allowed OPP (optional cpufreq-cap=<MHz>) + verify readback
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceMemory.h>
#include <IOKit/IOMemoryDescriptor.h>
#include <kern/thread.h>
#include <kern/clock.h>
#include <pexpert/pexpert.h>
#include <stdint.h>
#include <string.h>

extern "C" {
#include "QcomRpmh.h"
void iceland_gpu_telemetry(uint32_t out[6]) __attribute__((weak_import));
uint32_t iceland_dpu_activity_seq(void) __attribute__((weak_import));
uint32_t iceland_dpu_dfps_hz(void) __attribute__((weak_import));
int iceland_dpu_dfps_idle_set(bool enterIdle) __attribute__((weak_import));
int iceland_dpu_dfps_vfp_step(bool enterIdle) __attribute__((weak_import));
volatile uint32_t iceland_thermal_unlock = 1u; // author Mode 3 couples thermal-unlock=1 (hardware hard limits still apply)
volatile uint32_t iceland_perf_mode = 3u; // default Mode 3 Extreme (author's 4.608GHz+1200MHz tuned profile; override via iceland-perf-mode=0..3)
volatile uint32_t iceland_vsync_pace_hz = 0u; // 0=省电(PowerSave), 1=均衡(Balanced), 2=性能(Performance), 3=极致(Extreme)
void iceland_power_log(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
void iceland_cpufreq_probe(void);
void iceland_cpufreq_sleep(bool entering);
void iceland_input_boost(uint32_t ms);
void iceland_gpu_input_boost(uint32_t ms) __attribute__((weak_import));
void iceland_gpu_activity_notify(uint32_t busyPct);
int32_t iceland_soc_max_temp_deci(void);
int32_t iceland_cpu_temp_deci(unsigned domain);
uint32_t iceland_cpu_temp_checks(void);
int32_t iceland_battery_temp_deci(void) __attribute__((weak_import));
extern volatile uint32_t iceland_pm_lpm __attribute__((weak_import));
void iceland_thermal_update_iopm(uint32_t warn, uint32_t cpuSpeedPct) __attribute__((weak_import));
void iceland_cpu_telemetry(uint32_t out[8]);
// XNU kernel per-CPU load telemetry (statically linked into kernel, weak_import for safety).
extern void *processor_array[] __attribute__((weak_import));
extern void processor_cpu_load_info(void *processor, uint32_t ticks[4]) __attribute__((weak_import));
}

namespace {
volatile uint64_t gBootBoostUntilNs = 0;
volatile uint64_t gBootCapUntilNs = 0;
volatile uint64_t gInputBoostUntilNs = 0;
volatile uint64_t gGpuLightUntilNs = 0;
volatile uint64_t gGpuHeavyUntilNs = 0;
volatile uint64_t gWakeCapUntilNs = 0;
volatile uint32_t gWakeFreshSample = 0;
volatile int32_t  gSocMaxTempDeci = 450;
volatile uint32_t gBoostWait = 0;
volatile uint32_t gCpuSleepLocked = 0;
volatile uint32_t gCpuSleepParked = 0;
volatile uint32_t gCpuWorkerReady = 0;
volatile uint32_t gCpuLiveMHz[2]      = { 0u, 0u };
volatile uint32_t gCpuLiveMaxMHz[2]   = { 0u, 0u };
volatile uint32_t gCpuLiveUtilPct[2]  = { 0u, 0u };
volatile int32_t  gCpuLiveTempDeci[2] = { -1000, -1000 };
volatile uint32_t gCpuTempChecks      = 0u;

uint64_t nowNs() {
    uint64_t ns = 0;
    absolutetime_to_nanoseconds(mach_absolute_time(), &ns);
    return ns;
}

constexpr uint64_t kPdpSramBase   = 0x81f08000ULL;
constexpr uint64_t kPdpSramSize   = 0x1000ULL;     // covers 0x81f08000 (rx) and 0x81f08100 (tx)
constexpr uint32_t kPdpTxShmemOff = 0x100u;        // pdp_tx = 0x81f08100 (0x80 B)
constexpr uint64_t kPdpTxMboxBase = 0x19980000ULL; // qcom,pdp0 tx doorbell
constexpr uint64_t kPdpTxMboxSize = 0x1000ULL;
constexpr uint32_t kTxMboxCmd0Off = 0x100u;        // APSS_CPUCP_TX_MBOX_CMD(0)
constexpr uint32_t kTxMboxCmdWord = 0x104u;        // + APSS_CPUCP_MBOX_CMD_OFF (0x4)

// SM8850P PDP fast-channel LEVEL_SET registers (channel 3 cmd + doorbell 0xf)
constexpr uint64_t kFcPageBase[2] = { 0x19980000ULL, 0x1a980000ULL };
constexpr uint32_t kFcCmdOff      = 0x118u;
constexpr uint32_t kFcDbOff       = 0x11cu;
constexpr uint32_t kFcDbSet       = 0xfu;

// SM8850P CPU TSENS TM blocks: tsens1 (0x0c22a000, 12 sensors -> dom0), tsens3 (0x0c22c000, 4 sensors -> dom1)
// Note: 3nm Oryon Gen 3 die hotspot easily reaches 92-100 C during brief 4.4 GHz single-core bursts
// while battery/chassis stay cool (<35 C); Qualcomm tj_cfg is 105.0 C. Use smooth staged die step-down
// up to 104.0 C while keeping strict battery thermal caps (40.5 / 42.5 / 44.5 C) intact.
constexpr uint64_t kTsensBase[2]  = { 0x0c22a000ULL, 0x0c22c000ULL };
constexpr uint32_t kTsensCount[2] = { 12u, 4u };

// APSS RSC DRV2 (0x18920000, TCS +0xd00): WCN uses TCS 0, ADSP uses TCS 1, CPU BCM uses TCS 2.
constexpr uint64_t kCmdDbBase = 0x81c60000ULL;
constexpr uint64_t kCmdDbSize = 0x00020000ULL;
constexpr uint64_t kRscDrv    = 0x18920000ULL;
constexpr uint32_t kRscTcs    = 0x0d00u;
constexpr unsigned kBcmTcs    = 2u;
constexpr uint32_t kBcmCommitBit = 1u << 30;
constexpr uint32_t kBcmValidBit  = 1u << 29;
constexpr uint32_t kBcmVoteMax   = 0x3fffu;
constexpr uint32_t kAcvActiveWord = kBcmCommitBit | kBcmValidBit | 2u;
constexpr uint32_t kCpuBcmDdrKHz[5]  = { 0u, 1555000u, 3187000u, 4224000u, 5333000u };
constexpr uint32_t kCpuBcmLlccKHz[5] = { 0u,  533000u,  806000u, 1066000u, 1350000u };
constexpr int32_t  kHotDeci       = 980;   // 98.0 C: gentle step-down to high sustained floor
constexpr int32_t  kCoolDeci      = 940;   // 94.0 C: responsive climb back up (+2 levels / 500 ms)
constexpr int32_t  kTooHotDeci    = 1000;  // 100.0 C: fast step-down to warm sustained floor + 1.5 s hold
constexpr int32_t  kEmergDeci     = 1020;  // 102.0 C: one-shot hard clamp (3 C margin below 105 C tj_cfg)

// Standard ARM SCMI shared memory layout (DEN0056)
struct ScmiShmem {
    uint32_t reserved;
    uint32_t channel_status;  // bit 0: 1 = free, 0 = busy; bit 1: error
    uint32_t reserved2[2];
    uint32_t flags;           // bit 0: 0 = polling, 1 = interrupt
    uint32_t length;          // 4 + payload bytes
    uint32_t msg_header;      // [27:18]=token, [17:10]=proto_id, [9:8]=type(0=cmd), [7:0]=msg_id
    uint32_t payload[24];
};

constexpr uint8_t kProtoBase = 0x10u;
constexpr uint8_t kProtoPerf = 0x13u;

constexpr uint8_t kMsgVersion         = 0x00u;
constexpr uint8_t kMsgAttributes      = 0x01u;
constexpr uint8_t kPerfDomainAttrs    = 0x03u;
constexpr uint8_t kPerfDescribeLevels = 0x04u;
constexpr uint8_t kPerfLevelSet       = 0x07u;
constexpr uint8_t kPerfLevelGet       = 0x08u;

struct Win { IOMemoryMap *map = nullptr; uintptr_t va = 0; };

bool mapWin(Win &w, uint64_t base, uint64_t size) {
    IODeviceMemory *m = IODeviceMemory::withRange(base, size);
    w.map = m ? m->map(kIOMapAnywhere | kIOMapInhibitCache) : nullptr;
    if (m) m->release();
    w.va = w.map ? static_cast<uintptr_t>(w.map->getVirtualAddress()) : 0;
    return w.va != 0;
}

inline uint32_t rd32(uintptr_t addr) {
    uint32_t v = *reinterpret_cast<volatile uint32_t *>(addr);
    __asm__ volatile("dsb ld" ::: "memory");
    return v;
}
inline void wr32(uintptr_t addr, uint32_t v) {
    *reinterpret_cast<volatile uint32_t *>(addr) = v;
    __asm__ volatile("dsb sy" ::: "memory");
}

struct ScmiCtx {
    Win sram, txMbox;
    uint32_t token = 1;
    bool use64Doorbell = false;
};

int scmiXfer(ScmiCtx &ctx, uint8_t proto, uint8_t msgId,
             const uint32_t *txWords, unsigned txCount,
             uint32_t *rxWords, unsigned maxRxWords, unsigned *outRxWords) {
    uintptr_t sh = ctx.sram.va + kPdpTxShmemOff;
    uint32_t st = rd32(sh + 0x04);
    if (st == 0xffffffffu) return -19;
    for (unsigned t = 0; t < 200 && !(st & 1u); ++t) {
        IODelay(100);
        st = rd32(sh + 0x04);
    }
    if (!(st & 1u)) return -110;

    uint32_t tok = (ctx.token++) & 0x3ffu;
    uint32_t hdr = (tok << 18) | ((uint32_t)proto << 10) | (uint32_t)msgId;

    wr32(sh + 0x10, 0u);                              // flags = 0 (polling)
    wr32(sh + 0x14, 4u + txCount * 4u);               // length
    wr32(sh + 0x18, hdr);                             // msg_header
    for (unsigned i = 0; i < txCount; ++i) {
        wr32(sh + 0x1c + i * 4u, txWords[i]);
    }
    // Clear channel_status bit 0 -> busy
    wr32(sh + 0x04, 0u);

    // Ring qcom,pdp0 TX channel 0 doorbell:
    // Standard qcom-cpucp-mbox writes 1 to +0x104 (APSS_CPUCP_TX_MBOX_CMD(0) + APSS_CPUCP_MBOX_CMD_OFF).
    if (ctx.use64Doorbell) {
        wr32(ctx.txMbox.va + kTxMboxCmd0Off, 1u);
    }
    wr32(ctx.txMbox.va + kTxMboxCmdWord, 1u);

    // Poll for completion (channel_status bit 0 set back to 1 by PDP firmware, up to 50 ms)
    bool done = false;
    for (unsigned t = 0; t < 500; ++t) {
        st = rd32(sh + 0x04);
        if (st & 1u) { done = true; break; }
        IODelay(100);
    }
    if (!done) return -110;
    if (st & 2u) return -5;

    uint32_t rlen = rd32(sh + 0x14);
    if (rlen < 8u || rlen > 0x64u) return -22;
    unsigned words = (rlen - 4u) / 4u;
    uint32_t status = rd32(sh + 0x1c);
    if (outRxWords) *outRxWords = words > 1 ? words - 1 : 0;
    for (unsigned i = 1; i < words && (i - 1) < maxRxWords; ++i) {
        rxWords[i - 1] = rd32(sh + 0x1c + i * 4u);
    }
    return (int32_t)status;
}

struct PerfOpp {
    uint32_t perfVal;
    uint32_t powerCost;
    uint32_t latency;
    uint32_t freqKHz;  // SCMI v3.1+ level_index / indicative_freq or perfVal * freq_scale
};

void cpufreqWorker(void *arg, wait_result_t) {
    const unsigned mode = static_cast<unsigned>(reinterpret_cast<uintptr_t>(arg));
    unsigned capMHz = 0;
    (void)PE_parse_boot_argn("cpufreq-cap", &capMHz, sizeof capMHz);
    IOSleep(1200);

    ScmiCtx ctx;
    if (!mapWin(ctx.sram, kPdpSramBase, kPdpSramSize) ||
        !mapWin(ctx.txMbox, kPdpTxMboxBase, kPdpTxMboxSize)) {
        iceland_power_log("[cpufreq] MMIO map failed\n");
        thread_terminate(current_thread());
        return;
    }

    const uint32_t initSt = rd32(ctx.sram.va + kPdpTxShmemOff + 0x04);
    iceland_power_log("[cpufreq] SM8850P PDP-SCMI probe mode=%u cap=%uMHz shmem_st=0x%08x\n",
                      mode, capMHz, initSt);

    uint32_t rx[20] = {};
    unsigned rxN = 0;
    int rc = scmiXfer(ctx, kProtoBase, kMsgVersion, nullptr, 0, rx, 20, &rxN);
    if (rc == -110) {
        // Fallback: retry doorbell writing both low and high 32-bit words of channel 0
        ctx.use64Doorbell = true;
        // Restore channel free if timed out? Wait: only retry if PDP freed it or try once more cleanly
        iceland_power_log("[cpufreq] PDP-SCMI base version timeout on +0x104 (st=0x%08x), retrying 64b doorbell\n",
                          rd32(ctx.sram.va + kPdpTxShmemOff + 0x04));
        wr32(ctx.sram.va + kPdpTxShmemOff + 0x04, 1u);
        rc = scmiXfer(ctx, kProtoBase, kMsgVersion, nullptr, 0, rx, 20, &rxN);
    }
    if (rc != 0) {
        iceland_power_log("[cpufreq] PDP-SCMI BASE_VERSION failed rc=%d (st=0x%08x)\n",
                          rc, rd32(ctx.sram.va + kPdpTxShmemOff + 0x04));
        thread_terminate(current_thread());
        return;
    }
    const uint32_t baseVer = rxN >= 1 ? rx[0] : 0;

    uint32_t perfVer = 0, perfAttr = 0;
    rc = scmiXfer(ctx, kProtoPerf, kMsgVersion, nullptr, 0, rx, 20, &rxN);
    if (rc == 0 && rxN >= 1) perfVer = rx[0];
    rc = scmiXfer(ctx, kProtoPerf, kMsgAttributes, nullptr, 0, rx, 20, &rxN);
    if (rc == 0 && rxN >= 1) perfAttr = rx[0];
    const unsigned numDomains = perfAttr & 0xffffu;
    iceland_power_log("[cpufreq] PDP-SCMI ready base=0x%x perf=0x%x domains=%u (attr=0x%08x)\n",
                      baseVer, perfVer, numDomains, perfAttr);

    Win fcWin[2], tsensWin[2];
    fcWin[0].va = ctx.txMbox.va; // 0x19980000 already mapped
    (void)mapWin(fcWin[1], kFcPageBase[1], 0x1000ULL);
    (void)mapWin(tsensWin[0], kTsensBase[0], 0x1000ULL);
    (void)mapWin(tsensWin[1], kTsensBase[1], 0x1000ULL);

    auto fcSetLevel = [&](unsigned d, uint32_t lvl) -> bool {
        if (d >= 2u || !fcWin[d].va) return false;
        wr32(fcWin[d].va + kFcCmdOff, lvl);
        wr32(fcWin[d].va + kFcDbOff, kFcDbSet);
        return true;
    };

    auto readDomainTempDeci = [&](unsigned d) -> int32_t {
        if (d >= 2u || !tsensWin[d].va) return -1000;
        int32_t hottest = -1000;
        for (uint32_t i = 0; i < kTsensCount[d]; ++i) {
            uint32_t v = rd32(tsensWin[d].va + 0xa0u + 4u * i);
            if (!(v & (1u << 21))) continue;
            int32_t deci = (int32_t)((v & 0xfffu) << 20) >> 20;
            if (deci > hottest) hottest = deci;
        }
        return hottest;
    };

    uint32_t domTarget[2] = { 0, 0 };
    uint32_t domCur[2] = { 0, 0 };
    uint32_t domSustPerf[2] = { 0, 0 };
    uint32_t domSustKHz[2] = { 0, 0 };
    uint32_t domMaxOppPerf[2] = { 0, 0 };
    uint32_t domMaxOppKHz[2] = { 0, 0 };
    uint32_t domOppKHz[2][32] = {};
    uint32_t domOppCount[2] = { 0u, 0u };

    unsigned ceilOn = 1u, riseLim = 2u, bcmOn = 1u, acvOn = 1u, dfpsAutoOn = 0u, idleZeroOn = 1u, boostOn = 1u, vsyncPaceOn = 1u;
    (void)PE_parse_boot_argn("vsync-pace", &vsyncPaceOn, sizeof vsyncPaceOn);
    (void)PE_parse_boot_argn("cpufreq-pceil", &ceilOn, sizeof ceilOn);
    (void)PE_parse_boot_argn("cpufreq-rise", &riseLim, sizeof riseLim);
    (void)PE_parse_boot_argn("cpufreq-bcm", &bcmOn, sizeof bcmOn);
    (void)PE_parse_boot_argn("cpufreq-acv", &acvOn, sizeof acvOn);
    (void)PE_parse_boot_argn("dfps-auto", &dfpsAutoOn, sizeof dfpsAutoOn);
    (void)PE_parse_boot_argn("cpufreq-idle0", &idleZeroOn, sizeof idleZeroOn);
    (void)PE_parse_boot_argn("cpufreq-boost", &boostOn, sizeof boostOn);
    if (riseLim > 8u) riseLim = 8u;

    const unsigned scanDomains = numDomains > 2u ? 2u : numDomains;
    for (unsigned d = 0; d < scanDomains; ++d) {
        uint32_t domArg = d;
        char domName[17] = {};
        uint32_t domFlags = 0, domSustainedKHz = 0, domSustainedPerf = 0, domMult = 0;
        if (scmiXfer(ctx, kProtoPerf, kPerfDomainAttrs, &domArg, 1, rx, 20, &rxN) == 0 && rxN >= 5) {
            domFlags = rx[0];
            domSustainedKHz = rx[2];
            domSustainedPerf = rx[3];
            memcpy(domName, &rx[4], 16);
            domName[16] = 0;
            if (rxN >= 9) domMult = rx[8]; // SCMI v3.2 perf_freq_mult
        }
        domSustPerf[d] = domSustainedPerf;
        domSustKHz[d] = domSustainedKHz;

        uint32_t curLevel = 0;
        int getRc = scmiXfer(ctx, kProtoPerf, kPerfLevelGet, &domArg, 1, rx, 20, &rxN);
        if (getRc == 0 && rxN >= 1) curLevel = rx[0];

        // Paginate PERF_DESCRIBE_LEVELS to discover all OPPs (including Boost OPPs above domSustainedPerf)
        uint32_t maxOppPerf = domSustainedPerf;
        uint32_t maxOppKHz = domSustainedKHz;
        uint32_t totalOpps = 0u;
        uint32_t nextIdx = 0u;
        for (unsigned page = 0; page < 32u; ++page) {
            uint32_t descArgs[2] = { d, nextIdx };
            uint32_t descRx[24] = {};
            unsigned descN = 0;
            if (scmiXfer(ctx, kProtoPerf, kPerfDescribeLevels, descArgs, 2, descRx, 24, &descN) != 0 || descN < 4) {
                break;
            }
            const uint32_t numRet = descRx[0] & 0xfffu;
            const uint32_t numRem = (descRx[0] >> 16) & 0xffffu;
            if (numRet == 0u) break;
            const unsigned stride = (descN >= 1u + numRet * 5u) ? 5u : ((descN >= 1u + numRet * 3u) ? 3u : 0u);
            if (page == 0u && descN >= 6u) {
                iceland_power_log("[cpufreq] dom%u desc0 n=%u num=0x%x stride=%u w=(%u,%u,%u,%u,%u | %u,%u,%u,%u,%u)\n",
                                  d, descN, descRx[0], stride,
                                  descRx[1], descRx[2], descRx[3], descRx[4], descRx[5],
                                  descN > 6 ? descRx[6] : 0u, descN > 7 ? descRx[7] : 0u,
                                  descN > 8 ? descRx[8] : 0u, descN > 9 ? descRx[9] : 0u,
                                  descN > 10 ? descRx[10] : 0u);
            }
            if (stride == 0u) break;
            for (uint32_t k = 0; k < numRet; ++k) {
                const uint32_t base = 1u + k * stride;
                const uint32_t pVal = descRx[base + 0u];
                const uint32_t indFreq = (stride >= 5u) ? descRx[base + 3u] : 0u;
                const uint32_t rawFreq = (indFreq > 0u) ? indFreq : pVal;
                const uint64_t fKHz = (domMult && rawFreq > 0u)
                    ? ((uint64_t)rawFreq * domMult) / 1000ULL
                    : (uint64_t)rawFreq;
                const uint32_t idx = totalOpps + k;
                if (idx < 32u && fKHz > 0u && fKHz <= 10000000ULL) {
                    domOppKHz[d][idx] = (uint32_t)fKHz;
                    if (idx + 1u > domOppCount[d]) domOppCount[d] = idx + 1u;
                }
            }
            totalOpps += numRet;
            nextIdx += numRet;
            if (numRem == 0u) break;
        }
        domMaxOppPerf[d] = maxOppPerf;
        domMaxOppKHz[d] = maxOppKHz;
        iceland_power_log("[cpufreq] dom%u opp-table n=%u [0]=%uMHz [1]=%uMHz [sust=%u]=%uMHz [27]=%uMHz [28]=%uMHz\n",
                          d, domOppCount[d],
                          domOppCount[d] > 0u ? domOppKHz[d][0] / 1000u : 0u,
                          domOppCount[d] > 1u ? domOppKHz[d][1] / 1000u : 0u,
                          domSustainedPerf,
                          (domSustainedPerf < domOppCount[d]) ? domOppKHz[d][domSustainedPerf] / 1000u : domSustainedKHz / 1000u,
                          domOppCount[d] > 27u ? domOppKHz[d][27] / 1000u : 0u,
                          domOppCount[d] > 28u ? domOppKHz[d][28] / 1000u : 0u);

        auto toMHz = [&](uint32_t pv) -> uint32_t {
            if (pv < domOppCount[d] && domOppKHz[d][pv] > 0u)
                return domOppKHz[d][pv] / 1000u;
            if (maxOppPerf && maxOppKHz && pv == maxOppPerf)
                return maxOppKHz / 1000u;
            if (domSustainedPerf && domSustainedKHz)
                return (uint32_t)((uint64_t)pv * domSustainedKHz / ((uint64_t)domSustainedPerf * 1000ULL));
            return pv > 10000u ? pv / 1000u : pv;
        };

        // On SM8850P PDP-SCMI v4.0, PERF_LEVEL_GET/SET take the domain performance level index (0..maxOppPerf).
        uint32_t bestPerf = maxOppPerf ? maxOppPerf : domSustainedPerf;
        if (capMHz && domSustainedPerf && domSustainedKHz) {
            uint64_t capped = ((uint64_t)capMHz * 1000ULL * domSustainedPerf) / domSustainedKHz;
            if (capped < 1ULL) capped = 1ULL;
            if (capped < bestPerf) bestPerf = (uint32_t)capped;
        }
        domTarget[d] = bestPerf;
        domCur[d] = curLevel;

        iceland_power_log("[cpufreq] dom%u '%s' flags=0x%x opps=%u sust=%uMHz(%u) max=%uMHz(%u) mult=%u cur=%u(%uMHz) target=%u(%uMHz)\n",
                          d, domName, domFlags, totalOpps, domSustainedKHz / 1000u, domSustainedPerf,
                          maxOppKHz / 1000u, maxOppPerf, domMult,
                          curLevel, toMHz(curLevel), bestPerf, toMHz(bestPerf));

        const uint32_t initPerf = (bestPerf * ((d == 0u) ? 40u : 30u) + 50u) / 100u;
        const uint32_t probePerf = initPerf ? initPerf : bestPerf;
        if (mode >= 2u && probePerf > 0u && probePerf != curLevel) {
            bool usedFc = fcSetLevel(d, probePerf);
            int setRc = 0;
            if (!usedFc) {
                uint32_t setArgs[2] = { d, probePerf };
                setRc = scmiXfer(ctx, kProtoPerf, kPerfLevelSet, setArgs, 2, rx, 20, &rxN);
            }
            IOSleep(20);
            uint32_t afterLevel = 0;
            (void)scmiXfer(ctx, kProtoPerf, kPerfLevelGet, &domArg, 1, rx, 20, &rxN);
            if (rxN >= 1) afterLevel = rx[0];
            domCur[d] = afterLevel ? afterLevel : probePerf;
            iceland_power_log("[cpufreq] dom%u %s=%u(%uMHz) rc=%d -> now=%u(%uMHz) t=%d.%dC\n",
                              d, usedFc ? "fc_set" : "set", probePerf, toMHz(probePerf), setRc,
                              afterLevel, toMHz(afterLevel),
                              readDomainTempDeci(d) / 10, (readDomainTempDeci(d) < 0 ? -readDomainTempDeci(d) : readDomainTempDeci(d)) % 10);
        }
    }

    // SM8850P Dual-Cluster Load-Driven DVFS + Differentiated Boost + TSENS Thermal Guard:
    //   - Cluster 0 (CPU 0..5, 6x Oryon M, up to 3.63 GHz) and Cluster 1 (CPU 6..7, 2x Oryon P,
    //     up to 4.23 GHz) scale INDEPENDENTLY based on real per-core XNU utilization + input/GPU hints.
    //   - Active tick: 25 ms; Idle tick: 100 ms; TSENS thermal guard: 500 ms.
    if (mode >= 2u && (tsensWin[0].va || tsensWin[1].va) && (domTarget[0] || domTarget[1])) {
        auto domMHz = [&](unsigned d, uint32_t pv) -> uint32_t {
            if (d < 2u && pv < domOppCount[d] && domOppKHz[d][pv] > 0u)
                return domOppKHz[d][pv] / 1000u;
            if (domMaxOppPerf[d] && domMaxOppKHz[d] && pv == domMaxOppPerf[d])
                return domMaxOppKHz[d] / 1000u;
            if (domSustPerf[d] && domSustKHz[d])
                return (uint32_t)((uint64_t)pv * domSustKHz[d] / ((uint64_t)domSustPerf[d] * 1000ULL));
            return pv;
        };
        auto pctLvl = [&](unsigned d, uint32_t pct) -> uint32_t {
            uint32_t v = (domTarget[d] * pct + 50u) / 100u;
            if (v < 1u) v = 1u;
            if (v > domTarget[d]) v = domTarget[d];
            return v;
        };
        // Pick highest OPP index <= domTarget[d] whose real silicon frequency <= targetMHz (fixes non-linear index bug).
        auto mhzFloorLvl = [&](unsigned d, uint32_t targetMHz) -> uint32_t {
            const uint32_t minIdx = (idleZeroOn != 0u) ? 0u : 1u;
            if (d < 2u && domOppCount[d] > 0u) {
                uint32_t best = minIdx;
                const uint32_t hi = (domTarget[d] < domOppCount[d]) ? domTarget[d] : (domOppCount[d] - 1u);
                for (uint32_t i = minIdx; i <= hi; ++i) {
                    if (domOppKHz[d][i] / 1000u <= targetMHz) best = i;
                }
                return best;
            }
            return pctLvl(d, (targetMHz * 100u) / (domSustKHz[d] ? (domSustKHz[d] / 1000u) : 4000u));
        };
        auto mhzNearLvl = [&](unsigned d, uint32_t targetMHz) -> uint32_t {
            uint32_t v = mhzFloorLvl(d, targetMHz);
            if (v < domTarget[d] && domOppCount[d] > v + 1u) {
                uint32_t lo = domOppKHz[d][v] / 1000u;
                uint32_t hi = domOppKHz[d][v + 1u] / 1000u;
                if (hi > targetMHz && targetMHz > lo && (hi - targetMHz) < (targetMHz - lo)) v = v + 1u;
            }
            return v;
        };
        uint32_t thermalCap[2] = { domTarget[0], domTarget[1] };
        uint32_t pceil[2] = { domTarget[0], domTarget[1] };
        int32_t ceilPrevT[2] = { -1000, -1000 };
        const uint32_t idleLvl[2] = { (idleZeroOn != 0u) ? 0u : 1u, (idleZeroOn != 0u) ? 0u : 1u };
        const uint32_t mode3IdleLvl[2] = { 1u, 1u }; // Keep Mode 3 idle behavior 100% untouched
        uint32_t floorLvl[2] = {
            pctLvl(0, 84u),
            pctLvl(1, 84u),
        };
        const uint32_t severeFloorLvl[2] = {
            pctLvl(0, 74u),
            pctLvl(1, 74u),
        };
        // Real MHz-calibrated ceilings & floors for Modes 0/1/2 (fixes linear index overshoot to 3763 MHz).
        const uint32_t inputFloorLpm[2]  = { mhzFloorLvl(0, 1200u), mhzFloorLvl(1, 1000u) };
        const uint32_t inputFloorBal[2]  = { mhzFloorLvl(0, 1600u), mhzFloorLvl(1, 1400u) };
        const uint32_t inputFloorPerf[2]  = { mhzFloorLvl(0, 2400u), mhzFloorLvl(1, 2600u) };
        const uint32_t inputFloorMax[2]  = { pctLvl(0, 78u), pctLvl(1, 65u) }; // Extreme touch boost (untouched)
        const uint32_t gpuLightBal[2]    = { mhzFloorLvl(0, 1250u), mhzFloorLvl(1, 1050u) };
        const uint32_t gpuLightLpm[2]    = { mhzFloorLvl(0, 1050u), mhzFloorLvl(1,  900u) };
        const uint32_t gpuHeavyBal[2]    = { mhzFloorLvl(0, 1900u), mhzFloorLvl(1, 1850u) };
        const uint32_t wakeCapLpm[2]     = { mhzFloorLvl(0, 1500u), mhzFloorLvl(1, 1250u) };
        const uint32_t bootCapLvl[2]     = { mhzFloorLvl(0, 1670u), mhzFloorLvl(1, 1632u) };
        const uint32_t bootFloorLvl[2]   = { mhzFloorLvl(0, 1000u), mhzFloorLvl(1,  950u) };
        const uint32_t lpmCapLvl[2]      = { mhzFloorLvl(0, 1670u), mhzFloorLvl(1, 1600u) };
        const uint32_t balCapLvl[2]      = { mhzFloorLvl(0, 2112u), mhzFloorLvl(1, 2050u) };
        const uint32_t perfCapLvl[2]     = { mhzFloorLvl(0, 3328u), mhzFloorLvl(1, 3628u) };
        const uint32_t quietBgCapBal     = mhzFloorLvl(0, 1670u); // quiet single-core daemon cap (Mode 1)
        const uint32_t quietBgCapPerf    = mhzFloorLvl(0, 2700u); // quiet single-core daemon cap (Mode 2, avoids launch choke)
        bool throttled[2] = { false, false };
        uint32_t downHold[2] = { 0, 0 };
        uint32_t hiStreak[2] = { 0, 0 };
        uint32_t lastUtil[2] = { 0, 0 };
        uint32_t lastMean[2] = { 0, 0 };
        uint32_t lastMaxU[2] = { 0, 0 };
        uint64_t hotHoldUntilNs[2] = { 0, 0 };

        // Independent CPU MC4 (DDR) / SH5 (LLCC) / ACV BCM voter via APSS RSC DRV2 TCS 2.
        struct BcmRes { bool valid = false; uint32_t addr = 0, unit = 0; uint16_t width = 0; uint8_t vcd = 0; };
        auto parseU16 = [](const uint8_t *p) -> uint16_t { return (uint16_t)(p[0] | ((uint16_t)p[1] << 8)); };
        auto parseU32 = [&](const uint8_t *p) -> uint32_t { return (uint32_t)parseU16(p) | ((uint32_t)parseU16(p + 2) << 16); };
        auto findBcm = [&](const uint8_t *db, size_t sz, const char *name) -> BcmRes {
            BcmRes r{};
            if (!db || sz < 144u || parseU32(db + 4) != 0x0c0330dbu) return r;
            char id[8] = {};
            for (unsigned i = 0; i < 8u && name[i]; ++i) id[i] = name[i];
            for (unsigned s = 0; s < 8u; ++s) {
                const uint8_t *sh = db + 8u + 16u * s;
                const unsigned slave = parseU16(sh);
                if (!slave) break;
                const size_t heads = 144u + parseU16(sh + 2), data = 144u + parseU16(sh + 4), count = parseU16(sh + 6);
                if (heads > sz || count * 24u > sz - heads || data > sz) return r;
                for (size_t e = 0; e < count; ++e) {
                    const uint8_t *en = db + heads + 24u * e;
                    unsigned ok = 1u;
                    for (unsigned i = 0; i < 8u && ok; ++i) ok = (en[i] == (uint8_t)id[i]);
                    if (!ok) continue;
                    const uint32_t addr = parseU32(en + 16);
                    const size_t len = parseU16(en + 20), at = data + parseU16(en + 22);
                    if (!addr || slave != 5u || ((addr >> 16) & 0xfu) != 5u || at > sz || len > sz - at) return r;
                    r.valid = true; r.addr = addr;
                    if (len >= 8u) { r.unit = parseU32(db + at); r.width = parseU16(db + at + 4); r.vcd = db[at + 6]; }
                    return r;
                }
            }
            return r;
        };
        auto bcmBwOk = [](const BcmRes &r) -> bool { return r.valid && r.addr && r.width && r.unit >= 1000u; };
        auto encBcm = [](const BcmRes &r, uint32_t khz, bool commit) -> uint32_t {
            uint32_t w = commit ? kBcmCommitBit : 0u;
            if (!khz || !r.width || r.unit < 1000u) return w;
            uint64_t y = ((uint64_t)khz * r.width) / (r.unit / 1000u);
            if (y > kBcmVoteMax) y = kBcmVoteMax;
            return w | kBcmValidBit | (uint32_t)y;
        };
        Win rscWin{};
        QcomRscLayout rscLayout{};
        BcmRes bcmMc4{}, bcmSh5{}, bcmAcv{};
        bool bcmAttempted = false, bcmReady = false, bcmForceResend = true;
        bool bcmCurAcv = false;
        unsigned bcmCurTier = 0u, bcmOkCnt = 0u, bcmErrCnt = 0u, bcmAcvCnt = 0u, bcmFailStreak = 0u;
        uint64_t bcmRetryNs = 0ULL;
        auto initCpuBcm = [&]() {
            if (bcmAttempted || bcmOn == 0u) return;
            bcmAttempted = true;
            Win dbW{};
            uint8_t *db = static_cast<uint8_t *>(IOMalloc(kCmdDbSize));
            if (!db || !mapWin(dbW, kCmdDbBase, kCmdDbSize)) {
                if (db) IOFree(db, kCmdDbSize);
                iceland_power_log("[cpufreq] bcm: cmddb map failed\n");
                return;
            }
            for (size_t i = 0; i < kCmdDbSize; i += 4u) {
                uint32_t w = rd32(dbW.va + i);
                memcpy(db + i, &w, 4u);
            }
            dbW.map->release(); dbW.map = nullptr; dbW.va = 0;
            const BcmRes mc0 = findBcm(db, kCmdDbSize, "MC0");
            const BcmRes sh0 = findBcm(db, kCmdDbSize, "SH0");
            BcmRes mc4 = findBcm(db, kCmdDbSize, "MC4");
            BcmRes sh5 = findBcm(db, kCmdDbSize, "SH5");
            BcmRes acv = (acvOn != 0u) ? findBcm(db, kCmdDbSize, "ACV") : BcmRes{};
            IOFree(db, kCmdDbSize);
            const bool pairOk = mc0.valid && sh0.valid && mc0.addr != sh0.addr &&
                                bcmBwOk(mc4) && bcmBwOk(sh5) && mc4.addr != sh5.addr &&
                                mc4.addr != mc0.addr && mc4.addr != sh0.addr &&
                                sh5.addr != mc0.addr && sh5.addr != sh0.addr;
            if (!pairOk) {
                iceland_power_log("[cpufreq] bcm: isolation failed mc0=%x sh0=%x mc4=%x sh5=%x\n",
                                  mc0.addr, sh0.addr, mc4.addr, sh5.addr);
                return;
            }
            if (!(acv.valid && acv.addr != mc4.addr && acv.addr != sh5.addr &&
                  acv.addr != mc0.addr && acv.addr != sh0.addr)) {
                acv = BcmRes{};
            }
            if (!mapWin(rscWin, kRscDrv, 0x10000ULL)) {
                iceland_power_log("[cpufreq] bcm: rsc map failed\n");
                return;
            }
            const uint32_t drvId = rd32(rscWin.va);
            rscLayout = qcom_rsc_layout(drvId);
            // Enable only TCS 2 IRQ bit after boot WCN/ADSP init settled (3.5 s+ post-worker start).
            const uint32_t tcsBit = 1u << kBcmTcs;
            wr32(rscWin.va + kRscTcs, rd32(rscWin.va + kRscTcs) | tcsBit);
            bcmMc4 = mc4; bcmSh5 = sh5; bcmAcv = acv;
            bcmReady = true; bcmForceResend = true;
            iceland_power_log("[cpufreq] bcm ready drv=0x%x tcs=%u MC4=%x(u=%u,w=%u,v=%u) SH5=%x(u=%u,w=%u,v=%u) ACV=%x(v=%u)\n",
                              drvId, kBcmTcs,
                              mc4.addr, mc4.unit, mc4.width, mc4.vcd,
                              sh5.addr, sh5.unit, sh5.width, sh5.vcd,
                              acv.addr, acv.vcd);
        };
        auto submitCpuBcm = [&](uint64_t tNs, unsigned tier, bool wantAcv) {
            if (!bcmReady) return;
            if (tier > 4u) tier = 4u;
            if (!bcmAcv.valid) wantAcv = false;
            if (!wantAcv && tier == 0u) wantAcv = false;
            if (tNs < bcmRetryNs && tier != 0u) return;
            const bool pairChg = bcmForceResend || (tier != bcmCurTier);
            const bool acvChg = bcmAcv.valid && (bcmForceResend || (wantAcv != bcmCurAcv));
            if (!pairChg && !acvChg) return;
            uint32_t addrs[3] = {}, vals[3] = {};
            uint8_t doms[3] = {};
            unsigned cnt = 0u;
            auto ins = [&](const BcmRes &r, uint32_t word) {
                unsigned pos = cnt++;
                while (pos > 0u && doms[pos - 1u] > r.vcd) {
                    doms[pos] = doms[pos - 1u]; addrs[pos] = addrs[pos - 1u]; vals[pos] = vals[pos - 1u];
                    --pos;
                }
                doms[pos] = r.vcd; addrs[pos] = r.addr; vals[pos] = word & ~kBcmCommitBit;
            };
            if (pairChg) {
                ins(bcmMc4, encBcm(bcmMc4, kCpuBcmDdrKHz[tier], false));
                ins(bcmSh5, encBcm(bcmSh5, kCpuBcmLlccKHz[tier], false));
            }
            if (acvChg) {
                ins(bcmAcv, (tier > 0u && wantAcv) ? kAcvActiveWord : kBcmCommitBit);
            }
            if (cnt == 0u) return;
            for (unsigned i = 0u; i < cnt; ++i) {
                if (i + 1u == cnt || doms[i] != doms[i + 1u]) vals[i] |= kBcmCommitBit;
            }
            const uint32_t tcsBit = 1u << kBcmTcs;
            const uint32_t stOff = kRscTcs + rscLayout.tcs_stride * kBcmTcs + rscLayout.status;
            if ((rd32(rscWin.va + stOff) & 1u) == 0u) {
                bcmErrCnt++; bcmFailStreak++; bcmForceResend = true;
                bcmRetryNs = tNs + 250000000ULL;
                return;
            }
            QcomRpmhWrite writes[24];
            const unsigned n = qcom_rpmh_active_request(&rscLayout, kBcmTcs, addrs, vals, cnt, writes, 24);
            if (!n) return;
            for (unsigned i = 0u; i < n; ++i) wr32(rscWin.va + kRscTcs + writes[i].offset, writes[i].value);
            bool ok = false;
            for (unsigned u = 0u; u < 250u; ++u) {
                if (rd32(rscWin.va + kRscTcs + rscLayout.irq_status) & tcsBit) { ok = true; break; }
                IODelay(20);
            }
            const unsigned m = qcom_rpmh_finish(&rscLayout, kBcmTcs, writes, 24);
            for (unsigned i = 0u; i < m; ++i) wr32(rscWin.va + kRscTcs + writes[i].offset, writes[i].value);
            if (ok) {
                bcmOkCnt++; bcmFailStreak = 0u; bcmForceResend = false; bcmRetryNs = 0ULL;
                bcmCurTier = tier;
                if (acvChg) { bcmCurAcv = (tier > 0u && wantAcv); bcmAcvCnt++; }
            } else {
                bcmErrCnt++; bcmFailStreak++; bcmForceResend = true;
                bcmRetryNs = tNs + (bcmFailStreak >= 8u ? 2000000000ULL : 250000000ULL);
                if (bcmFailStreak >= 16u) {
                    bcmReady = false;
                    iceland_power_log("[cpufreq] bcm disabled after %u timeouts\n", bcmErrCnt);
                }
            }
        };

        // Idle DFPS auto-60 state (strictly Modes 0/1/2).
        uint32_t domBoostMidLvl[2] = { domTarget[0], domTarget[1] };
        uint32_t domBoostLvl[2] = { domTarget[0], domTarget[1] };
        if (boostOn != 0u && domOppCount[1] > domTarget[1] + 1u &&
            domOppKHz[1][domTarget[1] + 1u] > domOppKHz[1][domTarget[1]]) {
            domBoostMidLvl[1] = domTarget[1] + 1u;
            uint32_t topIdx = domOppCount[1] - 1u;
            if (topIdx > domTarget[1] + 4u) topIdx = domTarget[1] + 4u;
            domBoostLvl[1] = topIdx;
        }
        int32_t lastBattT = 250;
        uint32_t lastDpuSeq = (&iceland_dpu_activity_seq) ? iceland_dpu_activity_seq() : 0u;
        uint64_t lastDispActiveNs = nowNs();
        uint64_t lastDfpsWakeNs = lastDispActiveNs;
        uint64_t lastDfpsStepNs = lastDispActiveNs;
        uint64_t flipBurstStartNs = 0ULL;
        uint32_t flipBurstCnt = 0u;
        bool idleDfpsActive = false;
        bool idleDfpsAtFloor = false;
        uint32_t dfpsLogCnt = 0u;

        // Per-core CPU tick tracking (CPU 0..5 -> dom0, CPU 6..7 -> dom1).
        // XNU processor_cpu_load_info ticks at 100 Hz (10 ms/tick); wait until at least 8 ticks
        // (~80-100 ms) have elapsed before computing a window so short background wakeups do not
        // quantize to 100% and spike the entire cluster to max voltage.
        const bool hasCpuLoad = (&processor_array != nullptr) && (&processor_cpu_load_info != nullptr);
        uint32_t prevBusy[8] = {};
        uint32_t prevTotal[8] = {};
        bool loadPrimed = false;
        auto sampleClusterUtil = [&](uint32_t outUtil[2], bool &isFresh) -> bool {
            isFresh = false;
            outUtil[0] = lastUtil[0];
            outUtil[1] = lastUtil[1];
            if (!hasCpuLoad) return false;
            uint32_t sumUtil[2] = { 0u, 0u };
            uint32_t cnt[2] = { 0u, 0u };
            uint32_t maxU[2] = { 0u, 0u };
            uint32_t curBusy[8] = {};
            uint32_t curTotal[8] = {};
            uint32_t maxDeltaTot = 0u;
            for (unsigned cpu = 0; cpu < 8u; ++cpu) {
                void *proc = processor_array[cpu];
                if (!proc) continue;
                uint32_t ticks[4] = {};
                processor_cpu_load_info(proc, ticks);
                curBusy[cpu] = ticks[0] + ticks[1] + ticks[3]; // USER + SYSTEM + NICE
                curTotal[cpu] = curBusy[cpu] + ticks[2];       // + IDLE
                if (loadPrimed) {
                    const uint32_t dTot = curTotal[cpu] - prevTotal[cpu];
                    if (dTot > maxDeltaTot) maxDeltaTot = dTot;
                }
            }
            if (!loadPrimed) {
                for (unsigned cpu = 0; cpu < 8u; ++cpu) {
                    prevBusy[cpu] = curBusy[cpu];
                    prevTotal[cpu] = curTotal[cpu];
                }
                loadPrimed = true;
                return false;
            }
            const uint32_t pmWin = __atomic_load_n(&iceland_perf_mode, __ATOMIC_RELAXED);
            const uint32_t minTicks = (pmWin >= 3u) ? 4u : ((pmWin == 2u) ? 6u : 8u);
            if (maxDeltaTot < minTicks) {
                return true; // Hold previous window until >= 40 ms (Perf/Max) or >= 80 ms (Save/Bal)
            }
            isFresh = true;
            bool anyValid = false;
            for (unsigned cpu = 0; cpu < 8u; ++cpu) {
                if (!processor_array[cpu]) continue;
                const uint32_t dBusy = curBusy[cpu] - prevBusy[cpu];
                const uint32_t dTot = curTotal[cpu] - prevTotal[cpu];
                prevBusy[cpu] = curBusy[cpu];
                prevTotal[cpu] = curTotal[cpu];
                if (dTot > 0u) {
                    uint32_t u = (dBusy * 100u) / dTot;
                    if (u > 100u) u = 100u;
                    const unsigned cl = (cpu < 6u) ? 0u : 1u;
                    sumUtil[cl] += u;
                    cnt[cl] += 1u;
                    if (u > maxU[cl]) maxU[cl] = u;
                    anyValid = true;
                }
            }
            for (unsigned cl = 0; cl < 2u; ++cl) {
                const uint32_t avg = cnt[cl] ? (sumUtil[cl] / cnt[cl]) : 0u;
                lastMean[cl] = avg;
                lastMaxU[cl] = maxU[cl];
                // A 100%-busy single thread migrating across 2-3 cores within a 40 ms sample window
                // splits its busy ticks across cores (e.g. maxU=30..50%, sumUtil=95..100%). Require
                // maxU >= 25% before using cappedSum so 6 light background daemons (~7% each) never
                // sum to 42% and spike the entire cluster + LPDDR5X bandwidth at idle!
                const uint32_t cappedSum = (sumUtil[cl] > 100u) ? 100u : sumUtil[cl];
                if (cappedSum >= 40u && maxU[cl] >= 25u) outUtil[cl] = cappedSum;
                else if (maxU[cl] >= 30u) outUtil[cl] = maxU[cl];
                else if (maxU[cl] >= 18u) outUtil[cl] = (avg + maxU[cl] * 2u) / 3u;
                else outUtil[cl] = (avg * 2u + maxU[cl]) / 3u;
            }
            return anyValid;
        };

        uint64_t lastTsensNs = 0;
        uint64_t lastThermalUpNs = 0;
        uint64_t lastLogNs = 0;
        // 10 s moderate boot floor + 75 s cool boot ceiling (~2.10 GHz) so desktop/Chrome login never hits 4.4 GHz / 100 C.
        const uint64_t bootT0 = nowNs();
        __atomic_store_n(&gBootBoostUntilNs, bootT0 + 6000000000ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gBootCapUntilNs,   bootT0 + 60000000000ULL, __ATOMIC_RELEASE);
        for (unsigned d = 0; d < scanDomains; ++d) {
            __atomic_store_n(&gCpuLiveMaxMHz[d], domMHz(d, domBoostLvl[d]), __ATOMIC_RELEASE);
            __atomic_store_n(&gCpuLiveMHz[d], domMHz(d, domCur[d]), __ATOMIC_RELEASE);
        }
        iceland_power_log("[cpufreq] SM8850P dual-cluster DVFS active (load_telemetry=%d d0_max=%uMHz d1_sust=%uMHz d1_boost=%uMHz)\n",
                          hasCpuLoad ? 1 : 0, domMHz(0, domTarget[0]), domMHz(1, domTarget[1]), domMHz(1, domBoostLvl[1]));
        {
            extern "C" { extern uint64_t max_mem; extern uint64_t max_mem_actual; }
            iceland_power_log("[cpufreq] RAM max_mem=%llu max_mem_actual=%llu (%llu.%02llu GiB)\n",
                              (unsigned long long)max_mem, (unsigned long long)max_mem_actual,
                              (unsigned long long)(max_mem >> 30), (unsigned long long)(((max_mem & ((1ULL<<30)-1)) * 100) >> 30));
        }
        __atomic_store_n(&gCpuWorkerReady, 1u, __ATOMIC_RELEASE);

        for (;;) {
            if (__atomic_load_n(&gCpuSleepLocked, __ATOMIC_ACQUIRE) != 0u) {
                for (unsigned d = 0; d < scanDomains; ++d) {
                    if (!domTarget[d]) continue;
                    if (domCur[d] != idleLvl[d]) {
                        if (fcSetLevel(d, idleLvl[d])) domCur[d] = idleLvl[d];
                    }
                    __atomic_store_n(&gCpuLiveMHz[d], domMHz(d, domCur[d]), __ATOMIC_RELEASE);
                }
                if (bcmReady) submitCpuBcm(nowNs(), 0u, false);
                __atomic_store_n(&iceland_vsync_pace_hz, 0u, __ATOMIC_RELEASE);
                idleDfpsActive = false;
                idleDfpsAtFloor = false;
                __atomic_store_n(&gCpuSleepParked, 1u, __ATOMIC_RELEASE);
                while (__atomic_load_n(&gCpuSleepLocked, __ATOMIC_ACQUIRE) != 0u) {
                    uint64_t sleepDl = 0;
                    clock_interval_to_deadline(200, NSEC_PER_MSEC, &sleepDl);
                    (void)assert_wait_deadline(event_t(&gBoostWait), THREAD_UNINT, sleepDl);
                    thread_block(THREAD_CONTINUE_NULL);
                }
                __atomic_store_n(&gCpuSleepParked, 0u, __ATOMIC_RELEASE);
                lastDispActiveNs = nowNs();
                lastDfpsWakeNs = lastDispActiveNs;
                lastDpuSeq = (&iceland_dpu_activity_seq) ? iceland_dpu_activity_seq() : 0u;
                lastTsensNs = 0;
                continue;
            }
            const uint64_t now0 = nowNs();
            const bool wakeFresh = (__atomic_exchange_n(&gWakeFreshSample, 0u, __ATOMIC_ACQ_REL) != 0u);
            const bool anyBoost0 =
                (now0 < __atomic_load_n(&gBootBoostUntilNs, __ATOMIC_ACQUIRE)) ||
                (now0 < __atomic_load_n(&gInputBoostUntilNs, __ATOMIC_ACQUIRE)) ||
                (now0 < __atomic_load_n(&gGpuLightUntilNs, __ATOMIC_ACQUIRE)) ||
                (now0 < __atomic_load_n(&gGpuHeavyUntilNs, __ATOMIC_ACQUIRE));
            const bool atIdle = !wakeFresh && !anyBoost0 &&
                                (domCur[0] <= idleLvl[0]) && (domCur[1] <= idleLvl[1]) &&
                                (lastUtil[0] < 10u) && (lastUtil[1] < 10u);
            if (!wakeFresh) {
                const uint32_t pmPoll = __atomic_load_n(&iceland_perf_mode, __ATOMIC_RELAXED);
                const uint32_t pollMs = (pmPoll == 0u && !anyBoost0) ? (atIdle ? 200u : 40u)
                                      : (pmPoll == 1u && !anyBoost0) ? (atIdle ? 140u : 25u)
                                      : (atIdle ? 100u : 25u);
                uint64_t deadline = 0;
                clock_interval_to_deadline(pollMs, NSEC_PER_MSEC, &deadline);
                (void)assert_wait_deadline(event_t(&gBoostWait), THREAD_UNINT, deadline);
                thread_block(THREAD_CONTINUE_NULL);
            }
            const uint64_t tNs = nowNs();
            const bool bootBoost  = (tNs < __atomic_load_n(&gBootBoostUntilNs, __ATOMIC_ACQUIRE));
            const bool bootCap    = (tNs < __atomic_load_n(&gBootCapUntilNs, __ATOMIC_ACQUIRE));
            const bool inputBoost = (tNs < __atomic_load_n(&gInputBoostUntilNs, __ATOMIC_ACQUIRE));
            const bool gpuLight   = (tNs < __atomic_load_n(&gGpuLightUntilNs, __ATOMIC_ACQUIRE));
            const bool gpuHeavy   = (tNs < __atomic_load_n(&gGpuHeavyUntilNs, __ATOMIC_ACQUIRE));
            const bool wakeQuiet  = (tNs < __atomic_load_n(&gWakeCapUntilNs, __ATOMIC_ACQUIRE));

            uint32_t util[2] = { 0u, 0u };
            bool utilFresh = false;
            const bool utilOk = sampleClusterUtil(util, utilFresh);
            if (utilOk) {
                lastUtil[0] = util[0];
                lastUtil[1] = util[1];
                __atomic_store_n(&gCpuLiveUtilPct[0], util[0], __ATOMIC_RELEASE);
                __atomic_store_n(&gCpuLiveUtilPct[1], util[1], __ATOMIC_RELEASE);
            }

            // Check TSENS + battery thermal guard every 100 ms for fast hard-brake response.
            if (lastTsensNs == 0 || (tNs - lastTsensNs) >= 100000000ULL) {
                lastTsensNs = tNs;
                const bool thUnlock = (__atomic_load_n(&iceland_thermal_unlock, __ATOMIC_RELAXED) != 0u);
                const uint32_t pMode = __atomic_load_n(&iceland_perf_mode, __ATOMIC_RELAXED);
                const bool unlockOrMax = thUnlock || pMode >= 3u;
                const bool allowClimb = (lastThermalUpNs == 0 || (tNs - lastThermalUpNs) >= (unlockOrMax ? 300000000ULL : 500000000ULL));
                if (allowClimb) lastThermalUpNs = tNs;
                int32_t temp[2] = { readDomainTempDeci(0), readDomainTempDeci(1) };
                const int32_t battT = (&iceland_battery_temp_deci) ? iceland_battery_temp_deci() : 250;
                lastBattT = battT;
                if (temp[0] > -1000) __atomic_store_n(&gCpuLiveTempDeci[0], temp[0], __ATOMIC_RELEASE);
                if (temp[1] > -1000) __atomic_store_n(&gCpuLiveTempDeci[1], temp[1], __ATOMIC_RELEASE);
                int32_t maxT = (temp[0] > temp[1]) ? temp[0] : temp[1];
                if (maxT > -1000) {
                    __atomic_store_n(&gSocMaxTempDeci, maxT, __ATOMIC_RELEASE);
                }
                __atomic_fetch_add(&gCpuTempChecks, 1u, __ATOMIC_RELEASE);
                int32_t effEmerg  = kEmergDeci;
                int32_t effTooHot = kTooHotDeci;
                int32_t effHot    = kHotDeci;
                int32_t effCool   = kCoolDeci;
                if (unlockOrMax) {
                    effEmerg = 1015; effTooHot = 995; effHot = 970; effCool = 935;
                } else if (pMode == 2u) {
                    effEmerg = 1020; effTooHot = 1000; effHot = 980; effCool = 940;
                } else if (pMode == 0u) {
                    effEmerg = 990; effTooHot = 940; effHot = 880; effCool = 820;
                } else {
                    effEmerg = 1010; effTooHot = 980; effHot = 950; effCool = 900;
                }
                for (unsigned d = 0; d < scanDomains; ++d) {
                    if (!domTarget[d] || temp[d] <= -1000) continue;
                    if (ceilOn != 0u && !unlockOrMax && pMode <= 2u) {
                        const int32_t prevT = ceilPrevT[d];
                        ceilPrevT[d] = temp[d];
                        const int32_t rise = (prevT > -1000 && temp[d] > prevT) ? (temp[d] - prevT) : 0;
                        const int32_t pred = temp[d] + rise;
                        const int32_t softDeci = (pMode == 2u) ? 880 : ((pMode == 1u) ? 820 : 760);
                        const int32_t hardDeci = (pMode == 2u) ? 1000 : ((pMode == 1u) ? 950 : 900);
                        uint32_t low = mhzFloorLvl(d, (d == 0u) ? 2035u : 2400u);
                        if (low > domTarget[d]) low = domTarget[d];
                        uint32_t wantCeil = domTarget[d];
                        if (pred >= hardDeci) wantCeil = low;
                        else if (pred > softDeci) {
                            const uint64_t span = (uint64_t)(hardDeci - softDeci);
                            const uint64_t drop = ((uint64_t)(pred - softDeci) * (uint64_t)(domTarget[d] - low) + span - 1ULL) / span;
                            wantCeil = (drop < domTarget[d] - low) ? (domTarget[d] - (uint32_t)drop) : low;
                        }
                        if (wantCeil < pceil[d]) pceil[d] = wantCeil;
                        else if (wantCeil > pceil[d]) pceil[d]++;
                    } else {
                        pceil[d] = domTarget[d];
                        ceilPrevT[d] = temp[d];
                    }
                    uint32_t cap = thermalCap[d];
                    const uint32_t severeFloor = severeFloorLvl[d];
                    const bool holdActive = (tNs < hotHoldUntilNs[d]);
                    const uint32_t climbStep = unlockOrMax ? 3u : 2u;
                    if (battT >= 445) { // >= 44.5 C battery: strict hard emergency clamp
                        const uint32_t battEmergMin = (d == 0u) ? 12u : 10u;
                        hotHoldUntilNs[d] = tNs + 4000000000ULL;
                        if (cap > battEmergMin) cap = battEmergMin;
                    } else if (unlockOrMax && temp[d] >= 1040) { // Extreme safety net (1.0 C margin below 105 C tj_cfg)
                        const uint32_t hardMin = pctLvl(d, (d == 0u) ? 52u : 46u);
                        hotHoldUntilNs[d] = tNs + 1500000000ULL;
                        if (cap > hardMin) cap = hardMin;
                    } else if (temp[d] >= effEmerg) { // Stage-1 ceiling: avoid cliff in Extreme/Unlock
                        const uint32_t emergMin = unlockOrMax
                            ? pctLvl(d, (d == 0u) ? 78u : 76u)
                            : pctLvl(d, (d == 0u) ? 52u : 46u);
                        hotHoldUntilNs[d] = tNs + (unlockOrMax ? 800000000ULL : 2500000000ULL);
                        if (cap > emergMin) cap = emergMin;
                    } else if (temp[d] >= effTooHot || battT >= 425) {
                        hotHoldUntilNs[d] = tNs + (unlockOrMax ? 600000000ULL : 1500000000ULL);
                        if (cap > severeFloor) {
                            const uint32_t stepDown = unlockOrMax ? 3u : 4u;
                            cap = (cap > severeFloor + stepDown) ? (cap - stepDown) : severeFloor;
                        } else if (allowClimb && cap < severeFloor) {
                            cap = (cap + 1u <= severeFloor) ? (cap + 1u) : severeFloor;
                        }
                    } else if (temp[d] >= effHot || battT >= 405) {
                        if (cap > floorLvl[d]) {
                            cap = (cap > floorLvl[d] + 1u) ? (cap - 1u) : floorLvl[d];
                        } else if (allowClimb && cap < floorLvl[d]) {
                            cap = (cap + 1u <= floorLvl[d]) ? (cap + 1u) : floorLvl[d];
                        }
                    } else if (allowClimb && temp[d] <= effCool && battT < 405 && cap < domTarget[d]) {
                        const uint32_t maxRecov = holdActive ? floorLvl[d] : domTarget[d];
                        if (cap < maxRecov) {
                            cap = (cap + climbStep <= maxRecov) ? (cap + climbStep) : maxRecov;
                        }
                    } else if (allowClimb && cap < floorLvl[d] && battT < 425) {
                        cap = (cap + climbStep <= floorLvl[d]) ? (cap + climbStep) : floorLvl[d];
                    }
                    if (cap != thermalCap[d]) {
                        thermalCap[d] = cap;
                        bool nowThrot = (cap < domTarget[d]);
                        if (nowThrot != throttled[d] || temp[d] >= effTooHot) {
                            throttled[d] = nowThrot;
                            iceland_power_log("[cpufreq] thermal dom%u t=%d.%dC -> cap=%u(%uMHz)\n",
                                              d, temp[d] / 10, (temp[d] < 0 ? -temp[d] : temp[d]) % 10,
                                              cap, domMHz(d, cap));
                        }
                    }
                }
                if (&iceland_thermal_update_iopm != nullptr) {
                    uint32_t warn = 0u;
                    if (maxT >= effEmerg || battT >= 445) warn = 10u;
                    else if (maxT >= effTooHot || battT >= 425) warn = 5u;
                    uint32_t minPct = 100u;
                    for (unsigned d = 0; d < scanDomains; ++d) {
                        if (!domTarget[d]) continue;
                        uint32_t p = (thermalCap[d] * 100u + domTarget[d] / 2u) / domTarget[d];
                        if (p < minPct) minPct = p;
                    }
                    iceland_thermal_update_iopm(warn, minPct);
                }
                if ((tNs - lastLogNs) >= 30000000000ULL) { // every 30 s
                    lastLogNs = tNs;
                    const uint32_t curHzNow = (&iceland_dpu_dfps_hz) ? iceland_dpu_dfps_hz() : 0u;
                    iceland_power_log("[cpufreq] live d0=%u/%uMHz(%u%%,%d.%dC) d1=%u/%uMHz(%u%%,%d.%dC) boost=%d%d%d bcm=T%u(%u/%u/%u) hz=%u pace=%u\n",
                                      domMHz(0, domCur[0]), domMHz(0, thermalCap[0]), lastUtil[0],
                                      temp[0] / 10, (temp[0] < 0 ? -temp[0] : temp[0]) % 10,
                                      domMHz(1, domCur[1]), domMHz(1, thermalCap[1]), lastUtil[1],
                                      temp[1] / 10, (temp[1] < 0 ? -temp[1] : temp[1]) % 10,
                                      inputBoost ? 1 : 0, gpuLight ? 1 : 0, gpuHeavy ? 1 : 0,
                                      bcmCurTier, bcmOkCnt, bcmErrCnt, bcmAcvCnt, curHzNow,
                                      __atomic_load_n(&iceland_vsync_pace_hz, __ATOMIC_RELAXED));
                }
            }

            // Compute per-cluster target OPP independently and apply via PDP fast-channel
            const uint32_t perfMode = __atomic_load_n(&iceland_perf_mode, __ATOMIC_RELAXED);
            const bool thUnlockNow = (__atomic_load_n(&iceland_thermal_unlock, __ATOMIC_RELAXED) != 0u);
            const bool sysLpm = (&iceland_pm_lpm != nullptr &&
                                 __atomic_load_n(&iceland_pm_lpm, __ATOMIC_RELAXED) != 0u);
            const bool lpmActive = !bootBoost && (perfMode == 0u || (perfMode == 1u && sysLpm));
            const bool perfHigh  = (perfMode == 2u);
            const bool perfMax   = (perfMode >= 3u);
            const bool balMode   = !bootBoost && !lpmActive && !perfHigh && !perfMax;
            for (unsigned d = 0; d < scanDomains; ++d) {
                if (!domTarget[d]) continue;
                uint32_t effCap = thermalCap[d];
                if (perfMax && d == 1u && domBoostLvl[1] > domTarget[1] &&
                    thermalCap[1] >= domTarget[1] && lastBattT < 415) {
                    const int32_t pt = __atomic_load_n(&gCpuLiveTempDeci[1], __ATOMIC_RELAXED);
                    const int32_t mt = __atomic_load_n(&gCpuLiveTempDeci[0], __ATOMIC_RELAXED);
                    if (pt < 930 && mt < 900 && lastBattT < 405) effCap = domBoostLvl[1];          // 4608 MHz
                    else if (pt < 960 && mt < 930 && lastBattT < 410) effCap = domBoostMidLvl[1];  // 4512 MHz
                }
                if (ceilOn != 0u && !perfMax && !thUnlockNow && pceil[d] < effCap) effCap = pceil[d];
                if (lpmActive && lpmCapLvl[d] < effCap) effCap = lpmCapLvl[d];
                if (balMode && balCapLvl[d] < effCap) effCap = balCapLvl[d];
                if (perfHigh && !bootBoost && perfCapLvl[d] < effCap) effCap = perfCapLvl[d];
                if (wakeQuiet && !bootBoost && perfMode < 2u) {
                    if (wakeCapLpm[d] < effCap) effCap = wakeCapLpm[d];
                }
                if (bootCap && perfMode < 2u && bootCapLvl[d] < effCap) effCap = bootCapLvl[d];
                // Single-core quiet daemon cap (Modes 1/2): keep background single-thread daemons from
                // dragging all 6 M cores to 3 GHz when no touch/GPU burst or multi-core load is present.
                if (d == 0u && !perfMax && !lpmActive && !bootBoost && !inputBoost && !gpuHeavy &&
                    utilOk && lastMean[0] < 38u) {
                    const uint32_t bgCap = perfHigh ? quietBgCapPerf : quietBgCapBal;
                    if (bgCap < effCap) effCap = bgCap;
                }
                const uint32_t domIdle = perfMax ? mode3IdleLvl[d] : idleLvl[d];
                uint32_t floor = domIdle;
                if (bootBoost && !perfMax) {
                    floor = bootFloorLvl[d];
                } else if (perfMax) {
                    if (inputBoost && inputFloorMax[d] > floor) floor = inputFloorMax[d];
                    if (gpuHeavy) {
                        const uint32_t gpuMaxFloor = (d == 1u) ? effCap : pctLvl(0, 75u);
                        if (gpuMaxFloor > floor) floor = gpuMaxFloor;
                    }
                } else if (perfHigh) {
                    if (inputBoost && inputFloorPerf[d] > floor) floor = inputFloorPerf[d];
                    if (gpuHeavy) {
                        const uint32_t gpuPerfFloor = mhzFloorLvl(d, (d == 1u) ? 2450u : 2250u);
                        if (gpuPerfFloor > floor) floor = gpuPerfFloor;
                    }
                } else if (lpmActive) {
                    if (inputBoost && inputFloorLpm[d] > floor) floor = inputFloorLpm[d];
                    if (gpuLight && gpuLightLpm[d] > floor) floor = gpuLightLpm[d];
                } else {
                    if (inputBoost && inputFloorBal[d] > floor) floor = inputFloorBal[d];
                    if (gpuLight && gpuLightBal[d] > floor) floor = gpuLightBal[d];
                    if (gpuHeavy && gpuHeavyBal[d] > floor) floor = gpuHeavyBal[d];
                }
                if (floor > effCap) floor = effCap;

                uint32_t want = floor;
                const uint32_t curUtil = utilOk ? util[d] : 0u;
                if (utilOk) {
                    const uint32_t curMHz = domMHz(d, domCur[d]);
                    const uint32_t maxMHz = domMHz(d, domTarget[d]);
                    const bool inTurbo = (!perfMax && maxMHz > 0u && curMHz * 100u >= maxMHz * 75u);
                    if (perfMax) {
                        // Extreme (Mode 3): 100% untouched.
                        const uint32_t maxBoostThresh = (d == 0u) ? 18u : 12u;
                        if (curUtil >= maxBoostThresh) {
                            hiStreak[d] = 0u;
                            want = effCap;
                            downHold[d] = 0u;
                        } else if (curUtil >= 10u) {
                            const uint32_t rampBase = pctLvl(d, 48u);
                            uint32_t base = (domCur[d] > rampBase) ? domCur[d] : rampBase;
                            uint32_t need = (base * curUtil + 34u) / 35u;
                            if (need < domIdle) need = domIdle;
                            if (need > effCap) need = effCap;
                            if (need > want) want = need;
                        }
                    } else if (d == 1u && !inputBoost && !gpuHeavy && !bootBoost &&
                               (curUtil < 18u || lastMaxU[1] < 24u)) {
                        // C1 quiet gate: ignore brief background ticks so P-cores settle cleanly at idle OPP.
                        if (utilFresh) hiStreak[1] = 0u;
                        want = floor;
                    } else {
                        // Normal [42%, 62%] / Turbo [55%, 68%] deadband + sustained streak before snapping to cap.
                        const uint32_t upThresh = inTurbo ? 68u : (perfHigh ? 62u : (lpmActive ? 78u : 68u));
                        const uint32_t downThresh = inTurbo ? 55u : (perfHigh ? 42u : (lpmActive ? 30u : 42u));
                        const uint32_t needStreak = balMode ? 3u : (perfHigh ? 2u : 2u);
                        if (curUtil >= upThresh) {
                            if (utilFresh && hiStreak[d] < needStreak) hiStreak[d]++;
                            if (hiStreak[d] < needStreak && !inputBoost) {
                                const uint32_t midMHz = perfHigh
                                    ? ((d == 0u) ? 2200u : 2250u)
                                    : (lpmActive ? ((d == 0u) ? 1350u : 1200u) : ((d == 0u) ? 1750u : 1700u));
                                uint32_t mid = mhzFloorLvl(d, midMHz);
                                if (mid > effCap) mid = effCap;
                                if (mid > want) want = mid;
                            } else {
                                want = effCap;
                            }
                            downHold[d] = 0u;
                        } else if (curUtil >= downThresh && domCur[d] > floor) {
                            // Deadband hold: keep current level steady without hunting up/down.
                            if (utilFresh) hiStreak[d] = 0u;
                            want = (domCur[d] <= effCap) ? domCur[d] : effCap;
                        } else {
                            if (utilFresh) hiStreak[d] = 0u;
                            const uint32_t loUtil = lpmActive ? 22u : (perfHigh ? 18u : ((d == 1u) ? 24u : 20u));
                            if (curUtil >= loUtil) {
                                const uint32_t minMHz = (d == 0u) ? (lpmActive ? 700u : (perfHigh ? 1050u : 850u))
                                                                  : (lpmActive ? 883u : (perfHigh ? 1200u : 1000u));
                                const uint32_t hiMHz  = (d == 0u) ? (lpmActive ? 1600u : (perfHigh ? 2750u : 2035u))
                                                                  : (lpmActive ? 1500u : (perfHigh ? 2950u : 1950u));
                                const uint32_t spanU = (upThresh > loUtil) ? (upThresh - loUtil) : 1u;
                                const uint32_t tgtMHz = minMHz + ((curUtil - loUtil) * (hiMHz - minMHz)) / spanU;
                                uint32_t need = mhzNearLvl(d, tgtMHz);
                                if (need < domIdle) need = domIdle;
                                if (need > effCap) need = effCap;
                                if (need > want) want = need;
                            }
                        }
                    }
                } else if (inputBoost || gpuLight || gpuHeavy) {
                    want = effCap;
                }

                if (want > effCap) want = effCap;
                if (!perfMax && !thUnlockNow && riseLim > 0u &&
                    __atomic_load_n(&gCpuLiveTempDeci[d], __ATOMIC_RELAXED) > 860 &&
                    want > domCur[d] + riseLim) {
                    want = domCur[d] + riseLim;
                }
                if (__atomic_load_n(&iceland_thermal_unlock, __ATOMIC_RELAXED) == 0u &&
                    !perfHigh && !perfMax &&
                    gpuHeavy && !bootBoost && __atomic_load_n(&gSocMaxTempDeci, __ATOMIC_RELAXED) >= 950) {
                    const uint32_t gpuFirstCap = mhzFloorLvl(d, 2500u);
                    if (want > gpuFirstCap) want = gpuFirstCap;
                }
                if (domCur[d] > effCap) {
                    downHold[d] = 0u;
                    want = effCap;
                } else if (want < domCur[d]) {
                    const bool trulyIdle = (!bootBoost && !inputBoost && !(gpuHeavy && (!perfMax || d == 1u)) && curUtil < 12u);
                    const uint32_t holdNeed = perfMax
                        ? (trulyIdle ? 8u : 28u)
                        : (perfHigh ? (trulyIdle ? 3u : 6u)
                        : (lpmActive ? (trulyIdle ? 1u : 3u) : (trulyIdle ? 2u : 4u)));
                    if (++downHold[d] < holdNeed) {
                        want = domCur[d];
                    } else {
                        downHold[d] = 0u;
                        const uint32_t diff = domCur[d] - want;
                        if (perfMax) {
                            const uint32_t step = trulyIdle ? (diff > 8u ? 8u : diff) : (diff > 4u ? 2u : 1u);
                            want = (domCur[d] > want + step) ? (domCur[d] - step) : want;
                        } else if (lpmActive && trulyIdle) {
                            // Drop cleanly to idle OPP in PowerSave when idle.
                        } else {
                            const uint32_t step = trulyIdle ? (diff > 6u ? 6u : diff) : (diff > 6u ? 3u : (diff > 2u ? 2u : 1u));
                            want = (domCur[d] > want + step) ? (domCur[d] - step) : want;
                        }
                    }
                } else {
                    downHold[d] = 0u;
                }

                if (want != domCur[d]) {
                    if (fcSetLevel(d, want)) domCur[d] = want;
                }
                __atomic_store_n(&gCpuLiveMHz[d], domMHz(d, domCur[d]), __ATOMIC_RELEASE);
            }

            // Initialize isolated CPU BCM voter after 3.5 s so WCN/ADSP finish touching RSC IRQ_EN.
            if (!bcmAttempted && (tNs - bootT0) >= 3500000000ULL) {
                initCpuBcm();
            }
            if (bcmReady) {
                const uint32_t m0 = domMHz(0, domCur[0]);
                const uint32_t m1 = domMHz(1, domCur[1]);
                const uint32_t peakU = (lastUtil[0] > lastUtil[1]) ? lastUtil[0] : lastUtil[1];
                unsigned bcmTier = 0u;
                if (inputBoost || gpuHeavy || peakU >= 22u || m0 >= 1670u || m1 >= 1800u) {
                    if (perfMax && (m0 >= 2600u || m1 >= 3400u || peakU >= 55u)) bcmTier = 4u;
                    else if (m1 >= 3000u || m0 >= 2600u || (perfHigh && peakU >= 58u)) bcmTier = 3u;
                    else if (m1 >= 2100u || m0 >= 2000u || peakU >= 40u || inputBoost || gpuHeavy) bcmTier = 2u;
                    else bcmTier = 1u;
                    if (lpmActive && bcmTier > 2u) bcmTier = 2u;
                    if (balMode && bcmTier > 3u && peakU < 80u) bcmTier = 3u;
                }
                const bool activeDemand = (bcmTier > 0u) && (inputBoost || gpuHeavy || peakU >= 25u || lastMean[0] >= 20u);
                const bool wantAcv = activeDemand && (m0 > 2035u || m1 >= 3200u);
                submitCpuBcm(tNs, bcmTier, wantAcv);
            }

            // Option 1: Software VSync pacing keeps panel hardware locked at native 144/120 Hz
            // (zero flicker, zero hardware underruns, instant 6.9/8.3 ms wake on touch/mouse/key/GPU).
            if (vsyncPaceOn != 0u) {
                uint32_t gpuBusyP = 0u;
                if (&iceland_gpu_telemetry) {
                    uint32_t gt[6] = {};
                    iceland_gpu_telemetry(gt);
                    gpuBusyP = gt[2];
                }
                const bool wakeNowP = perfMax || inputBoost || (gpuBusyP >= 45u);
                if (wakeNowP) {
                    lastDispActiveNs = tNs;
                    if (__atomic_exchange_n(&iceland_vsync_pace_hz, 0u, __ATOMIC_ACQ_REL) != 0u && dfpsLogCnt < 24u) {
                        dfpsLogCnt++;
                        iceland_power_log("[cpufreq] vsync-pace wake -> full (pm=%u ib=%d gb=%u)\n",
                                          perfMode, inputBoost ? 1 : 0, gpuBusyP);
                    }
                } else if (!perfMax && !bootBoost) {
                    const uint64_t idleDropNs = (perfMode == 0u) ? 1500000000ULL
                                              : (perfMode == 1u) ? 2500000000ULL
                                                                 : 3500000000ULL;
                    if ((tNs - lastDispActiveNs) >= idleDropNs) {
                        if (__atomic_exchange_n(&iceland_vsync_pace_hz, 60u, __ATOMIC_ACQ_REL) != 60u && dfpsLogCnt < 24u) {
                            dfpsLogCnt++;
                            iceland_power_log("[cpufreq] vsync-pace idle -> 60 (pm=%u)\n", perfMode);
                        }
                    }
                }
            }
            // Legacy hardware DFPS auto-switch disabled by default (dfps-auto=1 opt-in only when vsync-pace=0).
            if (vsyncPaceOn == 0u && dfpsAutoOn != 0u && &iceland_dpu_dfps_idle_set && &iceland_dpu_activity_seq) {
                uint32_t gpuBusy = 0u;
                if (&iceland_gpu_telemetry) {
                    uint32_t gt[6] = {};
                    iceland_gpu_telemetry(gt);
                    gpuBusy = gt[2];
                }
                const uint32_t curSeq = iceland_dpu_activity_seq();
                const bool seqChanged = (curSeq != lastDpuSeq);
                if (seqChanged) {
                    lastDpuSeq = curSeq;
                    if (flipBurstStartNs == 0ULL || (tNs - flipBurstStartNs) > 400000000ULL) {
                        flipBurstStartNs = tNs;
                        flipBurstCnt = 1u;
                    } else {
                        flipBurstCnt++;
                    }
                }
                // Step 3: strictly input-driven auto-60 (dfps-auto=1 default; dfps-auto=2 restores flip wake).
                // Opening any number of windows/animations/monitoring apps still drops to 60 Hz when mouse/screen are idle.
                const bool multiFlip = (dfpsAutoOn == 2u) && (flipBurstStartNs != 0ULL && (tNs - flipBurstStartNs) <= 400000000ULL && flipBurstCnt >= 2u);
                const bool gpuGameActive = (gpuBusy >= 45u);
                const bool wakeNow = perfMax || inputBoost || gpuGameActive || multiFlip;
                if (wakeNow) {
                    lastDispActiveNs = tNs;
                    if (idleDfpsActive) {
                        const int rc = (&iceland_dpu_dfps_vfp_step)
                            ? iceland_dpu_dfps_vfp_step(false)
                            : ((iceland_dpu_dfps_idle_set(false) == 0) ? 2 : -1);
                        if (rc >= 0) {
                            idleDfpsActive = false;
                            idleDfpsAtFloor = false;
                            lastDfpsWakeNs = tNs;
                            lastDfpsStepNs = tNs;
                            if (rc > 0 && dfpsLogCnt < 24u) {
                                dfpsLogCnt++;
                                iceland_power_log("[cpufreq] dfps wake -> %uHz (pm=%u ib=%d gb=%u mf=%d)\n",
                                                  (&iceland_dpu_dfps_hz) ? iceland_dpu_dfps_hz() : 0u,
                                                  perfMode, inputBoost ? 1 : 0, gpuBusy, multiFlip ? 1 : 0);
                            }
                        }
                    }
                } else if (!perfMax && !bootBoost && !idleDfpsAtFloor) {
                    const uint64_t idleDropNs = (perfMode == 0u) ? 1500000000ULL
                                              : (perfMode == 1u) ? 2500000000ULL
                                                                 : 3500000000ULL;
                    const bool readyFirst = !idleDfpsActive && (tNs - lastDispActiveNs) >= idleDropNs && (tNs - lastDfpsWakeNs) >= 1000000000ULL;
                    const bool readyStep  = idleDfpsActive && (tNs - lastDfpsStepNs) >= 180000000ULL;
                    if (readyFirst || readyStep) {
                        const int rc = (&iceland_dpu_dfps_vfp_step)
                            ? iceland_dpu_dfps_vfp_step(true)
                            : ((iceland_dpu_dfps_idle_set(true) == 0) ? 2 : -1);
                        if (rc == 1) {
                            idleDfpsActive = true;
                            lastDfpsStepNs = tNs;
                            if (dfpsLogCnt < 24u) {
                                dfpsLogCnt++;
                                iceland_power_log("[cpufreq] dfps step -> %uHz (pm=%u)\n",
                                                  (&iceland_dpu_dfps_hz) ? iceland_dpu_dfps_hz() : 0u,
                                                  perfMode);
                            }
                        } else if (rc == 2) {
                            idleDfpsActive = true;
                            idleDfpsAtFloor = true;
                            lastDfpsStepNs = tNs;
                            if (dfpsLogCnt < 24u) {
                                dfpsLogCnt++;
                                iceland_power_log("[cpufreq] dfps idle -> %uHz (pm=%u)\n",
                                                  (&iceland_dpu_dfps_hz) ? iceland_dpu_dfps_hz() : 0u,
                                                  perfMode);
                            }
                        } else if (rc == 0) {
                            idleDfpsAtFloor = true; // e.g. user manually locked 144 Hz (no jump)
                        }
                    }
                }
            }
        }
    }

    thread_terminate(current_thread());
}
}  // namespace

extern "C" int32_t iceland_soc_max_temp_deci(void) {
    return __atomic_load_n(&gSocMaxTempDeci, __ATOMIC_ACQUIRE);
}

extern "C" int32_t iceland_cpu_temp_deci(unsigned domain) {
    if (domain >= 2u) return -1000;
    return __atomic_load_n(&gCpuLiveTempDeci[domain], __ATOMIC_ACQUIRE);
}

extern "C" uint32_t iceland_cpu_temp_checks(void) {
    return __atomic_load_n(&gCpuTempChecks, __ATOMIC_ACQUIRE);
}

extern "C" void iceland_cpu_telemetry(uint32_t out[8]) {
    if (!out) return;
    out[0] = __atomic_load_n(&gCpuLiveMHz[0], __ATOMIC_ACQUIRE);
    out[1] = __atomic_load_n(&gCpuLiveMaxMHz[0], __ATOMIC_ACQUIRE);
    out[2] = __atomic_load_n(&gCpuLiveUtilPct[0], __ATOMIC_ACQUIRE);
    out[3] = (uint32_t)__atomic_load_n(&gCpuLiveTempDeci[0], __ATOMIC_ACQUIRE);
    out[4] = __atomic_load_n(&gCpuLiveMHz[1], __ATOMIC_ACQUIRE);
    out[5] = __atomic_load_n(&gCpuLiveMaxMHz[1], __ATOMIC_ACQUIRE);
    out[6] = __atomic_load_n(&gCpuLiveUtilPct[1], __ATOMIC_ACQUIRE);
    out[7] = (uint32_t)__atomic_load_n(&gCpuLiveTempDeci[1], __ATOMIC_ACQUIRE);
}

extern "C" void iceland_cpufreq_sleep(bool entering) {
    if (!__atomic_load_n(&gCpuWorkerReady, __ATOMIC_ACQUIRE)) return;
    if (entering) {
        __atomic_store_n(&gInputBoostUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gGpuLightUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gGpuHeavyUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gWakeCapUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gWakeFreshSample, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&gCpuSleepParked, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&gCpuSleepLocked, 1u, __ATOMIC_RELEASE);
        thread_wakeup(event_t(&gBoostWait));
        for (unsigned w = 0u; w < 60u && __atomic_load_n(&gCpuSleepParked, __ATOMIC_ACQUIRE) == 0u; w += 2u) {
            IOSleep(2);
        }
        iceland_power_log("[cpufreq] sleep park -> d0=%uMHz d1=%uMHz (parked=%u)\n",
                          __atomic_load_n(&gCpuLiveMHz[0], __ATOMIC_ACQUIRE),
                          __atomic_load_n(&gCpuLiveMHz[1], __ATOMIC_ACQUIRE),
                          __atomic_load_n(&gCpuSleepParked, __ATOMIC_ACQUIRE));
    } else {
        // Do not fire a blind 3.0/3.5 GHz + GPU L15 boost on wake; let real load/touch drive DVFS
        // under a 5 s post-wake efficiency cap so background wake bursts stay cool.
        __atomic_store_n(&gInputBoostUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gGpuLightUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gGpuHeavyUntilNs, 0ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gWakeCapUntilNs, nowNs() + 10000000000ULL, __ATOMIC_RELEASE);
        __atomic_store_n(&gWakeFreshSample, 1u, __ATOMIC_RELEASE);
        __atomic_store_n(&gCpuSleepLocked, 0u, __ATOMIC_RELEASE);
        __atomic_store_n(&gCpuSleepParked, 0u, __ATOMIC_RELEASE);
        thread_wakeup(event_t(&gBoostWait));
    }
}

extern "C" void iceland_input_boost(uint32_t ms) {
    if (__atomic_load_n(&gCpuSleepLocked, __ATOMIC_ACQUIRE) != 0u) return;
    const uint64_t until = nowNs() + (uint64_t)(ms + 120u) * 1000000ULL;
    uint64_t prev = __atomic_load_n(&gInputBoostUntilNs, __ATOMIC_RELAXED);
    if (until > prev) {
        __atomic_store_n(&gInputBoostUntilNs, until, __ATOMIC_RELEASE);
        if (nowNs() >= prev) {
            thread_wakeup(event_t(&gBoostWait));
        }
    }
    if (&iceland_gpu_input_boost) {
        iceland_gpu_input_boost(ms + 150u);
    }
}

extern "C" void iceland_gpu_activity_notify(uint32_t busyPct) {
    if (__atomic_load_n(&gCpuSleepLocked, __ATOMIC_ACQUIRE) != 0u) return;
    if (busyPct >= 55u) {
        const uint64_t until = nowNs() + 220000000ULL;
        uint64_t prev = __atomic_load_n(&gGpuHeavyUntilNs, __ATOMIC_RELAXED);
        if (until > prev) {
            __atomic_store_n(&gGpuHeavyUntilNs, until, __ATOMIC_RELEASE);
            if (nowNs() >= prev) thread_wakeup(event_t(&gBoostWait));
        }
    } else if (busyPct >= 25u) {
        const uint64_t until = nowNs() + 180000000ULL;
        uint64_t prev = __atomic_load_n(&gGpuLightUntilNs, __ATOMIC_RELAXED);
        if (until > prev) {
            __atomic_store_n(&gGpuLightUntilNs, until, __ATOMIC_RELEASE);
            if (nowNs() >= prev) thread_wakeup(event_t(&gBoostWait));
        }
    }
}

extern "C" void iceland_cpufreq_probe(void) {
    static bool started = false;
    if (started) return;
    unsigned mode = 0;
    if (!PE_parse_boot_argn("cpufreq", &mode, sizeof mode) || mode == 0u) return;
    uint32_t pmArg = 0u;
    if ((PE_parse_boot_argn("iceland-perf-mode", &pmArg, sizeof pmArg) ||
         PE_parse_boot_argn("perf-mode", &pmArg, sizeof pmArg)) && pmArg <= 3u) {
        __atomic_store_n(&iceland_perf_mode, pmArg, __ATOMIC_RELAXED);
        iceland_power_log("[cpufreq] boot-arg perf mode = %u\n", pmArg);
    }
    started = true;
    thread_t th = nullptr;
    if (kernel_thread_start(cpufreqWorker, reinterpret_cast<void *>(static_cast<uintptr_t>(mode)), &th) == KERN_SUCCESS) {
        thread_deallocate(th);
    }
}
