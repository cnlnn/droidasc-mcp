# DroidASC MCP 1.0

[English](README.md) · 简体中文 · [v1.0.0-rc.1](https://github.com/cnlnn/droidasc-mcp/releases/tag/v1.0.0-rc.1)

Droid ASC MCP 服务可以直接读取本地 APK 和 DEX。比如，要看启动页调用了哪些方法，可以先从 Manifest 找到入口 Activity，再查看方法源码和调用图，无需导出整个应用。也可以直接在命令行查询，结果以 JSON 返回。

1.0 是继 Python 0.2.x 后的首个大版本，用 Rust 重写了服务端和反编译流程。**分析 APK 和 DEX 不需要 Python、Java 或 JADX。** 只有可选的 JVM class 反编译功能需要 Java 和 Vineflower。

## 下载

当前为 **1.0.0 的首个候选版本**，尚未发布正式版。0.2.x 是 Python 版本，启动命令和工具接口都不同。维护旧客户端时请查阅 [Python 接口文档](https://github.com/cnlnn/droidasc-mcp/blob/python/docs/python.zh-CN.md)。

| 平台 | 压缩包 | 校验文件 |
| --- | --- | --- |
| Linux x64 | [droidasc-native-1.0.0-rc.1-linux-x64.tar.gz](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-linux-x64.tar.gz) | [SHA-256](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-linux-x64.tar.gz.sha256) |
| Windows x64 | [droidasc-native-1.0.0-rc.1-windows-x64.tar.gz](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-windows-x64.tar.gz) | [SHA-256](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/droidasc-native-1.0.0-rc.1-windows-x64.tar.gz.sha256) |

解压前，用 Linux 的 `sha256sum` 或 PowerShell 的 `Get-FileHash` 计算压缩包的哈希，与对应的校验文件核对。解压后可以找到可执行文件、使用手册和许可证。

## 接入 MCP 客户端

将下面两个路径分别改成可执行文件和 APK 所在目录的绝对路径。客户端通过 stdio 启动服务，无需添加启动参数。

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

Windows 下，JSON 中的路径可写成 `C:\\Tools\\DroidASC\\droidasc-native.exe` 和 `D:\\APKs`。多个目录在 Windows 上用分号分隔，在 Linux 上用冒号分隔。不设置时，只允许读取服务进程工作目录下的文件。

使用本地 HTTP 客户端时，运行 `droidasc-native --http 8000`，连接 `http://127.0.0.1:8000/mcp`。这个接口没有身份验证，请勿对外开放。

## 查看一个 APK

1. 调用 `load_artifact`，传入 `{"path":"/srv/apks/sample.apk"}`。记下返回的 `analysis_id`，后续调用在同一会话中使用这个 ID。
2. 用这个 ID 调用 `apk_get_manifest` 找入口 Activity，或调用 `apk_list_classes`，用 `query: "MainActivity"` 搜索类名。
3. 将 ID 和返回的 `class_name` 传给 `apk_get_class_outline`。同名方法可能有多个重载，请使用完整的 `method_descriptor`。
4. 将 ID、类名和方法描述符传给 `apk_get_class_source` 看源码，或传给 `apk_disassemble_method` 看指令。要找调用方，用 `apk_get_call_graph` 并指定 `direction: "callers"`。
5. 查看完毕，用该 ID 调用 `close_artifact`。

不用 MCP 也可以直接查询。把 APK 放在当前目录，按实际包名、类名和方法签名替换示例：

```sh
./droidasc-native sample.apk
./droidasc-native sample.apk 'Lcom/example/MainActivity;'
./droidasc-native sample.apk 'Lcom/example/MainActivity;' 'Lcom/example/MainActivity;->onCreate(Landroid/os/Bundle;)V'
```

三条命令依次列出前 200 个类、查看指定类、查看单个方法。在 PowerShell 中，把 `./droidasc-native` 换成 `.\droidasc-native.exe`。

## 如何理解结果

默认输出 Java 风格的源码，即使原程序用 Kotlin 编写。查看内部类时可以选 `nested_classes=true`；要尝试还原 Kotlin，单独选 `source_language="kotlin"`。源码与指令不一致时，以 DEX 指令为准。调用图显示指令中声明的目标，运行时实际调用的实现可能不同。

在 F-Droid 和 Termux 的 236 个固定样本中，**222 个类**能分别通过 `javac` 编译。其中 **30 个**通过方法句柄调用编译器隐藏的合成方法，不用这项回退的有 **192 个**。这项测试不代表整个 APK 能重新构建。[测试方法](native/quality.zh-CN.md) · [验收数据](https://github.com/cnlnn/droidasc-mcp/releases/download/v1.0.0-rc.1/acceptance.json)

## 从源码构建

```sh
cargo build --release --locked --manifest-path native/Cargo.toml
```

可执行文件位于 `native/target/release/`。分页、配置和源码选项见[原生版手册](native/README.zh-CN.md)，测试步骤见[贡献指南](CONTRIBUTING.md)。

[更新记录](CHANGELOG.md) · [安全说明](SECURITY.md) · [Apache-2.0 许可证](LICENSE) · [第三方声明](NOTICE)
