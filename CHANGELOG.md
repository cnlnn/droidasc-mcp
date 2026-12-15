# Changelog

## [1.0.0-rc.1](https://github.com/cnlnn/droidasc-mcp/releases/tag/v1.0.0-rc.1) · 2026-12-15

This first 1.0 release candidate replaces the withdrawn preview. Run `droidasc-native` directly
on Linux or Windows x64. APK and DEX analysis no longer requires a Python
launcher, a JDK or JADX. The 0.2.x Python interface is documented [separately](https://github.com/cnlnn/droidasc-mcp/blob/python/docs/python.md).

This prerelease restores more Compose callbacks, exception handlers and
Kotlin constructors. Of 236 classes tested, 222 compiled individually,
including 30 that needed method handles. [Test details](native/quality.md).

这是 Rust 版的首个发布候选版本，取代已撤回的旧预发布包。Linux 和 Windows x64 用户可直接运行
`droidasc-native`，分析 APK 和 DEX 不再需要 Python、JDK 或 JADX。
旧客户端请参考 [Python 接口](https://github.com/cnlnn/droidasc-mcp/blob/python/docs/python.zh-CN.md)。

本版改进了 Compose 回调、异常处理和 Kotlin 构造器还原。236 个样本中，222 个类
可以单独编译，其中 30 个使用方法句柄。[测试详情](native/quality.zh-CN.md)。

Versions 0.2.3 through 0.2.5 were withdrawn. Their entries below are historical.
0.2.3 至 0.2.5 已下架，下文保留当时的变更记录。

[Python release history / Python 版本记录](https://github.com/cnlnn/droidasc-mcp/blob/python/CHANGELOG.md)
