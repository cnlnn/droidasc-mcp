# DroidASC MCP 1.0

English · [简体中文](README.zh-CN.md) · [v1.0.0-rc.1](https://github.com/cnlnn/droidasc-mcp/releases/tag/v1.0.0-rc.1)

The Droid ASC MCP server opens local **APK, DEX, JAR and AAR** files. Read an Android manifest, trace DEX calls or inspect a Java library without exporting the whole archive. The same executable also works as a JSON command-line tool.

The Rust server needs no Python, Java or JADX for APK and DEX analysis or for listing JVM classes and reading their declarations. Only JVM source rendering needs Java.

## Download

This is a **release candidate**, not the final 1.0.0 build. The Python packages on the 0.2.x line use a different launcher and tool set. For an existing Python client, see the [Python reference](https://github.com/cnlnn/droidasc-mcp/blob/python/docs/python.md).

| Platform | Archive | Checksum |
| --- | --- | --- |
| Linux x64 | [droidasc-native-1.0.0-rc.1-linux-x64.tar.gz](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-linux-x64.tar.gz) | [SHA-256](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-linux-x64.tar.gz.sha256) |
| Windows x64 | [droidasc-native-1.0.0-rc.1-windows-x64.tar.gz](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-windows-x64.tar.gz) | [SHA-256](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-windows-x64.tar.gz.sha256) |

Compare the archive digest with the linked checksum before extracting. Use `sha256sum` on Linux or `Get-FileHash` in PowerShell. The archive contains the executable, the manual and the licenses.

## Connect an MCP client

Set the executable path and the directory containing your APKs. The client starts the server over stdio, without arguments.

```json
{
  "mcpServers": {
    "droidasc": {
      "command": "/opt/droidasc/droidasc-native",
      "env": {
        "DROIDASC_MCP_ALLOWED_ROOTS": "/srv/apks"
      }
    }
  }
}
```

On Windows, use paths such as `C:\\Tools\\DroidASC\\droidasc-native.exe` and `D:\\APKs` in JSON. Separate multiple directories with `;` on Windows or `:` on Linux. Without this setting, the server uses its working directory.

For a local HTTP client, run `droidasc-native --http 8000` and connect to `http://127.0.0.1:8000/mcp`. The endpoint has no authentication. Keep it on loopback.

## Inspect a JAR or AAR

Open the archive with `load_artifact`, then pass its `analysis_id` to `apk_list_jvm_classes`. Use the exact returned `path`, for example `org/example/Widget.class` or `classes.jar!/org/example/Widget.class`, with `apk_get_jvm_class_outline` or `apk_get_jvm_class_source`. Source requests render one class at a time. DEX call graphs do not cover JVM bytecode.

The [source build](native/README.md#optional-jvm-source) supports CFR on JDK 8 and 11 and Vineflower on JDK 17, 21 and 25. The RC1 downloads predate CFR support and the Windows Java path fix.

The source build also indexes JVM method calls, field reads and writes, and direct inheritance without a JDK. See [DEX and JVM queries](native/README.md#dex-and-jvm-queries) for graph selectors and source export.

## Inspect an APK

1. Call `load_artifact` with `{"path":"/srv/apks/sample.apk"}`. Keep the returned `analysis_id` for this session.
2. Pass that ID to `apk_get_manifest` to find the entry activity, or to `apk_list_classes` with `query: "MainActivity"`.
3. Pass the ID and a returned `class_name` to `apk_get_class_outline`. Copy the full `method_descriptor` to distinguish overloads.
4. Use the same ID, class and descriptor with `apk_get_class_source` or `apk_disassemble_method`. To see callers, use `apk_get_call_graph` with `direction: "callers"`.
5. Call `close_artifact` with the ID when finished.

For a quick look without MCP, put the APK in the working directory and substitute its actual class and method names:

```sh
./droidasc-native sample.apk
./droidasc-native sample.apk 'Lcom/example/MainActivity;'
./droidasc-native sample.apk 'Lcom/example/MainActivity;' 'Lcom/example/MainActivity;->onCreate(Landroid/os/Bundle;)V'
```

The first command lists up to 200 classes. The next two print a class and a single method. In PowerShell, use `.\droidasc-native.exe` instead of `./droidasc-native`.

## Reading the output

Java is the default, including for Kotlin bytecode. Try `nested_classes=true` for an inner class or `source_language="kotlin"` for a supported Kotlin class. These are separate modes. When the source and the disassembly disagree, use the DEX instructions. The call graph shows declared targets, not runtime dispatch.

On a fixed set of 236 F-Droid and Termux classes, `javac` compiled **224** individually from the source build, compared with **222** from RC1. Both builds compiled **192** without method handles. These are class-level results, not an APK rebuild. [Test conditions](native/quality.md) · [RC1 results](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/acceptance.json)

## Build from source

```sh
cargo build --release --locked --manifest-path native/Cargo.toml
```

The executable is in `native/target/release/`. See the [native manual](native/README.md) for paging, configuration and source modes, or [Contributing](CONTRIBUTING.md) for tests.

[Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Apache-2.0](LICENSE) · [Third-party notices](NOTICE)
