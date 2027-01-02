#!/usr/bin/env python3
"""Apply VM16K physical/geometry compatibility fix to Adreno740 GPU memory manager.

VM16K sets logical PAGE_SIZE to 16384 while hardware translation granule in TCR stays 4 KiB.
Adreno740's geometry check demanded TCR TG==16K when PAGE_SIZE==16384 and required 16 KiB
physical contiguity per logical page, rejecting 4 KiB-granular IOBufferMemoryDescriptor segments
with kIOReturnUnsupported (0xe00002c7), blocking GMU context and Metal BO import creation.
"""
import sys
from pathlib import Path


def find_adreno_dir(ws: Path) -> Path:
    direct = ws / "external" / "drivers" / "Adreno740"
    if (direct / "NativeAdrenoMemory.cpp").is_file():
        return direct
    hits = sorted(p.parent for p in ws.rglob("NativeAdrenoMemory.cpp")
                  if p.parent.name == "Adreno740" and "legacy-tree" not in p.parts)
    assert hits, f"Adreno740 directory with NativeAdrenoMemory.cpp not found under {ws}"
    return hits[0]


def main():
    ws = Path(sys.argv[1]).resolve()
    d = find_adreno_dir(ws)
    h_p = d / "NativeAdrenoMemory.h"
    m_p = d / "NativeAdrenoMemory.cpp"
    c_p = d / "NativeAdrenoGmuContext.cpp"
    for p in (h_p, m_p, c_p):
        assert p.is_file(), f"Missing expected file {p}"

    ht = h_p.read_text(encoding="utf-8")
    old_h = """    if(p!=4096 && p!=16384)return false;
    return state.kernel_page_bytes==p && state.kernel_map_page_bytes==p &&
        ((state.tcr>>14)&3)==(p==4096?0u:2u) && ((state.tcr>>30)&3)==(p==4096?2u:1u) &&
        (state.sctlr&1) && (state.ttbr1&UINT64_C(0x0000fffffffff000)) &&
        !(state.ttbr1&uint64_t(p-1)&~UINT64_C(1));"""
    new_h = """    if(p!=4096 && p!=16384)return false;
    /* VM16K (mixed page size kernel): hardware TCR translation granule is authoritative (4K here). */
    if(((state.tcr>>14)&3)==0u && ((state.tcr>>30)&3)==2u)
        return (state.kernel_page_bytes==4096 || state.kernel_page_bytes==16384) &&
            (state.kernel_map_page_bytes==4096 || state.kernel_map_page_bytes==16384) &&
            (state.sctlr&1) && (state.ttbr1&UINT64_C(0x0000fffffffff000)) && !(state.ttbr1&uint64_t(4094));
    return state.kernel_page_bytes==p && state.kernel_map_page_bytes==p &&
        ((state.tcr>>14)&3)==(p==4096?0u:2u) && ((state.tcr>>30)&3)==(p==4096?2u:1u) &&
        (state.sctlr&1) && (state.ttbr1&UINT64_C(0x0000fffffffff000)) &&
        !(state.ttbr1&uint64_t(p-1)&~UINT64_C(1));"""
    assert ht.count(old_h) == 1, "NativeAdrenoMemory.h geometry block mismatch"
    h_p.write_text(ht.replace(old_h, new_h), encoding="utf-8")

    mt = m_p.read_text(encoding="utf-8")
    reps = [
        ("    uint64_t cpu_start=0;\n", ""),
        ("""    const size_t cpu=NativeAdrenoCpuPageBytes();
    if(!backing_bytes_ || backing_bytes_!=backingAllocationBytes(bytes))return kIOReturnUnsupported;""",
         """    if(!backing_bytes_ || backing_bytes_!=backingAllocationBytes(bytes))return kIOReturnUnsupported;"""),
        ("""    const size_t cpu=NativeAdrenoCpuPageBytes();
    /* Pool pages first: taken and zero-filled here, outside the driver's lock. Nothing to clean, no cache holds them. */""",
         """    /* Pool pages first: taken and zero-filled here, outside the driver's lock. Nothing to clean, no cache holds them. */"""),
        ("""        if(!(offset&(cpu-1))) {
            if((physical&(cpu-1)) || length<cpu || cpu>limit-physical)return kIOReturnUnsupported;
            cpu_start=physical;
        } else if(physical!=cpu_start+(offset&(cpu-1)))return kIOReturnUnsupported;""",
         """        /* VM16K: IOBufferMemoryDescriptor physical segments are 4 KiB-granular (validated above).
         * Spans are built from 4 KiB physical runs below, independent of logical cpu page size. */"""),
        ("    if(!mapping_ || ((uintptr_t)mapping_&(cpu-1)) || backing>UINTPTR_MAX-(uintptr_t)mapping_ ||",
         "    if(!mapping_ || ((uintptr_t)mapping_&4095) || backing>UINTPTR_MAX-(uintptr_t)mapping_ ||"),
        ("""            if(!physical || (physical&(cpu-1)) || length<cpu) {cleaned=false;break;}
            if(length>backing-offset)length=backing-offset;
            length&=~IOByteCount(cpu-1);""",
         """            if(!physical || (physical&4095) || length<4096) {cleaned=false;break;}
            if(length>backing-offset)length=backing-offset;
            length&=~IOByteCount(4095);
            if(!length) {cleaned=false;break;}"""),
    ]
    for old, new in reps:
        assert mt.count(old) == 1, f"NativeAdrenoMemory.cpp pattern mismatch: {old[:70]}"
        mt = mt.replace(old, new)
    m_p.write_text(mt, encoding="utf-8")

    ct = c_p.read_text(encoding="utf-8")
    old_c = "    report->status=status;"
    new_c = ('    if(status)IOLog("native-gmu-ctx: bringUp failed step=%u status=0x%x prog_phase=%u '
             'prog_st=%d route_st=%d mismatch=0x%x\\n",(unsigned)report->step,status,report->program_phase,'
             '(int)report->program_status,report->route_status,report->mismatch);\n    report->status=status;')
    assert ct.count(old_c) == 1, "NativeAdrenoGmuContext.cpp report->status line mismatch"
    ct = ct.replace(old_c, new_c)
    c_p.write_text(ct, encoding="utf-8")
    print(f"Patched Adreno740 VM16K memory geometry compatibility in {d}", flush=True)


if __name__ == "__main__":
    main()
