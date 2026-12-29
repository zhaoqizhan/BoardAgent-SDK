"""Build the portable Python application, containing no local data or site packages."""
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile, copytree
import zipapp

root = Path(__file__).resolve().parents[1]
destination = root / "dist/boardagent.pyz"
destination.parent.mkdir(exist_ok=True)
with TemporaryDirectory() as directory:
    package = Path(directory) / "boardagent"
    package.mkdir()
    copytree(root / "boardagent/web", package / "web")
    for path in (root / "boardagent").glob("*.py"):
        copyfile(path, package / path.name)
    (Path(directory) / "__main__.py").write_text(
        "from boardagent.__main__ import main\nraise SystemExit(main())\n", encoding="utf-8")
    zipapp.create_archive(directory, destination, compressed=True)
print(destination)
