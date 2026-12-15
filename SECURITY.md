# Security / 安全说明

## Reporting / 报告问题

Use [GitHub private vulnerability reporting](https://github.com/cnlnn/droidasc-mcp/security/advisories/new). Include the server version, platform and a minimal example. Keep sensitive APKs, credentials and private paths out of public issues.

请通过 [GitHub 私密漏洞报告](https://github.com/cnlnn/droidasc-mcp/security/advisories/new) 提交问题，注明服务版本、运行平台和最小复现步骤。不要在公开 Issue 中上传敏感 APK、凭据或内部路径。

## Local files / 本地文件

Set `DROIDASC_MCP_ALLOWED_ROOTS` to the directories containing the files you intend to share. The default is the server's working directory. Use a dedicated directory, not your home folder.

用 `DROIDASC_MCP_ALLOWED_ROOTS` 指定允许客户端读取的目录。默认值是服务的工作目录。建议单独存放样本，不要把整个用户主目录开放给客户端。

Rust 1.0 runs each MCP session in a worker process. The Python server runs analysis in a separate process group. Neither isolates a hostile input like a virtual machine. Use an offline disposable VM for untrusted samples.

Rust 1.0 为每个 MCP 会话启动独立工作进程。Python 版用单独的进程组运行分析。进程隔离不能替代虚拟机。处理来源不明的样本时，请使用断网的临时虚拟机。

## HTTP

The native HTTP endpoint has no authentication. Keep it on loopback and do not forward it to a shared network.

原生版 HTTP 接口没有身份验证，请只在本机使用，不要将端口转发到共享网络。

