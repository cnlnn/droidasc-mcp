# Contributing / 参与开发

## Rust 1.0

Run these commands from the repository root with Rust, Node.js, JDK 17, Gradle and the Android SDK installed.
On Windows, use `droidasc-native.exe`. The JDK and Android SDK are for building and testing the fixture, not for running the packaged APK reader.

在仓库根目录执行以下命令。开发环境需要 Rust、Node.js、JDK 17、Gradle 和 Android SDK。Windows 下的可执行文件名为 `droidasc-native.exe`。JDK 和 Android SDK 用于构建和测试样例，使用发布包读取 APK 时不需要安装。

```sh
cargo build --release --locked --manifest-path native/Cargo.toml
gradle -p tests/fixtures/android :app:assembleDebug
node native/check.mjs tests/fixtures/android/app/build/outputs/apk/debug/app-debug.apk
```

For decompiler changes, add a case that exercises the new rule and one that looks similar but must stay unchanged. If evaluation order or exceptions can change, compare the outputs of the original and recompiled fixtures. See [source tests](native/quality.md).

修改反编译器时，请同时提供一个应该命中新规则的样例和一个相似但不应该命中的反例。涉及求值顺序或异常处理时，还要比较原始样例与复编样例的运行结果。详见[源码测试](native/quality.zh-CN.md)。

Python 0.2.x: [development instructions / 开发说明](https://github.com/cnlnn/droidasc-mcp/blob/python/CONTRIBUTING.md).

## Pull requests / 提交变更

Keep MCP results structured and paginated. Do not expose a generic shell or arbitrary CLI commands. Only commit APK fixtures with documented provenance and redistribution rights.

MCP 结果要有明确的字段和分页方式。不要开放通用 Shell 或任意命令执行接口。提交 APK 样例时，请说明来源和再分发许可。
