# obs selftest runner: calls every t_* function of the selftest_* modules; any exception = failure.
import importlib, inspect, os, sys, traceback

MODULES = ("selftest_text", "selftest_vault", "selftest_search", "selftest_actions", "selftest_system", "selftest_cmds", "selftest_fixes")


def run(entry):
    failed = total = 0
    for name in MODULES:
        mod = importlib.import_module(name)
        for fn_name in sorted(n for n in dir(mod) if n.startswith("t_")):
            total += 1
            try:
                fn = getattr(mod, fn_name)
                fn(entry) if inspect.signature(fn).parameters else fn()
            except BaseException:
                failed += 1
                print(f"FAIL {name}.{fn_name}", file=sys.stderr)
                print("".join(traceback.format_exc().splitlines(True)[-6:]), file=sys.stderr)
                if os.environ.get("OBS_FAILFAST"): sys.exit(1)
    print(f"obs selftest: {total - failed}/{total} passed")
    sys.exit(1 if failed else 0)
