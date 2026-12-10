import ctypes
import ctypes.util
import shutil
import subprocess


def _lib_eval(script):
    libname = ctypes.util.find_library("z3")
    if not libname:
        raise RuntimeError("Z3 not found; install z3")
    lib = ctypes.CDLL(libname)
    pointer = ctypes.c_void_p
    for name, restype, argtypes in [
        ("Z3_mk_config", pointer, []), ("Z3_mk_context", pointer, [pointer]),
        ("Z3_del_config", None, [pointer]), ("Z3_del_context", None, [pointer]),
        ("Z3_eval_smtlib2_string", ctypes.c_char_p, [pointer, ctypes.c_char_p]),
    ]:
        f = getattr(lib, name)
        f.restype, f.argtypes = restype, argtypes
    callback_type = ctypes.CFUNCTYPE(None, pointer, ctypes.c_uint)
    errors = []
    callback = callback_type(lambda ctx, code: errors.append(code))
    lib.Z3_set_error_handler.argtypes = [pointer, callback_type]
    lib.Z3_set_error_handler.restype = None
    config = lib.Z3_mk_config()
    context = lib.Z3_mk_context(config)
    lib.Z3_del_config(config)
    lib.Z3_set_error_handler(context, callback)
    try:
        output = lib.Z3_eval_smtlib2_string(context, script.encode()).decode()
        if errors:
            raise RuntimeError(output.strip() or f"Z3 error {errors}")
        return output
    finally:
        lib.Z3_del_context(context)


def _evaluate(script, timeout):
    if shutil.which("z3"):
        r = subprocess.run(["z3", "-in", "-smt2"], input=script, text=True, capture_output=True, timeout=timeout / 1000 + 5)
        if r.returncode:
            raise RuntimeError(r.stdout + r.stderr)
        return r.stdout
    return _lib_eval(script)


def solve(vc, timeout=10000):
    if timeout < 1:
        raise ValueError("timeout must be positive")
    script = f"(set-option :timeout {int(timeout)})\n(set-option :produce-models true)\n" + vc + "\n(check-sat)\n"
    result = _evaluate(script, timeout).strip()
    if result == "sat":
        answer = _evaluate(script + "(get-model)\n", timeout).strip()
        return result, answer.partition("\n")[2]
    if result in {"unsat", "unknown"}:
        return result, ""
    raise RuntimeError(f"unexpected Z3 output: {result}")
