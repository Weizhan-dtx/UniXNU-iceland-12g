#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Apply 12GB DRAM memory-table adaptation onto uefi-iceland 'iceland' branch (4972f097 layout).

Ground truth (live /proc/iomem on this 12GB OPD2513 unit):
  8c0000000-affdbefff : System RAM  -> high window [0x8C0000000, 0xAFFDBF000), length 0x23FDBF000.
Only this verified High_RAM window is exposed as allocatable Conventional memory, identical to
the proven 12G UEFI memory table; the newly added Low1/Low2 entries are kept reserved (not allocated).
"""
import sys
from pathlib import Path


def rep(text, old, new, label):
    c = text.count(old)
    if c != 1:
        raise SystemExit(f"FATAL {label}: expected 1 match, found {c} for {old!r}")
    return text.replace(old, new, 1)


def main():
    uefi = Path(sys.argv[1])
    mm = uefi / "Platforms/OnePlus/icelandPkg/Library/MemoryMapLib/MemoryMapLib.c"
    log = uefi / "Platforms/OnePlus/icelandPkg/Drivers/Opd2513UfsLogDxe/Opd2513UfsLogDxe.c"
    mt = mm.read_text(encoding="utf-8")

    mt = rep(mt,
             '{"High_RAM_Low1",      0x886000000ULL, 0x0296F0000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Conv, WRITE_BACK_XN}',
             '{"High_RAM_Low1",      0x886000000ULL, 0x0296F0000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Reserv, WRITE_BACK_XN}',
             "High_RAM_Low1 -> Reserv")
    mt = rep(mt,
             '{"High_RAM_Low2",      0x8B0000000ULL, 0x006500000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Conv, WRITE_BACK_XN}',
             '{"High_RAM_Low2",      0x8B0000000ULL, 0x006500000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Reserv, WRITE_BACK_XN}',
             "High_RAM_Low2 -> Reserv")
    mt = rep(mt,
             '{"High_RAM",           0x8C0000000ULL, 0x33FDA0000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Conv, WRITE_BACK_XN}',
             '{"High_RAM",           0x8C0000000ULL, 0x23FDBF000ULL, AddMem, SYS_MEM, SYS_MEM_CAP, Conv, WRITE_BACK_XN}',
             "High_RAM size -> 0x23FDBF000")
    mm.write_text(mt, encoding="utf-8")

    lt = log.read_text(encoding="utf-8")
    lt = rep(lt,
             "((HdrAddr >= 0x8C0000000ULL) && (HdrAddr < 0xBC0000000ULL))",
             "((HdrAddr >= 0x8C0000000ULL) && (HdrAddr < 0xAFFDBF000ULL))",
             "InMappedRam upper bound")
    log.write_text(lt, encoding="utf-8")
    print("UEFI 12GB memory-table patch applied OK: High_RAM [0x8C0000000, 0xAFFDBF000) len=0x23FDBF000; Low1/Low2 reserved")


if __name__ == "__main__":
    main()
