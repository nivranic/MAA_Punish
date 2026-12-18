"""``tools/ci/patch_maafwapp_portrait.py`` 的回归：幂等、幂等失败要炸、锚点缺失要拒。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools/ci/patch_maafwapp_portrait.py"

SPEC = importlib.util.spec_from_file_location("patch_maafwapp_portrait", SCRIPT)
assert SPEC and SPEC.loader
portrait = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(portrait)


SAMPLE = """package com.aliothmoon.maafw

import android.os.Bundle

class MainActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        setContent { }
    }
}
"""


def test_patch_inserts_import_and_portrait_once():
    patched, changed = portrait.patch_text(SAMPLE)

    assert changed is True
    assert patched.count(portrait.PORTRAIT_LINE) == 1
    assert patched.count(portrait.IMPORT_LINE) == 1
    # import 必须落在 class 之前，赋值必须落在 super.onCreate 之后
    assert patched.index(portrait.IMPORT_LINE) < patched.index("class MainActivity")
    assert patched.index(portrait.ANCHOR_LINE) < patched.index(portrait.PORTRAIT_LINE)
    # 原有代码不能丢
    assert "setContent { }" in patched
    assert patched.endswith("}\n")


def test_patch_is_idempotent():
    once, changed = portrait.patch_text(SAMPLE)
    twice, changed_again = portrait.patch_text(once)

    assert changed is True
    assert changed_again is False
    assert twice == once
    assert twice.count(portrait.PORTRAIT_LINE) == 1


def test_patch_keeps_existing_import_when_upstream_already_has_it():
    source = SAMPLE.replace(
        "import android.os.Bundle\n",
        f"import android.os.Bundle\n{portrait.IMPORT_LINE}\n",
    )

    patched, changed = portrait.patch_text(source)

    assert changed is True
    assert patched.count(portrait.IMPORT_LINE) == 1
    assert patched.count(portrait.PORTRAIT_LINE) == 1


def test_patch_rejects_unknown_upstream_structure():
    with pytest.raises(portrait.PatchError):
        portrait.patch_text("package com.aliothmoon.maafw\n\nclass MainActivity\n")


def test_patch_file_reports_missing_tree(tmp_path: Path, capsys):
    assert portrait.patch_file(tmp_path) is False
    assert "skip" in capsys.readouterr().out


def test_patch_file_writes_source_unchanged_by_default(tmp_path: Path):
    target = tmp_path / "app/src/main/java/com/aliothmoon/maafw/MainActivity.kt"
    target.parent.mkdir(parents=True)
    target.write_text(SAMPLE, encoding="utf-8")

    assert portrait.patch_file(tmp_path) is True
    written = target.read_text(encoding="utf-8")
    assert written.count(portrait.PORTRAIT_LINE) == 1
    assert portrait.patch_file(tmp_path) is False
    assert target.read_text(encoding="utf-8") == written
