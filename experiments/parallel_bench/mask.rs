use std::{
    hint::black_box,
    io::{self, Read},
    time::Instant,
};

// 入力は非空の二値画像、幅、観測間隔。行頭で初期化し区間末尾ごとに出力する。
type Runs = Vec<(bool, u64)>;
type Kernel = fn(Filter, bool, u64) -> Filter;
fn initial() -> Filter {
    Filter { mode: Level::L3 }
}
fn sequential(mut s: Filter, e: bool, n: u64) -> Filter {
    for _ in 0..n {
        s = step(s, e);
    }
    s
}
// 独立な手書き飽和演算。8状態なので増減幅は最大7で十分。
fn direct(s: Filter, e: bool, n: u64) -> Filter {
    use Level::*;
    let v = s.mode as usize;
    let k = n.min(7) as usize;
    let i = if e {
        (v + k).min(7)
    } else {
        v.saturating_sub(k)
    };
    Filter {
        mode: [L0, L1, L2, L3, L4, L5, L6, L7][i].clone(),
    }
}
fn pack(data: &[u8], width: usize, stride: usize) -> Vec<Runs> {
    let mut result = Vec::new();
    for row in data.chunks(width) {
        for block in row.chunks(stride) {
            let mut runs = Runs::new();
            for &x in block {
                let e = x != 0;
                if let Some((last, n)) = runs.last_mut() {
                    if *last == e {
                        *n += 1;
                        continue;
                    }
                }
                runs.push((e, 1));
            }
            result.push(runs);
        }
    }
    result
}
// 第一の基準は圧縮を必要としない画素単位の処理。出力配列も測定に含める。
fn raw(data: &[u8], width: usize, stride: usize, hand: bool) -> Vec<u8> {
    let mut out = Vec::new();
    for row in data.chunks(width) {
        let mut s = initial();
        for block in row.chunks(stride) {
            for &x in block {
                s = if hand {
                    direct(s, x != 0, 1)
                } else {
                    step(s, x != 0)
                };
            }
            out.push(s.mode.clone() as u8);
        }
    }
    out
}
fn packed(data: &[Runs], cols: usize, f: Kernel) -> Vec<u8> {
    let mut out = Vec::new();
    for row in data.chunks(cols) {
        let mut s = initial();
        for block in row {
            for &(e, n) in block {
                s = f(s, e, n);
            }
            out.push(s.mode.clone() as u8);
        }
    }
    out
}
// 区間配列を作らず、連続する同値画素の検出と遷移を一度の走査で行う。
fn stream(data: &[u8], w: usize, k: usize, f: Kernel) -> Vec<u8> {
    let mut out = Vec::new();
    for row in data.chunks(w) {
        let mut s = initial();
        for block in row.chunks(k) {
            for run in block.chunk_by(|a, b| a == b) {
                s = f(s, run[0] != 0, run.len() as u64);
            }
            out.push(s.mode.clone() as u8);
        }
    }
    out
}
fn measure(name: &str, data: &[u8], w: usize, k: usize) {
    let p = pack(data, w, k);
    let cols = w.div_ceil(k);
    let mut lens: Vec<_> = p.iter().flatten().map(|x| x.1).collect();
    lens.sort_unstable();
    let reads: u32 = lens.iter().map(|n| n.min(&8).count_ones()).sum();
    println!(
        "{name} pixels={} runs={} med={} p95={} max={} reads={reads}",
        data.len(),
        lens.len(),
        lens[lens.len() / 2],
        lens[(95 * lens.len()).div_ceil(100) - 1],
        lens.last().unwrap()
    );
    let bench = |i| match i {
        0 => raw(black_box(data), w, k, false),
        1 => raw(black_box(data), w, k, true),
        2 => packed(&pack(black_box(data), w, k), cols, glyph_repeat_final),
        3 => packed(&pack(black_box(data), w, k), cols, direct),
        4 => packed(black_box(&p), cols, sequential),
        5 => packed(black_box(&p), cols, glyph_repeat_final),
        6 => packed(black_box(&p), cols, direct),
        7 => stream(black_box(data), w, k, glyph_repeat_final),
        8 => stream(black_box(data), w, k, direct),
        _ => unreachable!(),
    };
    let expected = bench(0);
    for i in 0..9 {
        assert_eq!(expected, bench(i));
    }
    let mut times = vec![vec![]; 9];
    // 27回の順序を循環させる。短い処理もタイマーの分解能を超えるよう反復。
    for round in 0..27 {
        for j in 0..9 {
            let i = (j + round) % 9;
            let reps = if (5..=6).contains(&i) && lens.len() < 100 {
                4096
            } else {
                4
            };
            let t = Instant::now();
            for _ in 0..reps {
                black_box(bench(i));
            }
            times[i].push(t.elapsed().as_nanos() / reps);
        }
    }
    println!(
        "outputs={} sum={} ns median/p95",
        expected.len(),
        expected.iter().map(|&x| x as u64).sum::<u64>()
    );
    for v in &mut times {
        v.sort_unstable();
        print!("{}/{} ", v[13], v[25]);
    }
    println!();
}
fn main() {
    let mut mask = Vec::new();
    io::stdin().read_to_end(&mut mask).unwrap();
    assert_eq!(mask.len(), 310 * 310);
    assert!(mask.iter().all(|&x| x <= 1));
    measure("icon", &mask, 310, 64);
    for k in [1, 16, 65536] {
        let data: Vec<u8> = (0..262144usize).map(|i| ((i / k) % 2) as u8).collect();
        measure(&format!("run{k}"), &data, 65536, 65536);
    }
}
