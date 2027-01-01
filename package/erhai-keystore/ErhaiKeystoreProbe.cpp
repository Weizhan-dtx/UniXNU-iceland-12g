// SPDX-License-Identifier: BSD-2-Clause-Patent
// Board glue to bring up Erhai's BSD-2-Clause-Patent KeyStoreStandIn (AppleKeyStore + AppleKeyStoreUserClient)
// on IOResources in place of UniXNU's state-only AppleKeyStoreState, matching Erhai's non-SEP design.
#include <IOKit/IOService.h>
#include <IOKit/IOLib.h>
#include <IOKit/IODeviceTreeSupport.h>
#include <libkern/c++/OSData.h>
#include <string.h>
#include <libkern/OSKextLib.h>
#include <libkern/c++/OSMetaClass.h>
#include <mach/kmod.h>
#include <kern/thread.h>
#include <pexpert/pexpert.h>

extern kmod_info_t g_kernel_kmod_info;
extern "C" __attribute__((weak)) void ks_static_init(void) __asm__("__GLOBAL__sub_I_KeyStoreStandIn.cpp");
extern "C" __attribute__((weak)) void sep_static_init(void) __asm__("__GLOBAL__sub_I_SepManagerStandIn.cpp");

static volatile int g_ks_started = 0;
static volatile int g_ks_result = -1;

static void erhai_ks_worker(void *, wait_result_t)
{
    IOSleep(3000);
    if (g_ks_started)
        thread_terminate(current_thread());
    g_ks_started = 1;

    void *handle = OSMetaClass::preModLoad(g_kernel_kmod_info.name);
    if (handle) {
        if (ks_static_init)
            ks_static_init();
        if (sep_static_init)
            sep_static_init();
        if (OSMetaClass::postModLoad(handle)) {
            IOLog("ErhaiKeyStore: postModLoad failed\n");
            g_ks_result = -11;
            thread_terminate(current_thread());
        }
    } else {
        IOLog("ErhaiKeyStore: preModLoad failed\n");
        g_ks_result = -10;
        thread_terminate(current_thread());
    }

    OSObject *obj = OSMetaClass::allocClassWithName("AppleKeyStore");
    IOService *svc = OSDynamicCast(IOService, obj);
    IOService *parent = IOService::getResourceService();
    bool ok = false;
    if (svc && parent && svc->init()) {
        if (svc->attach(parent)) {
            ok = svc->start(parent);
            if (!ok) {
                svc->detach(parent);
            }
        }
        svc->release();
    }
    g_ks_result = ok ? 0 : -20;
    IOLog("ErhaiKeyStore: AppleKeyStore registerService ok=%d\n", ok ? 1 : 0);
    thread_terminate(current_thread());
}

extern "C" void native_keystore_probe(void)
{
    thread_t th = nullptr;
    if (kernel_thread_start(erhai_ks_worker, nullptr, &th) == KERN_SUCCESS)
        thread_deallocate(th);
}

// Compatibility weak symbols in case any other board unit references them
extern "C" {
__attribute__((weak)) size_t native_aks_device_id(uint8_t *out, size_t capacity) {
    IORegistryEntry *chosen = IORegistryEntry::fromPath("/chosen", gIODTPlane);
    OSData *id = chosen ? OSDynamicCast(OSData, chosen->getProperty("unique-chip-id")) : nullptr;
    size_t n = 0;
    if (id && id->getLength() >= 8 && id->getLength() <= capacity && out) {
        const uint8_t *b = static_cast<const uint8_t *>(id->getBytesNoCopy());
        memcpy(out, b, id->getLength());
        n = id->getLength();
    }
    if (chosen) chosen->release();
    return n;
}
__attribute__((weak)) uint32_t native_aks_lock_state(void) { return 0; }
__attribute__((weak)) bool native_aks_state_enabled(void) { return true; }
}
