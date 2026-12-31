"""Install a pinned, relocatable CMake under the current Linux ARM64 deployment."""
import hashlib
from pathlib import Path
import platform
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

URL = ("https://files.pythonhosted.org/packages/1e/97/c950850b00daf4a79c38a9f2e463dc75581a43a9575186439cff43cf4740/"
       "cmake-3.31.6-py3-none-manylinux_2_17_aarch64.manylinux2014_aarch64.whl")
DIGEST = "42d9883b8958da285d53d5f69d40d9650c2d1bcf922d82b3ebdceb2b3a7d4521"


def install():
    if platform.machine() != "aarch64" or platform.system() != "Linux":
        raise SystemExit("Linux ARM64 only")
    dest = Path("runtime/cmake")
    dest.parent.mkdir(exist_ok=True)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            archive = Path(tmp)/"cmake.whl"
            with urlopen(URL, timeout=30) as response:
                archive.write_bytes(response.read(30000000))
            if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
                raise SystemExit("CMake wheel checksum mismatch")
            with ZipFile(archive) as wheel:
                for entry in wheel.namelist():
                    if entry.startswith("cmake/data/"):
                        wheel.extract(entry, tmp)
            tree = Path(tmp)/"cmake/data"
            for program in (tree/"bin").iterdir():
                program.chmod(0o755)
            tree.rename(dest)
    subprocess.run([str(dest/"bin/cmake"), "--version"], check=True)


if __name__ == "__main__":
    install()
