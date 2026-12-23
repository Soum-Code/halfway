"""Runs one MCP server over stdio in its own private directory."""
import json
import os
import queue
import signal
import subprocess
import tempfile
import threading
import time


class Died(Exception):
    """The server stopped, or never answered."""


class Session:
    def __init__(self, cmd, root, env=None, timeout=20):
        self.root, self.timeout = root, timeout
        self.next_id = 0
        self.inbox = queue.Queue()
        # HOME, TMPDIR and the working directory all live under root, so every
        # file the server is able to write is part of the state we compare.
        for d in ("work", "home", "tmp"):
            os.makedirs(f"{root}/{d}", exist_ok=True)
        full_env = {
            "PATH": os.environ["PATH"], "LANG": "C.UTF-8",
            "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1", "UV_THREADPOOL_SIZE": "1",
            "HOME": f"{root}/home", "TMPDIR": f"{root}/tmp",
            **{k: fill(v, root) for k, v in (env or {}).items()},
        }
        self.errors = tempfile.TemporaryFile()  # to explain a server that does not start
        self.proc = subprocess.Popen(
            fill(cmd, root), cwd=f"{root}/work", env=full_env, start_new_session=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors)
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.request("initialize", {
                "protocolVersion": "2025-06-18", "capabilities": {"roots": {}},
                "clientInfo": {"name": "halfway", "version": "0.1"}})
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException as err:
            self.kill()
            if isinstance(err, Died):
                self.errors.seek(0)
                said = self.errors.read().decode(errors="replace").strip()[-600:]
                raise Died(f"{err}; its last words: {said}" if said else str(err)) from err
            raise

    def _read(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue  # servers sometimes print logs to stdout
            if isinstance(msg, dict):
                self.inbox.put(msg)
        self.inbox.put(None)

    def _send(self, msg):
        try:
            self.proc.stdin.write(json.dumps(msg).encode() + b"\n")
            self.proc.stdin.flush()
        except OSError as e:
            raise Died("server closed its input") from e

    def request(self, method, params, stop=lambda: False):
        self.next_id += 1
        self._send({"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params})
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            if stop():
                raise Died("killed on purpose")
            try:
                msg = self.inbox.get(timeout=0.005)
            except queue.Empty:
                continue
            if msg is None:
                raise Died("server exited")
            if "method" in msg and "id" in msg:  # the server is asking us something
                answer = {"error": {"code": -32601, "message": "not supported"}}
                if msg["method"] == "roots/list":  # which folders it may work in
                    answer = {"result": {"roots": [{"uri": f"file://{self.root}/work", "name": "work"}]}}
                self._send({"jsonrpc": "2.0", "id": msg["id"], **answer})
            elif msg.get("id") == self.next_id:
                if "error" in msg:
                    return {"isError": True, "error": msg["error"]}
                return {**msg["result"], "isError": True} if refused(msg["result"]) else msg["result"]
        raise Died("no answer in time")

    def call(self, tool, args, stop=lambda: False):
        return self.request("tools/call", {"name": tool, "arguments": args}, stop)

    def tools(self):
        found, cursor = [], None
        while True:
            page = self.request("tools/list", {"cursor": cursor} if cursor else {})
            found += page.get("tools", [])
            cursor = page.get("nextCursor")
            if not cursor:
                return found

    def pids(self):
        """The server and any helpers it started."""
        out = []
        for p in filter(str.isdigit, os.listdir("/proc")):
            try:
                if os.getsid(int(p)) == self.proc.pid:
                    out.append(int(p))
            except ProcessLookupError:
                pass
        return out

    def close(self):
        """Ends the way a normal client does: close input, then insist."""
        try:
            self.proc.stdin.close()
            self.proc.wait(3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        self.kill()

    def kill(self):
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        self.proc.wait()


def refused(result):
    """Whether the tool says that it failed. Many say so only in their text, as {"ok": false}."""
    if not isinstance(result, dict) or result.get("isError"):
        return isinstance(result, dict)
    for part in result.get("content") or []:
        try:
            said = json.loads(part.get("text", ""))
        except (ValueError, AttributeError, TypeError):
            continue
        if isinstance(said, dict) and (said.get("ok") is False or said.get("success") is False
                                       or said.get("error") and "ok" not in said and "success" not in said):
            return True
    return False


def fill(value, root):
    """Replaces {root} and {work} anywhere inside a command, env or argument."""
    if isinstance(value, str):
        return value.replace("{root}", root).replace("{work}", f"{root}/work")
    if isinstance(value, list):
        return [fill(v, root) for v in value]
    if isinstance(value, dict):
        return {k: fill(v, root) for k, v in value.items()}
    return value
