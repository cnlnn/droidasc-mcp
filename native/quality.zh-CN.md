# Java 和 Kotlin 还原测试

[English](quality.md) · [下载验收数据](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/acceptance.json)

## RC1 之后的源码构建版

沿用下述样本和编译条件，单类通过 224/236，困难样本通过 33/37。新增通过的两个类都用到了方法句柄。排除方法句柄后仍为 192/236，嵌套类按宿主去重后仍为 137/164。共 5 份源码发生变化，原有通过项无回退。剩余 12 个类产生 34 条编译诊断。这里没有执行真实应用，不代表运行时行为等价。

## 1.0.0-rc.1，2026-12-15

从 F-Droid 取 128 个类，从 Termux 取 108 个类。每次通过 MCP 请求一个 DEX 类，按分页顺序拼接返回的 Java 源码，不改源码，直接交给 Java 17 的编译器。类路径包含 Android SDK 35 和原始 DEX 声明，不使用 Relink，也不用上一个样本编译出的类。

| 统计对象 | 前一开发版本 | 当前版本 |
| --- | ---: | ---: |
| 单个 DEX 类 | 190/236 | 222/236 |
| 排除方法句柄回退 | 190/236 | 192/236 |
| 原有困难样本 | 26/37 | 32/37 |
| 困难样本排除方法句柄回退 | 26/37 | 26/37 |
| 嵌套源码按宿主去重 | 137/164 | 137/164 |

新增通过的 32 个类都用独立的 `javac` 进程重新编译过新旧源码。两个类直接还原了回调，另外 30 个类使用[方法句柄](README.zh-CN.md#合成方法和名称)，其中包括新增通过的 6 个困难样本。核对这 30 个类的编译产物后，62 个调用的名称、访问权限、分派方式和签名都与原声明相符。

仍有 14 个类复编失败，共 77 条诊断。排除所有标记为 `Java only:` 或 `DEX singleton:` 的类后，另有 185 个类通过。嵌套源码按最外层宿主计数，不与单类成绩相加。

表格对比的是重写期间的两个开发快照。候选版重新打包后的测试范围和结果见页首的验收数据。

## 开发快照的跨平台复验

Linux 使用原始 APK。为了复验 Windows 版本，把这两个 APK 的全部 3 个 DEX 原样装进只含 DEX 的 ZIP 文件，每个条目都核对了 SHA-256。两边分别解压安装包，在 Linux 和 Windows 11 x64 实机上读取这两份 ZIP，生成声明依赖，重新反编译并逐类编译。236 份源码的哈希和每个类的编译结果均与原 APK 测试一致。两个安装包另用完整测试 APK 验证了 stdio 和 HTTP。

## 行为测试

真实应用只做编译检查，不执行应用代码。运行测试使用仓库内的样例：先执行原始类，再对还原源码编译出的类运行相同输入，比较输出。21 组 Java 和 Kotlin 样例共 272 行输出一致；另有 504 组控制流输出一致。通过这些样例并不能证明整个 APK 可以重建，或所有输入下行为相同。

从仓库根目录运行：

```sh
cargo build --release --locked --manifest-path native/Cargo.toml
node native/flow-smoke.mjs native/target/release/droidasc-native
node native/roundtrip.mjs native/target/release/droidasc-native
```

先设置 `JAVA_HOME` 和 `NATIVE_ANDROID_TOOLS`，分别指向 JDK 和 Android SDK 的 build-tools 目录。完整的对照测试还需要 Kotlin 编译器和对照工具，见[环境配置与历史记录](quality.md#run-the-controlled-tests)。
