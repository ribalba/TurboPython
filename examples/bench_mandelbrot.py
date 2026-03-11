#!/usr/bin/env python3
"""
Benchmark: TurboPython vs Pure Python — Mandelbrot set

Computes a 400x300 image at 256 iterations, timing both implementations.

Usage:
    python examples/bench_mandelbrot.py
"""

import ctypes
import os
import sys
import time

# ---------------------------------------------------------------------------
# Pure Python implementation (identical algorithm)
# ---------------------------------------------------------------------------

def mandelbrot_py(cx: float, cy: float, max_iter: int) -> int:
    zx = 0.0
    zy = 0.0
    for i in range(max_iter):
        if zx * zx + zy * zy > 4.0:
            return i
        tx = zx * zx - zy * zy + cx
        zy = 2.0 * zx * zy + cy
        zx = tx
    return max_iter


def compute_row_py(y: int, width: int, height: int, max_iter: int) -> int:
    total = 0
    for x in range(width):
        cx = (x - width / 2.0) / (width / 4.0)
        cy = (y - height / 2.0) / (height / 4.0)
        total += mandelbrot_py(cx, cy, max_iter)
    return total


def bench_python(width: int, height: int, max_iter: int) -> int:
    total = 0
    for y in range(height):
        total += compute_row_py(y, width, height, max_iter)
    return total


# ---------------------------------------------------------------------------
# TurboPython implementation — compile mandelbrot.tpy, load via ctypes
# ---------------------------------------------------------------------------

def compile_tpy():
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, repo_root)
    from turbopython.compiler import compile_file

    tpy_path = os.path.join(os.path.dirname(__file__), "mandelbrot.tpy")
    result = compile_file(tpy_path)
    if not result.success:
        print("Compilation failed:")
        for e in result.errors:
            print(f"  {e}")
        sys.exit(1)
    return result.so_path


def bench_turbopython(so_path: str, width: int, height: int, max_iter: int) -> int:
    lib = ctypes.CDLL(so_path)
    lib.compute_row.argtypes = [
        ctypes.c_int64, ctypes.c_int64, ctypes.c_int64, ctypes.c_int64
    ]
    lib.compute_row.restype = ctypes.c_int64

    total = 0
    for y in range(height):
        total += lib.compute_row(y, width, height, max_iter)
    return total


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

WIDTH    = 400
HEIGHT   = 300
MAX_ITER = 256

def run(label: str, fn, *args) -> tuple[float, int]:
    t0 = time.perf_counter()
    result = fn(*args)
    elapsed = time.perf_counter() - t0
    return elapsed, result


if __name__ == "__main__":
    print(f"Mandelbrot benchmark  ({WIDTH}x{HEIGHT}, {MAX_ITER} iterations)\n")

    # Pure Python
    py_time, py_result = run("Pure Python", bench_python, WIDTH, HEIGHT, MAX_ITER)
    print(f"Pure Python  : {py_time:.3f}s   (checksum: {py_result})")

    # TurboPython
    print("Compiling mandelbrot.tpy...", end=" ", flush=True)
    so_path = compile_tpy()
    print("done")

    tp_time, tp_result = run("TurboPython", bench_turbopython, so_path, WIDTH, HEIGHT, MAX_ITER)
    print(f"TurboPython  : {tp_time:.3f}s   (checksum: {tp_result})")

    if py_result != tp_result:
        print("\nWARNING: checksums differ — results do not match!")
    else:
        speedup = py_time / tp_time if tp_time > 0 else float("inf")
        print(f"\nSpeedup      : {speedup:.1f}x faster")
