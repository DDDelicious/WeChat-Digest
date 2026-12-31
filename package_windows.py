"""Build from the Git index plus the original PSF embedded Python archive."""
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

RUNTIME = "python-3.11.9-embed-amd64.zip"
CHECKSUM = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
FILES = """DEMO.md LICENSE THIRD_PARTY_NOTICES.md Start-Demo.cmd Start-Workspace.cmd workspace.py
Start-Notifications.cmd notifications.py notification_feed.py windows_notifications.ps1 docs/notifications.md
Start-Visible-Row.cmd visible_row.py visible_row.ps1
app.py brief.py collection.py collector.py daily.py deadlines.py
demo.py digest.py message_query.py message_store.py model_client.py
web/index.html web/styles.css web/app.js web/collection.js web/digest.js web/favicon.svg""".split()


def git(*args):
    return subprocess.check_output(["git", *args])


def check(data):
    secret = os.environ.get("DEEPSEEK_API_KEY", "").strip().encode()
    if (secret and secret in data) or re.search(rb"sk-[A-Za-z0-9_-]{20,}", data):
        raise ValueError("Potential API credential detected; export cancelled")


def verify_archive(path, files):
    """Require exactly the approved inputs, including their uncompressed bytes."""
    expected = {"WeChat-Digest/" + name: data for name, data in files.items()}
    with zipfile.ZipFile(path) as package:
        entries = package.infolist()
        if len(entries) != len(expected) or set(package.namelist()) != set(expected):
            raise ValueError("Unexpected, duplicate or missing package entry")
        for entry in entries:
            original = expected[entry.filename]
            check(original)
            if entry.file_size != len(original) or package.read(entry) != original:
                raise ValueError("Distribution content mismatch")


def write_archive(output, files):
    # Never overwrite a verified archive with a partial build or a failed secret check.
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temporary = Path(folder) / output.name
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as package:
            for name, data in files.items():
                check(data)
                info = zipfile.ZipInfo("WeChat-Digest/" + name)
                info.compress_type = zipfile.ZIP_DEFLATED
                package.writestr(info, data)
        verify_archive(temporary, files)
        os.replace(temporary, output)


def build():
    archive = Path(".private") / RUNTIME
    if sha256(archive.read_bytes()).hexdigest() != CHECKSUM:
        raise ValueError("Unexpected Python runtime checksum")
    tree = git("write-tree").decode().strip()
    files = {}
    for path in git("ls-tree", "-r", "--name-only", tree).decode().splitlines():
        data = git("show", f"{tree}:{path}")
        check(data)
        if path in FILES:
            files[path] = data.replace(b"\n", b"\r\n") if path.endswith(".cmd") else data
    if not set(FILES) <= files.keys():
        raise ValueError("Missing distribution files")
    with zipfile.ZipFile(archive) as runtime:
        for name in runtime.namelist():
            if Path(name).name != name:
                raise ValueError("Unexpected runtime entry")
            data = runtime.read(name)
            if name == "python311._pth":
                data += b"\r\n..\r\n"
            files["runtime/" + name] = data
    output = Path("exports/WeChat-Digest-Multi-Row-Windows-x64.zip")
    write_archive(output, files)
    print(tree, len(files), sha256(output.read_bytes()).hexdigest())


if __name__ == "__main__":
    build()
