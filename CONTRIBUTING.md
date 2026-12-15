# Contributing / 参与开发

For Rust development, see [main](https://github.com/cnlnn/droidasc-mcp/blob/main/CONTRIBUTING.md). Rust 版开发说明见主分支。

## Python 0.2.x

For the [Python server](docs/python.md) only, run the following commands.
以下命令仅用于维护 [Python 版](docs/python.zh-CN.md)。

```sh
uv sync --locked --extra dev
uv run ruff check .
uv run pytest
```

Before publishing Python packages, run `uv build` and check the matching sdist and wheel with `scripts/verify_dist.py` on Python 3.12 or newer.
发布 Python 包之前，用 `uv build` 构建，再用 Python 3.12 或更高版本运行 `scripts/verify_dist.py`，核对同一版本的源码包和 wheel。

## Pull requests / 提交变更

Keep MCP results structured and paginated. Do not expose a generic shell or arbitrary CLI commands. Only commit APK fixtures with documented provenance and redistribution rights.

MCP 结果要有明确的字段和分页方式。不要开放通用 Shell 或任意命令执行接口。提交 APK 样例时，请说明来源和再分发许可。
