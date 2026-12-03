import img_copy_detector
from img_copy_detector.main import main


def test_package_exposes_version() -> None:
    assert img_copy_detector.__version__
    assert callable(main)


def test_bundle_paths_point_at_real_files() -> None:
    from img_copy_detector.paths import font_file, static_dir

    assert (static_dir() / "index.html").is_file()
    assert font_file().is_file()
