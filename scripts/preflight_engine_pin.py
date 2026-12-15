"""Check that exact candidate packages resolve the reviewed engine over public Git."""

import argparse
import os
import re
import subprocess
import tarfile
import tempfile
import zipfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath

SOURCE_URL = "https://github.com/cnlnn/droidasc-mcp.git"
SOURCE_SUBDIRECTORY = "third_party/droidasc_sourcefixes"
ENGINE_PIN = re.compile(
    rf"droidasc\s*@\s*git\+{re.escape(SOURCE_URL)}@"
    rf"([0-9a-f]{{40}})#subdirectory={SOURCE_SUBDIRECTORY}"
)


def engine_pin(artifact: Path) -> str:
    if artifact.suffix == ".whl":
        with zipfile.ZipFile(artifact) as archive:
            (name,) = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
            metadata = archive.read(name)
    else:
        with tarfile.open(artifact) as archive:
            (member,) = [
                item
                for item in archive
                if item.isfile()
                and PurePosixPath(item.name).name == "PKG-INFO"
                and len(PurePosixPath(item.name).parts) == 2
            ]
            with archive.extractfile(member) as stream:
                metadata = stream.read()
    requirements = BytesParser().parsebytes(metadata).get_all("Requires-Dist", [])
    engine = [item for item in requirements if re.match(r"droidasc\b(?!-)", item, re.I)]
    if len(engine) != 1 or (match := ENGINE_PIN.fullmatch(engine[0])) is None:
        raise ValueError(f"{artifact}: expected one immutable, reviewed Droid ASC Git pin")
    return match[1]


def check_public_pin(source_sha: str) -> None:
    # Resolve the same object pip will fetch, without a checkout cache, credential
    # helper, or the caller's URL rewrites masking a missing public object.
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
    )
    with tempfile.TemporaryDirectory(prefix="droidasc-engine-pin-") as root:
        git = ["git", "-C", root, "-c", "credential.helper=", "-c", "core.askPass="]
        for command in (
            ["init", "--quiet"],
            ["fetch", "--quiet", "--depth=1", "--no-tags", SOURCE_URL, source_sha],
            ["cat-file", "-e", f"FETCH_HEAD:{SOURCE_SUBDIRECTORY}/pyproject.toml"],
        ):
            subprocess.run([*git, *command], env=env, check=True, timeout=45)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifacts", nargs="+", type=Path)
    parser.add_argument("--source-sha", help="Also confirm the CI release job's expected SHA")
    args = parser.parse_args()
    try:
        pins = {engine_pin(artifact) for artifact in args.artifacts}
        if len(pins) != 1:
            raise ValueError("candidate packages disagree on the Droid ASC Git pin")
        (pin,) = pins
        if args.source_sha is not None and args.source_sha != pin:
            raise ValueError(f"candidate pin {pin} does not match expected pin {args.source_sha}")
        check_public_pin(pin)
    except (
        OSError,
        ValueError,
        subprocess.SubprocessError,
        tarfile.TarError,
        zipfile.BadZipFile,
    ) as exc:
        parser.exit(1, f"Engine pin preflight failed: {exc}\n")
    print(f"Public Git resolves Droid ASC {pin} from {SOURCE_SUBDIRECTORY}")


if __name__ == "__main__":
    main()
