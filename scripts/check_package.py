"""Checks a built wheel of Helie: python3 scripts/check_package.py dist/helie-X.Y.Z-py3-none-any.whl

- it holds the helie command and every file the installer reads (HELIE_FILES), under helie/;
- its version is the one of VERSION;
- installed in a new virtual environment, without network, `helie --version` answers that version.
"""
import os
import re
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main(wheel):
    with open(os.path.join(ROOT, "VERSION"), encoding="utf-8") as f:
        version = f.read().strip()
    with open(os.path.join(ROOT, "install-coordinator.sh"), encoding="utf-8") as f:
        files = re.search(r"^HELIE_FILES=\(\n(.*?)\n\)$", f.read(), re.M | re.S).group(1).split()
    names = set(zipfile.ZipFile(wheel).namelist())
    missing = [rel for rel in ["install-coordinator.sh", "__init__.py", "cli.py", "__main__.py"] + files
               if "helie/" + rel not in names]
    if missing:
        sys.exit("missing from the wheel: %s" % ", ".join(missing))
    if not os.path.basename(wheel).startswith("helie-%s-" % version):
        sys.exit("the wheel %s is not version %s" % (os.path.basename(wheel), version))
    with tempfile.TemporaryDirectory(prefix="helie-wheel-") as tmp:
        venv = os.path.join(tmp, "venv")
        subprocess.run([sys.executable, "-m", "venv", venv], check=True)
        env = dict(os.environ, PIP_DISABLE_PIP_VERSION_CHECK="1")
        subprocess.run([os.path.join(venv, "bin", "python"), "-m", "pip", "install", "-q", "--no-index", wheel],
                       check=True, env=env)
        out = subprocess.run([os.path.join(venv, "bin", "helie"), "--version"], capture_output=True, text=True, check=True)
        if out.stdout.strip() != "helie %s" % version:
            sys.exit("helie --version says %r" % out.stdout.strip())
    print("%s: %d files, helie %s" % (os.path.basename(wheel), len(names), version))


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
