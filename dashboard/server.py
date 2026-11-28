"""Local lab catalogue and browser terminal. Run from the repository root."""
import asyncio
import fcntl
import json
import os
import pty
import signal
import struct
import termios
import uuid
from collections import defaultdict
from contextlib import suppress
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tools.build_site import parse_conf, render_readme

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ADDRESS = "127.0.0.1:18700"
ORIGIN = f"http://{ADDRESS}"
PILOT = {"bash-functions", "backups-rsync-cron"}
catalogue = {
    path.parent.name: parse_conf(path)
    for path in sorted((ROOT / "labs").glob("*/lab.conf"))
}
locks = defaultdict(asyncio.Lock)
templates = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape())
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

assets = {
    "terminal.js": "@xterm/xterm/lib/xterm.js",
    "terminal.css": "@xterm/xterm/css/xterm.css",
    "fit.js": "@xterm/addon-fit/lib/addon-fit.js",
}


@app.middleware("http")
async def local_requests(request: Request, call_next):
    if request.method == "POST" and request.headers.get("origin") != ORIGIN:
        return PlainTextResponse("Local dashboard requests only", status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        f"connect-src 'self' ws://{ADDRESS}; frame-ancestors 'none'; "
        "object-src 'none'; base-uri 'none'; form-action 'none'"
    )
    return response


@app.get("/favicon.ico")
def favicon():
    return FileResponse(ROOT / "tools" / "assets" / "favicon.ico")


@app.get("/vendor/{asset}")
def vendor(asset: str):
    if asset not in assets:
        raise HTTPException(404)
    return FileResponse(HERE / "node_modules" / assets[asset])


@app.get("/", response_class=HTMLResponse)
def index():
    return templates.get_template("page.html").render(catalogue=catalogue, pilot=PILOT)


@app.get("/labs/{name}/", response_class=HTMLResponse)
def detail(name: str):
    if name not in catalogue:
        raise HTTPException(404)
    body = (ROOT / "labs" / name / "README.md").read_text()
    return templates.get_template("page.html").render(
        name=name, lab=catalogue[name], body=render_readme(body, f"labs/{name}"), pilot=PILOT
    )


@app.get("/labs/{name}/screenshots/{filename}")
def screenshot(name: str, filename: str):
    if name not in catalogue or Path(filename).suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise HTTPException(404)
    path = ROOT / "labs" / name / "screenshots" / filename
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404)
    return FileResponse(path)


async def cli(*args):
    proc = await asyncio.create_subprocess_exec(
        str(ROOT / "lab"), *args, cwd=ROOT,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    output, errors = await proc.communicate()
    return proc.returncode, output.decode(errors="replace"), errors.decode(errors="replace")


async def lab_status(name):
    code, output, errors = await cli("status", name, "--json")
    if code:
        raise HTTPException(503, errors.strip() or "Could not read lab status")
    return json.loads(output)


async def change_lab(name, action):
    if name not in PILOT:
        raise HTTPException(404)
    async with locks[name]:
        state = await lab_status(name)
        if action == "start":
            args = ("up", name, "--resume")
            needed = not state["running"] or state["partial"]
        else:
            args = ("down", name)
            needed = state["any_running"]
        if needed:
            code, output, errors = await cli(*args)
            if code:
                raise HTTPException(409, (errors or output).strip() or "Lab action failed")
            state = await lab_status(name)
            if (action == "start" and (not state["running"] or state["partial"])) or (action == "stop" and state["any_running"]):
                raise HTTPException(409, "The lab did not reach the requested state")
        return state


@app.get("/labs/{name}/status")
async def status(name: str):
    if name not in PILOT:
        raise HTTPException(404)
    return await lab_status(name)


@app.post("/labs/{name}/start")
async def start(name: str):
    return await change_lab(name, "start")


@app.post("/labs/{name}/stop")
async def stop(name: str):
    return await change_lab(name, "stop")


@app.post("/labs/{name}/check")
async def check(name: str):
    if name not in PILOT:
        raise HTTPException(404)
    async with locks[name]:
        code, output, errors = await cli("check", name, "--json")
    rows = [json.loads(line) for line in output.splitlines()]
    if not rows or not rows[-1].get("summary") or (code and not rows[-1]["fail"]):
        raise HTTPException(409, errors.strip() or "Check did not finish")
    return {"checks": rows[:-1], "summary": rows[-1]}


async def relay(ws, name):
    session = uuid.uuid4().hex
    master, slave = pty.openpty()
    try:
        proc = await asyncio.create_subprocess_exec(
            str(ROOT / "lab"), "shell", name, "--dashboard-session", session, cwd=ROOT,
            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
            env={**os.environ, "TERM": "xterm-256color"},
        )
    except BaseException:
        os.close(master)
        raise
    finally:
        os.close(slave)
    loop = asyncio.get_running_loop()
    os.set_blocking(master, False)

    async def ready(register, remove):
        future = loop.create_future()
        def wake():
            if not future.done():
                future.set_result(None)
        register(master, wake)
        try:
            await future
        finally:
            remove(master)

    async def output():
        # Compose can print diagnostics before the container shell starts.
        marker = f"uig-lab-ready-{session}".encode()
        pending = b""
        started = False
        while True:
            await ready(loop.add_reader, loop.remove_reader)
            try:
                data = os.read(master, 16384)
            except OSError:
                return
            if not data:
                return
            if not started:
                pending += data
                lines = pending.split(b"\n")
                pending = lines.pop()
                for line in lines:
                    if line.rstrip(b"\r") == marker:
                        started = True
                        await ws.send_text("Connected")
                    else:
                        await ws.send_bytes(line + b"\n")
                if not started:
                    continue
                data, pending = pending, b""
            if data:
                await ws.send_bytes(data)

    async def input_stream():
        while True:
            event = await ws.receive_json()
            if event.get("type") == "resize":
                cols = max(2, min(800, int(event["cols"])))
                rows = max(1, min(400, int(event["rows"])))
                fcntl.ioctl(master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
                with suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGWINCH)
            elif event.get("type") == "input":
                data = event["data"].encode()
                while data:
                    try:
                        data = data[os.write(master, data):]
                    except BlockingIOError:
                        await ready(loop.add_writer, loop.remove_writer)

    tasks = [asyncio.create_task(output()), asyncio.create_task(input_stream())]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        os.close(master)
        with suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGHUP)
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()
        await cli("close-dashboard-session", name, session)


@app.websocket("/labs/{name}/terminal")
async def terminal(ws: WebSocket, name: str):
    if name not in PILOT or ws.headers.get("origin") != ORIGIN:
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        if not (await lab_status(name))["running"]:
            await ws.send_text("Starting the lab…")
        await change_lab(name, "start")
        await relay(ws, name)
    except HTTPException as error:
        with suppress(WebSocketDisconnect, OSError):
            await ws.send_text(str(error.detail))
    except (WebSocketDisconnect, OSError):
        pass
    finally:
        with suppress(RuntimeError, OSError, WebSocketDisconnect):
            await ws.close()
