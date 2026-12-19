"""CI 后端测试分片（#1709）：把 backend/tests/test_*.py 按估计耗时均衡分成 N 片，打印第 i 片的文件。

用法（backend 目录下）：python ../scripts/ci_test_shard.py <片号 0 起> <总片数>
      python ../scripts/ci_test_shard.py --check <总片数>   # 自检：每个文件恰好在一片里

只用标准库（必要性阶梯：不引入 pytest-split / pytest-xdist）。按文件分片，同一文件的用例仍在同一进程里按原顺序跑，
不改测试逻辑。耗时估计 = 每个用例 0.7 秒（CI PostgreSQL 一遍 6816 秒 / 5168 例去掉下面的长用例后的均值），
少数长用例按 CI --durations 实测覆盖；以后出现新的长用例，把文件加进 HEAVY 即可。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "backend" / "tests"
PER_TEST = 0.7
# 文件 → 估计秒数（CI PostgreSQL 2026-12-19 --durations 实测，含该文件其余用例）
HEAVY = {
    "test_pentest_fuzz.py": 1600,
    "test_my_tasks_store.py": 1500,
    "test_my_tasks_layers.py": 220,
    "test_n1_probe.py": 70,
}
_TEST_DEF = re.compile(r"^(?:async\s+)?def\s+test_", re.M)
_PARAM = re.compile(r"@pytest\.mark\.parametrize")


def weights() -> dict[str, float]:
    out: dict[str, float] = {}
    for f in sorted(TESTS.glob("test_*.py")):
        text = f.read_text(encoding="utf-8")
        n = len(_TEST_DEF.findall(text)) + 2 * len(_PARAM.findall(text))   # 参数化粗算多几例
        out[f.name] = HEAVY.get(f.name, max(n, 1) * PER_TEST)
    return out


def shards(total: int) -> list[list[str]]:
    bins: list[list[str]] = [[] for _ in range(total)]
    load = [0.0] * total
    # 最长处理时间优先（LPT）：从重到轻，每次放进当前最轻的一片；同重按文件名，结果确定
    for name, w in sorted(weights().items(), key=lambda kv: (-kv[1], kv[0])):
        i = min(range(total), key=lambda k: (load[k], k))
        bins[i].append(name)
        load[i] += w
    return [sorted(b) for b in bins]   # 片内按文件名，与不分片时的相对顺序一致


def main(argv: list[str]) -> int:
    if argv[:1] == ["--check"]:
        total = int(argv[1])
        got = [n for b in shards(total) for n in b]
        want = sorted(weights())
        if sorted(got) != want or len(got) != len(set(got)):
            print("分片不完整或有重复", file=sys.stderr)
            return 1
        w = weights()
        for i, b in enumerate(shards(total)):
            print(f"片 {i}：{len(b)} 个文件，估计 {sum(w[n] for n in b):.0f} 秒")
        return 0
    idx, total = int(argv[0]), int(argv[1])
    if not 0 <= idx < total:
        print("片号越界", file=sys.stderr)
        return 1
    print(" ".join(f"tests/{n}" for n in shards(total)[idx]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
