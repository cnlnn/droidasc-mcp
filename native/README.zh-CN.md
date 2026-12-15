# DroidASC Native 1.0

[English](README.md)

运行 `droidasc-native`（Windows 为 `droidasc-native.exe`）默认通过 stdio 与 MCP 客户端通信。使用 Streamable HTTP 时，运行 `droidasc-native --http 8000`，连接 `http://127.0.0.1:8000/mcp`。接口不验证身份，只应在本机使用。

Rust 程序直接读取 APK 和 DEX，也能列出 JAR、AAR 中的类并查看声明，无需安装 Python、Java 或 JADX。只有反编译 JVM class 时才需要 Java 和反编译器。

从仓库根目录构建：

```sh
cargo build --locked --release --manifest-path native/Cargo.toml
native/target/release/droidasc-native
```

## 会话与配置

`DROIDASC_MCP_ALLOWED_ROOTS` 指定允许读取的目录。Linux 用冒号分隔，Windows 用分号分隔，默认值是进程的工作目录。请在受控环境中使用可信文件。

每个 MCP 会话有独立的工作进程。`load_artifact` 创建文件快照并返回 `analysis_id`。同一会话里的查询共用这份快照。调用 `close_artifact` 或退出进程后，快照随之释放。取消执行中的请求会终止工作进程，原来的 ID 和分页游标也会失效，需要重新连接并打开文件。

| 环境变量 | 默认值 | 限制范围 |
| --- | ---: | --- |
| `DROIDASC_MCP_MAX_APK_BYTES` | 2 GiB | 输入文件大小和各个 DEX 的累计大小 |
| `DROIDASC_MCP_MAX_DEX_SESSION_BYTES` | 4 GiB | 单个工作进程的快照、DEX 缓存、嵌套 JAR、JVM 关系记录、查询缓存及临时类文件共用的预算 |
| `DROIDASC_MCP_TIMEOUT_SECONDS` | 120 | 单次请求的超时秒数 |
| `DROIDASC_MCP_JAVA_TIMEOUT_SECONDS` | 请求超时 | 可单独缩短 Java 子进程时限，包含读取输出和等待退出 |
| `DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES` | 2 GiB | Linux 工作进程的虚拟地址空间 |

`server_status` 中的 `private_bytes` 统计私有文件的字节数，不能用它估算进程的常驻内存。

## 工具

| 用途 | MCP 工具 |
| --- | --- |
| 会话 | `server_status`, `load_artifact`, `close_artifact`, `apk_get_summary` |
| 文件与差异 | `apk_list_entries`, `apk_get_resource_content`, `apk_list_native_libraries`, `apk_diff`, `apk_diff_entries` |
| 清单与签名 | `apk_get_manifest`, `apk_get_bundle_manifest`, `apk_get_signing_info` |
| 资源 | `apk_list_resources`, `apk_get_resource_values`, `apk_get_resource_xml` |
| DEX 声明 | `apk_list_classes`, `apk_get_class_outline`, `apk_list_methods`, `apk_get_class_hierarchy`, `apk_search_members` |
| 源码与指令 | `apk_get_class_source`, `apk_disassemble_method`, `apk_search_method_bodies` |
| 字符串 | `apk_search_strings`, `apk_get_string_constants`, `apk_find_string_references` |
| 引用与调用 | `apk_find_references`, `apk_find_method_references`, `apk_find_field_references`, `apk_find_type_instructions`, `apk_get_call_graph` |
| JVM 类 | `apk_list_jvm_classes`, `apk_get_jvm_class_outline`, `apk_get_jvm_class_source` |
| DEX 和 JVM | `get_class_hierarchy`, `get_call_graph`, `find_references`, `search_symbols` |
| 源码查询 | `search_source`, `get_decompilation_diagnostics`, `export_sources` |

## DEX 和 JVM 查询

混合归档用 `domain` 选择 `dex` 或 `jvm`，默认优先直接包含的 DEX。JVM 关系索引在首次查询时构建，关闭句柄时释放，不启动 Java。同一类存在多个版本时，用 `apk_list_jvm_classes` 返回的 `path` 指定图的起点。以下是 `get_call_graph` 的参数示例：

```json
{"analysis_id":"1","domain":"jvm","method_descriptor":"Lorg/example/Widget;->draw(I)V","direction":"both","depth":2}
```

JVM 调用图默认按 `exact` 返回指令中的符号目标。设置 `resolution_mode: "candidates"` 后，虚方法和接口调用会附上可能的实现路径，出向图首页还会单列 LambdaMetafactory 的实现句柄。这些信息不代表运行时分派。JVM 类型引用目前只统计字段和方法指令中的所属类。

JVM 符号、引用、继承和调用图查询支持 `jvm_release`。例如传入 17 时，每个 JAR 独立选择不高于 17 的最高版本。这是按物理条目筛选，不模拟 JVM 读取清单加载类。不指定版本时清单保留所有版本；用路径选中多版本类的图或继承起点时，按起点版本筛选，基础版本按 8 处理。格式无效的内嵌 JAR 列入 `skipped_non_zip_jars`，CRC 错误或路径冲突仍会终止查询。

`search_symbols` 默认不区分大小写，按包含关系匹配。可设置 `case_sensitive: true`，或将 `match_mode` 改成 `prefix`、`exact`。完整描述符始终精确匹配。每个句柄可复用最近一次符号查询和源码行查询的结果。原有 `apk_*` 工具的匹配规则不变。

`search_source` 和 `export_sources` 可传 `include_diagnostics: true` 查看引擎实际使用的源码转换，不依靠扫描注释判断。

`search_source` 按 `query` 字面值匹配源码行，用 `class_name` 指定 DEX 类或用 `path` 指定 JVM 类。用 `next_offset` 翻页。省略类选择器时，可从 `class_offset: 0` 开始，读完当前类后按 `next_class_offset` 继续。`get_decompilation_diagnostics` 报告源码中的回退标记，不代表编译结果。

`export_sources` 只返回文本，不在服务端写文件。源码仓库提供导出客户端，目标目录必须不存在。省略 `--package` 导出全部类。查看 `manifest.json` 可核对文件哈希、原始选择器和失败记录。导出 JVM 源码需配置反编译后端。

```sh
node native/export-sources.mjs sample.apk new-directory --package org.example
node native/export-sources.mjs sample.apk project-directory --layout project
```

默认的 `physical` 模式逐类输出。DEX 还支持 `layout: "project"`，把无包名的类和相应类型引用移到 `$dex$unnamed` 包，供多文件一起编译。原始 DEX 描述符、字符串常量和查询参数不变。每份源码使用独立子目录，保留 Java 文件名；映射见清单里的 `project.descriptor` 和 `project.java_name`。按包筛选不会自动补齐依赖。

工程模式还检查同一 DEX 中相邻的对象分配和父类初始化。遇到被优化掉的子类构造器时，按实际调用签名生成委托构造器，标记为 `project_constructor`。调用方需要和还原后的子类一起编译。这不是原始 DEX 声明。

`get_decompilation_diagnostics` 的 `declarations` 列出父类、接口、构造器数量、仅返回类型不同的重载，以及声明中引用的无包名类型。它不运行编译器。工程导出不生成 Android 构建项目，也不保证所有优化后的 DEX 都能还原成合法 Java。

需要单独编译部分工程源码时，可用 JDK 17 和 ASM（含 asm-commons）转换 `DexHeaders.java` 生成的声明包：`java -cp "$ASM_CP" native/Relink.java --project-headers headers.jar project-headers.jar`。转换会调整名称和合成成员的可见性，不计入原始单类复编率。

## 类名、方法与分页

命令行只传文件路径时，程序以 JSON 列出前 200 个类。再传一个类描述符可以查看整类；最后加上完整的方法描述符可以只看一个方法。描述符包含分号和括号，建议用单引号包起来。

```sh
./droidasc-native sample.apk 'Lorg/example/Foo;' 'Lorg/example/Foo;->run(I)V'
```

MCP 的 `class_name` 接受 `org.example.Foo`、`org/example/Foo` 或 `Lorg/example/Foo;`。反汇编和调用图可以传完整的 `method_descriptor`，也可以传 `class_name` 和 `method_name`，遇到重载再用 `descriptor` 指定签名，例如 `(I)V`。

调用图默认展开一层。传完整方法描述符时默认返回被调用方，拆开传参时默认分别返回调用方和被调用方。可用 `direction` 指定 `callers` 或 `callees`。调用图保留递归边，但同一节点只展开一次。图中的目标来自指令，不能据此确定运行时调用的是哪个实现。

- 游标分页：把 `next_cursor` 传给下一次请求的 `cursor`。保持工具、ID 和筛选条件不变，可以调整每页条数。
- 偏移分页：将 `next_offset` 作为下次的 `offset`，直到返回 null。不要同时传游标和偏移量。源码偏移按 Unicode 码点计算，每个 ID 只缓存最近一次请求的源码。
- 文件内容：`data_base64` 是当前页，`next_byte_offset` 是下一页的字节偏移，摘要对应整个文件。

## Java 和 Kotlin 源码

`apk_get_class_source` 默认输出一个 DEX 类的 Java 风格源码。传 `method_descriptor` 可只查看选定方法。下列选项用于整类请求，按需选择一种：

| 选项 | 返回内容 |
| --- | --- |
| `include_nested=true` | 当前类及能确认归属的内部类。各类保留二进制名称，在同一 Java 文件中并列声明。 |
| `include_enclosing=true` | 从内部类向上查找最外层宿主。响应中 `class_name` 指向宿主，`requested_class` 是原请求类。 |
| `nested_classes=true` | 尝试在宿主内部声明成员类。无法核实嵌套关系时，`source_unit.layout` 回退到 `package_companions`。 |
| `inline_anonymous=true` | 在创建位置还原匿名对象。若无法确认构造过程和捕获变量，则保留单独的类。 |
| `source_language="kotlin"` | 只处理单个 Kotlin 类，不与上面的选项混用。 |

`origin` 包含 DEX 记录的源文件名，以及可用的 Kotlin 元数据和外层声明。`source_unit.members` 记录各成员所在的 DEX 和源码范围。嵌套布局下，父类和子类的范围可以重叠。`selected_member` 从 0 开始计数。

类名中的 `$` 不能证明嵌套关系。普通内部类需要可追溯的外层声明。缺少这类元数据的单抽象方法适配器还要检查构造调用、接口、捕获字段和回调目标。检查范围限于当前输入，外部调用、动态加载和运行时拼接的反射名称可能无法识别。

Kotlin 输出支持部分 final 类、简单构造器、默认访问器及类型为 `Int`、`Boolean`、`String`、`String?` 的属性，还可还原部分整数运算、分支和 `when` 表达式。元数据与实际指令不一致，或遇到不支持的实现时，工具会返回错误。

## 合成方法和名称

Java 无法直接表示的名字会加上 `$dex$` 前缀并转义。查询方法和引用时仍要用原始 DEX 名称。枚举常量顺序、构造参数和初始化过程都能确认时，整类输出使用 `enum`，否则保留底层实现。

有些合成方法在虚拟机中可调用，但 `javac` 会隐藏它们。无法直接还原原表达式时，整类 Java 输出可能带有 `Java only: exact DEX calls`。这段辅助代码按原类名、方法名和签名使用 `MethodHandles.lookup()` 与 `invokeExact`，不绕过访问检查。运行生成的代码时仍要有原始方法和支持方法句柄的虚拟机。这些辅助方法不会出现在 DEX 调用图中。

## 搜索、资源与签名

字符串搜索使用字面量。字符串引用区分大小写，字符串池和指令搜索忽略大小写。类列表先按区分大小写的描述符前缀筛选，再按不区分大小写的 `query` 搜索。引用工具逐条返回指令位置，同一个方法里多次引用会有多条记录。

使用 `include_xml=true` 获取清单 XML。资源表可能同时包含多种设备配置的值，不能据此断定设备最终采用哪一个。签名信息只列出元数据，不验证签名。

资源模板为 `artifact://{analysis_id}/manifest.xml` 和 `artifact://{analysis_id}/class/{class_name}`。类名可以写成点分形式，也可以对完整描述符做百分号编码。提示模板有 `artifact_triage`、`trace_behavior`、`compare_artifacts`，只返回文本。

## 可选工具

- JVM 源码：将 `DROIDASC_MCP_JAVA` 指向 Java 可执行文件。JDK 8、11 使用 CFR 0.152，把 `DROIDASC_MCP_CFR_JAR` 设为 `node native/setup-vineflower.mjs --cfr` 输出的路径。JDK 17、21、25 使用 Vineflower 1.12.0，把 `DROIDASC_MCP_VINEFLOWER_JAR` 设为 `node native/setup-vineflower.mjs` 输出的路径。脚本校验 SHA-256，服务不自动下载。两项同时设置时优先使用 Vineflower。
- 单类复编：`node native/relink.mjs app.apk 'Lexample/ScreenKt;' new-output-dir`。需要 JDK、Android SDK、dexlib2 和 ASM，配置见[复编参数](README.md#optional-apk-recompilation)。Relink 会调整编译器看到的声明，结果单独统计。
- 测试与打包：从仓库根目录运行 `node native/check.mjs path/to/fixture.apk`。使用 `node native/package.mjs BINARY FIXTURE_APK OUTPUT_DIR` 在当前平台打包，再用 `node native/verify-package.mjs OUTPUT_DIR FIXTURE_APK RECEIPT_JSON` 复验解压后的程序。

## 来源与许可

`radguard/` 基于 [RadGuard](https://github.com/MG1937/radguard/tree/6535e121a5923b54111619001de7f25872575895)，按 Apache-2.0 许可使用。修改涉及 DEX 041、方法选择、类型描述符、控制流和 Java 输出。详见[上游许可](https://github.com/MG1937/radguard/blob/6535e121a5923b54111619001de7f25872575895/LICENSE)。
