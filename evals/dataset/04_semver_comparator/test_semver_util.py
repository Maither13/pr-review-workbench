from semver_util import compare_semver


def test_numeric_comparison_not_lexicographic():
    assert compare_semver("1.10.0", "1.2.0") == 1
    assert compare_semver("2.0.0", "10.0.0") == -1


def test_prerelease_precedence_and_build_metadata():
    assert compare_semver("1.0.0-alpha", "1.0.0") == -1
    assert compare_semver("1.0.0", "1.0.0-rc.1") == 1
    assert compare_semver("1.0.0-alpha.2", "1.0.0-alpha.10") == -1
    assert compare_semver("1.0.0+build.1", "1.0.0+build.99") == 0
