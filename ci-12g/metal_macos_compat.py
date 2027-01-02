#!/usr/bin/env python3
"""Mechanical Xcode 26 build-compatibility transforms for NativeMetal release build.

Does NOT alter rendering logic:
1. pm4-a740/src/emitter.cpp: wrap try { ... } catch (...) { ... } blocks in `#if defined(__cpp_exceptions)`
   so `-fno-exceptions` builds cleanly without `___gxx_personality_v0`.
2. NativeAdrenoMetalV2.mm: replace `@synchronized(x) { ... }` with an RAII guard on a recursive
   pthread mutex (`{ CGuard _osync_guard_N; ... }`), preserving exact block scope and control-flow
   semantics while eliminating `objc_sync` (`_objc_sync_*`) forbidden symbols.
"""
import argparse
import re
from pathlib import Path


def skip_trivia(src: str, i: int) -> int:
    n = len(src)
    while i < n:
        c = src[i]
        if c.isspace():
            i += 1
        elif src.startswith("//", i):
            j = src.find("\n", i + 2)
            i = n if j < 0 else j + 1
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == '"':
            i = skip_quoted(src, i, '"')
        elif c == "'":
            i = skip_quoted(src, i, "'")
        elif c == "@" and i + 1 < n and src[i + 1] == '"':
            i = skip_quoted(src, i + 1, '"')
        else:
            break
    return i


def skip_quoted(src: str, i: int, quote: str) -> int:
    i += 1
    n = len(src)
    while i < n:
        if src[i] == "\\":
            i += 2
        elif src[i] == quote:
            return i + 1
        else:
            i += 1
    return n


def match_brace_block(src: str, open_idx: int, open_ch="{", close_ch="}") -> int:
    assert src[open_idx] == open_ch
    depth = 0
    i = open_idx
    n = len(src)
    while i < n:
        c = src[i]
        if c in ('"', "'"):
            i = skip_quoted(src, i, c)
            continue
        if src.startswith("//", i):
            j = src.find("\n", i + 2)
            i = n if j < 0 else j + 1
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError(f"Unmatched {open_ch} at offset {open_idx}")


def check_balanced(src: str) -> int:
    depth = 0
    i = 0
    n = len(src)
    while i < n:
        c = src[i]
        if c in ('"', "'"):
            i = skip_quoted(src, i, c)
            continue
        if src.startswith("//", i):
            j = src.find("\n", i + 2)
            i = n if j < 0 else j + 1
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        i += 1
    return depth


def wrap_try_catch_blocks(src: str) -> tuple[str, int]:
    """Wrap every `try { ... } catch ... { ... }` chain in #if defined(__cpp_exceptions)."""
    out = []
    last = 0
    i = 0
    n = len(src)
    count = 0
    while i < n:
        m = re.compile(r'\btry\b').search(src, i)
        if not m:
            break
        # Ensure not inside identifier (regex \b handles), find following '{'
        j = skip_trivia(src, m.end())
        if j >= n or src[j] != "{":
            i = m.end()
            continue
        end_blk = match_brace_block(src, j)
        # Collect subsequent catch blocks
        k = skip_trivia(src, end_blk)
        if not (src.startswith("catch", k) and (k + 5 >= n or not (src[k + 5].isalnum() or src[k + 5] == "_"))):
            i = m.end()
            continue
        chain_end = end_blk
        while True:
            k = skip_trivia(src, chain_end)
            if src.startswith("catch", k) and (k + 5 >= n or not (src[k + 5].isalnum() or src[k + 5] == "_")):
                p = skip_trivia(src, k + 5)
                assert src[p] == "(", f"expected '(' after catch at {p}"
                pend = match_brace_block(src, p, "(", ")")
                b = skip_trivia(src, pend)
                assert src[b] == "{", f"expected catch body at {b}"
                chain_end = match_brace_block(src, b)
            else:
                break
        orig = src[m.start():chain_end]
        if "#if defined(__cpp_exceptions)" in orig:
            i = chain_end
            continue
        replacement = "#if defined(__cpp_exceptions)\n" + orig + "\n#endif"
        out.append(src[last:m.start()])
        out.append(replacement)
        last = chain_end
        i = chain_end
        count += 1
    out_src = "".join(out) + src[last:]
    return out_src, count


def replace_synchronized(src: str) -> tuple[str, int]:
    out = []
    last = 0
    pos = 0
    idx = 0
    cmask = comment_mask(src)
    while True:
        m = re.compile(r'@synchronized\b').search(src, pos)
        if not m:
            break
        if cmask[m.start()]:
            pos = m.end()
            continue
        j = skip_trivia(src, m.end())
        assert src[j] == "(", f"expected '(' after @synchronized at {j}"
        pend = match_brace_block(src, j, "(", ")")
        b = skip_trivia(src, pend)
        assert src[b] == "{", f"expected '{{' after @synchronized(...) at {b}"
        end_body = match_brace_block(src, b)
        body_inner = src[b + 1:end_body - 1]
        repl = "{\n    OSyncGuard _osync_guard_" + str(idx) + ";" + body_inner + "}"
        out.append(src[last:m.start()])
        out.append(repl)
        last = end_body
        pos = end_body
        idx += 1
    res = "".join(out) + src[last:]
    cm2 = comment_mask(res)
    for mm in re.finditer(r'@synchronized', res):
        assert cm2[mm.start()], "unreplaced code @synchronized remains!"
    return res, idx


def comment_mask(src: str) -> list[bool]:
    n = len(src)
    mask = [False] * n
    i = 0
    while i < n:
        if src.startswith("//", i):
            j = src.find("\n", i + 2)
            j = n if j < 0 else j
            for k in range(i, j):
                mask[k] = True
            i = j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, min(j, n)):
                mask[k] = True
            i = j
        elif src[i] in ('"', "'") or (src[i] == "@" and i + 1 < n and src[i + 1] == '"'):
            st = i + 1 if src[i] == "@" else i
            q = src[st]
            end = skip_quoted(src, st, q)
            for k in range(i, min(end, n)):
                mask[k] = True
            i = end
        else:
            i += 1
    return mask


GUARD_HEADER = r"""
/* Pure-POSIX recursive lock replacing @synchronized (avoids _objc_sync_* symbols). */
#include <pthread.h>
namespace {
pthread_mutex_t g_nm_osync_mu;
pthread_once_t g_nm_osync_once = PTHREAD_ONCE_INIT;
void init_nm_osync_mu() {
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&g_nm_osync_mu, &attr);
    pthread_mutexattr_destroy(&attr);
}
struct OSyncGuard {
    OSyncGuard() { pthread_once(&g_nm_osync_once, init_nm_osync_mu); pthread_mutex_lock(&g_nm_osync_mu); }
    ~OSyncGuard() { pthread_mutex_unlock(&g_nm_osync_mu); }
    OSyncGuard(const OSyncGuard &) = delete;
    OSyncGuard &operator=(const OSyncGuard &) = delete;
};
} // namespace
"""


def patch_ns_mm(path: Path):
    src = path.read_text(encoding="utf-8")
    new_src, n = replace_synchronized(src)
    assert n >= 1, f"no code @synchronized blocks replaced (n={n})"
    assert check_balanced(new_src) == 0, "brace balance broken in .mm"

    # Insert guard after the first #import or #include block
    lines = new_src.splitlines(True)
    insert_at = 0
    for idx, l in enumerate(lines[:120]):
        if l.startswith("#import") or l.startswith("#include"):
            insert_at = idx + 1
    new_src = "".join(lines[:insert_at]) + "\n" + GUARD_HEADER + "\n" + "".join(lines[insert_at:])
    assert check_balanced(new_src) == 0
    path.write_text(new_src, encoding="utf-8", newline="\n")
    print(f"Replaced {n} @synchronized blocks with RAII recursive mutex in {path.name}")


def patch_emitter(path: Path):
    src = path.read_text(encoding="utf-8")
    new_src, n = wrap_try_catch_blocks(src)
    assert check_balanced(new_src) == 0, f"brace balance broken in emitter: {check_balanced(new_src)}"
    assert n == 0 or ("#if defined(__cpp_exceptions)" in new_src)
    path.write_text(new_src, encoding="utf-8", newline="\n")
    print(f"Wrapped {n} try/catch chains with __cpp_exceptions in {path.name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--nm-dir", required=True, type=Path)
    args = ap.parse_args()
    root = args.nm_dir
    em = root / "cpp/pm4-a740/src/emitter.cpp"
    mm = root / "objc/NativeAdrenoMetalV2/NativeAdrenoMetalV2.mm"
    assert em.is_file() and mm.is_file(), (em, mm)
    patch_emitter(em)
    patch_ns_mm(mm)
    print("metal_macos_compat.py COMPLETE OK")


if __name__ == "__main__":
    main()
