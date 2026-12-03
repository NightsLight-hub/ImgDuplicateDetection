"""Pages, polling, and downloads for the single homepage."""

from __future__ import annotations

import secrets
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from img_copy_detector.config import Settings
from img_copy_detector.run.current import BadRequest, Conflict, NotReady, RunManager
from img_copy_detector.web.security import authorize_write

_STATIC = Path(__file__).resolve().parent.parent / "static"


def create_app(settings: Settings) -> FastAPI:
    manager = RunManager(settings)
    app = FastAPI(title="ImgCopyDetector", docs_url=None, redoc_url=None)
    app.state.settings = settings
    app.state.manager = manager
    app.state.session_token = secrets.token_urlsafe(24)
    if _STATIC.is_dir():
        app.mount("/static", StaticFiles(directory=_STATIC), name="static")

    @app.get("/", response_class=HTMLResponse)
    def home_page() -> HTMLResponse:
        html = (_STATIC / "index.html").read_text(encoding="utf-8")
        html = html.replace("__SESSION_TOKEN__", app.state.session_token)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    @app.get("/api/home")
    def api_home() -> dict:
        return {"run": manager.snapshot()}

    @app.post("/api/run", status_code=202)
    async def api_run(
        request: Request,
        files: list[UploadFile] = File(...),
        request_token: str = Form(...),
        channel: str = Form("gray"),
        min_display_ratio: float | None = Form(None),
    ) -> dict:
        authorize_write(request, app.state.session_token)
        if channel not in {"gray", "green"}:
            raise HTTPException(status_code=400, detail="通道参数无效")
        if min_display_ratio is not None and not 0 <= min_display_ratio <= 1:
            raise HTTPException(status_code=400, detail="展示阈值无效")
        uploads: list[tuple[str, bytes]] = []
        for item in files:
            payload = await item.read()
            uploads.append((item.filename or "image.png", payload))
        if len(uploads) < 2:
            raise HTTPException(status_code=400, detail="至少需要两张有效图片")
        params = settings.detect_params(channel=channel, min_display_ratio=min_display_ratio)
        try:
            run = manager.start(uploads, request_token, params)
        except Conflict as exc:
            raise HTTPException(
                status_code=409,
                detail={"message": "已有检测正在进行", "run_id": exc.run_id},
            ) from exc
        except BadRequest as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail={"message": exc.message, "rejected": exc.rejected},
            ) from exc
        return {
            "run_id": run.run_id,
            "pair_total": run.pair_total,
            "image_count": run.image_count,
            "rejected": run.rejected,
        }

    @app.get("/api/results")
    def api_results(
        run_id: str,
        offset: int = 0,
        limit: int = 24,
        q: str = "",
        min_ratio: float | None = None,
        tier: str = "",
    ) -> dict:
        if limit < 1 or limit > 100 or offset < 0:
            raise HTTPException(status_code=400, detail="分页参数无效")
        if min_ratio is not None and not 0 <= min_ratio <= 1:
            raise HTTPException(status_code=400, detail="展示阈值无效")
        payload = manager.results(
            run_id,
            query=q.strip(),
            min_ratio=min_ratio,
            tier=tier,
            offset=offset,
            limit=limit,
        )
        if payload is None:
            raise HTTPException(status_code=404, detail="没有这批结果")
        return payload

    @app.get("/download/{run_id}/{file_id}")
    def download(run_id: str, file_id: str, disposition: str = "inline") -> FileResponse:
        try:
            path = manager.resolve(run_id, file_id)
        except NotReady as exc:
            raise HTTPException(status_code=409, detail="结果包还在整理") from exc
        if path is None:
            raise HTTPException(status_code=404, detail="没有这个文件")
        kind = "attachment" if disposition == "attachment" else "inline"
        media = "application/zip" if path.suffix == ".zip" else "image/png"
        return FileResponse(path, media_type=media, content_disposition_type=kind, filename=path.name)

    return app
