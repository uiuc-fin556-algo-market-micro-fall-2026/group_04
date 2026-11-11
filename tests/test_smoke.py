"""冒烟测试：保证 clone 下来 pip install 后一键可跑。

运行: pytest tests/ -v
目标（教授要求）: 100% deterministic，无手工步骤。
"""
import subprocess
import sys


def test_imports():
    """核心依赖全部可导入。"""
    import numpy  # noqa: F401
    import pandas  # noqa: F401
    import pyarrow  # noqa: F401


def test_repo_hygiene():
    """红线自检：确保数据目录没有被 git 追踪。"""
    out = subprocess.run(
        ["git", "check-ignore", "-q", "data/test.pcm"],
        capture_output=True,
    )
    # 返回码 0 = data/ 下的文件被正确忽略
    assert out.returncode == 0, "data/ 未被 gitignore 覆盖！"
