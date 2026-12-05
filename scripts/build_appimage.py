"""Build CloudSync GUI as an AppImage: one file that runs on most Linux systems.

Usage::

    uv run python scripts/build_appimage.py                 # dist/*.AppImage
    uv run python scripts/build_appimage.py --appdir-only   # dist/AppDir only

The AppImage carries its own Python, the application and the libraries it
needs, at the versions in ``uv.lock``; nothing is taken from the system but
the OneDrive client and rclone, which the application finds on the PATH as
when it is installed any other way. Steps:

1. The application's wheel, built by the project's backend.
2. uv's standalone CPython (python-build-standalone, made to be moved),
   copied into ``usr/python``.
3. The locked runtime dependencies, then the wheel, installed into that
   Python, compiled to bytecode (the AppImage is read-only once built).
4. ``AppRun`` starting ``python -I -m cloudsync_gui.main`` (``-I``: no
   PYTHONPATH or user packages from the system), the launcher, icon and
   AppStream file from ``packaging/linux``.
5. ``appimagetool`` packs the folder, with the type 2 runtime. Both are
   downloaded once into a cache, at pinned versions, and checked against
   the SHA-256 digests GitHub publishes for them before they are run.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINUX = ROOT / "packaging" / "linux"
APP_ID = "cloudsync-gui"
METAINFO = "io.github.marius_27.cloudsync_gui.metainfo.xml"
PYTHON_VERSION = "3.14"


@dataclass(frozen=True)
class Tool:
    name: str
    url: str
    sha256: str


APPIMAGETOOL = Tool(
    "appimagetool-1.9.1-x86_64.AppImage",
    "https://github.com/AppImage/appimagetool/releases/download/1.9.1/"
    "appimagetool-x86_64.AppImage",
    "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
)
RUNTIME = Tool(
    "runtime-20251108-x86_64",
    "https://github.com/AppImage/type2-runtime/releases/download/20251108/"
    "runtime-x86_64",
    "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
)

APPRUN = """#!/bin/sh
# Starts the application with the Python inside this AppImage.
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/python/bin/python{version}" -I -m cloudsync_gui.main "$@"
"""

# Parts of the standard library no desktop application of ours uses.
STDLIB_UNUSED = ("test", "idlelib", "turtledemo", "ensurepip")


def version() -> str:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(project["project"]["version"])


def uv() -> str:
    found = shutil.which("uv")
    if found is None:
        raise SystemExit("uv not found: https://docs.astral.sh/uv/")
    return found


def run(*command: str | Path, cwd: Path = ROOT) -> str:
    result = subprocess.run(
        [str(part) for part in command],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def standalone_python() -> Path:
    """The root of uv's standalone CPython, installing it if needed."""
    run(uv(), "python", "install", PYTHON_VERSION)
    executable = Path(
        run(uv(), "python", "find", "--managed-python", PYTHON_VERSION).strip()
    ).resolve()
    root = executable.parents[1]
    if not (root / "lib" / f"python{PYTHON_VERSION}" / "os.py").is_file():
        raise SystemExit(f"Not a standalone Python installation: {root}")
    return root


def build_appdir(appdir: Path) -> Path:
    """Fill ``appdir`` with everything the AppImage holds; return it."""
    if appdir.exists():
        shutil.rmtree(appdir)
    with tempfile.TemporaryDirectory(prefix="cloudsync-build-") as scratch:
        work = Path(scratch)
        run(uv(), "build", "--wheel", "--no-sources", "--out-dir", work / "dist")
        wheel = next((work / "dist").glob("cloudsync_gui-*.whl"))
        requirements = work / "requirements.txt"
        requirements.write_text(
            run(
                uv(),
                "export",
                "--frozen",
                "--no-dev",
                "--no-hashes",
                "--no-emit-project",
                "--format",
                "requirements-txt",
            ),
            encoding="utf-8",
        )

        python_root = appdir / "usr" / "python"
        shutil.copytree(standalone_python(), python_root, symlinks=True)
        stdlib = python_root / "lib" / f"python{PYTHON_VERSION}"
        # uv marks its Pythons as managed by uv; this copy is the AppImage's own.
        (stdlib / "EXTERNALLY-MANAGED").unlink(missing_ok=True)
        for name in STDLIB_UNUSED:
            shutil.rmtree(stdlib / name, ignore_errors=True)
        python = python_root / "bin" / f"python{PYTHON_VERSION}"
        install = (
            uv(),
            "pip",
            "install",
            "--python",
            python,
            "--no-config",
            "--link-mode",
            "copy",
            "--compile-bytecode",
        )
        run(*install, "--requirements", requirements)
        run(*install, "--no-deps", wheel)

    apprun = appdir / "AppRun"
    apprun.write_text(APPRUN.format(version=PYTHON_VERSION), encoding="utf-8")
    apprun.chmod(0o755)
    icon = ROOT / "src" / "cloudsync_gui" / "assets" / f"{APP_ID}.svg"
    places = {
        LINUX / f"{APP_ID}.desktop": (
            appdir / f"{APP_ID}.desktop",
            appdir / "usr/share/applications" / f"{APP_ID}.desktop",
        ),
        icon: (
            appdir / f"{APP_ID}.svg",
            appdir / "usr/share/icons/hicolor/scalable/apps" / f"{APP_ID}.svg",
        ),
        LINUX / METAINFO: (appdir / "usr/share/metainfo" / METAINFO,),
    }
    for source, targets in places.items():
        for target in targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    (appdir / ".DirIcon").symlink_to(f"{APP_ID}.svg")
    return appdir


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME", "")
    root = Path(base) if base and Path(base).is_absolute() else Path.home() / ".cache"
    return root / "cloudsync-gui-build"


def fetch(tool: Tool) -> Path:
    """The tool from the cache, downloaded first if needed; always checked."""
    path = cache_dir() / tool.name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".partial")
        with urllib.request.urlopen(tool.url, timeout=60) as response:
            partial.write_bytes(response.read())
        partial.replace(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != tool.sha256:
        path.unlink()
        raise SystemExit(
            f"{tool.name}: SHA-256 {digest} is not the published {tool.sha256}; "
            "the download was removed"
        )
    return path


def build_appimage(appdir: Path, output: Path) -> Path:
    appimagetool = fetch(APPIMAGETOOL)
    appimagetool.chmod(0o755)
    runtime = fetch(RUNTIME)
    environment = dict(
        os.environ,
        ARCH="x86_64",
        # appimagetool is itself an AppImage: no FUSE needed to run it.
        APPIMAGE_EXTRACT_AND_RUN="1",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(appimagetool), "--runtime-file", str(runtime), str(appdir), str(output)],
        check=True,
        env=environment,
    )
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--out", type=Path, default=ROOT / "dist", help="output folder (dist)"
    )
    parser.add_argument(
        "--appdir-only",
        action="store_true",
        help="prepare the folder the AppImage is made from, without packing it",
    )
    arguments = parser.parse_args()
    out: Path = arguments.out.resolve()
    appdir = build_appdir(out / "AppDir")
    print(f"AppDir: {appdir}")
    if arguments.appdir_only:
        return 0
    appimage = build_appimage(
        appdir, out / f"CloudSync_GUI-{version()}-x86_64.AppImage"
    )
    print(f"AppImage: {appimage}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
