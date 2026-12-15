"""Finding and running kicad-cli.

This module does not import FreeCAD, so it can be tested on its own.
"""

import glob
import os
import re
import shutil
import subprocess
import sys


class KiCadCliError(Exception):
    """Raised when kicad-cli can't be found or the export fails."""


# Environment variables that FreeCAD sets for its own bundled Python and
# libraries. If kicad-cli inherits them it can load the wrong libraries and
# crash, so they are removed before kicad-cli is started.
_ENV_TO_DROP = (
    "PYTHONHOME",
    "PYTHONPATH",
    "LD_LIBRARY_PATH",
    "DYLD_LIBRARY_PATH",
    "DYLD_FRAMEWORK_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH",
    "QT_PLUGIN_PATH",
    "QT_QPA_PLATFORM_PLUGIN_PATH",
    "QTWEBENGINEPROCESS_PATH",
    "GDK_PIXBUF_MODULE_FILE",
    "GSETTINGS_SCHEMA_DIR",
    "FONTCONFIG_FILE",
    "FONTCONFIG_PATH",
)

_flag_cache = {}


def candidate_paths():
    """Return the places kicad-cli is normally installed, best guess first."""
    paths = []
    if sys.platform == "darwin":
        for root in ("/Applications", os.path.expanduser("~/Applications")):
            paths.append(os.path.join(root, "KiCad/KiCad.app/Contents/MacOS/kicad-cli"))
            paths.extend(sorted(glob.glob(os.path.join(root, "KiCad*/KiCad.app/Contents/MacOS/kicad-cli")), reverse=True))
            paths.append(os.path.join(root, "KiCad.app/Contents/MacOS/kicad-cli"))
    elif sys.platform.startswith("win"):
        for env in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)"):
            base = os.environ.get(env)
            if base:
                paths.extend(sorted(glob.glob(os.path.join(base, "KiCad", "*", "bin", "kicad-cli.exe")), reverse=True))
    else:
        paths.extend(["/usr/bin/kicad-cli", "/usr/local/bin/kicad-cli", "/snap/bin/kicad.kicad-cli"])
    return paths


def find(override=""):
    """Return the path to kicad-cli, or None if it can't be found.

    `override` is a path the user picked. It wins when it points at a file.
    """
    if override and os.path.isfile(override):
        return override
    on_path = shutil.which("kicad-cli", path=clean_env().get("PATH"))
    if on_path:
        return on_path
    for path in candidate_paths():
        if os.path.isfile(path):
            return path
    return None


def clean_env():
    """Return a copy of the environment that is safe to start kicad-cli with."""
    env = dict(os.environ)
    for name in _ENV_TO_DROP:
        env.pop(name, None)
    # AppImage and similar launchers save the original values under *_ORIG.
    for name in ("LD_LIBRARY_PATH", "PYTHONPATH", "PYTHONHOME"):
        original = os.environ.get(name + "_ORIG")
        if original:
            env[name] = original
    return env


def _run(args, timeout):
    kwargs = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    return subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        stdin=subprocess.DEVNULL,
        env=clean_env(),
        timeout=timeout,
        universal_newlines=True,
        errors="replace",
        **kwargs
    )


def supported_flags(cli):
    """Return the set of `--flags` this kicad-cli accepts for STEP export.

    The list comes from kicad-cli's own help text, so options that a given
    KiCad version does not have are never passed to it.
    """
    if cli in _flag_cache:
        return _flag_cache[cli]
    try:
        result = _run([cli, "pcb", "export", "step", "--help"], 60)
    except (OSError, subprocess.SubprocessError) as err:
        raise KiCadCliError("Could not run kicad-cli at {}:\n{}".format(cli, err))
    flags = set(re.findall(r"--[a-z][a-z0-9-]+", result.stdout or ""))
    if "--output" not in flags:
        raise KiCadCliError(
            "The kicad-cli at {} does not support STEP export. "
            "KiCad 7 or newer is needed.\n\n{}".format(cli, (result.stdout or "").strip()[-600:])
        )
    _flag_cache[cli] = flags
    return flags


def export_step(cli, board_file, step_file, flags=(), timeout=1800):
    """Export `board_file` to `step_file`. Returns kicad-cli's text output.

    `flags` is a list of `--flags`. Any flag this kicad-cli does not know is
    left out.
    """
    if not os.path.isfile(board_file):
        raise KiCadCliError("Board file not found:\n{}".format(board_file))
    known = supported_flags(cli)
    args = [cli, "pcb", "export", "step", "--output", step_file]
    for flag in ["--force"] + list(flags):
        if flag in known and flag not in args:
            args.append(flag)
    args.append(board_file)
    if os.path.exists(step_file):
        os.remove(step_file)
    try:
        result = _run(args, timeout)
    except subprocess.TimeoutExpired:
        raise KiCadCliError("kicad-cli did not finish within {} seconds.".format(timeout))
    except OSError as err:
        raise KiCadCliError("Could not run kicad-cli at {}:\n{}".format(cli, err))
    output = (result.stdout or "").strip()
    if not os.path.isfile(step_file) or os.path.getsize(step_file) == 0:
        raise KiCadCliError(
            "kicad-cli did not produce a STEP file (exit code {}).\n\n{}".format(result.returncode, output[-1500:])
        )
    return output
