"""入力はリポジトリの画像と合成二値列。実験用生成器で同一バイナリを作り測定する。"""
from pathlib import Path
import subprocess
import tempfile
from time import perf_counter_ns

from PIL import Image
from experiments.bench_history import saturation
from experiments.machine_rust import emit


def main():
    """画像の各行を独立に扱う。画像読込と二値化は全方式に共通なので別計測。"""
    here = Path(__file__).resolve().parent
    start = perf_counter_ns()
    with Image.open(here.parents[1] / "desktop/src-tauri/icons/Square310x310Logo.png") as im:
        if im.size != (310, 310):
            raise ValueError(im.size)
        mask = bytes(v >= 128 for v in im.convert("L").tobytes())
    print("mask_ns", perf_counter_ns() - start, "ones", sum(mask), flush=True)
    source, _ = saturation()
    start = perf_counter_ns()
    rust, ok = emit(source, bits=64)
    if not ok:
        raise RuntimeError("特殊化失敗")
    print("emit_ns", perf_counter_ns() - start, flush=True)
    with tempfile.TemporaryDirectory(dir=here) as temp:
        path = Path(temp)
        src = path / "bench.rs"
        src.write_text(rust + "\n" + (here / "mask.rs").read_text())
        start = perf_counter_ns()
        subprocess.run(["rustc", "--edition=2021", "-O", src, "-o", path / "bench"], check=True)
        print("compile_ns", perf_counter_ns() - start, flush=True)
        subprocess.run([path / "bench"], input=mask, check=True)


if __name__ == "__main__":
    main()
