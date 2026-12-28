"""Check an actual regression receipt against the local LSP and MCP processes."""

import json
import os
import subprocess
import tomllib
from contextlib import contextmanager


class CheckFailed(Exception):
    """A diagnostic containing only the test name and public expectations."""


def read_frame(stream, lsp):
    if not lsp:
        return json.loads(stream.readline())
    headers = {}
    while True:
        line = stream.readline()
        if not line:
            raise ValueError("language server closed before its reply")
        if not line.strip():
            break
        name, value = line.split(b":", 1)
        headers[name.lower()] = value.strip()
    length = int(headers[b"content-length"])
    if length <= 0:
        raise ValueError("invalid LSP message length")
    return json.loads(stream.read(length))


@contextmanager
def server(command, directory, *, lsp=False, **env):
    with subprocess.Popen(
        command,
        cwd=directory,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ, **env},
    ) as process:

        def send(method, params, request=None):
            message = {"jsonrpc": "2.0", "method": method, "params": params}
            if request is not None:
                message["id"] = request
            body = json.dumps(message).encode()
            if lsp:
                body = f"Content-Length: {len(body)}\r\n\r\n".encode() + body
            else:
                body += b"\n"
            process.stdin.write(body)
            process.stdin.flush()
            if request is not None:
                while True:
                    frame = read_frame(process.stdout, lsp)
                    if frame.get("id") == request:
                        if "error" in frame:
                            raise ValueError(f"{method} returned a protocol error")
                        return frame["result"]

        try:
            yield send
            process.communicate()
            if process.returncode:
                raise CheckFailed("server did not exit cleanly")
        finally:
            if process.poll() is None:
                process.kill()


def check_editor(result, script, receipt):
    tick, channel, value = receipt["tick"], receipt["channel"], receipt["actual"]
    watches = result["watches"]
    if (
        result["execution"] is not True
        or result["tick"] != tick
        or result["ticks"] != 5
        or len(watches) != 1
        or watches[0]["name"] != channel
        or len(watches[0]["samples"]) != result["ticks"]
        or watches[0]["samples"][tick] != value
        or not any(
            event["kind"] == "write"
            and event["tick"] == tick
            and event["name"] == channel
            and event["value"] == value
            and event["inputs"]
            and event["location"]["uri"] == script.as_uri()
            for event in result["events"]
        )
    ):
        raise CheckFailed("editor could not replay the failed calculation")


def check_mcp(response, receipt, selected):
    if response["isError"] is not False:
        raise CheckFailed("MCP simulation failed")
    result = response["structuredContent"]
    ticks = receipt["tick"] + 1
    if result["run"]["ticks"] != ticks:
        raise CheckFailed("MCP replay used a different sample clock")
    outputs = result["outputs"]
    reply = json.dumps(response)
    if "Root.Controller.Request" in reply or (
        not selected and (outputs != [] or receipt["channel"] in reply)
    ):
        raise CheckFailed("MCP response included an unrequested channel")
    if selected and (
        len(outputs) != 1
        or outputs[0]["channel"] != receipt["channel"]
        or outputs[0]["samples"] != ticks
        or outputs[0]["last_value"] != receipt["actual"]
    ):
        raise CheckFailed("MCP and the failure receipt disagree")


def replay(tools, work, script, receipt):
    project = work / receipt["project"]
    scenario = work / receipt["scenario"]
    channel = receipt["channel"]
    tick = receipt["tick"]
    with server(
        [tools["m1-lsp"], "--stdio"], work, lsp=True, M1_EVAL_PATH=tools["m1-eval"]
    ) as send:
        init = send("initialize", {"capabilities": {}, "rootUri": work.as_uri()}, 1)
        if init["capabilities"]["experimental"]["m1TraceDebugger"] is not True:
            raise CheckFailed("language server did not advertise trace debugging")
        send("initialized", {})
        send(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": script.as_uri(),
                    "languageId": "m1",
                    "version": 1,
                    "text": script.read_text(),
                }
            },
        )
        result = send(
            "m1/debugTrace",
            {
                "project": project.as_uri(),
                "run": {"input": scenario.as_uri(), "skipProjectConfig": True},
                "tick": tick,
                "watches": [channel],
            },
            2,
        )
        check_editor(result, script, receipt)
        send("shutdown", None, 3)
        send("exit", None)

    with server([tools["m1-mcp"]], work) as send:
        send(
            "initialize",
            {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "m1-compat", "version": "1"},
            },
            1,
        )
        send("notifications/initialized", {})
        # The MCP result reports the last value. End the same stimulus at the
        # failed tick and request only the channel named by the receipt.
        stimulus = tomllib.loads(scenario.read_text())
        stimulus["duration_s"] = (tick + 1) / stimulus["base_rate_hz"]
        args = {"project": str(project), "scenario": stimulus}
        for index, selected in enumerate((False, True), 2):
            if selected:
                args["outputs"] = [channel]
            response = send("tools/call", {"name": "m1_simulate", "arguments": args}, index)
            check_mcp(response, receipt, selected)
