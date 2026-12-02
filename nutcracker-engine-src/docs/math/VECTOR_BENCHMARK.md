# Step 12 · Isolated dense vector scoring

The benchmark scans a contiguous row-major matrix of normalized `f32` vectors and writes one
clamped `f32` score per row. The scalar kernel matches the current dense search dot product in
`crates/application/context-manager/src/search/vectors.rs`. The AVX kernel converts four components
at a time to `f64` and adds products into four `f64` lanes before reducing them. Rayon runs each
kernel over the same row and output buffers with a dedicated four-thread pool.

## Reproduction

From `nutcracker-engine-src`:

```bash
export CARGO_TARGET_DIR="$PWD/target/step12/cargo"
cargo build --locked --offline --release --manifest-path tools/vector-bench/Cargo.toml
mkdir -p target/step12/final
for run in 1 2 3; do
  taskset -c 0-3 "$CARGO_TARGET_DIR/release/nutcracker-vector-bench" 4 > "target/step12/final/run-${run}.csv"
done
```

Measured on Linux 7.0.0-44-generic, x86-64, AMD Ryzen 7 7800X3D, Rust 1.99.1, and Rayon
1.12.0 using the default release profile. The mask selected four distinct physical cores on
this host. Each run sampled 101 scans per case after 12 warmups, rotating backend order each
round. The deterministic matrix and query were reused in each case. The matrices ranged from
1 KiB to 384 MiB. Timed work includes dispatch, scanning and writing preallocated scores.
Normalization, allocations, permission checks, best-chunk aggregation, and top-K selection
are outside the timed region. Throughput is rows divided by median scan time for a single
query. The repeated scans reflect reuse of the same data, with cache residency depending on
matrix size. CPU frequency and other host activity were uncontrolled.

## Coverage

The benchmark checks every generated row score against the scalar reference with an absolute
tolerance of `1e-5`. Separate assertions cover positive and negative collinearity, cancellation,
normalization of maximal and subnormal finite `f32` inputs, and scalar tails on non-multiples of
four. Top-K order for near ties and end-to-end search latency require separate validation.

Rayon was cached offline. SimSIMD, Faer and Criterion were absent from the local crate cache
and static.crates.io failed to resolve. SimSIMD and Faer have no measured results here. The AVX
numbers describe the standalone kernel above. Batched matrix multiplication was unmeasured.
The benchmark has its own manifest and lockfile outside the production Cargo workspace.

## Results

Latency in microseconds, reported as the median of the three per-run p95 values. Speedup compares each shape’s fastest p95 with scalar.

| Rows | Dimensions | Scalar | Rayon scalar | AVX | Rayon AVX | Best speedup |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 256 | 0.201 | 0.210 | 0.080 | 0.080 | 2.51× |
| 1 | 1,024 | 0.792 | 0.801 | 0.221 | 0.231 | 3.58× |
| 1 | 3,072 | 2.325 | 2.335 | 0.612 | 0.612 | 3.80× |
| 16 | 256 | 2.435 | 4.309 | 0.551 | 3.306 | 4.42× |
| 16 | 1,024 | 9.949 | 5.691 | 2.394 | 3.778 | 4.16× |
| 16 | 3,072 | 29.386 | 15.319 | 8.246 | 7.884 | 3.73× |
| 128 | 256 | 21.530 | 14.417 | 4.148 | 9.277 | 5.19× |
| 128 | 1,024 | 92.094 | 34.365 | 20.840 | 13.976 | 6.59× |
| 128 | 3,072 | 260.763 | 92.514 | 65.283 | 28.965 | 9.00× |
| 4,096 | 256 | 690.226 | 261.064 | 143.061 | 57.969 | 11.91× |
| 4,096 | 1,024 | 2,864.867 | 1,022.985 | 601.146 | 236.738 | 12.10× |
| 4,096 | 3,072 | 8,254.640 | 2,876.981 | 2,280.753 | 762.312 | 10.83× |
| 32,768 | 256 | 5,046.312 | 1,892.178 | 1,161.196 | 409.324 | 12.33× |
| 32,768 | 1,024 | 23,560.393 | 7,132.529 | 5,429.507 | 2,053.733 | 11.47× |
| 32,768 | 3,072 | 71,998.460 | 18,723.927 | 16,964.559 | 7,501.946 | 9.60× |

Throughput in millions of rows per second, using the median of the three per-run median scan rates.

| Rows | Dimensions | Scalar | Rayon scalar | AVX | Rayon AVX |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 256 | 5.000 | 5.000 | 14.286 | 14.286 |
| 1 | 1,024 | 1.279 | 1.264 | 4.545 | 4.545 |
| 1 | 3,072 | 0.432 | 0.430 | 1.637 | 1.637 |
| 16 | 256 | 6.625 | 4.899 | 30.132 | 6.465 |
| 16 | 1,024 | 1.613 | 3.784 | 6.826 | 5.525 |
| 16 | 3,072 | 0.545 | 1.161 | 2.218 | 3.758 |
| 128 | 256 | 6.795 | 12.087 | 31.699 | 22.812 |
| 128 | 1,024 | 1.652 | 4.407 | 7.062 | 13.364 |
| 128 | 3,072 | 0.547 | 1.493 | 2.232 | 4.942 |
| 4,096 | 256 | 6.821 | 19.573 | 31.210 | 85.349 |
| 4,096 | 1,024 | 1.639 | 4.852 | 6.979 | 21.921 |
| 4,096 | 3,072 | 0.543 | 1.783 | 2.190 | 7.084 |
| 32,768 | 256 | 6.816 | 21.148 | 30.832 | 107.809 |
| 32,768 | 1,024 | 1.629 | 5.881 | 6.594 | 21.334 |
| 32,768 | 3,072 | 0.537 | 2.047 | 2.063 | 4.978 |

Maximum observed absolute error versus scalar on the generated rows was 0 after rounding to the stored score type. All edge assertions passed.

## Implications for step 13

Serial AVX reduced p95 in all 15 shapes, by 2.51–5.19×. Four-thread Rayon with AVX
had the lowest p95 in all six shapes with at least 4,096 rows, where it was
9.60–12.33× faster than scalar. At 128 rows, the faster backend depended on dimension.
For 128 × 256, parallel AVX raised p95 from 4.148 to 9.277 microseconds. At
32,768 × 3,072, it reduced p95 from 72.0 ms with scalar and 17.0 ms with serial AVX
to 7.50 ms.

These measurements support validating serial AVX with scalar fallback in the existing
search path. A production Rayon cutoff needs measurements with real candidate density,
filtering, sorting, and concurrent queries because this harness gives one scan exclusive
use of its worker pool. The largest matrix on this host exceeded the 96 MiB L3 cache.

## Step 13 · Serial AVX in dense search

Dense search now selects serial AVX on x86-64 with runtime AVX support and
256–3,072 dimensions, the range bracketed by the step 12 measurements. The scalar
kernel handles other dimensions and CPUs. The AVX kernel sums in four `f64` lanes.
When a conservative error interval spans more than one clamped `f32` result, the
scalar kernel computes the score. This preserves scalar scores around zero and
near ties, where even a small difference can affect filtering or top-K. The
search regression covers cancellation, a partial SIMD chunk, best-chunk selection,
and top-K tie-breaking. Parallel search remains an experiment.

A temporary harness in `target/step13/search-bench` compiled the before and after
`vectors.rs` modules directly with matching search-index fields and a synthetic
searchability predicate. It timed dense search including query normalization,
filtering, best-of-two chunk aggregation, and top-10 sorting. Each case rotated
through eight deterministic queries, checked exact score and ID list equality,
and took 101 samples per backend after 12 warmups. The backends alternated order.
The table gives median per-run p95 across three release runs pinned to one logical
CPU on the Linux Ryzen host above. The 25% predicate selects every fourth document.
The one-row case always searches its only document.

| Rows | Dimensions | Searchable | Scalar p95 (µs) | AVX p95 (µs) | Speedup |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 256 | 100% | 0.591 | 0.441 | 1.34× |
| 1 | 1,024 | 100% | 2.204 | 1.623 | 1.36× |
| 1 | 3,072 | 100% | 6.493 | 4.759 | 1.36× |
| 128 | 256 | 100% | 21.691 | 6.963 | 3.12× |
| 128 | 256 | 25% | 5.811 | 2.174 | 2.67× |
| 128 | 1,024 | 100% | 85.311 | 24.667 | 3.46× |
| 128 | 1,024 | 25% | 21.731 | 7.394 | 2.94× |
| 128 | 3,072 | 100% | 246.587 | 73.479 | 3.36× |
| 128 | 3,072 | 25% | 67.237 | 21.391 | 3.14× |
| 4,096 | 256 | 100% | 730.792 | 279.729 | 2.61× |
| 4,096 | 256 | 25% | 185.511 | 76.765 | 2.42× |
| 4,096 | 1,024 | 100% | 2,687.471 | 756.611 | 3.55× |
| 4,096 | 1,024 | 25% | 678.744 | 194.788 | 3.48× |
| 4,096 | 3,072 | 100% | 8,175.117 | 2,829.810 | 2.89× |
| 4,096 | 3,072 | 25% | 2,260.374 | 669.456 | 3.38× |

These measurements cover single-query dense search on one x86-64 host with
synthetic vectors. Full engine latency, concurrent queries, other CPUs and
Python wheel/runtime performance were unmeasured in this step.
