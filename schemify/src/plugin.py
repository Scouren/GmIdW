"""GmIdW as a Schemify plugin: a process plugin (one JSON object per line on stdin and stdout)
that hands the handshake, function calls and tool calls to `gmidw.Library`, which holds all the
logic. Schemify holds none: it starts this file, calls `gmid.*` functions in expressions and
runs the tools of `config/tools.lua` (`gmid.point`, `gmid.characterize` and the older lookups).

    {"abi":1,"root":...,"op_dir":...}                        <- Schemify, once
    {"abi":1,"prefix":"gmid","functions":[...],"tools":[...]} -> the handshake
    {"id":7,"fn":"w","args":["nch",12,5e-7,1e-5]}            <- {"id":7,"ok":3.88e-06}
    {"id":8,"tool":"gmid.lookup","args":{...}}               <- {"id":8,"result":{...}}
    a failure is {"id":N,"err":{"code":"X010","msg":...}}; any answer may add "reads": [kit files]
"""
import json
import sys
import threading

try:
    import gmidw
except ImportError:                       # a checkout: python/ is the package
    import importlib.util
    import pathlib
    _root = pathlib.Path(__file__).resolve().parent.parent.parent / "python"
    _spec = importlib.util.spec_from_file_location(
        "gmidw", _root / "__init__.py", submodule_search_locations=[str(_root)])
    gmidw = importlib.util.module_from_spec(_spec)
    sys.modules["gmidw"] = gmidw
    _spec.loader.exec_module(gmidw)
from gmidw.library import PREFIX, TOOLS, Bad, Library

OUT = threading.Lock()


def send(obj):
    with OUT:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


def fail(rid, e, reads=()):
    send({"id": rid, "err": {"code": e.code, "msg": e.msg}, "reads": list(reads) or e.reads})


def run_tool(lib, rid, tool, args):
    try:
        result, reads = lib.tool(tool, args, lambda text: send({"id": rid, "progress": text}))
        send({"id": rid, "result": result, "reads": reads, "reload": tool == "gmid.characterize"})
    except Bad as e:
        fail(rid, e)
    except Exception as e:                # a crash in a tool is an answer, not a dead plugin
        fail(rid, Bad("X010", f"{type(e).__name__}: {e}"))


def main():
    hello = json.loads(sys.stdin.readline())
    lib = Library(hello["root"])
    send({"abi": 1, "prefix": PREFIX, "functions": lib.declared(), "tools": list(TOOLS)})
    for line in sys.stdin:
        req = json.loads(line)
        rid = req["id"]
        if "fn" in req:
            try:
                send({"id": rid, "ok": lib.call(req["fn"], req["args"])})
            except Bad as e:
                fail(rid, e)
        else:                             # a tool: a lookup answers at once, a long one runs on
            threading.Thread(target=run_tool,   # its own thread so functions keep answering
                             args=(lib, rid, req["tool"], req.get("args") or {})).start()


main()
