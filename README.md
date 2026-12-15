# DroidASC MCP · Python 0.2.x

[简体中文](README.zh-CN.md) · [Python reference](docs/python.md) · [Rust on main](https://github.com/cnlnn/droidasc-mcp/blob/main/README.md)

This branch maintains the Python server. For a new installation, use the [Rust release](https://github.com/cnlnn/droidasc-mcp/releases/tag/v1.0.0-rc.1). This tree includes changes that were never published as Python packages.

## Run from source

Use Python 3.10 or later, Git and uv. From the repository root:

```sh
uv sync --locked --extra dev
uv run droidasc-mcp
```

The server uses stdio by default. Set `DROIDASC_MCP_ALLOWED_ROOTS` to your input directories. Use `asc_ping` to check the configuration.

[Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [License](LICENSE)
