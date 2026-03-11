# TurboPython Compiler — Architecture Design Document

## 1. Overview

TurboPython is a compiled Python dialect that addresses five independent axes
of performance overhead in CPython:

| Axis | Problem in CPython | TurboPython Solution |
|---|---|---|
| **Type dispatch** | Every operation does runtime type lookup | Compile-time type resolution, unboxed primitives |
| **Interpretation** | Bytecode eval loop overhead per instruction | Emit native C, compiled via GCC -O2 |
| **Memory layout** | Objects heap-allocated with 56+ byte overhead | `struct` value types, contiguous `array[T,N]` |
| **Reference counting** | Refcount inc/dec on every assignment | Ownership/borrowing, deterministic deallocation |
| **GIL serialization** | Single-threaded execution for CPU work | `parallel for` via OpenMP, `spawn` for tasks |

### Compilation Strategy

TurboPython compiles to C, then delegates machine code generation to GCC.
This gives us:
- Mature optimization passes (inlining, vectorization, loop unrolling)
- OpenMP support for parallelism with a single pragma
- Cross-platform portability via GCC's target support
- Incremental adoption: only annotated functions are compiled

The resulting `.so` is loadable from standard Python via `ctypes`, allowing
TurboPython and CPython code to coexist in the same process.

---

## 2. Pipeline Architecture

```
┌─────────────┐     ┌─────────┐     ┌──────────┐     ┌───────────┐
│ TurboPython  │────▶│  Python  │────▶│   Type   │────▶│ Ownership │
│   Source     │     │   AST    │     │  Checker  │     │  Checker  │
│  (.tpy)      │     │          │     │           │     │           │
└─────────────┘     └─────────┘     └──────────┘     └───────────┘
       │                                                      │
  Preprocessor                                                │
  (struct→class,                                              ▼
   parallel→for,                                     ┌───────────┐
   owned/ref strip)                                  │  C Code   │
                                                     │ Generator  │
                                                     └───────────┘
                                                          │
                                                          ▼
                                                 ┌─────────────────┐
                                                 │  GCC -O2 -fPIC  │
                                                 │   -fopenmp       │
                                                 └─────────────────┘
                                                          │
                                                          ▼
                                                  ┌──────────────┐
                                                  │  output.so   │──▶ ctypes
                                                  └──────────────┘
```

### Stage 1: Preprocessor (`preprocessor.py`)

**Input:** TurboPython source (`.tpy` file)
**Output:** Valid Python source + metadata side tables

The preprocessor performs text-level transformations to convert
TurboPython-specific syntax into valid Python that `ast.parse` can handle:

| TurboPython | Transformed To | Side Table |
|---|---|---|
| `struct Foo:` | `class Foo:` + marker | `struct_names` |
| `parallel for i in range(n):` | `for i in range(n):` | `parallel_lines` |
| `const X: int = 42` | `X: int = 42` | `const_names` |
| `spawn func(args)` | `func(args)` | `spawn_lines` |
| `data: owned list[int]` | `data: list[int]` | `ownership_annotations` |
| `data: ref list[int]` | `data: list[int]` | `ownership_annotations` |
| `data: mut ref list[int]` | `data: list[int]` | `ownership_annotations` |

This design avoids writing a custom parser entirely. Python's `ast` module
is battle-tested and handles all the syntax we need.

### Stage 2: Parsing

Uses Python's built-in `ast.parse()`. Zero custom code needed — the
preprocessor guarantees syntactically valid Python.

### Stage 3: Type Checker (`type_checker.py`)

**Input:** AST + struct names from preprocessor
**Output:** Type environment (every variable and function fully typed)

The type checker:
1. Resolves all type annotations to `TurboType` objects
2. Registers struct definitions with field layouts
3. Records function signatures (parameter types + return type)
4. Infers types for unannotated local variables via assignment analysis
5. Reports errors for unresolvable types

Type hierarchy:
```
TurboType(name)           — primitives: int, float, bool, str, None
  ├── ArrayType(elem, N)  — array[T, N] or list[T]
  └── StructType(fields)  — struct with known field layout
```

Each type knows its C representation via `.c_type()`:
- `int` → `int64_t`
- `float` → `double`
- `bool` → `int`
- `str` → `const char*`
- `struct Foo` → `Foo` (typedef'd)
- `array[float, N]` → `double*`

### Stage 4: Ownership Checker (`ownership.py`)

**Input:** AST + ownership annotations from preprocessor
**Output:** Errors/warnings for ownership violations

Tracks per-variable state:
```
VarState:
  alive: bool          — false after move
  ref_count: int       — number of active immutable borrows
  mut_borrowed: bool   — true if exclusively borrowed
```

Rules enforced:
1. After `owned` move, variable is dead → compile error on subsequent use
2. Multiple `ref` borrows are allowed simultaneously
3. `mut ref` is exclusive — no other borrows allowed
4. Cannot borrow a moved variable

This is a conservative, flow-sensitive analysis. It walks the function body
sequentially and tracks state changes at each statement.

### Stage 5: C Code Generator (`codegen.py`)

**Input:** Typed AST + preprocessor metadata
**Output:** Complete C source file

Mapping rules:

**Structs:**
```c
typedef struct { double x; double y; double z; } Vec3;
static inline Vec3 Vec3_new(double x, double y, double z) { ... }
```

**Functions:**
- `@native` → regular C function (exported symbol)
- `@inline` → `static inline` C function
- `@jit` → same as `@native` in this POC (a real JIT would defer compilation)

**Parallel for:**
```c
#pragma omp parallel for
for (int64_t i = 0; i < n; i += 1) { ... }
```

**Arithmetic:** Direct C operators, `pow()` for exponentiation,
`fabs/fmin/fmax` for builtins.

**Type mapping:** All variables declared with their C types. No boxing,
no heap allocation for primitives or structs.

### Stage 6: GCC Compilation

```bash
gcc -shared -fPIC -O2 -fopenmp -lm -o output.so output.c
```

Flags:
- `-shared -fPIC`: produce a shared library loadable via `dlopen`/ctypes
- `-O2`: standard optimization (inlining, loop optimization, vectorization)
- `-fopenmp`: enable OpenMP for `parallel for` pragmas
- `-lm`: link math library for `pow`, `sqrt`, etc.

---

## 3. What This POC Demonstrates vs. Production Gaps

### Working Now (POC)

- Full pipeline: `.tpy` source → preprocessor → AST → type check → C → `.so`
- Struct value types compiled to C structs (24 bytes for Vec3 vs ~200+ in Python)
- `@native` functions with unboxed `int64_t` and `double` arithmetic
- `@inline` hint propagated to C
- `parallel for` emitted as OpenMP pragmas
- Ownership model with move/borrow/exclusive-borrow state tracking
- Runtime execution: compiled functions callable from Python via ctypes
- 40 passing tests covering all stages

### Production Gaps (Future Work)

| Gap | What's Needed | Difficulty |
|---|---|---|
| **Struct passing via ctypes** | Marshal Python objects ↔ C structs automatically | Medium |
| **JIT compilation** | Deferred compilation + profiling + deoptimization | Hard |
| **Generic functions** | Monomorphization (generate one C function per concrete type) | Medium |
| **Closures / lambdas** | Capture environment as struct, pass function pointers | Medium |
| **String operations** | String library with SSO, UTF-8, refcounted buffers | Hard |
| **Error handling** | Map Python exceptions to C longjmp or return codes | Medium |
| **List/dict support** | Specialized container implementations in C | Hard |
| **Module system** | Separate compilation, linking, symbol resolution | Medium |
| **Lifetime analysis** | Full region-based lifetime inference (Rust NLL-style) | Very Hard |
| **Garbage collection** | Cycle collector for objects that escape ownership | Hard |
| **Debugging** | Source maps from C back to .tpy line numbers | Medium |
| **Incremental compilation** | Cache .so files, recompile only changed functions | Medium |

---

## 4. Extension Roadmap

### Phase 1: Robust Single-Function Compilation (current + 2-4 weeks)

- Struct ↔ ctypes marshaling (auto-generate ctypes.Structure subclasses)
- Full `array[T, N]` support with bounds checking
- Tuple unpacking in assignments
- While loops, nested functions (without closures)
- Comprehensive error messages with source locations

### Phase 2: Module-Level Compilation (1-2 months)

- Compile entire `.tpy` modules to `.so` files
- Import system: `import mandelbrot` loads the `.so` transparently
- Separate compilation with header generation
- Basic string support (immutable, refcounted)

### Phase 3: Containers and Interop (2-4 months)

- Specialized `list[T]` and `dict[K, V]` with unboxed storage
- Seamless Python ↔ TurboPython object conversion
- Exception handling across the FFI boundary
- `@jit` with basic profiling and specialization

### Phase 4: Advanced Optimizations (4-6 months)

- Full lifetime/region inference (eliminate remaining refcounts)
- Monomorphization for generic functions
- Auto-vectorization hints for SIMD
- Profile-guided optimization (PGO) integration

---

## 5. File Structure

```
turbopython/
├── turbopython/
│   ├── __init__.py          # Public API
│   ├── preprocessor.py      # Stage 1: syntax transformation
│   ├── type_checker.py      # Stage 3: type resolution + validation
│   ├── ownership.py         # Stage 4: ownership/borrow checking
│   ├── codegen.py           # Stage 5: C code generation + GCC invocation
│   ├── compiler.py          # Driver: orchestrates all stages
│   └── cli.py               # Command-line interface
├── tests/
│   └── test_compiler.py     # 40 tests across all 6 stages
├── examples/
│   ├── mandelbrot.tpy       # Fractal computation (@native, typed math)
│   ├── vectors.tpy          # 3D vector math (struct, @inline)
│   └── nbody.tpy            # N-body simulation (parallel for)
└── ARCHITECTURE.md           # This document
```

---

## 6. Usage

### Compile and run:

```python
from turbopython import compile_module
import ctypes

result = compile_module('''
@native
def fib(n: int) -> int:
    if n < 2:
        return n
    a: int = 0
    b: int = 1
    for i in range(2, n + 1):
        tmp: int = a + b
        a = b
        b = tmp
    return b
''')

lib = ctypes.CDLL(result.so_path)
lib.fib.argtypes = [ctypes.c_int64]
lib.fib.restype = ctypes.c_int64
print(lib.fib(40))  # 102334155 — computed in native code
```

### CLI:

```bash
# Compile to .so
python turbopython/cli.py compile examples/mandelbrot.tpy --verbose

# Inspect compilation stages
python turbopython/cli.py inspect examples/vectors.tpy
```
