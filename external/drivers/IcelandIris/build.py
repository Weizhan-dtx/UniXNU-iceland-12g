#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone YouNiXNU build script for IcelandIris (SM8850P Iris VPU 4.0 + VtParavirt)."""
import argparse
import importlib.util
import os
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

    tree = Path(os.path.abspath(args.tree))
    comp = Path(os.path.abspath(args.component))
    out = Path(os.path.abspath(args.out))
    objs_dir = out / 'objs'
    objs_dir.mkdir(parents=True, exist_ok=True)

    idb = helper('iceland_driver_build', tree / 'kits/IcelandDriverBuild/iceland_driver_build.py')
    tc = idb.make_compilers(tree)
    objcopy = tc['objcopy']
    compile_c = tc['compile_c']
    compile_cpp = tc['compile_cpp']

    iris_dir = comp / 'vendor/QcomIris'
    iris_src = iris_dir / 'src'
    iris_inc = iris_dir / 'include'
    iris_kern = iris_dir / 'kernel'
    iris_linux = iris_dir / 'deps/linux/drivers/media/platform/qcom/iris'
    iris_shim = iris_dir / 'shim'
    sheng_hdr = comp / 'vendor/sheng'
    smmu_dir = tree / 'kits/ArmSmmu4K'

    idb.require((iris_linux / 'iris_vpu_buffer.c').is_file(), f'Missing {iris_linux / "iris_vpu_buffer.c"}')
    idb.require((iris_kern / 'VtParavirt.cpp').is_file(), f'Missing {iris_kern / "VtParavirt.cpp"}')
    idb.require((smmu_dir / 'ArmSmmu4KLive.h').is_file(), f'Missing {smmu_dir / "ArmSmmu4KLive.h"}')

    c_flags = (
        '-I', str(comp),
        '-I', str(iris_inc),
        '-I', str(iris_kern),
        '-I', str(iris_shim),
        '-I', str(iris_linux),
        '-I', str(smmu_dir),
        '-I', str(sheng_hdr),
        '-Wno-sign-compare',
        '-Wno-unused-function',
        '-Wno-unused-const-variable',
    )

    c_sources = [
        (comp / 'KaanapaliIrisBuffers.c', 'KaanapaliIrisBuffers.o'),
        (iris_src / 'IrisCore.c', 'IrisCore.o'),
        (iris_src / 'IrisHfi.c', 'IrisHfi.o'),
        (iris_src / 'IrisIova.c', 'IrisIova.o'),
        (iris_src / 'IrisMmu.c', 'IrisMmu.o'),
        (iris_src / 'IrisSession.c', 'IrisSession.o'),
        (iris_src / 'IrisSystem.c', 'IrisSystem.o'),
        (iris_linux / 'iris_vpu_buffer.c', 'iris_vpu_buffer.o'),
        (comp / 'KaanapaliVideoCc.c', 'KaanapaliVideoCc.o'),
        (comp / 'KaanapaliIrisVpu.c', 'KaanapaliIrisVpu.o'),
    ]

    objs = []
    for src, dst_name in c_sources:
        dst = objs_dir / dst_name
        compile_c(src, dst, c_flags)
        idb.move_text_const_to_data_const(dst)
        objs.append(dst)

    cpp_flags = c_flags + ('-Wno-unused-variable',)

    media_o = objs_dir / 'IrisMedia.o'
    vthost_o = objs_dir / 'VtHost.o'
    vtpv_o = objs_dir / 'VtParavirt.o'
    vtpv_late = objs_dir / 'VtParavirt.late.o'
    probe_o = objs_dir / 'IcelandVideoProbe.o'

    # Heap-allocate IrisMedia's 149 KiB static gTable[8] + gRing[256] so __DATA fits inside the prelink budget.
    media_src = (iris_kern / 'IrisMedia.cpp').read_text()
    media_src = media_src.replace(
        'extern "C" { extern volatile uint32_t iris_media_stats[14]; }',
        'extern "C" { extern volatile uint32_t iris_media_stats[14]; void iceland_vpu_lock_note(uint32_t, uint32_t, uint32_t); }',
        1,
    )
    media_src = media_src.replace(
        'Media gTable[MaxSessions];\nuint32_t gNextId = 1;\nNote gRing[RingSize];',
        'Media *gTable = nullptr;\nuint32_t gNextId = 1;\nNote *gRing = nullptr;\n'
        'static bool ensureMediaHeap() {\n'
        '    if (!gTable) gTable = static_cast<Media *>(IOMallocZeroData(sizeof(Media) * MaxSessions));\n'
        '    if (!gRing) gRing = static_cast<Note *>(IOMallocZeroData(sizeof(Note) * RingSize));\n'
        '    return gTable && gRing;\n'
        '}',
        1,
    )
    media_src = media_src.replace(
        '    for (Media &m : gTable) if (m.used && m.id == id) return &m;',
        '    if (!gTable) return nullptr;\n    for (unsigned i = 0; i < MaxSessions; ++i) if (gTable[i].used && gTable[i].id == id) return &gTable[i];',
        1,
    )
    media_src = media_src.replace(
        '    for (Media &candidate : gTable) if (!candidate.used) { m = &candidate; break; }',
        '    if (ensureMediaHeap()) for (unsigned i = 0; i < MaxSessions; ++i) if (!gTable[i].used) { m = &gTable[i]; break; }',
        1,
    )
    media_src = media_src.replace(
        'int iris_media_open(unsigned device, uint32_t *session) {\n    if (!iris_media_is_up(device) || !session) return Enodev;\n    IOLockLock(lock());',
        'int iris_media_open(unsigned device, uint32_t *session) {\n    if (!iris_media_is_up(device) || !session) return Enodev;\n    IOLockLock(lock());\n    iceland_vpu_lock_note(5u, 0u, 0u);',
        1,
    )
    media_src = media_src.replace(
        'int iris_media_close(unsigned device, uint32_t session) {\n    if (device != IrisMediaDecoder) return Enodev;\n    IOLockLock(lock());',
        'int iris_media_close(unsigned device, uint32_t session) {\n    if (device != IrisMediaDecoder) return Enodev;\n    IOLockLock(lock());\n    iceland_vpu_lock_note(6u, 0u, session);',
        1,
    )
    media_src = media_src.replace(
        'int iris_media_ioctl(unsigned device, uint32_t session, uint32_t code, void *payload, uint32_t out, uint32_t in) {\n    if (device != IrisMediaDecoder || !payload) return Enodev;\n    const uint32_t size = out > in ? out : in;\n    IOLockLock(lock());',
        'int iris_media_ioctl(unsigned device, uint32_t session, uint32_t code, void *payload, uint32_t out, uint32_t in) {\n    if (device != IrisMediaDecoder || !payload) return Enodev;\n    const uint32_t size = out > in ? out : in;\n    IOLockLock(lock());\n    iceland_vpu_lock_note(7u, code, session);',
        1,
    )
    media_src = media_src.replace(
        'int iris_media_qbuf(unsigned device, uint32_t session, void *v4l2_buffer, IOMemoryDescriptor *memory) {\n    if (device != IrisMediaDecoder || !v4l2_buffer || !memory) return Enodev;\n    V4l2Buffer *b = static_cast<V4l2Buffer *>(v4l2_buffer);\n    IOLockLock(lock());',
        'int iris_media_qbuf(unsigned device, uint32_t session, void *v4l2_buffer, IOMemoryDescriptor *memory) {\n    if (device != IrisMediaDecoder || !v4l2_buffer || !memory) return Enodev;\n    V4l2Buffer *b = static_cast<V4l2Buffer *>(v4l2_buffer);\n    IOLockLock(lock());\n    iceland_vpu_lock_note(8u, b->type, b->index);',
        1,
    )
    media_src = media_src.replace(
        '    IOLockUnlock(lock());',
        '    iceland_vpu_lock_note(0u, 0u, 0u);\n    IOLockUnlock(lock());',
    )
    media_heap_cpp = objs_dir / 'IrisMediaHeap.cpp'
    media_heap_cpp.write_text(media_src)

    vthost_src = (iris_kern / 'VtHost.cpp').read_text()
    vthost_src = vthost_src.replace(
        'int proc_selfpid(void);',
        'int proc_selfpid(void);\nvoid iceland_vth_note(uint32_t stage, uint32_t wstage, uint32_t warg);',
        1,
    )
    vthost_src = vthost_src.replace(
        'void teardown(Session *s) {\n    if (s->workerRunning) {',
        'void teardown(Session *s) {\n    iceland_vth_note(10u, 0xffffffffu, 0u);\n    if (s->workerRunning) {',
        1,
    )
    vthost_src = vthost_src.replace(
        '    closeDevice(s);\n    s->decodeOrder = false;',
        '    iceland_vth_note(11u, 0xffffffffu, 0u);\n    closeDevice(s);\n    iceland_vth_note(12u, 0xffffffffu, 0u);\n    s->decodeOrder = false;',
        1,
    )
    vthost_src = vthost_src.replace(
        '    makeRoom(s);\n    int r = iris_media_open(s->device, &s->v4l2);',
        '    iceland_vth_note(20u, 0xffffffffu, 0u);\n    makeRoom(s);\n    iceland_vth_note(21u, 0xffffffffu, 0u);\n    int r = iris_media_open(s->device, &s->v4l2);\n    iceland_vth_note(22u, 0xffffffffu, 0u);',
        1,
    )
    vthost_src = vthost_src.replace(
        '        if (e.kind == MediaEvtEvent && e.type == EventSourceChange) {',
        '        iceland_vth_note(0xffffffffu, 100u + e.kind, (e.type << 16) | (e.index & 0xffffu));\n        if (e.kind == MediaEvtEvent && e.type == EventSourceChange) {',
        1,
    )
    vthost_src = vthost_src.replace(
        '            IOLockSleepDeadline(s->lock, &s->events, deadline, THREAD_UNINT);',
        '            iceland_vth_note(0xffffffffu, 1u, s->pendingFrames);\n            IOLockSleepDeadline(s->lock, &s->events, deadline, THREAD_UNINT);\n            iceland_vth_note(0xffffffffu, 2u, s->eventHead - s->eventTail);',
        1,
    )
    vthost_src = vthost_src.replace(
        '            closeDevice(s);\n            IOLockLock(s->lock);',
        '            iceland_vth_note(0xffffffffu, 50u, s->v4l2);\n            closeDevice(s);\n            iceland_vth_note(0xffffffffu, 51u, s->v4l2);\n            IOLockLock(s->lock);',
        1,
    )
    vthost_diag_cpp = objs_dir / 'VtHostDiag.cpp'
    vthost_diag_cpp.write_text(vthost_src)

    compile_cpp(media_heap_cpp, media_o, cpp_flags)
    compile_cpp(vthost_diag_cpp, vthost_o, cpp_flags)
    compile_cpp(iris_kern / 'VtParavirt.cpp', vtpv_o, cpp_flags)
    idb.make_late(objcopy, vtpv_o, vtpv_late, 'VtParavirt.cpp')
    compile_cpp(comp / 'IcelandVideoProbe.cpp', probe_o, cpp_flags)
    for o in (media_o, vthost_o, vtpv_late, probe_o):
        idb.move_text_const_to_data_const(o)

    objs += [media_o, vthost_o, vtpv_late, probe_o]
    archive = out / 'libIcelandIris.a'
    idb.archive_objects(archive, objs)
    print(f'SUCCESS IcelandIris: {len(objs)} objects -> {archive} ({archive.stat().st_size} B)')


if __name__ == '__main__':
    main()
