"""Worker-side stdio MCP. The trusted peer independently enforces the grant."""
import json
import socket
import sys
from pathlib import Path

BRIDGE = "/bridge/tool"
WORKSPACE = Path("/workspace")
FILE_LIMIT = 25 * 1024 * 1024
NOT_SENT = ("Nothing was sent. Pass the path of a file in /workspace, up to 25 MiB, "
            "outside hidden folders and not hidden itself.")


def forward(params, data=b""):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(45)
        sock.connect(BRIDGE)
        sock.sendall(json.dumps(params, ensure_ascii=False, separators=(",", ":")).encode() + b"\n" + data)
        with sock.makefile("rb") as stream:
            return json.loads(stream.readline())


def content(path):
    file = (WORKSPACE / path).resolve()
    if (file.is_relative_to(WORKSPACE) and file.is_file() and file.stat().st_size <= FILE_LIMIT
            and not any(part.startswith(".") for part in file.relative_to(WORKSPACE).parts)):
        return file.read_bytes()


def call(name, arguments):
    params = {"name": name, "arguments": arguments}
    if name != "bot_send_file":
        return forward(params)
    # The trusted side cannot see this folder, so the bytes follow the request.
    data = content(arguments["path"])
    if data is None:
        return {"content": [{"type": "text", "text": NOT_SENT}], "isError": True}
    return forward({**params, "size": len(data)}, data)


for line in sys.stdin:
    msg = json.loads(line)
    if "id" not in msg:
        continue
    response = {"jsonrpc": "2.0", "id": msg["id"]}
    method = msg.get("method")
    if method == "initialize":
        response["result"] = {
            "protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
            "serverInfo": {"name": "conversation", "version": "1"},
        }
    elif method == "ping":
        response["result"] = {}
    elif method in ("tools/list", "tools/call"):
        try:
            if method == "tools/list":
                result = forward({"method": method})
            else:
                params = msg["params"]
                result = call(params["name"], params.get("arguments", {}))
            if result is None:
                response["error"] = {"code": -32602, "message": "Denied by worker policy"}
            else:
                response["result"] = result
        except (KeyError, TypeError, ValueError, OSError):
            response["error"] = {"code": -32603, "message": "Unavailable"}
    else:
        response["error"] = {"code": -32601, "message": "Unavailable"}
    print(json.dumps(response), flush=True)
