"""上线前检查自检脚本 scripts/golive_check.sh 的 .env 判定（#1125）。"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "golive_check.sh"
SECRET = "S3cretValue-should-never-print"


def _bash() -> str:
    bash = os.environ.get("GOLIVE_BASH") or shutil.which("bash")
    if not bash or (os.name == "nt" and not os.environ.get("GOLIVE_BASH")):
        pytest.skip("需要 bash（CI 上跑；Windows 设 GOLIVE_BASH 指向 Git Bash）")
    return bash


def _run(tmp_path: Path, body: str, *mode: str) -> tuple[int, str]:
    env_file = tmp_path / "env"
    env_file.write_text(body, encoding="utf-8", newline="\n")
    os.chmod(env_file, 0o600)
    r = subprocess.run([_bash(), str(SCRIPT), "--check-env", env_file.as_posix(), *mode],
                       capture_output=True, text=True, encoding="utf-8", check=False)
    rc = r.returncode
    if os.name == "nt" and _verdict(r.stdout, "5c") == ["不通过"]:
        rc -= 1   # NTFS 上 chmod 600 不生效，权限项另由 Linux 专用用例覆盖
    return rc, r.stdout


PROD_OK = (
    "APP_ENV=prod\nCOOKIE_SECURE=true\nLLM_EXTERNAL=false\n"
    "REGRESSION_GATE=true\nREGRESSION_GATE_AS=eval-bot\n"
    f"POSTGRES_PASSWORD={SECRET}\nLLM_API_KEY={SECRET}\n"
    "# TEST_ACCOUNT_USERNAME=commented-out\n"
)


def _verdict(out: str, code: str) -> list[str]:
    return [ln.split()[1] for ln in out.splitlines() if ln.split()[:1] == [code]]


def test_prod_clean_env_passes(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK)
    assert rc == 0, out
    assert _verdict(out, "5a") == ["通过"]


def test_test_account_fails_in_prod(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK + f"TEST_ACCOUNT_USERNAME=tester\nTEST_ACCOUNT_PASSWORD={SECRET}\n")
    assert rc == 1, out
    assert _verdict(out, "5a") == ["不通过"]
    assert "TEST_ACCOUNT_PASSWORD" in out and "TEST_ACCOUNT_USERNAME" in out


def test_seed_role_accounts_fail_in_prod(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK + f"TEST_KB_ADMIN_USERNAME=kb\nTEST_LEAD_PASSWORD={SECRET}\n"
                      f"TEST_LEAD2_PASSWORD={SECRET}\n")
    assert rc == 1, out
    assert _verdict(out, "5a") == ["不通过"]
    assert "TEST_KB_ADMIN_USERNAME" in out and "TEST_LEAD_PASSWORD" in out and "TEST_LEAD2_PASSWORD" in out


def test_bootstrap_admin_fails(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK + f"BOOTSTRAP_ADMIN_PASSWORD={SECRET}\n", "--mode", "trial")
    assert rc == 1, out
    assert _verdict(out, "5b") == ["不通过"]


def test_trial_mode_relaxes_app_env_and_test_account(tmp_path: Path) -> None:
    body = PROD_OK.replace("APP_ENV=prod", "APP_ENV=test") + f"TEST_ACCOUNT_PASSWORD={SECRET}\n"
    rc, out = _run(tmp_path, body, "--mode", "trial")
    assert rc == 0, out
    assert _verdict(out, "1a") == ["试用放行"]
    assert _verdict(out, "5a") == ["试用放行"]
    rc, out = _run(tmp_path, body)   # 默认生产口径
    assert rc == 2, out


def test_llm_external_true_fails_even_in_trial(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK.replace("LLM_EXTERNAL=false", 'LLM_EXTERNAL="True"  # 注释'), "--mode", "trial")
    assert rc == 1, out
    assert "LLM_EXTERNAL 为 true" in out


def test_cookie_secure_false_fails(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, PROD_OK.replace("COOKIE_SECURE=true", "COOKIE_SECURE=false"))
    assert rc == 1, out
    assert "COOKIE_SECURE 不是 true" in out


def test_output_never_contains_values(tmp_path: Path) -> None:
    body = PROD_OK + f"TEST_ACCOUNT_PASSWORD={SECRET}\nBOOTSTRAP_ADMIN_TOTP_SECRET={SECRET}\n"
    for mode in ((), ("--mode", "trial")):
        _, out = _run(tmp_path, body, *mode)
        assert SECRET not in out
        assert "tester" not in out


@pytest.mark.skipif(os.name == "nt", reason="NTFS 没有 Unix 权限位")
def test_env_permission_not_600_fails(tmp_path: Path) -> None:
    _, out = _run(tmp_path, PROD_OK)
    assert _verdict(out, "5c") == ["通过"]
    env_file = tmp_path / "env"
    os.chmod(env_file, 0o644)
    r = subprocess.run([_bash(), str(SCRIPT), "--check-env", env_file.as_posix()],
                       capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 1
    assert _verdict(r.stdout, "5c") == ["不通过"]


def test_missing_env_file_fails(tmp_path: Path) -> None:
    r = subprocess.run([_bash(), str(SCRIPT), "--check-env", (tmp_path / "nope").as_posix()],
                       capture_output=True, text=True, encoding="utf-8", check=False)
    assert r.returncode == 1
    assert "找不到" in r.stdout


@pytest.mark.parametrize("flag", ["--mode", "--env-file", "--check-env", "--backup-dir"])
def test_flag_without_value_exits_64(flag: str) -> None:
    # 缺值的选项放最后时 shift 2 失败，旧脚本会死循环（#1137）
    r = subprocess.run([_bash(), str(SCRIPT), flag], capture_output=True, text=True,
                       encoding="utf-8", check=False, timeout=20)
    assert r.returncode == 64, r.stdout + r.stderr
    assert f"缺少参数：{flag}" in r.stderr


def test_runtime_failures_carry_troubleshoot_hints(tmp_path: Path) -> None:
    # 第 4 项查不到 consult_% 账号、第 8a 项 crontab 无 backup.sh 时，提示带排查命令（#1137）
    stub = tmp_path / "bin"
    stub.mkdir()
    for name in ("docker", "crontab"):
        f = stub / name
        f.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
        os.chmod(f, 0o700)  # 桩脚本只需属主可执行
    env_file = tmp_path / "env"
    env_file.write_text(PROD_OK, encoding="utf-8", newline="\n")
    cmd = (f'PATH="{stub.as_posix()}:$PATH" "$BASH" "$0" --env-file "{env_file.as_posix()}"'
           f' --backup-dir "{(tmp_path / "bk").as_posix()}"')
    r = subprocess.run([_bash(), "-c", cmd, str(SCRIPT)], capture_output=True, text=True,
                       encoding="utf-8", check=False, timeout=60)
    out = r.stdout + r.stderr   # 脚本在仓库里不带可执行位，经 $BASH 调用（#1138 CI）
    row4 = next((ln for ln in out.splitlines() if ln.split()[:1] == ["4"]), "")
    row8a = next((ln for ln in out.splitlines() if ln.split()[:1] == ["8a"]), "")
    assert "不通过" in row4 and "\du consult_*" in row4, out
    assert "不通过" in row8a and "crontab -l -u" in row8a, out


def _without_gate(body: str) -> str:
    return "".join(ln + "\n" for ln in body.splitlines() if not ln.startswith("REGRESSION_GATE"))


def test_regression_gate_off_fails_in_prod(tmp_path: Path) -> None:
    """负责人 2026-12-10：上线前必须打开回归评测门（换模型先评测）。"""
    rc, out = _run(tmp_path, _without_gate(PROD_OK))
    assert rc == 1, out
    assert _verdict(out, "14") == ["不通过"]


def test_regression_gate_without_account_fails(tmp_path: Path) -> None:
    rc, out = _run(tmp_path, _without_gate(PROD_OK) + "REGRESSION_GATE=true\nREGRESSION_GATE_AS=\n")
    assert rc == 1, out
    assert _verdict(out, "14") == ["不通过"]
    assert "REGRESSION_GATE_AS" in out


def test_regression_gate_off_relaxed_in_trial(tmp_path: Path) -> None:
    _, out = _run(tmp_path, _without_gate(PROD_OK), "--mode", "trial")
    assert _verdict(out, "14") == ["试用放行"]


def test_regression_gate_on_passes(tmp_path: Path) -> None:
    _, out = _run(tmp_path, PROD_OK)
    assert _verdict(out, "14") == ["通过"]


# ---- 承诺兑现（#1948）：告知模板每条承诺 → 后端测试名，缺一条判不通过 ----
REPO = SCRIPT.parents[1]
PROMISE_IDS = [f"P{i}" for i in range(1, 8)]


def _promises(*extra: str) -> tuple[int, str]:
    r = subprocess.run([_bash(), str(SCRIPT), "--check-promises", *extra],
                       capture_output=True, text=True, encoding="utf-8", check=False, timeout=60)
    return r.returncode, r.stdout


def _promise_table() -> list[list[str]]:
    text = SCRIPT.read_text(encoding="utf-8")
    body = text.split("PROMISES='", 1)[1].split("'", 1)[0]
    return [ln.split("|") for ln in body.splitlines() if ln.strip()]


def test_promise_table_lists_tests_that_exist_and_cover_notice_doc() -> None:
    """不依赖 bash 的静态核对：每条承诺至少一条测试、测试函数真实存在，告知模板的承诺都有对应行。"""
    rows = _promise_table()
    assert [r[0] for r in rows] == PROMISE_IDS
    for pid, text, tests, entry in rows:
        names = tests.split()
        assert names and entry.strip(), pid
        for t in names:
            file, fn = t.split("::")
            src = (REPO / "backend" / "tests" / file).read_text(encoding="utf-8")
            assert f"\ndef {fn}(" in src, f"{pid} 引用的测试不存在：{t}"
    doc = (REPO / "docs" / "客户数据告知模板与合同条款.md").read_text(encoding="utf-8")
    joined = " ".join(r[1] for r in rows)
    for kw in ("24 小时", "5 个工作日", "6 个月", "删除记录", "访问记录摘要", "工作底稿", "摘要卡"):
        assert kw in doc, kw          # 告知模板仍有这条承诺
        assert kw in joined, kw       # 表里有对应行


def test_check_promises_all_pass_in_repo() -> None:
    rc, out = _promises()
    assert rc == 0, out
    for pid in PROMISE_IDS:
        assert _verdict(out, pid) == ["通过"], out
    assert "入口 GET /api/projects/{code}/access-summary" in out


def test_check_promises_missing_test_fails(tmp_path: Path) -> None:
    # 拷一份测试目录，删掉一个被引用的测试函数：对应承诺判不通过，其余照常通过
    tests = tmp_path / "backend" / "tests"
    shutil.copytree(REPO / "backend" / "tests", tests,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    f = tests / "test_statutory_hold.py"
    f.write_text(f.read_text(encoding="utf-8").replace("def test_purge_keeps_statutory_deliverable(",
                                                       "def renamed_away("), encoding="utf-8")
    rc, out = _promises("--repo-root", tmp_path.as_posix())
    assert rc == 1, out
    assert _verdict(out, "P6") == ["不通过"]
    assert "test_statutory_hold.py::test_purge_keeps_statutory_deliverable" in out
    assert all(_verdict(out, p) == ["通过"] for p in PROMISE_IDS if p != "P6"), out
    rc, out = _promises("--repo-root", (tmp_path / "nope").as_posix())   # 目录不对：全部不通过
    assert rc == len(PROMISE_IDS), out


def test_full_run_includes_promise_section(tmp_path: Path) -> None:
    stub = tmp_path / "bin"
    stub.mkdir()
    for name in ("docker", "crontab"):
        f = stub / name
        f.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
        os.chmod(f, 0o700)
    env_file = tmp_path / "env"
    env_file.write_text(PROD_OK, encoding="utf-8", newline="\n")
    cmd = (f'PATH="{stub.as_posix()}:$PATH" "$BASH" "$0" --env-file "{env_file.as_posix()}"'
           f' --backup-dir "{(tmp_path / "bk").as_posix()}"')
    r = subprocess.run([_bash(), "-c", cmd, str(SCRIPT)], capture_output=True, text=True,
                       encoding="utf-8", check=False, timeout=60)
    assert "— 承诺兑现 —" in r.stdout
    assert all(_verdict(r.stdout, p) == ["通过"] for p in PROMISE_IDS), r.stdout
    _, env_only = _run(tmp_path, PROD_OK)          # 只判 .env 时不跑承诺小节
    assert "P1" not in env_only


def test_check_promises_flag_without_repo_root_value_exits_64() -> None:
    r = subprocess.run([_bash(), str(SCRIPT), "--check-promises", "--repo-root"], capture_output=True,
                       text=True, encoding="utf-8", check=False, timeout=20)
    assert r.returncode == 64 and "缺少参数：--repo-root" in r.stderr
