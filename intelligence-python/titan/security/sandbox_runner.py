"""Executed in a separate interpreter (`python -I`). Must stay standard-library only.

argv: policy.json mode target
  mode "skill": load target, call run(params) with params read from stdin as JSON
  mode "script": run target as __main__
  mode "unittest": discover and run tests in directory target
The audit hook confines file, network and process access. It is defence in depth for code that was
already inspected, not a boundary against native exploits: see docs/SECURITY.md.
"""

import json
import os
import sys

MARK = "\x1eTITAN-RESULT\x1e"


def _install(policy):
    realpath, sep, fsdecode = os.path.realpath, os.sep, os.fsdecode
    normcase = os.path.normcase
    write_roots = tuple(normcase(realpath(p)) for p in policy["write_roots"])
    read_roots = write_roots + tuple(normcase(realpath(p)) for p in policy["read_roots"])
    network, subproc = bool(policy.get("network")), bool(policy.get("subprocess"))
    null = normcase(os.devnull)
    Denied = PermissionError
    WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
    busy = [False]

    def inside(path, roots):
        if isinstance(path, int):
            return True
        try:
            p = normcase(realpath(fsdecode(path)))
        except (TypeError, ValueError):
            return False
        if p == null:
            return True
        for r in roots:
            if p == r or p.startswith(r if r.endswith(sep) else r + sep):
                return True
        return False

    PATH_WRITE = {"os.remove": (0,), "os.rename": (0, 1), "os.rmdir": (0,), "os.mkdir": (0,), "os.chmod": (0,), "os.chown": (0,), "os.truncate": (0,),
                  "os.utime": (0,), "os.link": (0, 1), "os.symlink": (0, 1), "shutil.rmtree": (0,), "shutil.move": (0, 1), "shutil.copyfile": (1,), "shutil.make_archive": (0,)}
    PATH_READ = {"os.listdir", "os.scandir"}
    DENY_NET = ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto", "socket.sendmsg", "socket.__new__")
    DENY_PROC = ("subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn", "os.startfile", "os.startfile/2", "pty.spawn", "os.kill", "os.killpg", "_winapi.CreateProcess")
    DENY_ALWAYS = ("ctypes.dlopen", "ctypes.dlsym", "ctypes.call_function", "sys.setprofile", "sys.settrace", "gc.get_objects", "gc.get_referrers", "gc.get_referents", "winreg.OpenKey", "winreg.CreateKey", "code.__new__")

    def hook(event, args):
        if busy[0]:
            return
        if event == "open":
            busy[0] = True
            try:
                path, mode, flags = args[0], args[1], args[2] or 0
                write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or bool(flags & WRITE_FLAGS)
                if not inside(path, write_roots if write else read_roots):
                    raise Denied("TITAN: acces fichier refuse: %r" % (path,))
            finally:
                busy[0] = False
        elif event in PATH_WRITE:
            busy[0] = True
            try:
                for i in PATH_WRITE[event]:
                    if i < len(args) and args[i] is not None and not inside(args[i], write_roots):
                        raise Denied("TITAN: modification refusee: %r" % (args[i],))
            finally:
                busy[0] = False
        elif event in PATH_READ:
            busy[0] = True
            try:
                if args and args[0] is not None and not inside(args[0], read_roots):
                    raise Denied("TITAN: lecture refusee: %r" % (args[0],))
            finally:
                busy[0] = False
        elif event in DENY_NET and not network:
            raise Denied("TITAN: reseau interdit (%s)" % event)
        elif event in DENY_PROC and not subproc:
            raise Denied("TITAN: creation de processus interdite (%s)" % event)
        elif event in DENY_ALWAYS:
            raise Denied("TITAN: operation interdite (%s)" % event)

    sys.addaudithook(hook)


def _limits(policy):
    try:
        import resource
    except ImportError:
        return
    for name, value in (("RLIMIT_CPU", policy.get("cpu_seconds", 60)), ("RLIMIT_FSIZE", policy.get("max_file_bytes", 50_000_000)), ("RLIMIT_NOFILE", 128)):
        try:
            resource.setrlimit(getattr(resource, name), (value, value))
        except (ValueError, OSError):
            pass


def main(argv):
    with open(argv[0], encoding="utf-8") as f:
        policy = json.load(f)
    mode, target = argv[1], argv[2]
    sys.dont_write_bytecode = True
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    # Anything the modes below need is imported before the hook closes the door.
    import ast  # noqa: F401
    import collections.abc  # noqa: F401
    import csv  # noqa: F401
    import datetime  # noqa: F401
    import decimal  # noqa: F401
    import importlib.util
    import io
    import math  # noqa: F401
    import random  # noqa: F401
    import re  # noqa: F401
    import runpy
    import statistics  # noqa: F401
    import traceback
    import unittest

    params = json.loads(sys.stdin.read() or "{}") if mode == "skill" else None
    root = target if mode == "unittest" else os.path.dirname(os.path.abspath(target))
    sys.path.insert(0, root)
    _limits(policy)
    _install(policy)
    out = {"ok": False}
    try:
        if mode == "skill":
            spec = importlib.util.spec_from_file_location("titan_skill", target)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            out = {"ok": True, "result": mod.run(params)}
        elif mode == "script":
            sys.argv = [target, *argv[3:]]
            runpy.run_path(target, run_name="__main__")
            out = {"ok": True, "result": None}
        else:
            suite = unittest.defaultTestLoader.discover(target, pattern="test*.py", top_level_dir=target)
            buf = io.StringIO()
            res = unittest.TextTestRunner(stream=buf, verbosity=2).run(suite)
            out = {"ok": res.wasSuccessful() and res.testsRun > 0, "result": {"run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors), "skipped": len(res.skipped), "log": buf.getvalue()[-6000:]}}
    except SystemExit as e:
        out = {"ok": e.code in (0, None), "result": None, "error": "exit %r" % (e.code,)}
    except BaseException as e:
        out = {"ok": False, "error": "%s: %s" % (type(e).__name__, e), "traceback": traceback.format_exc()[-3000:]}
    try:
        payload = json.dumps(out, ensure_ascii=True)
    except (TypeError, ValueError) as e:
        payload = json.dumps({"ok": False, "error": "resultat non serialisable: %s" % e})
    sys.stdout.write("\n" + MARK + payload + MARK + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
