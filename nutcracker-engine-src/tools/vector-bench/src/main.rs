use rayon::prelude::*;
use std::hint::black_box;
use std::time::Instant;

const SAMPLES: usize = 101;
const WARMUP: usize = 12;
const TOLERANCE: f32 = 1e-5;
type Dot = fn(&[f32], &[f32]) -> f64;

fn scalar(row: &[f32], query: &[f32]) -> f64 {
    row.iter()
        .zip(query)
        .map(|(&a, &b)| f64::from(a) * f64::from(b))
        .sum()
}

#[cfg(target_arch = "x86_64")]
mod x86 {
    use std::arch::x86_64::*;

    // The caller selects this kernel only after checking AVX support.
    #[target_feature(enable = "avx")]
    pub(super) unsafe fn dot(row: &[f32], query: &[f32]) -> f64 {
        let mut sum = _mm256_setzero_pd();
        let (rows, row_tail) = row.as_chunks::<4>();
        let (queries, query_tail) = query.as_chunks::<4>();
        for (a, b) in rows.iter().zip(queries) {
            // Each chunk contains four readable floats; the loads allow unaligned addresses.
            let a = unsafe { _mm256_cvtps_pd(_mm_loadu_ps(a.as_ptr())) };
            let b = unsafe { _mm256_cvtps_pd(_mm_loadu_ps(b.as_ptr())) };
            sum = _mm256_add_pd(sum, _mm256_mul_pd(a, b));
        }
        let mut lanes = [0.0; 4];
        unsafe { _mm256_storeu_pd(lanes.as_mut_ptr(), sum) };
        lanes.iter().sum::<f64>() + super::scalar(row_tail, query_tail)
    }
}

fn avx_kernel() -> Option<Dot> {
    #[cfg(target_arch = "x86_64")]
    if std::arch::is_x86_feature_detected!("avx") {
        return Some(|row, query| {
            assert_eq!(row.len(), query.len());
            // Feature detection gates this function pointer.
            unsafe { x86::dot(row, query) }
        });
    }
    None
}

struct Backend {
    name: &'static str,
    parallel: bool,
    dot: Dot,
}

impl Backend {
    fn score(&self, rows: &[f32], query: &[f32], out: &mut [f32]) {
        let score = |row| (self.dot)(row, query).clamp(-1.0, 1.0) as f32;
        if self.parallel {
            out.par_iter_mut()
                .zip(rows.par_chunks_exact(query.len()))
                .for_each(|(slot, row)| *slot = score(row));
        } else {
            out.iter_mut()
                .zip(rows.chunks_exact(query.len()))
                .for_each(|(slot, row)| *slot = score(row));
        }
    }
}

fn normalize(vector: &mut [f32]) {
    let norm = scalar(vector, vector).sqrt();
    assert!(norm.is_finite() && norm > 0.0);
    for value in vector {
        *value = (f64::from(*value) / norm) as f32;
    }
}

fn generated_vector(vector: &mut [f32], state: &mut u64) {
    for value in vector.iter_mut() {
        *state = state.wrapping_mul(6364136223846793005).wrapping_add(1);
        *value = ((*state >> 40) as f32 / (1 << 23) as f32) - 1.0;
    }
    normalize(vector);
}

fn check_scores(expected: &[f32], actual: &[f32]) -> f32 {
    expected.iter().zip(actual).fold(0.0_f32, |max, (&a, &b)| {
        let error = (a - b).abs();
        assert!(error <= TOLERANCE, "expected {a}, got {b}");
        max.max(error)
    })
}

fn check_edge_cases(backends: &[Backend]) {
    for dim in [1, 3, 4, 7, 3072, 3073] {
        let mut query = vec![f32::MAX; dim];
        normalize(&mut query);
        let mut opposite = vec![-f32::from_bits(1); dim];
        normalize(&mut opposite);
        let mut cancelling = query.clone();
        cancelling.iter_mut().step_by(2).for_each(|x| *x = -*x);
        let rows = [query.clone(), opposite, cancelling].concat();
        let expected = [
            1.0,
            -1.0,
            if dim % 2 == 0 { 0.0 } else { -1.0 / dim as f32 },
        ];
        for backend in backends {
            let mut out = [0.0; 3];
            backend.score(&rows, &query, &mut out);
            check_scores(&expected, &out);
        }
    }
}

fn measure(count: usize, dim: usize, backends: &[Backend]) {
    let mut seed = 20261128;
    let mut rows = vec![0.0; count * dim];
    let mut query = vec![0.0; dim];
    for row in rows.chunks_exact_mut(dim) {
        generated_vector(row, &mut seed);
    }
    generated_vector(&mut query, &mut seed);

    let mut reference = vec![0.0; count];
    let mut out = vec![0.0; count];
    backends[0].score(&rows, &query, &mut reference);
    let errors: Vec<_> = backends
        .iter()
        .map(|backend| {
            backend.score(&rows, &query, &mut out);
            check_scores(&reference, &out)
        })
        .collect();
    let mut times = vec![Vec::with_capacity(SAMPLES); backends.len()];
    for round in 0..WARMUP + SAMPLES {
        for offset in 0..backends.len() {
            let index = (round + offset) % backends.len();
            let start = Instant::now();
            backends[index].score(black_box(&rows), black_box(&query), black_box(&mut out));
            black_box(&out);
            let elapsed = start.elapsed();
            if round >= WARMUP {
                times[index].push(elapsed);
            }
        }
    }

    for ((backend, mut samples), max_error) in backends.iter().zip(times).zip(errors) {
        samples.sort_unstable();
        let p50_us = samples[SAMPLES / 2].as_secs_f64() * 1e6;
        let p95_us = samples[(95 * SAMPLES).div_ceil(100) - 1].as_secs_f64() * 1e6;
        let rows_per_second = count as f64 / (p50_us / 1e6);
        println!(
            "{count},{dim},{},{p50_us:.3},{p95_us:.3},{rows_per_second:.0},{max_error:.3e}",
            backend.name
        );
    }
}

fn main() {
    let threads = std::env::args()
        .nth(1)
        .map_or(4, |value| value.parse().expect("positive thread count"));
    assert!(threads > 0);
    let pool = rayon::ThreadPoolBuilder::new()
        .num_threads(threads)
        .build()
        .expect("Rayon thread pool");
    let mut backends = vec![
        Backend {
            name: "scalar",
            parallel: false,
            dot: scalar,
        },
        Backend {
            name: "rayon-scalar",
            parallel: true,
            dot: scalar,
        },
    ];
    if let Some(dot) = avx_kernel() {
        backends.extend([
            Backend {
                name: "avx",
                parallel: false,
                dot,
            },
            Backend {
                name: "rayon-avx",
                parallel: true,
                dot,
            },
        ]);
    } else {
        eprintln!("AVX unavailable");
    }
    eprintln!("threads={threads}, samples={SAMPLES}, warmup={WARMUP}");
    println!("rows,dimensions,backend,p50_us,p95_us,median_rows_per_second,max_abs_error");
    pool.install(|| {
        check_edge_cases(&backends);
        for count in [1, 16, 128, 4096, 32768] {
            for dim in [256, 1024, 3072] {
                measure(count, dim, &backends);
            }
        }
    });
}
