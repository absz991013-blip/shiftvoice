"""Flask server for the ShiftVoice 2.0 prototype.

Run:
    python -m server.app            (from prototype/)
    PORT=8787 python -m server.app

The API key stays in this process (NEBIUS_API_KEY); the browser never sees it.
"""
from __future__ import annotations

import base64
import logging
import os
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from .config import Settings
from .nebius_client import NebiusBudgetExceeded, NebiusError
from .pipeline import Service, ServiceError

log = logging.getLogger("shiftvoice")


def _sniff_mime(data: bytes, fallback: str = "") -> str:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    fb = (fallback or "").lower()
    if fb in ("image/jpeg", "image/jpg"):
        return "image/jpeg"
    if fb in ("image/png", "image/webp"):
        return fb
    return "application/octet-stream"


def create_app(service: Service | None = None, settings: Settings | None = None) -> Flask:
    settings = settings or (service.settings if service else Settings())
    service = service or Service(settings)
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = max(8 * 1024 * 1024, settings.max_image_bytes * 2)
    app.config["SERVICE"] = service

    @app.get("/")
    def index():
        return send_from_directory(str(settings.web_dir), "index.html")

    @app.get("/favicon.ico")
    def favicon():
        return ("", 204)

    @app.get("/<path:filename>")
    def web_asset(filename: str):
        """Serve the console's own static files (styles.css, app.js) from web/."""
        if filename.startswith("api/"):
            return jsonify({"error": "not_found", "message": "no such endpoint"}), 404
        web_dir = Path(settings.web_dir).resolve()
        target = (web_dir / filename).resolve()
        if not str(target).startswith(str(web_dir) + os.sep) and target != web_dir:
            return jsonify({"error": "not_found", "message": "no such file"}), 404
        if target.is_file():
            return send_from_directory(str(web_dir), filename)
        return jsonify({"error": "not_found", "message": "no such file"}), 404

    @app.get("/api/health")
    def health():
        return jsonify(service.health())

    @app.get("/api/models")
    def models():
        return jsonify({"mode": service.mode, "models": service._models_info()})

    @app.get("/api/logs")
    def logs():
        return jsonify({"rows": service.store.list_rows()[-20:]})

    @app.get("/api/sample-image")
    def sample_image():
        path = Path(settings.fixtures_dir)
        for name in ("sample_log_shift_b.jpg", "sample_log_shift_b.png"):
            if (path / name).exists():
                return send_from_directory(str(path), name)
        return jsonify({"error": "no_sample_image"}), 404

    @app.post("/api/ask")
    def ask():
        payload = request.get_json(silent=True) or {}
        question = payload.get("question")
        if not isinstance(question, str):
            raise ServiceError("bad_payload", "JSON body with a 'question' string is required", 400)
        return jsonify(service.ask(question))

    @app.post("/api/lens/extract")
    def lens_extract():
        context: dict = {}
        image_bytes: bytes | None = None
        mime = ""
        if request.files.get("image"):
            f = request.files["image"]
            image_bytes = f.read()
            mime = _sniff_mime(image_bytes, f.mimetype or "")
            for k in ("station", "shift", "note", "sample"):
                v = request.form.get(k)
                if v:
                    context[k] = v[:200]
        else:
            payload = request.get_json(silent=True) or {}
            b64 = payload.get("image_base64")
            if isinstance(b64, str) and b64:
                if "," in b64 and b64.strip().startswith("data:"):
                    head, b64 = b64.split(",", 1)
                    mime = head[5:].split(";")[0] or mime
                try:
                    image_bytes = base64.b64decode(b64, validate=True)
                except Exception:
                    raise ServiceError("bad_base64", "image_base64 is not valid base64", 400)
                if not mime:
                    mime = _sniff_mime(image_bytes)
            for k in ("station", "shift", "note", "sample"):
                if isinstance(payload.get(k), str):
                    context[k] = payload[k][:200]
        if not image_bytes:
            raise ServiceError("missing_image", "image file or image_base64 is required", 400)
        return jsonify(service.extract_log(image_bytes, mime, context))

    @app.post("/api/log/draft")
    def log_draft():
        payload = request.get_json(silent=True) or {}
        extraction = payload.get("extraction")
        if not isinstance(extraction, dict):
            raise ServiceError("bad_payload", "JSON body with 'extraction' object is required", 400)
        return jsonify(service.draft_log(extraction))

    @app.post("/api/log/approve")
    def log_approve():
        payload = request.get_json(silent=True) or {}
        return jsonify(service.approve_log(payload))

    @app.post("/api/handover/brief")
    def handover_brief():
        payload = request.get_json(silent=True) or {}
        return jsonify(service.handover_brief(payload.get("items")))

    @app.errorhandler(ServiceError)
    def handle_service_error(err: ServiceError):
        return jsonify({"error": err.code, "message": err.message, "detail": err.detail}), err.status

    @app.errorhandler(NebiusBudgetExceeded)
    def handle_budget(err: NebiusBudgetExceeded):
        return jsonify({"error": err.code, "message": str(err), "spent": err.spent, "cap": err.cap}), 402

    @app.errorhandler(NebiusError)
    def handle_nebius(err: NebiusError):
        log.warning("Nebius API error: %s", err)
        return jsonify({"error": err.code, "message": str(err), "status": err.status}), 502

    @app.errorhandler(413)
    def handle_too_large(_err):
        return jsonify({"error": "image_too_large", "message": "upload is too large"}), 413

    @app.errorhandler(404)
    def handle_not_found(_err):
        return jsonify({"error": "not_found", "message": "no such endpoint"}), 404

    @app.errorhandler(405)
    def handle_method(_err):
        return jsonify({"error": "method_not_allowed", "message": "method not allowed"}), 405

    @app.errorhandler(Exception)
    def handle_unexpected(err: Exception):
        log.exception("Unhandled error: %s", err)
        return jsonify({"error": "server_error", "message": "unexpected server error"}), 500

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()
    service = Service(settings)
    app = create_app(service=service, settings=settings)
    port = int(os.environ.get("PORT", "8787"))
    print(f"ShiftVoice 2.0 prototype · mode={service.mode} · http://127.0.0.1:{port}")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=port, debug=False)


if __name__ == "__main__":
    main()
