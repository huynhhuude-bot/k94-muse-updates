from pathlib import Path


def test_core_paths_and_version():
    import hhd_core

    assert hhd_core.APP_DIR.is_dir()
    assert hhd_core.DATA_DIR.is_dir()
    assert hhd_core.parse_semver_tuple("4.6.2") == (4, 6, 2)
    assert hhd_core.get_app_version()


def test_source_files_exist():
    root = Path(__file__).resolve().parents[1]
    for name in ("hhd_main.py", "hhd_extensions.py", "hhd_muse_driver.py", "hhd_voice_slide.py"):
        assert (root / name).is_file()
