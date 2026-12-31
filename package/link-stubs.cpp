// SPDX-License-Identifier: BSD-2-Clause-Patent
// Kernel static-link definitions for weak_import platform/AKS hooks referenced by UniXNU
// component/driver archives (ArmCpu, NativeKeyStoreEvents) that upstream sheng patches or
// board callbacks provide on sheng, but iceland's patch set intentionally does not.
// Linked via force_load in libNativeLegacyDisplay.late.a so ld64 resolves every symbol.

#include <stdint.h>

typedef uint32_t cpu_id_t;
typedef unsigned int boolean_t;
static_assert(sizeof(boolean_t) == 4, "XNU boolean_t is a 32-bit type");
typedef boolean_t (*idle_migrate_local_timers_fn)(void);

extern "C" {

/* ArmCpu.cpp declares these two global function-pointer variables weak_import and assigns
 * them in ArmCpu::start only when boot-arg armcpu-psci-idle != 0 (not set on iceland).
 * Without sheng's cpu.c PSCI-idle patch no kernel code calls them; define the storage so
 * static ld64 has concrete backing even if the boot-arg is experimented with. */
boolean_t (*arm64_platform_idle_enter_hook)(cpu_id_t, boolean_t, idle_migrate_local_timers_fn) = nullptr;
void (*arm64_platform_idle_resume_hook)(cpu_id_t) = nullptr;

/* ArmCpu::psciIdleEnter guards each of these with `&sym != nullptr` (weak optional state).
 * Idle flags: iceland has no sheng AMP scheduler / sheng sleep state and panel/external
 * display power state is tracked inside NativeLegacyDisplay; defaults are all inactive. */
volatile uint32_t native_legacy_panel_off = 0;
volatile uint32_t native_external_display_active = 0;
volatile uint32_t sheng_system_sleeping = 0;

bool sheng_sched_has_active_gpu_render(void)
{
    return false;
}

/* AppleKeyStoreState NativeKeyStoreEvents.cpp optional callbacks.
 * On macOS (XNU_TARGET_OS_OSX=1) undefined perUserNotFoundEnabled() and softScreenLockEnabled()
 * both fall through to `return true`; returning 1 keeps that exact behavior (`mode >= 0` -> `mode > 0`).
 * native_aks_call_detail is a pure diagnostic hook guarded by `if (&native_aks_call_detail)`. */
int native_aks_per_user_not_found(void)
{
    return 1;
}

int native_aks_soft_screen_lock(void)
{
    return 1;
}

void native_aks_call_detail(uint32_t selector, uint32_t scalar_in_count, uint64_t scalar_in0, int32_t result)
{
    (void)selector;
    (void)scalar_in_count;
    (void)scalar_in0;
    (void)result;
}

} // extern "C"

// Weak fallback definitions for optional PSCI/DPU symbols referenced by upstream power drivers
// under this core's ld64 -undefined error policy; overridden by strong driver definitions when present.
extern "C" {
volatile uint64_t armcpu_psci_idle_entries[8] __attribute__((weak)) = {};
volatile uint32_t armcpu_psci_idle_fails[8] __attribute__((weak)) = {};
volatile uint32_t armcpu_sleep_psci_entries __attribute__((weak)) = 0;
volatile uint32_t armcpu_sleep_psci_depth __attribute__((weak)) = 0;

static void weak_write_off(char *out, uint32_t out_sz)
{
    if (!out || out_sz == 0u) return;
    const char s[4] = {'o', 'f', 'f', 0};
    for (uint32_t i = 0; i < out_sz && i < 4u; ++i) out[i] = s[i];
    if (out_sz > 4u) out[3] = 0;
}

void iceland_dpu_ov_stat(char *out, uint32_t out_sz) __attribute__((weak));
void iceland_dpu_ov_stat(char *out, uint32_t out_sz) { weak_write_off(out, out_sz); }
void iceland_dpu_topo_stat(char *out, uint32_t out_sz) __attribute__((weak));
void iceland_dpu_topo_stat(char *out, uint32_t out_sz) { weak_write_off(out, out_sz); }
void iceland_dpu_vblank_stat(char *out, uint32_t out_sz) __attribute__((weak));
void iceland_dpu_vblank_stat(char *out, uint32_t out_sz) { weak_write_off(out, out_sz); }
int iceland_dpu_ov_enable_set(int en) __attribute__((weak));
int iceland_dpu_ov_enable_set(int en) { (void)en; return -1; }
} // extern "C"
