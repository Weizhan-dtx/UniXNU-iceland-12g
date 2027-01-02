#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone YouNiXNU build script for Adreno840."""
import argparse
import importlib.util
import json
import os
from pathlib import Path

EXPECTED_FIRMWARE = {
    'iceland_gmu_firmware': ('gen80200_gmu.bin', '7e2f9381dbae6ba3eda632e51e07377a90a9549e2e164a033255ab4ecd431ba8'),
    'iceland_sqe_firmware': ('gen80200_sqe.fw', '1f1c7bae8050a9910902ec42b3d741ff3a68bc21114dea966a502ade2a9b606d'),
    'iceland_aqe_firmware': ('gen80200_aqe.fw', 'ed7916ca84e663d63fa94b0d40cc8c222e362e6cff860c539a8cca30d3721b68'),
    'iceland_zap_firmware': ('gen80200_zap.mbn', '36ed0f27e04909bc961286041ae918fbf9f81e7d88381b6b87a1a3ccf12cb862'),
}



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
    objs_dir = out / 'objs'
    objs_dir.mkdir(parents=True, exist_ok=True)

    idb = helper('iceland_driver_build', tree / 'kits/IcelandDriverBuild/iceland_driver_build.py')
    adreno_dir = tree / 'drivers/Adreno740'
    metal_dir = tree / 'drivers/AdrenoMetal'
    smmu_dir = tree / 'kits/ArmSmmu4K'
    fw_kit_dir = tree / 'kits/AdrenoFirmware'
    pm4_dir = tree / 'kits/AdrenoPM4'
    ws_root = Path(os.environ.get('UNIXNU_WS_ROOT', str(comp.parents[1]))).resolve()
    fw_dir = Path(os.environ.get('ICELAND_GPU_FW_DIR', str(ws_root / 'inputs/gpu-fw')))

    tc = idb.make_compilers(tree)
    rec = tc['rec']
    objcopy = tc['objcopy']
    common_includes = (
        '-I', str(comp),
        '-I', str(adreno_dir),
        '-I', str(smmu_dir),
        '-I', str(fw_kit_dir),
        '-I', str(pm4_dir),
        '-I', str(metal_dir),
        '-I', str(tree / '.cache/xnu-work/osfmk'),
    )

    def compile_cpp(src: Path, dst: Path, extra=()):
        cmd, argv, i = [], rec['arguments'], 0
        while i < len(argv):
            val = argv[i]
            if val == rec['file']:
                cmd.append(str(src))
            elif val == '-o':
                cmd += ['-o', str(dst)]; i += 1
            elif val in ('-MF', '-MT', '-MQ', '-MJ'):
                i += 1
            elif val in ('-MD', '-MMD', '-MP'):
                pass
            elif val == '-Xclang' and argv[i + 1].startswith('-W'):
                i += 1
            elif not val.startswith('-W'):
                cmd.append(val)
            i += 1
        cmd += ['-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-Wno-unnecessary-virtual-specifier',
                '-Wno-c99-designator', '-Wno-reorder-init-list', '-Wno-deprecated-enum-enum-conversion',
                '-Wno-missing-designated-field-initializers', '-Wno-unused-but-set-global', '-Wno-overloaded-virtual',
                *common_includes, *extra]
        idb.run(cmd, cwd=rec['directory'])

    def compile_c(src: Path, dst: Path, extra=()):
        tc['compile_c'](src, dst, ('-std=gnu11', '-ffreestanding', '-fno-builtin', '-Wno-unused-command-line-argument', *common_includes, *extra))

    objects = []
    fw_asm = ['\t.section __DATA,__const\n']
    for sym, (fname, expected_sha) in EXPECTED_FIRMWARE.items():
        fpath = fw_dir / fname
        idb.require(fpath.is_file(), f'Missing GPU firmware: {fpath}')
        actual = idb.sha(fpath)
        idb.require(actual == expected_sha, f'SHA-256 mismatch for {fname}: got {actual}, want {expected_sha}')
        size = fpath.stat().st_size
        fw_asm.append(
            f'\t.p2align 4\n\t.globl _{sym}\n_{sym}:\n\t.incbin "{fpath}"\n'
            f'\t.p2align 3\n\t.globl _{sym}_size\n_{sym}_size:\n\t.quad {size}\n'
        )
    fw_s = objs_dir / 'iceland_gpu_firmware.S'
    fw_o = objs_dir / 'iceland_gpu_firmware.o'
    fw_s.write_text(''.join(fw_asm))
    tc['assemble'](fw_s, fw_o)
    objects.append(fw_o)

    for src in (
        smmu_dir / 'ArmSmmu4K.c', smmu_dir / 'ArmSmmu4KAudit.c', smmu_dir / 'ArmSmmu4KContext.c',
        smmu_dir / 'ArmSmmu4KLive.c', smmu_dir / 'ArmSmmu4KMmio.c', smmu_dir / 'ArmSmmu4KProgram.c',
        smmu_dir / 'ArmSmmu4KStreams.c', smmu_dir / 'ArmSmmu4KTableMemory.c',
        fw_kit_dir / 'AdrenoFirmware.c', fw_kit_dir / 'AdrenoHfi.c', pm4_dir / 'AdrenoPM4.c',
        comp / 'IcelandCmdDb.c', comp / 'IcelandGmu.c', comp / 'IcelandHfi.c',
    ):
        dst = objs_dir / (src.stem + '.o')
        compile_c(src, dst)
        objects.append(dst)

    for src in (
        adreno_dir / 'NativeAdrenoCpu.cpp', adreno_dir / 'NativeAdrenoGmuContext.cpp',
        adreno_dir / 'NativeAdrenoGmuMemory.cpp', adreno_dir / 'NativeAdrenoMemory.cpp',
        adreno_dir / 'NativeAdrenoPool.cpp', adreno_dir / 'NativeAdrenoSmmuContext.cpp',
        adreno_dir / 'NativeAdrenoSmmuMemory.cpp', adreno_dir / 'NativeAdrenoVm.cpp',
        adreno_dir / 'NativeAdrenoSubmit.cpp', adreno_dir / 'NativeAdrenoPreempt.cpp',
        adreno_dir / 'NativeAdrenoUserClient.cpp', adreno_dir / 'NativeAdrenoPublish.cpp',
        comp / 'NativeAdrenoGpuContext.cpp', comp / 'NativeAdrenoCpInit.cpp',
        comp / 'NativeAdrenoIrq.cpp', comp / 'NativeAdrenoTimer.cpp',
        comp / 'NativeAdrenoRing.cpp', comp / 'IcelandGpuPower.cpp',
    ):
        dst = objs_dir / (src.stem + '.o')
        extra = ('-include', str(comp / 'NativeAdrenoGpuContext.h')) if src.name == 'NativeAdrenoPublish.cpp' else ()
        compile_cpp(src, dst, extra)
        objects.append(dst)

    plan_path = tree / 'scripts/data/ioaccelerator-base-abi-26C5035r.json'
    idb.require(plan_path.is_file(), f'Missing IOAccelerator ABI plan: {plan_path}')
    plan = json.loads(plan_path.read_text())
    idb.require(not plan['operational_overrides'] and plan['instance_bytes'] == 136 and plan['virtual_entries'] == 272,
                'Unexpected macOS 27.3 IOAccelerator base ABI')
    acc_src = adreno_dir / 'NativeAdrenoAccelerator.cpp'
    acc_obj = objs_dir / 'NativeAdrenoAccelerator.o'
    acc_late = objs_dir / 'NativeAdrenoAccelerator.late.o'
    compile_cpp(acc_src, acc_obj)
    syms = idb.object_symbols(acc_obj.read_bytes())
    mangled = '13IOAccelerator'
    bindings = {
        f'__ZN{mangled}C2EPK11OSMetaClass': int(plan['protected_compatible_constructor_aliases'][0], 16),
        f'__ZN{mangled}D2Ev': int(plan['nondeleting_destructor'], 16),
        f'__ZN{mangled}10gMetaClassE': int(plan['metaclass'], 16),
    }
    undefined = {n for n, _, k in syms if k == 1 and mangled in n}
    extra = undefined - set(bindings)
    idb.require(not extra and (undefined & set(bindings)), f'Unexpected IOAccelerator imports: {sorted(extra)}')
    slide = int(plan['collection_slide'], 16)
    text, addrs = '.text\n.p2align 2\n', ''
    for name, addr in sorted(bindings.items()):
        if name not in undefined:
            continue
        if name.endswith('gMetaClassE'):
            addrs += f'.globl {name}\n.set {name}, {addr + slide:#x}\n'
        else:
            addrs += f'.globl {name}.original\n.set {name}.original, {addr + slide:#x}\n'
            text += f'.globl {name}\n{name}:\n bti c\n b {name}.original\n'
    (objs_dir / 'acc-bindings.S').write_text(text)
    (objs_dir / 'acc-addresses.S').write_text(addrs)
    tc['assemble'](objs_dir / 'acc-bindings.S', objs_dir / 'acc-bindings.o')
    tc['assemble'](objs_dir / 'acc-addresses.S', objs_dir / 'acc-addresses.o')
    idb.make_late(objcopy, acc_obj, acc_late, 'NativeAdrenoAccelerator.cpp')
    objects += [acc_late, objs_dir / 'acc-bindings.o', objs_dir / 'acc-addresses.o']

    archive = out / 'libAdreno840.a'
    idb.archive_objects(archive, objects)
    print(f'SUCCESS Adreno840: {len(objects)} objects -> {archive} ({archive.stat().st_size} B)')


if __name__ == '__main__':
    main()
