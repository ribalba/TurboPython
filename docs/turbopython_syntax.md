# TurboPython — A Hypothetical Fast Python Dialect

A syntax exploration: what would Python look like if it natively supported
static typing, native compilation, value types, ownership semantics, and
true parallelism — while remaining recognizably Pythonic?

---

## Design Principles

- Fully backward-compatible with standard Python when no annotations are used
  (graceful degradation to dynamic/interpreted mode).
- New semantics are **opt-in** via annotations and keywords.
- The compiler uses annotations to generate specialized native code;
  unannotated code falls back to CPython-style interpretation.

---

## 1. Strict Static Typing

Standard Python type hints are advisory. Here they are **enforced at compile time**.

```python
# Standard Python — hints are ignored at runtime
def distance(x: float, y: float) -> float:
    return (x**2 + y**2) ** 0.5

# TurboPython — identical syntax, but the compiler:
#   - emits native float64 arithmetic (no boxing)
#   - rejects type-incompatible calls at compile time
#   - eliminates all dynamic dispatch for this function
def distance(x: float, y: float) -> float:
    return (x**2 + y**2) ** 0.5

# Generics with constraints (similar to existing PEP 695, but enforced)
type Numeric = int | float | complex

def dot[T: Numeric](a: list[T], b: list[T]) -> T:
    return sum(x * y for x, y in zip(a, b))
```

**Key difference from Python:** type errors are compile-time failures, not
runtime surprises. The compiler refuses to build if types don't unify.

---

## 2. Value Types (structs) — Memory Layout Control

New `struct` keyword for stack-allocatable, contiguous-memory types.
No heap allocation, no refcount, no GC tracking.

```python
struct Vec3:
    x: float
    y: float
    z: float

    def length(self) -> float:
        return (self.x**2 + self.y**2 + self.z**2) ** 0.5

    def __add__(self, other: Vec3) -> Vec3:
        return Vec3(self.x + other.x, self.y + other.y, self.z + other.z)

# Memory layout: exactly 24 bytes (3 × float64), packed contiguously.
# Compare: a Python class with 3 float attrs ≈ 200+ bytes (object headers,
# dict, 3 separate float objects on the heap).

# Arrays of structs are packed contiguously — no pointer indirection
points: array[Vec3, 1000]  # 24,000 bytes, one contiguous block
# vs. Python list[object]: 1000 pointers + 1000 scattered heap objects
```

**Structs vs classes:**

```python
struct Point2D:          # stack-allocated, copied on assignment, no GC
    x: float
    y: float

class Particle:          # heap-allocated, reference-counted (as today)
    pos: Point2D         # but can embed structs inline for cache locality
    vel: Point2D
    mass: float
```

---

## 3. Ownership and Borrowing — Lifetime Management

Rust-inspired ownership with Pythonic syntax. The goal: eliminate refcount
overhead on the hot path and guarantee memory safety without a GC.

```python
# `owned` is the default for function arguments receiving heap objects.
# The caller TRANSFERS ownership — it can no longer use the object.
def consume(data: owned list[int]) -> int:
    return sum(data)

items = [1, 2, 3]
total = consume(items)
# print(items)  # COMPILE ERROR: `items` was moved into `consume`

# `ref` borrows immutably — zero-cost read access, no refcount increment.
def analyze(data: ref list[int]) -> float:
    return sum(data) / len(data)

items = [1, 2, 3]
avg = analyze(items)     # `items` is borrowed, not moved
print(items)             # OK — `items` is still valid

# `mut ref` borrows mutably — exclusive write access, statically enforced.
def normalize(data: mut ref list[float]) -> None:
    total = sum(data)
    for i in range(len(data)):
        data[i] /= total

values = [1.0, 2.0, 3.0]
normalize(values)        # mutates in-place, no copy, no refcount
print(values)            # [0.166..., 0.333..., 0.5]

# Within the same scope, the compiler enforces:
#   - Multiple `ref` borrows: OK (shared read)
#   - One `mut ref` borrow: OK (exclusive write)
#   - `mut ref` + any other borrow: COMPILE ERROR (data race prevention)
```

**Automatic lifetime inference** — no explicit lifetime annotations
in most cases (unlike Rust). The compiler infers lifetimes from scope
and control flow:

```python
def process() -> ref str:
    local = "hello"
    return local  # COMPILE ERROR: `local` does not live long enough
```

---

## 4. Native Compilation Directives

Explicit control over what gets compiled to native code.

```python
# @native — AOT compile this function to machine code.
# All types must be fully resolved at compile time.
@native
def mandelbrot(cx: float, cy: float, max_iter: int) -> int:
    zx: float = 0.0
    zy: float = 0.0
    for i in range(max_iter):
        if zx*zx + zy*zy > 4.0:
            return i
        zx, zy = zx*zx - zy*zy + cx, 2.0*zx*zy + cy
    return max_iter

# @jit — JIT compile on first call, specialize on observed types.
# Allows dynamic types but optimizes hot paths.
@jit
def flexible_sum(items):
    total = 0
    for item in items:
        total += item       # JIT specializes: int path, float path, etc.
    return total

# @inline — hint to inline small functions at call sites.
@inline
def clamp(val: float, lo: float, hi: float) -> float:
    return min(max(val, lo), hi)

# Compile-time evaluation for constants
const MAX_SIZE: int = 1024 * 1024
const LOOKUP: array[float, 256] = [sin(i * TAU / 256) for i in range(256)]
# The array is computed at compile time and embedded in the binary.
```

---

## 5. True Parallelism (No GIL)

New `parallel` block and `spawn` keyword for structured concurrency.

```python
# `parallel for` — compiler partitions iterations across cores.
# Loop body must be free of shared mutable state (enforced by ownership).
def render(pixels: mut ref array[Color, N], width: int, height: int) -> None:
    parallel for y in range(height):
        for x in range(width):
            cx = (x - width / 2) / (width / 4)
            cy = (y - height / 2) / (height / 4)
            pixels[y * width + x] = color_from(mandelbrot(cx, cy, 256))
    # implicit barrier: all iterations complete before continuing

# `spawn` — launch concurrent tasks with message passing.
def pipeline(data: owned list[Record]) -> list[Result]:
    chan_filtered = Channel[Record]()
    chan_results  = Channel[Result]()

    spawn filter_stage(data, chan_filtered)       # producer
    spawn transform_stage(chan_filtered, chan_results)  # consumer

    return chan_results.collect()

# The compiler verifies:
#   - `data` is moved into filter_stage (no shared mutable state)
#   - channels are the only communication mechanism
#   - no data races are possible
```

**Key difference from `threading`/`multiprocessing`:** the compiler
statically guarantees freedom from data races via ownership rules.
No GIL needed.

---

## 6. Putting It All Together

A realistic example combining all five axes:

```python
struct Particle:
    pos: Vec3
    vel: Vec3
    mass: float

@native
def gravity(a: ref Particle, b: ref Particle) -> Vec3:
    """Gravitational force of b on a. Fully unboxed, zero allocation."""
    dx = b.pos.x - a.pos.x
    dy = b.pos.y - a.pos.y
    dz = b.pos.z - a.pos.z
    dist_sq = dx*dx + dy*dy + dz*dz + 1e-10   # softening
    inv_dist = 1.0 / dist_sq ** 0.5
    f = b.mass * inv_dist * inv_dist * inv_dist
    return Vec3(dx * f, dy * f, dz * f)

@native
def step(particles: mut ref array[Particle, N], dt: float) -> None:
    """N-body simulation step — parallel, native, zero-copy."""
    forces: array[Vec3, N] = array(Vec3(0, 0, 0) for _ in range(N))

    # Accumulate forces in parallel (each iteration writes distinct index)
    parallel for i in range(N):
        for j in range(N):
            if i != j:
                forces[i] = forces[i] + gravity(particles[i], particles[j])

    # Update positions and velocities
    parallel for i in range(N):
        particles[i].vel = Vec3(
            particles[i].vel.x + forces[i].x * dt,
            particles[i].vel.y + forces[i].y * dt,
            particles[i].vel.z + forces[i].z * dt,
        )
        particles[i].pos = Vec3(
            particles[i].pos.x + particles[i].vel.x * dt,
            particles[i].pos.y + particles[i].vel.y * dt,
            particles[i].pos.z + particles[i].vel.z * dt,
        )

# Usage — still looks like Python
particles = array(
    Particle(
        pos=Vec3(random(), random(), random()),
        vel=Vec3(0, 0, 0),
        mass=1.0,
    )
    for _ in range(10_000)
)

for _ in range(1000):
    step(particles, dt=0.001)
```

---

## Summary of New Syntax vs Standard Python

| Concept              | Standard Python                    | TurboPython                              |
|----------------------|------------------------------------|------------------------------------------|
| Type enforcement     | Advisory hints (`x: int`)          | Compile-time enforced (`x: int`)         |
| Memory layout        | `class` (heap, dict-backed)        | `struct` (stack, packed, no GC)          |
| Ownership            | Refcounted, implicit sharing       | `owned`, `ref`, `mut ref`                |
| Compilation          | Interpreted bytecode               | `@native`, `@jit`, `@inline`            |
| Constants            | Convention (`UPPER_CASE`)          | `const` (compile-time evaluated)         |
| Parallelism          | `threading` (GIL-bound)            | `parallel for`, `spawn`, `Channel`       |
| Typed arrays         | `list` (boxed, pointer array)      | `array[T, N]` (contiguous, unboxed)      |

## What Stays the Same

- Indentation-based blocks
- `def`, `class`, `for`, `if`, `while`, `with`, `return`, `yield`
- List/dict/set comprehensions
- Dynamic mode as fallback (unannotated code runs as normal Python)
- Standard library compatibility
- The "feel" of writing Python

The philosophy: **you opt in to performance where it matters**, and the rest
of your code stays as expressive and dynamic as Python has always been.
