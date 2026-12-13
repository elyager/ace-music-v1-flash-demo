#!/usr/bin/env python3
"""Minimal local web server wrapping audio.cpp Metal CLI for ACE Music V1 Flash."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import subprocess
import threading
import time
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = Path(__file__).resolve().parent
CLI_PATH = ROOT / "audio.cpp" / "build" / "macos-metal-release" / "bin" / "audiocpp_cli"
MODEL_PATH = ROOT / "models" / "ace-music-v1-flash-q4_0.gguf"
OUTPUTS_DIR = ROOT / "outputs"
HISTORY_PATH = OUTPUTS_DIR / "history.json"

OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

LOCK = threading.Lock()
JOBS: dict[str, dict] = {}
ACTIVE_JOB_ID: str | None = None
ACTIVE_PROC: subprocess.Popen | None = None


def load_history() -> list[dict]:
    if not HISTORY_PATH.exists():
        return []
    try:
        items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        return [i for i in items if (OUTPUTS_DIR / i["filename"]).exists()]
    except Exception:
        return []


def save_history(items: list[dict]) -> None:
    HISTORY_PATH.write_text(json.dumps(items[:30], indent=2), encoding="utf-8")


def run_generation_job(job_id: str, params: dict) -> None:
    global ACTIVE_JOB_ID, ACTIVE_PROC

    filename = f"ace_{time.strftime('%Y%m%d_%H%M%S')}_{job_id[:6]}.wav"
    out_path = OUTPUTS_DIR / filename

    cmd = [
        str(CLI_PATH),
        "--task", "gen",
        "--family", "ace_music",
        "--model", str(MODEL_PATH),
        "--backend", "metal",
        "--threads", str(os.cpu_count() or 8),
        "--text", params["prompt"],
        "--request-option", f"duration_sec={params['duration_sec']}",
        "--request-option", f"num_inference_steps={params['steps']}",
        "--request-option", f"language={params['language']}",
        "--seed", str(params["seed"]),
        "--out", str(out_path),
        "--log",
    ]
    if params.get("lyrics", "").strip():
        cmd.extend(["--request-option", f"lyrics={params['lyrics'].strip()}"])
    if params.get("mem_saver", True):
        cmd.extend(["--session-option", "mem_saver=true"])

    start = time.time()
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            cwd=str(ROOT),
        )
        with LOCK:
            ACTIVE_PROC = proc
            JOBS[job_id]["command"] = " ".join(cmd)

        assert proc.stdout is not None
        for line in proc.stdout:
            with LOCK:
                JOBS[job_id]["logs"].append(line.rstrip("\n"))
                if len(JOBS[job_id]["logs"]) > 200:
                    JOBS[job_id]["logs"] = JOBS[job_id]["logs"][-200:]

        rc = proc.wait()
        elapsed = round(time.time() - start, 2)

        with LOCK:
            job = JOBS[job_id]
            job["elapsed_sec"] = elapsed
            if job["status"] == "cancelled":
                if out_path.exists():
                    out_path.unlink(missing_ok=True)
            elif rc == 0 and out_path.exists():
                job["status"] = "done"
                job["filename"] = filename
                job["audio_url"] = f"/outputs/{filename}"
                entry = {
                    "id": job_id,
                    "filename": filename,
                    "audio_url": f"/outputs/{filename}",
                    "prompt": params["prompt"],
                    "lyrics": params.get("lyrics", "").strip(),
                    "duration_sec": params["duration_sec"],
                    "steps": params["steps"],
                    "seed": params["seed"],
                    "elapsed_sec": elapsed,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
                history = load_history()
                history.insert(0, entry)
                save_history(history)
            else:
                job["status"] = "error"
                job["error"] = f"audiocpp_cli exited with code {rc}"
    except Exception as exc:
        with LOCK:
            JOBS[job_id]["status"] = "error"
            JOBS[job_id]["error"] = str(exc)
            JOBS[job_id]["elapsed_sec"] = round(time.time() - start, 2)
    finally:
        with LOCK:
            ACTIVE_PROC = None
            if ACTIVE_JOB_ID == job_id:
                ACTIVE_JOB_ID = None


class DemoHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, data: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        ctype, _ = mimetypes.guess_type(str(path))
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._send_file(DEMO_DIR / "index.html")
            return

        if path == "/api/status":
            with LOCK:
                active = JOBS.get(ACTIVE_JOB_ID) if ACTIVE_JOB_ID else None
                active_payload = None
                if active:
                    active_payload = {
                        "id": active["id"],
                        "status": active["status"],
                        "elapsed_sec": round(time.time() - active["started_at"], 1),
                    }
            self._send_json({
                "cli_ready": CLI_PATH.exists(),
                "model_ready": MODEL_PATH.exists(),
                "model_name": MODEL_PATH.name,
                "active_job": active_payload,
                "history": load_history(),
            })
            return

        if path.startswith("/api/job/"):
            job_id = path.removeprefix("/api/job/").strip("/")
            with LOCK:
                job = JOBS.get(job_id)
                if not job:
                    self._send_json({"error": "Job not found"}, HTTPStatus.NOT_FOUND)
                    return
                payload = dict(job)
                if payload["status"] == "running":
                    payload["elapsed_sec"] = round(time.time() - payload["started_at"], 1)
            self._send_json(payload)
            return

        if path.startswith("/outputs/"):
            name = Path(path.removeprefix("/outputs/")).name
            self._send_file(OUTPUTS_DIR / name)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        global ACTIVE_JOB_ID
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/generate":
            if not CLI_PATH.exists() or not MODEL_PATH.exists():
                self._send_json(
                    {"error": "CLI binary or model file is missing."},
                    HTTPStatus.SERVICE_UNAVAILABLE,
                )
                return

            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._send_json({"error": "Invalid JSON"}, HTTPStatus.BAD_REQUEST)
                return

            prompt = str(body.get("prompt", "")).strip()
            if not prompt:
                self._send_json({"error": "Prompt is required."}, HTTPStatus.BAD_REQUEST)
                return

            duration_sec = max(5.0, min(180.0, float(body.get("duration_sec", 15))))
            steps = max(4, min(40, int(body.get("steps", 15))))
            seed = max(0, min(4294967295, int(body.get("seed", 42))))
            language = str(body.get("language", "auto")).strip() or "auto"
            lyrics = str(body.get("lyrics", ""))
            mem_saver = bool(body.get("mem_saver", True))

            with LOCK:
                if ACTIVE_JOB_ID is not None:
                    self._send_json(
                        {"error": "A generation is already running.", "active_job_id": ACTIVE_JOB_ID},
                        HTTPStatus.CONFLICT,
                    )
                    return

                job_id = uuid.uuid4().hex
                ACTIVE_JOB_ID = job_id
                JOBS[job_id] = {
                    "id": job_id,
                    "status": "running",
                    "started_at": time.time(),
                    "elapsed_sec": 0.0,
                    "logs": [],
                    "audio_url": None,
                    "error": None,
                }

            params = {
                "prompt": prompt,
                "lyrics": lyrics,
                "duration_sec": duration_sec,
                "steps": steps,
                "seed": seed,
                "language": language,
                "mem_saver": mem_saver,
            }
            threading.Thread(
                target=run_generation_job,
                args=(job_id, params),
                daemon=True,
            ).start()
            self._send_json({"id": job_id, "status": "running"}, HTTPStatus.ACCEPTED)
            return

        if path.startswith("/api/job/") and path.endswith("/cancel"):
            job_id = path.removeprefix("/api/job/").removesuffix("/cancel").strip("/")
            with LOCK:
                job = JOBS.get(job_id)
                if not job or job["status"] != "running":
                    self._send_json({"error": "No running job with that id"}, HTTPStatus.NOT_FOUND)
                    return
                job["status"] = "cancelled"
                if ACTIVE_PROC is not None:
                    ACTIVE_PROC.terminate()
            self._send_json({"id": job_id, "status": "cancelled"})
            return

        self.send_error(HTTPStatus.NOT_FOUND)


def main() -> None:
    parser = argparse.ArgumentParser(description="ACE Music V1 Flash Metal Demo Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), DemoHandler)
    print(f"ACE Music V1 Flash (Metal) demo running at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
