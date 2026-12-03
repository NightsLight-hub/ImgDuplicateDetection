from pathlib import Path

from img_copy_detector.config import default_data_root, load_settings
from img_copy_detector.main import pick_port


def test_config_file_and_env(tmp_path, monkeypatch) -> None:
    config = tmp_path / "config.toml"
    config.write_text(
        "\n".join(
            [
                'host = "127.0.0.1"',
                "port = 8765",
                "open_browser = false",
                'data_root = "/tmp/ignored"',
                "",
                "[limits]",
                "max_files = 12",
                "max_file_bytes = 1000",
                "max_pixels = 2000",
                "max_detect_edge = 800",
                "",
                "[detect]",
                'channel = "green"',
                "min_display_ratio = 0.2",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("IMG_COPY_CONFIG", str(config))
    monkeypatch.setenv("IMG_COPY_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("IMG_COPY_HOST", "127.0.0.1")
    monkeypatch.setenv("IMG_COPY_PORT", "0")
    monkeypatch.setenv("IMG_COPY_OPEN_BROWSER", "0")
    settings = load_settings()
    assert settings.port == 0
    assert settings.open_browser is False
    assert settings.max_files == 12
    assert settings.channel == "green"
    assert settings.min_display_ratio == 0.2
    assert settings.data_root == tmp_path / "data"
    assert pick_port(settings.host, 0) > 0


def test_windows_data_root(monkeypatch) -> None:
    monkeypatch.setattr("img_copy_detector.config.sys.platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\me\AppData\Local")
    assert default_data_root() == Path(r"C:\Users\me\AppData\Local") / "ImgCopyDetector"


def test_main_binds_without_opening_a_browser(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("IMG_COPY_DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("IMG_COPY_PORT", "0")
    monkeypatch.setenv("IMG_COPY_OPEN_BROWSER", "0")
    monkeypatch.delenv("IMG_COPY_CONFIG", raising=False)
    monkeypatch.setattr("img_copy_detector.main.uvicorn.run", lambda *args, **kwargs: None)
    from img_copy_detector.main import main

    main()
    assert "操作台: http://127.0.0.1:" in capsys.readouterr().out
