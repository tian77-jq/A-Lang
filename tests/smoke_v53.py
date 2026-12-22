"""smoke_v53 —— 发布契约与规范副本一致性（纯标准库）。

覆盖：
- pyproject / alang.__version__ / CITATION.cff / README 版本徽章一致
- docs 与 alang/specs 下的 ALP / A2P / AER / PROTOCOL_BOUNDARIES / A2P schema 逐字节一致
- 必要发布元数据与入口存在（Console scripts、API freeze 文档、构建配置）
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import alang  # noqa: E402

PASS = 0


def ok(name, cond, detail=""):
    global PASS
    assert cond, "%s 失败 %s" % (name, detail)
    PASS += 1
    print("[OK] " + name)


def _read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def test_versions():
    pyproject = _read("pyproject.toml")
    m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', pyproject)
    ok("pyproject 可解析版本号", bool(m), pyproject[:80])
    ver = m.group(1)
    ok("alang.__version__ 与 pyproject 一致", alang.__version__ == ver,
       "%s != %s" % (alang.__version__, ver))

    citation = _read("CITATION.cff")
    mc = re.search(r'(?m)^version:\s*"?([^\s"]+)"?', citation)
    ok("CITATION.cff 版本一致", bool(mc) and mc.group(1) == ver,
       mc.group(1) if mc else "missing")

    readme = _read("README.md")
    mr = re.search(r"badge/version-([0-9][0-9A-Za-z.+-]*)-blue", readme)
    ok("README 顶部版本徽章一致", bool(mr) and mr.group(1) == ver,
       mr.group(1) if mr else "missing")


def test_spec_copies():
    names = ["ALP_SPEC.md", "A2P_SPEC.md", "AER_SPEC.md",
             "PROTOCOL_BOUNDARIES.md", "A2P_STATE.schema.json"]
    for name in names:
        doc = ROOT / "docs" / name
        pkg = ROOT / "alang" / "specs" / name
        ok("规范副本存在：%s" % name, doc.is_file() and pkg.is_file())
        ok("规范副本一致：%s" % name,
           doc.read_bytes() == pkg.read_bytes())


def test_release_metadata():
    pyproject = _read("pyproject.toml")
    ok("保留 alang 命令行入口", 'alang = "alang.__main__:main"' in pyproject)
    ok("保留 alang-studio 命令行入口", 'alang-studio = "alang.launcher:main"' in pyproject)
    ok("打包包含 specs 数据文件", '"specs/*.json"' in pyproject and '"specs/*.md"' in pyproject)
    ok("API freeze 文档存在", (ROOT / "docs" / "API_FREEZE_v1.md").is_file())
    ok("CITATION.cff 存在", (ROOT / "CITATION.cff").is_file())
    ok("README 含官网 / 仓库 / 视频入口",
       "tian77-jq.github.io/A-Lang" in _read("README.md")
       and "github.com/tian77-jq/A-Lang" in _read("README.md"))


def main():
    test_versions()
    test_spec_copies()
    test_release_metadata()
    print("smoke_v53 OK: %d checks" % PASS)
    return 0


if __name__ == "__main__":
    sys.exit(main())