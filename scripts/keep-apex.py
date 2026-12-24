#!/usr/bin/env python3

import os
import re
from pathlib import Path


def fail(message: str) -> None:
    raise SystemExit(f"[keep-apex] ERROR: {message}")


def patch_defs() -> None:
    path = Path("src/defs.rs")

    if not path.exists():
        fail("src/defs.rs not found; upstream layout may have changed")

    text = path.read_text(encoding="utf-8")

    pattern = re.compile(
        r'(pub const MANAGED_PARTITIONS:\s*&\[&str\]\s*=\s*&\[\n)'
        r'(.*?)'
        r'(\n\];)',
        re.S,
    )

    match = pattern.search(text)

    if not match:
        fail("MANAGED_PARTITIONS block not found in src/defs.rs")

    body = match.group(2)

    if '"apex"' not in body:
        vendor = '    "vendor",'

        if vendor not in body:
            fail('"vendor" entry not found in MANAGED_PARTITIONS')

        body = body.replace(
            vendor,
            vendor + '\n    "apex",',
            1,
        )

    new_block = match.group(1) + body + match.group(3)

    text = (
        text[:match.start()]
        + new_block
        + text[match.end():]
    )

    # 删除官方关于主动排除 /apex 的注释
    text = text.replace(
        "/// `/apex` is intentionally excluded because apexd owns its activation tree.\n",
        "",
    )

    # 如果当前上游仍然存在该测试，则同步调整测试逻辑
    text = text.replace(
        "fn apex_is_excluded_from_managed_partition_policy()",
        "fn apex_is_included_in_managed_partition_policy()",
    )

    text = text.replace(
        'assert!(!MANAGED_PARTITIONS.contains(&"apex"));',
        'assert!(MANAGED_PARTITIONS.contains(&"apex"));',
    )

    path.write_text(text, encoding="utf-8")


def patch_partition_layout() -> None:
    """Allow apexd's dedicated /apex mount alongside /system/apex."""

    path = Path("src/framework/scan/partitions/mod.rs")

    if not path.exists():
        fail(
            "src/framework/scan/partitions/mod.rs not found; "
            "upstream partition layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    if "// keep-apex: /apex is apexd's dedicated activation tree" in text:
        return

    old = '''            if (a.dev, a.ino) != (b.dev, b.ino) {
                return Err(Error::msg(
                    "candidate paths expose different directory trees",
                ));
            }
'''

    new = '''            if (a.dev, a.ino) != (b.dev, b.ino) {
                // keep-apex: /apex is apexd's dedicated activation tree, not
                // an alias of the static /system/apex package directory.
                if name == "apex"
                    && a.canonical == top
                    && visible_mount(snapshot, a)
                        .is_some_and(|mount| mount.mount_point == a.canonical)
                {
                    return Ok(a.clone());
                }
                return Err(Error::msg(
                    "candidate paths expose different directory trees",
                ));
            }
'''

    if text.count(old) != 1:
        fail(
            "partition candidate comparison not found exactly once "
            "in src/framework/scan/partitions/mod.rs"
        )

    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def patch_partition_tests() -> None:
    """Add a regression test for apex's tmpfs activation root."""

    path = Path("src/framework/scan/partitions/tests.rs")

    if not path.exists():
        fail(
            "src/framework/scan/partitions/tests.rs not found; "
            "upstream partition layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    if "fn apex_activation_mount_is_not_a_system_alias()" in text:
        return

    anchor = '''#[cfg(any(target_os = "linux", target_os = "android"))]
#[test]
fn captured_root_identity_matches_the_visible_mount() {'''

    test = '''#[test]
fn apex_activation_mount_is_not_a_system_alias() {
    let mut s = snapshot();
    s.mounts.push(mount("/apex", "/", 7));
    s.paths.insert("/apex".into(), evidence("/apex", 42, 7));
    s.paths
        .insert("/system/apex".into(), evidence("/system/apex", 43, 1));

    let l = discover_layout(&s, &["apex".into()], &[]);

    assert!(l.errors.is_empty(), "{:?}", l.errors);
    assert_eq!(l.roots.get("apex"), Some(&PathBuf::from("/apex")));
    assert_eq!(
        l.map_target("apex/com.android.conscrypt/cacerts/5aedb50f.0")
            .unwrap(),
        (
            "apex".into(),
            PathBuf::from("/apex/com.android.conscrypt/cacerts/5aedb50f.0")
        )
    );
}

'''

    if text.count(anchor) != 1:
        fail(
            "partition test insertion point not found exactly once "
            "in src/framework/scan/partitions/tests.rs"
        )

    path.write_text(text.replace(anchor, test + anchor, 1), encoding="utf-8")


def patch_metainstall() -> None:
    path = Path("module/metainstall.sh")

    if not path.exists():
        fail(
            "module/metainstall.sh not found; "
            "upstream layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    pattern = re.compile(
        r'^MANAGED_PARTITIONS="([^"]*)"$',
        re.M,
    )

    match = pattern.search(text)

    if not match:
        fail(
            "MANAGED_PARTITIONS not found "
            "in module/metainstall.sh"
        )

    partitions = match.group(1).split()

    if "apex" not in partitions:
        try:
            vendor_index = partitions.index("vendor")
        except ValueError:
            fail(
                '"vendor" not found in '
                "metainstall MANAGED_PARTITIONS"
            )

        partitions.insert(vendor_index + 1, "apex")

    replacement = (
        'MANAGED_PARTITIONS="'
        + " ".join(partitions)
        + '"'
    )

    text = (
        text[:match.start()]
        + replacement
        + text[match.end():]
    )

    path.write_text(text, encoding="utf-8")


def patch_update_url() -> None:
    """
    将模块自己的 updateJson 从官方地址
    改为本仓库 main/update.json。
    """

    repository = os.environ.get("GITHUB_REPOSITORY")

    if not repository:
        fail("GITHUB_REPOSITORY is not set")

    path = Path("xtask/src/main.rs")

    if not path.exists():
        fail(
            "xtask/src/main.rs not found; "
            "upstream build layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    update_url = (
        "https://raw.githubusercontent.com/"
        f"{repository}/main/update.json"
    )

    pattern = re.compile(
        r'const UPDATE_JSON_URL:\s*&str\s*=\s*'
        r'\n\s*"[^"]+";'
    )

    replacement = (
        'const UPDATE_JSON_URL: &str =\n'
        f'    "{update_url}";'
    )

    new_text, count = pattern.subn(
        replacement,
        text,
        count=1,
    )

    if count != 1:
        fail(
            "UPDATE_JSON_URL definition not found; "
            "upstream xtask may have changed"
        )

    path.write_text(
        new_text,
        encoding="utf-8",
    )


def patch_xtask_version_code() -> None:
    """Give APEX revisions ordered version codes above their base release."""

    path = Path("xtask/src/main.rs")

    if not path.exists():
        fail(
            "xtask/src/main.rs not found; "
            "upstream build layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    if "// keep-apex: APEX revisions follow the base release" in text:
        return

    anchor = '''    let slot = match version.pre.is_empty() {
        true => FINAL_SLOT,
        false => candidate_slot(version)?,
    };
'''

    addition = '''    // keep-apex: APEX revisions follow the base release in the reserved gap
    // before the next numeric version's alpha candidates.
    if let Some(raw) = version.pre.as_str().strip_prefix("apex.") {
        let revision: u64 = raw
            .parse()
            .ok()
            .filter(|value| (1..=99).contains(value))
            .ok_or_else(|| anyhow::anyhow!("APEX build revision '{raw}' must be from 1 to 99"))?;
        return base
            .checked_mul(VERSION_STRIDE)
            .and_then(|value| value.checked_add(FINAL_SLOT))
            .and_then(|value| value.checked_add(revision))
            .context("version is too large to encode as versionCode");
    }

'''

    if text.count(anchor) != 1:
        fail(
            "versionCode slot calculation not found exactly once "
            "in xtask/src/main.rs"
        )

    path.write_text(text.replace(anchor, addition + anchor, 1), encoding="utf-8")


def patch_xtask_version_tests() -> None:
    """Pin APEX version codes to the gap before the next upstream release."""

    path = Path("xtask/src/main.rs")

    if not path.exists():
        fail(
            "xtask/src/main.rs not found; "
            "upstream build layout may have changed"
        )

    text = path.read_text(encoding="utf-8")

    if "fn apex_revisions_fill_the_gap_after_the_base_release()" in text:
        return

    anchor = '''    #[test]
    fn unsupported_pre_release_shapes_are_refused() {'''

    test = '''    #[test]
    fn apex_revisions_fill_the_gap_after_the_base_release() {
        let code = |tag: &str| ReleaseVersion::parse(tag).expect("tag").version_code;

        assert_eq!(code("v6.3.0"), 603_000_999);
        for revision in 1..=99 {
            let tag = format!("v6.3.0-apex.{revision}");
            assert_eq!(code(&tag), 603_000_999 + revision, "{tag}");
        }
        assert_eq!(code("v6.3.1-alpha.1"), 603_001_101);
        assert!(code("v6.3.0-apex.99") < code("v6.3.1-alpha.1"));
        assert_eq!(code("v6.3.1-apex.1"), 603_002_000);
    }

'''

    if text.count(anchor) != 1:
        fail(
            "xtask test insertion point not found exactly once "
            "in xtask/src/main.rs"
        )

    path.write_text(text.replace(anchor, test + anchor, 1), encoding="utf-8")


def verify() -> None:
    defs = Path("src/defs.rs").read_text(
        encoding="utf-8"
    )

    install = Path(
        "module/metainstall.sh"
    ).read_text(
        encoding="utf-8"
    )

    if '"apex"' not in defs:
        fail(
            "verification failed: "
            "apex missing from defs.rs"
        )

    match = re.search(
        r'^MANAGED_PARTITIONS="([^"]*)"$',
        install,
        re.M,
    )

    if not match:
        fail(
            "verification failed: "
            "metainstall partition list missing"
        )

    if "apex" not in match.group(1).split():
        fail(
            "verification failed: "
            "apex missing from metainstall.sh"
        )

    partition_layout = Path(
        "src/framework/scan/partitions/mod.rs"
    ).read_text(encoding="utf-8")

    if (
        "// keep-apex: /apex is apexd's dedicated activation tree"
        not in partition_layout
    ):
        fail(
            "verification failed: "
            "apex activation mount compatibility patch missing"
        )

    xtask = Path("xtask/src/main.rs").read_text(encoding="utf-8")

    if "// keep-apex: APEX revisions follow the base release" not in xtask:
        fail(
            "verification failed: "
            "APEX versionCode compatibility patch missing"
        )

    if "fn apex_revisions_fill_the_gap_after_the_base_release()" not in xtask:
        fail(
            "verification failed: "
            "APEX versionCode regression test missing"
        )

    print(
        "[keep-apex] /apex support "
        "successfully restored"
    )


def main() -> None:
    patch_defs()
    patch_partition_layout()
    patch_partition_tests()
    patch_metainstall()
    patch_update_url()
    patch_xtask_version_code()
    patch_xtask_version_tests()
    verify()


if __name__ == "__main__":
    main()
