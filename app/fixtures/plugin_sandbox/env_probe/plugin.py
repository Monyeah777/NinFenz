"""env_probe 样例插件：回报子进程可见的 env/cwd/sys.path/flags（只读探针）。"""
import os
import sys


def run(request):
    return {"env": {key: os.environ[key] for key in sorted(os.environ)},
            "cwd": os.getcwd(),
            "sys_path": list(sys.path),
            "flags": {"isolated": int(sys.flags.isolated), "no_site": int(sys.flags.no_site),
                      "no_bytecode": int(sys.flags.dont_write_bytecode), "utf8": int(sys.flags.utf8_mode)},
            "executable": sys.executable}
