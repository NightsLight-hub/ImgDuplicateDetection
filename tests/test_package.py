import img_copy_detector
from img_copy_detector.main import main


def test_package_exposes_version() -> None:
    assert img_copy_detector.__version__
    assert callable(main)
