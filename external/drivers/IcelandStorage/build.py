#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone YouNiXNU build script for IcelandStorage."""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def helper(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--tree', required=True, type=Path)
    ap.add_argument('--component', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    args = ap.parse_args()

    tree = args.tree.resolve()
    comp = args.component.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    idb = helper('iceland_driver_build', tree / 'kits/IcelandDriverBuild/iceland_driver_build.py')
    build = helper('source_compile', tree / 'scripts/build-sheng-source-drivers.py')
    target = helper('source_target', tree / 'scripts/kernel_target.py')

    storage = (tree / 'refer/IOStorageFamily').resolve()
    headers_inc = out / 'headers/include'
    storage_hdrs = headers_inc / 'IOKit/storage'
    storage_hdrs.mkdir(parents=True, exist_ok=True)
    for h in sorted(storage.glob('*.h')):
        shutil.copyfile(h, storage_hdrs / h.name)
    tc_src = tree / '.cache/fakeroot/usr/include/TargetConditionals.h'
    if not tc_src.is_file():
        tc_src = tree / 'scripts/linux/TargetConditionals.h'
    shutil.copyfile(tc_src, headers_inc / 'TargetConditionals.h')

    osx_hdr = out / 'macos-target.h'
    osx_hdr.write_text(
        '/* Generated: macOS IOStorageFamily ABI on the iOS-triple arm64e kernel. */\n'
        '#include <TargetConditionals.h>\n'
        '#undef TARGET_OS_OSX\n'
        '#define TARGET_OS_OSX 1\n'
    )

    base_cpp = out / 'IOBlockStorageDevice.cpp'
    original = (storage / 'IOBlockStorageDevice.cpp').read_text()
    macro = 'OSDefineMetaClassAndAbstractStructors(IOBlockStorageDevice,IOService)'
    idb.require(original.count(macro) == 1, 'IOBlockStorageDevice.cpp registration macro mismatch')
    base_cpp.write_text(original.replace(macro, '''
extern "C" const OSMetaClass *native_source_storage_parent(void);
extern "C" const uint32_t iceland_expected_ioblockstoragedevice_size = sizeof(IOBlockStorageDevice);
OSDefineMetaClassWithInit(IOBlockStorageDevice, IOService, )
IOBlockStorageDevice::MetaClass::MetaClass()
    : OSMetaClass("UniXNUBlockStorageDevice", native_source_storage_parent(), sizeof(IOBlockStorageDevice)) {}
OSDefineAbstractStructors(IOBlockStorageDevice, IOService)
OSDefineOperatorMethods(IOBlockStorageDevice)
'''))

    obj = tree / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837'
    cpp_rec = json.loads((obj / 'iokit/DEVELOPMENT/IOPlatformExpert.cpo.json').read_text().strip().rstrip(','))
    ramblock_cpp = tree / 'drivers/RamBlock/NativeRamBlock.cpp'

    includes = [
        '-I', str(headers_inc),
        '-I', str(comp),
        '-I', str(ramblock_cpp.parent),
        '-I', str(tree / '.cache/xnu-work/osfmk'),
    ]
    flags = ['-include', str(osx_hdr), '-Wno-missing-designated-field-initializers', '-Wno-unused-but-set-global']
    for env_key, def_name in (
        ('UNIXNU_ROOT_OS_UUID', 'ICELAND_OS_VOLUME_UUID'),
        ('UNIXNU_ROOT_OS_SHA256', 'ICELAND_OS_IMAGE_SHA256'),
        ('UNIXNU_ROOT_SYSTEMOS_UUID', 'ICELAND_SYSTEMOS_VOLUME_UUID'),
        ('UNIXNU_ROOT_SYSTEMOS_SHA256', 'ICELAND_SYSTEMOS_IMAGE_SHA256'),
        ('UNIXNU_ROOT_APP_UUID', 'ICELAND_APP_VOLUME_UUID'),
        ('UNIXNU_ROOT_APP_SHA256', 'ICELAND_APP_IMAGE_SHA256'),
    ):
        val = os.environ.get(env_key)
        if val:
            flags.append(f'-D{def_name}="{val}"')

    sources = [
        (base_cpp, True, True),
        (comp / 'IcelandUfs.cpp', True, False),
        (ramblock_cpp, True, False),
        (comp / 'IcelandSourceStorage.cpp', False, False),
    ]
    objcopy = idb.find_objcopy()
    objects = []
    for src, is_late, allow_warn in sources:
        out_o = out / (src.stem + '.o')
        cmd = build.compile_command(cpp_rec, src, out_o, includes, flags)
        if allow_warn:
            cmd.append('-Wno-error')
        res = subprocess.run(cmd, cwd=cpp_rec['directory'], text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        (out / (src.stem + '.log')).write_text(res.stdout)
        if res.returncode != 0:
            raise SystemExit(f'Compile failed for {src.name}:\n{res.stdout[-6000:]}')
        target.check_object(out_o.read_bytes(), src.name)
        if is_late:
            late_o = out_o.with_suffix('.late.o')
            idb.make_late(objcopy, out_o, late_o, src.name)
            if src.name == 'NativeRamBlock.cpp':
                idb.move_text_const_to_data_const(late_o)
            out_o = late_o
        objects.append(out_o)

    archive = out / 'libIcelandStorage.a'
    idb.archive_objects(archive, objects)
    print(f'SUCCESS IcelandStorage: {len(objects)} objects -> {archive} ({archive.stat().st_size} B)')


if __name__ == '__main__':
    main()
