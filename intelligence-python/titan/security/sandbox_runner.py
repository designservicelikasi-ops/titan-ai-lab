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


# The guard runs in a private namespace with its own copy of the builtins: the confined code can patch os, posixpath or
# builtins without changing what the guard sees. A violation ends the process instead of raising: an exception would hand
# the guard's own frame to the code it confines.
_GUARD = """
def inside(path, roots):
    t = type(path)
    if t is int:
        return True
    if t is bytes:
        path = fsdecode(path)
    elif t is not str:
        return False
    try:
        p = normcase(realpath(path))
    except (OSError, ValueError):
        return False
    if p == null:
        return True
    for r in roots:
        if p == r or p.startswith(r if r.endswith(sep) else r + sep):
            return True
    return False

def stop(reason):
    body = '{"ok": false, "error": "PermissionError: TITAN: ' + ''.join(c if c.isalnum() or c in " ._-/()=:" and ord(c) < 128 else "?" for c in reason)[:300] + '"}'
    write(1, (chr(10) + MARK + body + MARK + chr(10)).encode("ascii", "replace"))
    leave(13)

def text(path):
    return path if type(path) is str else "objet"

def hook(event, args):
    if event == "open":
        path, mode, flags = args[0], args[1], args[2] or 0
        writing = (type(mode) is str and any(c in mode for c in "wax+")) or bool(flags & WRITE_FLAGS)
        if not inside(path, write_roots if writing else read_roots):
            stop("acces fichier refuse (%s)" % text(path))
        if type(path) is not int and isdir(path):
            stop("ouverture de dossier refusee")  # a directory descriptor would defeat path checks
    elif event in PATH_WRITE:
        for i in range(PATH_WRITE[event]):
            if i < len(args) and args[i] is not None and not inside(args[i], write_roots):
                stop("modification refusee (%s)" % event)
    elif event in PATH_READ:
        if args and args[0] is not None and not inside(args[0], read_roots):
            stop("lecture refusee (%s)" % event)
    elif event == "import":
        name, filename = args[0], args[1]
        if type(name) is str and (name in DENIED or name.partition(".")[0] in DENIED):
            root = name if name in DENIED else name.partition(".")[0]
            if root in modules and modules[root] is None:
                return  # the import system raises ImportError by itself
            stop("module interdit (%s)" % name)
        if type(filename) is str and filename.endswith((".so", ".pyd", ".dll", ".dylib")) and inside(filename, code_roots):
            stop("module natif refuse")
    elif event in DENY:
        stop("operation interdite (%s)" % event)
    elif event.startswith("socket.") and not network:
        stop("reseau interdit (%s)" % event)
    elif event.startswith(("ctypes.", "winreg.", "msvcrt.", "sqlite3.", "_winapi.", "gc.")):
        stop("operation interdite (%s)" % event)
"""

#: World-readable system facts the standard library reads by itself (time zones, OS version).
PUBLIC = ("/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/etc/localtime", "/etc/timezone", "/etc/os-release", "/usr/lib/os-release", "/usr/share/locale", "/var/db/timezone", "/System/Library/CoreServices/SystemVersion.plist")
DENIED = frozenset("""subprocess _posixsubprocess multiprocessing _multiprocessing _winapi pty posix nt sqlite3 _sqlite3 dbm _dbm _gdbm ctypes _ctypes cffi _cffi_backend
    gc _testcapi _testinternalcapi _testbuffer _xxsubinterpreters _interpreters _xxinterpchannels _imp readline curses _curses fcntl termios winreg _overlapped signal resource webbrowser""".split())
DENIED_NET = frozenset("socket _socket ssl _ssl http ftplib smtplib poplib imaplib urllib.request xmlrpc socketserver asyncio".split())


def _private_path():
    """A copy of posixpath/ntpath bound to C functions captured now."""
    import builtins
    import types
    src = os.path.__spec__.origin if getattr(os.path, "__spec__", None) and os.path.__spec__.origin else os.path.__file__
    ns = {"__name__": "_titan_path", "__builtins__": dict(vars(builtins))}
    try:
        with open(src, encoding="utf-8") as f:
            code = compile(f.read(), "<titan-path>", "exec")
    except (OSError, TypeError):  # packaged application: no source file, use the module's code object
        code = os.path.__spec__.loader.get_code(os.path.__name__)
    exec(code, ns)
    ns["os"] = types.SimpleNamespace(**vars(os))
    return ns


def _install(policy):
    import builtins
    import types
    net = bool(policy.get("network"))
    pp = _private_path()
    real, case = pp["realpath"], pp["normcase"]
    roots = tuple(case(real(p)) for p in policy["write_roots"])
    reads = roots + tuple(case(real(p)) for p in (*policy["read_roots"], *PUBLIC)) + (case(real(__file__)),)  # own source: needed to format tracebacks
    code = roots + (case(real(policy["code_root"])),) if policy.get("code_root") else roots
    isdir_c = os.stat
    is_dir_mode = __import__("_stat").S_ISDIR

    def isdir(path, _stat=isdir_c, _isdir=is_dir_mode):
        try:
            return _isdir(_stat(path).st_mode)
        except (OSError, ValueError):
            return False

    isdir = types.FunctionType(isdir.__code__, {"__builtins__": dict(vars(builtins))}, "isdir", isdir.__defaults__)
    ns = {
        "__builtins__": dict(vars(builtins)), "realpath": real, "normcase": case, "fsdecode": types.FunctionType((lambda b: b.decode("utf-8", "surrogateescape")).__code__, {"__builtins__": {}}),
        "sep": os.sep, "null": case(os.devnull), "modules": sys.modules, "write": os.write, "leave": os._exit, "isdir": isdir, "MARK": MARK, "network": net,
        "write_roots": roots, "read_roots": reads, "code_roots": code, "DENIED": DENIED if net else DENIED | DENIED_NET,
        "WRITE_FLAGS": os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND,
        "PATH_WRITE": types.MappingProxyType({"os.remove": 1, "os.rename": 2, "os.rmdir": 1, "os.mkdir": 1, "os.chmod": 1, "os.chown": 1, "os.truncate": 1, "os.utime": 1, "os.setxattr": 1, "os.removexattr": 1, "os.chflags": 1, "os.lchflags": 1, "os.lockf": 0}),
        "PATH_READ": frozenset(("os.listdir", "os.scandir", "os.listxattr", "os.getxattr", "os.walk", "os.fwalk")),
        "DENY": frozenset(("subprocess.Popen", "os.system", "os.exec", "os.fork", "os.forkpty", "os.posix_spawn", "os.spawn", "os.startfile", "os.startfile/2", "pty.spawn", "os.kill", "os.killpg", "os.symlink", "os.link", "os.add_dll_directory",
                           "sys.setprofile", "sys.settrace", "code.__new__", "sys.remote_exec", "fcntl.fcntl", "fcntl.ioctl", "signal.pthread_kill", "syslog.openlog",
                           "_thread.start_new_thread", "_thread.start_joinable_thread")),
    }
    exec(compile(_GUARD, "<titan-guard>", "exec"), ns)
    # C functions without an audit event.
    import shutil
    shutil._use_fd_functions = False
    shutil._USE_CP_SENDFILE = False  # Linux: os.sendfile is removed below, so copies must use the audited open/read/write path.
    for mod in (os, sys.modules.get("posix"), sys.modules.get("nt")):
        for name in ("mkfifo", "mknod", "chroot", "mount", "umount2", "unshare", "setns", "memfd_create", "pidfd_open", "copy_file_range", "sendfile", "login_tty", "posix_openpt", "openpty", "fchdir", "lchmod", "fchmodat"):
            if mod is not None and hasattr(mod, name):
                delattr(mod, name)
    # A None entry makes "import x" raise a clean ImportError (many libraries try optional modules); removing the entry
    # to force the import ends the process in the hook.
    denied = ns["DENIED"]
    for name in denied | {n for n in sys.modules if n.partition(".")[0] in denied}:
        if not (name in ("posix", "nt") and name in sys.modules):
            sys.modules[name] = None
    sys.addaudithook(ns["hook"])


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
    import sysconfig
    import traceback
    import unittest
    if os.name == "nt":
        sysconfig.get_config_vars()  # the first call imports _imp, refused once the door is closed (zoneinfo needs it)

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
