"""验证补丁在固定版本 MaaFwApp 上的安全应用与 CI 版本契约；实际 Kotlin 行为由上游 JVM 测试运行。"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".github" / "android"))

from patch_maafwapp import OVERLAYS, PATCHES, apply_patches, patched_text

spec = importlib.util.spec_from_file_location("mine_apk_version", ROOT / "tools/ci/mine_apk_version.py")
version_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(version_module)

PINNED_MAAFWAPP = ROOT / "build-android" / "MaaFwApp"


class PatchSafetyTest(unittest.TestCase):
    """补丁集里有按顺序链式扩展的条目（新补丁锚在上一条刚插入的文本上），
    所以不能再用「把各锚点拼成合成桩并二次应用」来验证幂等。真正要守住的是：
    对固定版本源码一次应用成功；锚点漂移、覆盖冲突这类不安全情况必须在落盘前
    失败，整棵树保持原样。
    """

    def setUp(self):
        if not (PINNED_MAAFWAPP / "app").is_dir():
            self.skipTest("固定版本 MaaFwApp 源码未检出（build-android/MaaFwApp）")
        temporary_root = ROOT / "build-debug" / "android-patch-tests"
        temporary_root.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "MaaFwApp"
        shutil.copytree(
            PINNED_MAAFWAPP,
            self.root,
            ignore=shutil.ignore_patterns(
                ".git", ".gitmodules", ".maa-cache", ".maafw", "build", ".gradle"
            ),
        )

    def snapshot(self):
        return {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob("*") if path.is_file()}

    def test_applies_to_pinned_source_and_installs_tracked_kotlin_tests(self):
        self.assertGreater(apply_patches(self.root), 0)
        tests = [source for source in OVERLAYS.rglob("*Test.kt") if source.is_file()]
        self.assertGreaterEqual(len(tests), 2)
        for source in tests:
            actual = (self.root / source.relative_to(OVERLAYS)).read_bytes()
            # The patch writer deliberately emits LF, even when a Windows
            # checkout has CRLF overlays. Compare the normalized full content.
            self.assertEqual(source.read_text(encoding="utf-8").encode("utf-8"), actual)
            self.assertFalse(actual.startswith(b"\xef\xbb\xbf"))
            self.assertTrue(actual.endswith(b"\n"))

    def test_reapplying_never_writes_a_partial_patch(self):
        self.assertGreater(apply_patches(self.root), 0)
        before = self.snapshot()
        try:
            changed = apply_patches(self.root)
        except ValueError:
            self.assertEqual(before, self.snapshot())
        else:
            self.assertEqual(0, changed)
            self.assertEqual(before, self.snapshot())

    def test_late_anchor_drift_does_not_modify_earlier_files(self):
        target = None
        for path, old, _ in reversed(PATCHES):
            candidate = self.root / path
            if not candidate.is_file():
                continue
            text = candidate.read_text(encoding="utf-8")
            if text.count(old) == 1:
                candidate.write_text(text.replace(old, "upstream drift"), encoding="utf-8")
                target = candidate
                break
        self.assertIsNotNone(target, "没有可用于漂移测试的晚段补丁锚点")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "无法安全补丁"):
            apply_patches(self.root)
        self.assertEqual(before, self.snapshot())

    def test_overlay_conflict_does_not_apply_partial_patch(self):
        patched_paths = {path for path, _, _ in PATCHES}
        source = next(
            path
            for path in sorted(OVERLAYS.rglob("*"))
            if path.is_file() and path.relative_to(OVERLAYS).as_posix() not in patched_paths
        )
        target = self.root / source.relative_to(OVERLAYS)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("unexpected upstream file", encoding="utf-8")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "已有不同内容"):
            apply_patches(self.root)
        self.assertEqual(before, self.snapshot())

class AnchorSafetyTest(unittest.TestCase):
    """纯函数契约，不依赖固定版本源码是否检出。"""

    def test_duplicate_and_mixed_anchors_are_rejected(self):
        for _, old, new in PATCHES:
            for text in (old + old, new + new, old + new):
                with self.subTest(old=old[:60], text=text[:60]), self.assertRaises(ValueError):
                    patched_text(text, "test.kt", old, new)


class MineVersionTest(unittest.TestCase):
    def test_commit_count_is_numeric_and_rerun_is_stable(self):
        self.assertEqual("v3.12.5-iqoo.2185", version_module.mine_version(["v3.12.5"], 2185))
        self.assertEqual("v3.12.5-iqoo.2186", version_module.mine_version(["v3.12.5"], 2186))
        self.assertEqual("v3.12.5-iqoo.2185", version_module.mine_version(["v3.12.5"], 2185))

    def test_upstream_progress_and_numeric_version_sort(self):
        tags = ["v3.9.99", "v3.12.5", "v3.12.6", "mine-v99.0.0-iqoo.9999", "v4.0.0-beta.1"]
        self.assertEqual("v3.12.6-iqoo.2190", version_module.mine_version(tags, 2190))

    def test_missing_stable_baseline_and_invalid_count_fail_explicitly(self):
        for tags, count in (([], 2185), (["v3.12.6-beta.1"], 2185), (["v03.12.5"], 2185), (["v3.12.5"], 0)):
            with self.subTest(tags=tags), self.assertRaises(ValueError):
                version_module.mine_version(tags, count)

    def test_apk_metadata_must_match_package_name_version_and_commit_count(self):
        expected = "3.12.6-iqoo.2185"
        metadata = {"applicationId": "com.overflow65537.maafw.punish.iqoo16", "elements": [{"versionName": expected, "versionCode": 2185}]}
        version_module.check_metadata(metadata, expected, 2185)
        for invalid in (
            {**metadata, "applicationId": "other.package"},
            {**metadata, "elements": [{"versionName": "cb3acf9c", "versionCode": 2185}]},
            {**metadata, "elements": [{"versionName": expected, "versionCode": 2184}]},
            {**metadata, "elements": []},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                version_module.check_metadata(invalid, expected, 2185)

    def test_apk_badging_checks_actual_manifest_and_rejects_hash_version(self):
        expected = "3.12.6-iqoo.2185"
        good = "package: name='com.overflow65537.maafw.punish.iqoo16' versionCode='2185' versionName='3.12.6-iqoo.2185' platformBuildVersionName='16'\napplication-label:'MAA Punish iqoo16'\napplication-label-zh-CN:'MAA Punish iqoo16'"
        version_module.check_badging(good, expected, 2185)
        for invalid in ("invalid", good.replace(expected, "cb3acf9c"), good.replace("2185'", "2184'"), good.replace("punish.iqoo16", "punish"), good.replace(" iqoo16", ""), good.replace("application-label-zh-CN:'MAA Punish iqoo16'", "application-label-zh-CN:'MAA Punish'")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                version_module.check_badging(invalid, expected, 2185)

    def test_nonstandalone_build_can_keep_its_original_identity_explicitly(self):
        version = "3.12.6-iqoo.2185"
        metadata = {"applicationId": "com.overflow65537.maafw.punish", "elements": [{"versionName": version, "versionCode": 2185}]}
        version_module.check_metadata(metadata, version, 2185, "com.overflow65537.maafw.punish")
        badging = "package: name='com.overflow65537.maafw.punish' versionCode='2185' versionName='3.12.6-iqoo.2185'\napplication-label:'MAA Punish'"
        version_module.check_badging(badging, version, 2185, "com.overflow65537.maafw.punish", "MAA Punish")
        with self.assertRaises(ValueError):
            version_module.check_metadata(metadata, version, 2185)

    def test_signer_output_accepts_numbered_and_sdk_range_certificates(self):
        digest = "a" * 64
        for prefix in (
            "Signer #1",
            "V2 Signer:",
            "V3 Signer:",
            "Signer (minSdkVersion=28, maxSdkVersion=2147483647)",
            "Signer (minSdkVersion=33 (dev release=true), maxSdkVersion=2147483647)",
            "Signer (minSdkVersion=28, maxSdkVersion=32) #1",
        ):
            output = f"{prefix} certificate SHA-256 digest: {digest.upper()}\n"
            with self.subTest(prefix=prefix):
                self.assertEqual(digest, version_module.check_signer_output(output, digest))
        repeated = (
            f"Signer (minSdkVersion=28, maxSdkVersion=32) certificate SHA-256 digest: {digest}\n"
            f"Signer (minSdkVersion=33, maxSdkVersion=2147483647) certificate SHA-256 digest: {digest}\n"
            f"Signer #1 public key SHA-256 digest: {'b' * 64}\n"
            f"Source Stamp Signer certificate SHA-256 digest: {'b' * 64}\n"
        )
        self.assertEqual(digest, version_module.check_signer_output(repeated, digest))

    def test_signer_output_rejects_missing_malformed_other_or_multiple_certificates(self):
        digest = "a" * 64
        good = f"Signer #1 certificate SHA-256 digest: {digest}\n"
        for output in (
            "",
            f"Signer #1 public key SHA-256 digest: {digest}\n",
            good.replace(digest, "b" * 64),
            good + f"Signer #2 certificate SHA-256 digest: {'b' * 64}\n",
            good + "Signer #2 certificate SHA-256 digest: malformed\n",
            good + f"Signer unknown certificate SHA-256 digest: {digest}\n",
            good + f"V2 Signer: certificate SHA-256 digest: {'b' * 64}\n",
            good + f"V2 Signer #2: certificate SHA-256 digest: {digest}\n",
        ):
            with self.subTest(output=output), self.assertRaises(ValueError):
                version_module.check_signer_output(output, digest)

    def test_actual_ci_v2_signer_output(self):
        digest = "a4eb8265896986293c8a746324c9ed25a79af0aee81e3ef77f249f31037db9a6"
        output = (
            "V2 Signer: certificate DN: CN=MAA Punish iQOO16, OU=Android, O=nivranic, C=CN\n"
            f"V2 Signer: certificate SHA-256 digest: {digest}\n"
            "V2 Signer: certificate SHA-1 digest: 6e44016c5ad1f1ba3f8d31ddc51a5d375b732328\n"
            "V2 Signer: certificate MD5 digest: 12dd299192472789ab41aac1e0a31004\n"
        )
        self.assertEqual(digest, version_module.check_signer_output(output, digest))


if __name__ == "__main__":
    unittest.main()
