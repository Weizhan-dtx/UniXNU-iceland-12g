#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Standalone YouNiXNU build script for IcelandUsb."""
import argparse
import importlib.util
import json
import os
import shutil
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
    require = idb.require
    run = idb.run
    objcopy = tc['objcopy']
    sdk = tc['sdk']
    triple = tc['triple']
    compile_c = tc['compile_c']
    compile_cpp = tc['compile_cpp']
    assemble = tc['assemble']
    make_late = idb.make_late
    object_symbols = idb.object_symbols
    object_vtable = idb.object_vtable
    discriminator = idb.discriminator
    move_const = idb.move_text_const_to_data_const
    _ = (sdk, triple, require, run, objcopy, compile_c, compile_cpp, assemble, make_late,
         object_symbols, object_vtable, discriminator, move_const, json, shutil)

    abi_meta = json.loads((tree / 'drivers/IcelandDisplay/legacy-display-26C5035r.json').read_text())
    slide = int(abi_meta['collection_slide'], 16)
    abi_sha = abi_meta['kernelcache_sha256']
    pure_target = int(abi_meta['pure_target'], 16)
    bu_mod = helper('build_usb', comp / 'build_usb.py')
    objs = bu_mod.build_usb_objects(
        pkg=comp, out=objs_dir, slide=slide, abi_sha=abi_sha,
        pure_target=pure_target, objcopy=objcopy,
        compile_cpp=compile_cpp, assemble=assemble, make_late=make_late,
        object_symbols=object_symbols, object_vtable=object_vtable, discriminator=discriminator,
        require=require,
    )
    move_const(objs_dir / 'usb/IcelandDwc3.late.o')

    archive = out / 'libIcelandUsb.a'
    idb.archive_objects(archive, objs)
    print(f'SUCCESS IcelandUsb: {len(objs)} objects -> {archive} ({archive.stat().st_size} B)')


if __name__ == '__main__':
    main()
