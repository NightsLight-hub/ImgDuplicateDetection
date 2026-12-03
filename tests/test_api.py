import io
import threading
import zipfile
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from PIL import Image

from img_copy_detector.config import Settings
from img_copy_detector.run.store import atomic_write_json
from img_copy_detector.web.app import create_app
from tests.synthetic import magnified_pair, png_bytes, textured


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(data_root=tmp_path, open_browser=False)
    app = create_app(settings)
    return TestClient(app)


def _headers(client: TestClient) -> dict[str, str]:
    return {"X-Session-Token": client.app.state.session_token}


def _post(client: TestClient, files: list[tuple[str, bytes]], token: str = "token-1"):
    payload = [("files", (name, io.BytesIO(data), "image/png")) for name, data in files]
    return client.post(
        "/api/run",
        data={"request_token": token, "channel": "gray", "min_display_ratio": "0.01"},
        files=payload,
        headers=_headers(client),
    )


def _wait(client: TestClient) -> dict:
    thread = client.app.state.manager.thread
    if thread is not None:
        thread.join(20)
    home = client.get("/api/home").json()["run"]
    assert home["status"] in {"completed", "failed", "interrupted"}
    return home


def test_magnified_pair_exports_red_boxes_and_zip(tmp_path: Path) -> None:
    base, other, _, _ = magnified_pair()
    client = _client(tmp_path)
    response = _post(
        client,
        [("图一.png", png_bytes(base)), ("局部放大.png", png_bytes(other))],
    )
    assert response.status_code == 202
    home = _wait(client)
    assert home["status"] == "completed"
    assert home["pair_total"] == 1
    assert home["hit_count"] >= 1
    assert home["zip_ready"] is True
    results = client.get("/api/results", params={"run_id": home["run_id"]}).json()
    item = next(entry for entry in results["items"] if entry["algorithm"] == "similarity-ransac-v1")
    assert "放大" in item["transform_label"]
    mirror = next(entry for entry in results["items"] if entry["algorithm"] == "mirror")
    assert mirror["found"] is False
    assert mirror["transform_label"] == "未发现镜像"
    assert item["filename_a"] == "图一.png"
    overview = client.get(item["overview"])
    assert overview.status_code == 200
    assert overview.headers["content-type"].startswith("image/png")
    bundle = client.get(f"/download/{home['run_id']}/bundle")
    assert bundle.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(bundle.content))
    names = set(archive.namelist())
    assert "results.csv" in names
    assert "results.json" in names
    assert "manifest.json" in names
    assert any(name.startswith("overview/") for name in names)
    csv_text = archive.read("results.csv").decode("utf-8")
    assert "图一.png" in csv_text
    assert "局部放大.png" in csv_text
    missing = client.get(f"/download/{home['run_id']}/../state.json")
    assert missing.status_code == 404
    escaped = client.get(f"/download/{home['run_id']}/%2e%2e")
    assert escaped.status_code == 404


def test_same_filename_and_corrupt_file(tmp_path: Path) -> None:
    left = textured(80, 60, 2)
    right = textured(80, 60, 4)
    client = _client(tmp_path)
    response = _post(
        client,
        [("同名.png", png_bytes(left)), ("坏图.jpg", b"not-a-jpeg"), ("同名.png", png_bytes(right))],
        token="batch-a",
    )
    assert response.status_code == 202
    assert response.json()["rejected"][0]["reason"] == "无法解码"
    home = _wait(client)
    assert home["pair_total"] == 1
    manifest = next(Path(tmp_path).glob("runs/*/manifest.json")).read_text(encoding="utf-8")
    assert manifest.count('"filename": "同名.png"') == 2


def test_rejects_single_valid_image_and_cross_site_post(tmp_path: Path) -> None:
    client = _client(tmp_path)
    alone = _post(client, [("only.png", png_bytes(textured(32, 32, 1)))])
    assert alone.status_code == 400
    denied = client.post(
        "/api/run",
        data={"request_token": "x"},
        files=[("files", ("a.png", io.BytesIO(png_bytes(textured(32, 32, 1))), "image/png"))],
        headers={"Origin": "https://evil.example"},
    )
    assert denied.status_code == 403


def test_only_one_run_at_a_time(tmp_path: Path, monkeypatch) -> None:
    started = threading.Event()
    release = threading.Event()

    def blocked(*_args, **_kwargs):
        started.set()
        release.wait(5)
        return None

    monkeypatch.setattr("img_copy_detector.run.worker.match_features", blocked)
    client = _client(tmp_path)
    first = _post(
        client,
        [("a.png", png_bytes(textured(64, 48, 1))), ("b.png", png_bytes(textured(64, 48, 2)))],
        token="one",
    )
    assert first.status_code == 202
    assert started.wait(5)
    second = _post(
        client,
        [("c.png", png_bytes(textured(64, 48, 3))), ("d.png", png_bytes(textured(64, 48, 4)))],
        token="two",
    )
    assert second.status_code == 409
    assert second.json()["detail"]["run_id"] == first.json()["run_id"]
    replay = _post(
        client,
        [("a.png", png_bytes(textured(64, 48, 1))), ("b.png", png_bytes(textured(64, 48, 2)))],
        token="one",
    )
    assert replay.status_code == 409
    assert len(list((tmp_path / "runs").iterdir())) == 1
    release.set()
    _wait(client)


def test_five_images_make_ten_pairs(tmp_path: Path) -> None:
    client = _client(tmp_path)
    files = [(f"{index}.png", png_bytes(np.full((24, 24, 3), index * 20, dtype=np.uint8))) for index in range(5)]
    response = _post(client, files, token="five")
    assert response.status_code == 202
    home = _wait(client)
    assert home["pair_total"] == 10
    assert home["pair_done"] == 10
    assert home["status"] == "completed"


def test_restart_marks_run_interrupted(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "20260101T000000-abcd1234"
    (run_dir / "thumbnails").mkdir(parents=True)
    Image.new("RGB", (4, 4), (1, 2, 3)).save(run_dir / "thumbnails" / "img_x.png")
    atomic_write_json(
        run_dir / "state.json",
        {
            "run_id": "20260101T000000-abcd1234",
            "status": "running",
            "phase": "pairs",
            "params": {"image_count": 2, "min_display_ratio": 0.01},
            "image_count": 2,
            "rejected": [],
            "pair_total": 1,
            "pair_done": 0,
            "hit_count": 0,
            "failed_count": 0,
            "error_summary": "",
            "started_at": "2026-01-01T00:00:00",
            "finished_at": None,
            "zip_ready": False,
        },
    )
    atomic_write_json(run_dir / "results.json", {"results": [], "failed": []})
    atomic_write_json(
        run_dir / "manifest.json",
        {"files": {"thumb_img_x": "thumbnails/img_x.png"}, "rejected": []},
    )
    client = _client(tmp_path)
    home = client.get("/api/home").json()["run"]
    assert home["status"] == "interrupted"
    assert home["error_summary"] == "上次检测已中断"
    preview = client.get("/download/20260101T000000-abcd1234/thumb_img_x")
    assert preview.status_code == 200
    missing = client.get("/download/20260101T000000-abcd1234/not-there")
    assert missing.status_code == 404
    early_zip = client.get("/download/20260101T000000-abcd1234/bundle")
    assert early_zip.status_code == 409


def test_identical_files_are_full_duplicates(tmp_path: Path) -> None:
    picture = png_bytes(textured(96, 72, 5))
    client = _client(tmp_path)
    response = _post(client, [("a.png", picture), ("b.png", picture)], token="same")
    assert response.status_code == 202
    home = _wait(client)
    item = client.get("/api/results", params={"run_id": home["run_id"], "min_ratio": 0}).json()["items"][0]
    assert item["transform"] == "identity"
    assert item["ratio_a"] == 1
    assert item["ratio_b"] == 1


def test_mirror_pair_is_its_own_row(tmp_path: Path) -> None:
    base = textured(640, 480, 4)
    x0, y0, side = 70, 50, 220
    other = textured(640, 480, 12)
    ox, oy = 280, 150
    other[oy : oy + side, ox : ox + side] = cv2.flip(base[y0 : y0 + side, x0 : x0 + side], 1)
    client = _client(tmp_path)
    response = _post(client, [("图一.png", png_bytes(base)), ("镜像.png", png_bytes(other))], token="mirror")
    assert response.status_code == 202
    home = _wait(client)
    items = client.get("/api/results", params={"run_id": home["run_id"], "min_ratio": 0}).json()["items"]
    mirrors = [item for item in items if item["algorithm"] == "mirror"]
    assert len(mirrors) == 1
    assert mirrors[0]["algorithm_label"] == "镜像"
    assert mirrors[0]["mirror"] == "horizontal"
    assert client.get(mirrors[0]["overview"]).status_code == 200
