"""Provision standalone Google Smali components and Vineflower for acceptance."""

import hashlib
import os
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

VINEFLOWER = (
    "https://repo.maven.apache.org/maven2/org/vineflower/vineflower/1.12.0/vineflower-1.12.0.jar",
    "1dfcfe974395734fa467ce620661c7623d05ba83670de0529b1fbd63ff548b9d",
)
SMALI = (
    (
        "https://dl.google.com/dl/android/maven2/com/android/tools/smali/smali/3.0.9/"
        "smali-3.0.9.jar",
        "98e917b1b1e4f5aa48e74c97fee786645725e9b79e9842e3d7e50f65896553f1",
    ),
    (
        "https://dl.google.com/dl/android/maven2/com/android/tools/smali/smali-util/3.0.9/"
        "smali-util-3.0.9.jar",
        "4673762894ba4156081fc5c642f74d6e78aef8b1a9c7702d691e3171d8cc1153",
    ),
    (
        "https://dl.google.com/dl/android/maven2/com/android/tools/smali/smali-baksmali/3.0.9/"
        "smali-baksmali-3.0.9.jar",
        "e7d0166945565a87f3997d1aea8779202dbb6cb0585a39ee20bab8a2f5ba87f6",
    ),
    (
        "https://repo.maven.apache.org/maven2/com/google/code/gson/gson/2.11.0/gson-2.11.0.jar",
        "57928d6e5a6edeb2abd3770a8f95ba44dce45f3b23b7a9dc2b309c581552a78b",
    ),
    (
        "https://repo.maven.apache.org/maven2/com/beust/jcommander/1.64/jcommander-1.64.jar",
        "156be736199c990321d9ff77090b199629cfc9865e2d6c13f7cd291bb1641817",
    ),
    (
        "https://repo.maven.apache.org/maven2/org/antlr/antlr-runtime/3.5.2/"
        "antlr-runtime-3.5.2.jar",
        "ce3fc8ecb10f39e9a3cddcbb2ce350d272d9cd3d0b1e18e6fe73c3b9389c8734",
    ),
    (
        "https://repo.maven.apache.org/maven2/org/antlr/antlr/3.5.2/antlr-3.5.2.jar",
        "5ac36c2acfb0a0f3d37dafe20b5b570f2643e2d000c648d44503c2738be643df",
    ),
    (
        "https://repo.maven.apache.org/maven2/org/antlr/stringtemplate/3.2.1/"
        "stringtemplate-3.2.1.jar",
        "f66ce72e965e5301cb0f020e54d2ba6ad76feb91b3cbfc30dbbf00c06a6df6d7",
    ),
    (
        "https://repo.maven.apache.org/maven2/org/antlr/ST4/4.0.8/ST4-4.0.8.jar",
        "58caabc40c9f74b0b5993fd868e0f64a50c0759094e6a251aaafad98edfc7a3b",
    ),
    (
        "https://repo.maven.apache.org/maven2/antlr/antlr/2.7.7/antlr-2.7.7.jar",
        "88fbda4b912596b9f56e8e12e580cc954bacfb51776ecfddd3e18fc1cf56dc4c",
    ),
)


def download(archive, url, expected):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=120) as source, archive.open("wb") as target:
                digest = hashlib.sha256()
                while block := source.read(1024 * 1024):
                    target.write(block)
                    digest.update(block)
            if digest.hexdigest() != expected:
                raise RuntimeError("JAR digest mismatch")
            return
        except urllib.error.HTTPError as error:
            if error.code not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2 ** (attempt + 1))


def install(folder, url, expected):
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / url.rsplit("/", 1)[1]
    if target.exists():
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"Existing JAR digest mismatch: {target}")
        return target
    with tempfile.TemporaryDirectory(dir=folder) as root:
        partial = Path(root) / "download.jar"
        download(partial, url, expected)
        partial.replace(target)
    return target


def main():
    from setup_dexlib import ARTIFACTS

    home = Path("artifacts/standalone-smali").resolve()
    for url, expected in ARTIFACTS + SMALI:
        install(home / "lib", url, expected)
    jar = install(home.parent, *VINEFLOWER)
    env = f"DROIDASC_MCP_SMALI_HOME={home}\nDROIDASC_MCP_VINEFLOWER_JAR={jar}\n"
    if os.getenv("GITHUB_ENV"):
        with Path(os.environ["GITHUB_ENV"]).open("a", encoding="utf-8") as output:
            output.write(env)
    print(env, end="")


if __name__ == "__main__":
    main()
