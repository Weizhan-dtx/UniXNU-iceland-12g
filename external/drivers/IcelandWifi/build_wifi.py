# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Build helper for OnePlus Pad 3 Pro (OPD2513) SM8850P Wi-Fi (PCIe0 + WCN7860 + SMMU + Ath12kWifi + en0)."""
import importlib.util
import os
from pathlib import Path


def _load_ath12k_builder(pkg: Path):
    spec = importlib.util.spec_from_file_location('build_ath12k', pkg / 'build_ath12k.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_wifi_objects(*, pkg: Path, out: Path, compile_c, compile_cpp):
    _ = compile_c
    wifi_dir = pkg
    wifi_out = out / 'wifi'
    wifi_out.mkdir(parents=True, exist_ok=True)

    sheng_pkg = pkg / 'vendor/sheng'
    ath_inc = pkg / 'vendor/Ath12kWifi/include'
    ath_env = os.environ.get('ICELAND_ATH12K_OBJS_DIR')
    if ath_env:
        ath_objs_dir = Path(ath_env)
        ath_objs = sorted(ath_objs_dir.glob('*.o'))
        assert ath_objs, f'Missing compiled Ath12kWifi objects in {ath_objs_dir}'
    else:
        mod_env = os.environ.get('ICELAND_ATH12K_MODULE_DIR')
        if mod_env:
            ath_mod = Path(mod_env)
        else:
            ws_root = Path(os.environ.get('UNIXNU_WS_ROOT', str(pkg.parents[1]))).resolve()
            ath_mod = ws_root / 'external/unixnu-sheng/drivers/Ath12kWifi'
        assert (ath_mod / 'out/ath12k-src').is_dir(), (
            f'Missing Ath12kWifi prepared sources at {ath_mod / "out/ath12k-src"}; '
            'set ICELAND_ATH12K_MODULE_DIR or prepare Ath12kWifi first'
        )
        builder = _load_ath12k_builder(pkg)
        triple = os.environ.get('DARWIN_TRIPLE', 'arm64e-apple-ios27.0')
        if triple.count('.') == 1:
            triple += '.0'
        ath_objs = builder.build_ath12k_objects(
            module=ath_mod,
            out=out / 'ath12k',
            triple=triple,
        )

    inc_flags = ('-DXNU_TARGET_OS_OSX=1', '-I', str(wifi_dir), '-I', str(sheng_pkg), '-I', str(ath_inc))
    runtime_o = wifi_out / 'IcelandWifiRuntime.o'
    net_o = wifi_out / 'IcelandWifiNet.o'
    compile_cpp(wifi_dir / 'IcelandWifiRuntime.cpp', runtime_o, inc_flags)
    compile_cpp(wifi_dir / 'IcelandWifiNet.cpp', net_o, inc_flags)
    print(f'SUCCESS IcelandWifi PCIe0+WCN7860+SMMU+Ath12kWifi(from-source)+IcelandWifiNet (26C5035r): {2 + len(ath_objs)} objects')
    return [runtime_o, net_o, *ath_objs]
