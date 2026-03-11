#!/usr/bin/env python3
"""
Benchmark: TurboPython vs Pure Python — Fibonacci

Calls fib_sum(500) (sum of fib(0)..fib(499)) 1000 times, timing both.

Usage:
    python benchmarks/bench_hello.py
"""

import ctypes
import os
import sys
import time

# fib_sum(N) = fib(N+2) - 1.  int64_t holds up to ~9.2e18; fib(92) ≈ 7.5e18,
# fib(93) overflows.  FIB_LIMIT=70 keeps the sum well within int64_t range.
REPS      = 5000
FIB_LIMIT = 150


# ---------------------------------------------------------------------------
# Pure Python
# ---------------------------------------------------------------------------

def fib_py(n: int) -> int:
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a


def fib_sum_py(limit: int) -> int:
    total = 0
    for i in range(limit):
        total += fib_py(i)
    return total


def bench_python(reps: int, limit: int) -> int:
    result = 0
    for _ in range(reps):
        result = fib_sum_py(limit)
    return result


# ---------------------------------------------------------------------------
# TurboPython
# ---------------------------------------------------------------------------

def compile_tpy():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, repo_root)
    from turbopython.compiler import compile_file

    tpy_path = os.path.join(os.path.dirname(__file__), "hello.tpy")
    result = compile_file(tpy_path)
    if not result.success:
        print("Compilation failed:")
        for e in result.errors:
            print(f"  {e}")
        sys.exit(1)
    return result.so_path


def bench_turbopython(so_path: str, reps: int, limit: int) -> int:
    lib = ctypes.CDLL(so_path)
    # fib_sum returns __int128 which ctypes can't represent; use fib_sum_lo
    # (low 64 bits) for timing and checksum comparison.
    lib.fib_sum_lo.argtypes = [ctypes.c_int64]
    lib.fib_sum_lo.restype  = ctypes.c_int64

    result = 0
    for _ in range(reps):
        result = lib.fib_sum_lo(limit)
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def run(label: str, fn, *args) -> tuple[float, int]:
    t0 = time.perf_counter()
    result = fn(*args)
    elapsed = time.perf_counter() - t0
    return elapsed, result


if __name__ == "__main__":
    print(f"Fibonacci benchmark  (fib_sum({FIB_LIMIT}) x {REPS} reps)\n")

    py_time, py_result = run("Pure Python", bench_python, REPS, FIB_LIMIT)
    print(f"Pure Python  : {py_time:.3f}s   (result: {py_result})")

    print("Compiling hello.tpy...", end=" ", flush=True)
    so_path = compile_tpy()
    print("done")

    tp_time, tp_result = run("TurboPython", bench_turbopython, so_path, REPS, FIB_LIMIT)
    print(f"TurboPython  : {tp_time:.3f}s   (result: {tp_result})")

    # TurboPython returns int64 (low 64 bits of int128); mask Python side to match
    MASK64 = (1 << 63) - 1  # signed 64-bit comparison
    py_lo = py_result & 0xFFFFFFFFFFFFFFFF
    if py_lo >= (1 << 63):
        py_lo -= (1 << 64)   # interpret as signed int64

    if py_lo != tp_result:
        print(f"\nWARNING: checksums differ — py_lo={py_lo} tp={tp_result}")
    else:
        speedup = py_time / tp_time if tp_time > 0 else float("inf")
        print(f"\nSpeedup      : {speedup:.1f}x faster")
