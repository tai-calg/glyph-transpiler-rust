"""直近3標本と飽和カウンタを評価する。合成データでRustの各実装を比較する。"""
from pathlib import Path
import subprocess
import tempfile
import time

from experiments.machine_rust import emit

SOURCE = """*History(a:B,b:B,c:B)
>step(s:History,e:B):History=History(s.b,s.c,e)
"""

HARNESS = """
use std::hint::black_box;
use std::time::Instant;

// 入力は直近3標本、同値の新標本、反復回数。出力は更新後の直近3標本。
fn direct(s: History, e: bool, n: u64) -> History {
    match n {
        0 => s,
        1 => History { a:s.b, b:s.c, c:e },
        2 => History { a:s.c, b:e, c:e },
        _ => History { a:e, b:e, c:e },
    }
}
fn sequential(mut s: History, e: bool, n: u64) -> History {
    for _ in 0..n { s = step(s, e); }
    s
}
type Kernel = fn(History, bool, u64) -> History;

// 全区間の最終値を集計し、処理の消去を防ぐ。入力生成と結果照合は測定外。
#[inline(never)]
fn batch(f: Kernel, data: &[(bool,u64)], reps: usize) -> u64 {
    let mut sum = 0u64;
    for _ in 0..reps {
        let mut s = History { a:false,b:true,c:false };
        for &(e,n) in data {
            s = f(s,e,n);
            let code = 4*s.a as u64 + 2*s.b as u64 + s.c as u64;
            sum = sum.wrapping_mul(31).wrapping_add(code);
        }
    }
    black_box(sum)
}
fn main() {
    let kernels: &[Kernel] = &[sequential, glyph_repeat_final, direct];
    for (length, reps) in [(1u64,256usize),(16,128),(1023,32),(1024,32),(65536,4),(0,8)] {
        // 0 は固定シードの不均一な区間長を示す。入力値は区間ごとに反転する。
        let mut seed = 17u64;
        let data: Vec<_> = (0..1024).map(|i| {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            let n = if length == 0 { 1 + (seed >> 53) } else { length };
            (i%2==0,n)
        }).collect();
        let expected = batch(direct,&data,reps);
        let mut samples = vec![Vec::new(); kernels.len()];
        for round in 0..22 {
            for k in 0..kernels.len() {
                let i = (round+k)%kernels.len();
                let start = Instant::now();
                let result = batch(black_box(kernels[i]),black_box(&data),reps);
                let elapsed = start.elapsed().as_nanos();
                assert_eq!(result,expected);
                if round != 0 { samples[i].push(elapsed as f64 / (reps*data.len()) as f64); }
            }
        }
        print!("length={length} checksum={expected}");
        for times in &mut samples {
            times.sort_by(f64::total_cmp);
            print!(" {:.3}/{:.3}",times[10],times[19]);
        }
        println!();
    }
}
"""


def saturation():
    """入力が真なら1増加、偽なら1減少する0〜7の飽和カウンタと独立な直接式を作る。"""
    levels = [f"L{i}" for i in range(8)]
    source = "+Level=" + "|".join(levels) + "\n*Filter(mode:Level)\n>step(s:Filter,e:B):Filter\n"
    for i in range(8):
        source += f"  s.mode==L{i}&e >> Filter(L{min(i+1,7)})\n"
        source += f"  s.mode==L{i} >> Filter(L{max(i-1,0)})\n"
    source += "  _ >> s\n"
    direct = """
fn direct(s: Filter, e: bool, n: u64) -> Filter {
    let v = s.mode as usize;
    let k = n.min(7) as usize;
    let idx = if e { (v+k).min(7) } else { v.saturating_sub(k) };
    use Level::*;
    Filter { mode: [L0,L1,L2,L3,L4,L5,L6,L7][idx].clone() }
}
"""
    harness = HARNESS[:HARNESS.index("// 入力")] + direct + HARNESS[HARNESS.index("fn sequential"):]
    harness = harness.replace("History", "Filter").replace(
        "Filter { a:false,b:true,c:false }", "Filter { mode: Level::L2 }"
    ).replace("4*s.a as u64 + 2*s.b as u64 + s.c as u64", "s.mode.clone() as u64")
    return source, harness


def benchmark(glyph, harness, *, compare_table=False):
    """入力はGlyphソースとRust測定コード。Rustの準備時間と区間あたり中央値/p95を標準出力へ記録する。"""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "history.rs"
        exe = Path(tmp) / "history"
        start = time.perf_counter()
        source, enabled = emit(glyph)
        if not enabled:
            raise RuntimeError("特殊化に失敗")
        generated = time.perf_counter()
        labels = "sequential generated direct"
        if compare_table:
            # 同じバイナリに従来版を追加し、同一の入力列で比較する。
            baseline, _ = emit(glyph, project=False)
            signature = "pub fn glyph_repeat_final"
            source += "\npub fn table_repeat" + baseline.split(signature, 1)[1]
            harness = harness.replace("glyph_repeat_final, direct]", "glyph_repeat_final, direct, table_repeat]")
            labels += " table"
        path.write_text(source + harness, encoding="utf-8")
        compile_start = time.perf_counter()
        subprocess.run(["rustc", "--edition=2021", "-C", "opt-level=3", path, "-o", exe], check=True)
        print(f"emit_ms={(generated-start)*1000:.2f} rustc_ms={(time.perf_counter()-compile_start)*1000:.2f}")
        print("ns/run median/p95:", labels, flush=True)
        subprocess.run([exe], check=True, timeout=120)


if __name__ == "__main__":
    subprocess.run(["rustc", "--version"], check=True)
    print("history")
    benchmark(SOURCE, HARNESS, compare_table=True)
    print("saturation")
    benchmark(*saturation())
