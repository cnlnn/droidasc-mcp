# DroidASC MCP · Python 0.2.x

[English](README.md) · [Python 接口文档](docs/python.zh-CN.md) · [Rust 主分支](https://github.com/cnlnn/droidasc-mcp/blob/main/README.zh-CN.md)

这里维护旧版 Python 服务。新用户请使用 [Rust 发行包](https://github.com/cnlnn/droidasc-mcp/releases/tag/v1.0.0-rc.1)。本分支包含未发布的修改，不等同于旧版安装包。

## 从源码启动

需要 Python 3.10 或更高版本、Git 和 uv。在仓库根目录执行：

```sh
uv sync --locked --extra dev
uv run droidasc-mcp
```

默认使用 stdio。将 `DROIDASC_MCP_ALLOWED_ROOTS` 设为允许读取的目录。请用 `asc_ping` 查看配置。

[更新记录](CHANGELOG.md) · [安全说明](SECURITY.md) · [许可](LICENSE)
