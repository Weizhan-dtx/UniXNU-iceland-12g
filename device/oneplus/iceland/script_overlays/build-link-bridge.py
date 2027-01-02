#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Static kernel link bridge for author's weak_import optional hooks that have no concrete provider
in the 14-component YouNiXNU offline profile.

Static arm64e MH_EXECUTE links (including PAC $auth_ptr slots) cannot bind weak_import data/function
symbols to address 0. Each definition below reproduces the exact branch outcome of the caller's
weak_import null check (`&sym != nullptr` / `if (sym)`):
  - idle hook pointers start NULL (ArmCpu only writes them when armcpu-psci-idle != 0);
  - telemetry counters and panel/sleep flags start 0;
  - scheduler weak_import probes behave as false / no-op;
  - native_ufs_store_readv loops over the REAL native_ufs_store_read (identical to NativeRamBlock fallback).
"""
import importlib.util
from pathlib import Path


def helper(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CPP_SOURCE = r'''#include <stdint.h>

extern "C" {
typedef int bridge_boolean_t;
typedef uint32_t bridge_cpu_id_t;

bridge_boolean_t (*arm64_platform_idle_enter_hook)(bridge_cpu_id_t, bridge_boolean_t, bridge_boolean_t (*)(void)) = nullptr;
void (*arm64_platform_idle_resume_hook)(bridge_cpu_id_t) = nullptr;

volatile uint64_t armcpu_psci_idle_entries[8] = {0};
volatile uint32_t armcpu_psci_idle_fails[8] = {0};
void armcpu_psci_idle_hold(uint32_t bit, bool hold) { (void)bit; (void)hold; }
volatile uint32_t armcpu_sleep_psci_depth = 0u;
volatile uint32_t armcpu_sleep_psci_entries = 0u;

volatile uint32_t native_legacy_panel_off = 0u;

int native_ufs_store_read(uint64_t block, uint32_t count, void *dst);
struct NativeUfsStoreRunBridge { uint64_t rel; uint32_t blocks; void *dst; };
static_assert(sizeof(NativeUfsStoreRunBridge) == 24, "NativeUfsStoreRun layout mismatch");
int native_ufs_store_readv(const NativeUfsStoreRunBridge *runs, uint32_t count) {
    if (!runs || count == 0u) return 0;
    for (uint32_t i = 0; i < count; ++i) {
        if (!native_ufs_store_read(runs[i].rel, runs[i].blocks, runs[i].dst)) return 0;
    }
    return 1;
}

bool sheng_sched_has_active_gpu_render(void) { return false; }
void sheng_sched_note_gpu_client_thread(void) {}
volatile uint32_t sheng_system_sleeping = 0u;
}
'''


def main():
    root = Path(__file__).resolve().parents[1]
    idb = helper('iceland_driver_build', root / 'kits/IcelandDriverBuild/iceland_driver_build.py')
    out = root / 'build/link-bridge'
    out.mkdir(parents=True, exist_ok=True)
    src_cpp = out / 'IcelandLinkBridge.cpp'
    src_cpp.write_text(CPP_SOURCE, encoding='utf-8', newline='\n')
    tc = idb.make_compilers(root)
    obj_o = out / 'IcelandLinkBridge.o'
    tc['compile_cpp'](src_cpp, obj_o, ('-Wall', '-Wno-unused-parameter'))
    archive = out / 'libLinkBridge.a'
    idb.archive_objects(archive, [obj_o])
    print(f'SUCCESS link bridge: {archive} ({archive.stat().st_size} B)')


if __name__ == '__main__':
    main()
