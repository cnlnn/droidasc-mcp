# DroidASC MCP 0.2.x：Python 接口

[English](python.md) · [Rust 1.0 使用说明](https://github.com/cnlnn/droidasc-mcp/blob/main/README.zh-CN.md)

本文记录 Python 工作树的接口，供维护旧客户端时查阅。它包含未发布的改动，不能当作 v0.2.2 的接口清单。v0.2.3 至 v0.2.5 已下架。

## 快速开始

不设置工具档案即可使用统一分析流程：调用 `load_artifact(path)`，确认返回的能力，
再用同一个 `analysis_id` 查摘要、Manifest、类或引用；结束后调用 `close_artifact`。
不确定允许访问哪些路径时，先调用 `asc_ping`。

## 兼容工具

下列旧工具仍可调用。依赖原工具列表的客户端可设置 `DROIDASC_MCP_TOOL_PROFILE=legacy`。

| 工具 | 用途 |
| --- | --- |
| `asc_ping` | 查看适配器、ASC 版本和当前运行限制 |
| `asc_apk_info` | 返回文件大小、SHA-256、Manifest 和 DEX 条目 |
| `asc_list_apk_entries` | 分页列出 APK 内容、资源、assets 和 native ABI |
| `asc_read_apk_entry` | 有界读取 UTF-8/base64 内容，支持二进制 XML 解码 |
| `asc_manifest_summary` | 分页返回组件、Intent Filter 和权限来源 |
| `asc_get_manifest` | 解码并分页读取 `AndroidManifest.xml` |
| `asc_list_classes` | 按包名前缀分页列出类 |
| `asc_get_class_source` | 定位并反编译单个类 |
| `asc_find_refs` | 跨 DEX 查找字符串、类型、方法、字段引用；直接继承/实现查询 |
| `asc_analyze_dex` | 分析裸 DEX 或明确指定的 DEX 集合，保留来源和哈希 |
| `asc_open_dex_session` | 创建哈希绑定、容量受限的不可变 DEX 会话 |
| `asc_query_dex_session` | 查询指定会话，保留原始哈希和 DEX 来源 |
| `asc_close_dex_session` | 关闭会话并释放私有文件 |
| `asc_signing_inventory` | 签名容器与证书指纹清单，不执行密码学验签 |
| `asc_inspect_artifact` | 容器能力清单，可选一并返回 Manifest 头部与 native ABI 摘要 |
| `asc_open_artifact_session` | 将所选容器中的直接 DEX 接入现有会话工作流 |
| `asc_diff_dex_sessions` | 对比哈希绑定版本的声明身份、声明属性或静态方法代码 |
| `asc_secret_candidates` | 固定模式检索 DEX 字符串，返回脱敏候选与精确位置 |

Python 版直接读取 DEX 041，按需构建索引。未安装 C 扩展时使用 Python 实现。
Smali 输出仍由 ASC CLI 生成。

- [容器、证书与版本对比](REVERSE_WORKFLOW.md)
- [DEX 查询测试](NATIVE_QUERY_VALIDATION.md)
- [接口差异](COMPETITOR_API_AUDIT.md)

`asc_inspect_artifact(include_summary=true)` 在同一份哈希绑定响应中补充条目数、ABI 清单和
Manifest 包名、版本与 SDK 声明；Manifest 诊断、ABI 总数与截断状态单独返回，不读取 DEX 正文。
`trace_exact_method` 提示可直接接收 `class_name` 与 `method_name`，用可选的
`target_descriptor` 指定重载原型，也保留完整 `method_descriptor` 入口。
默认档案另提供 `trace_behavior` 和 `compare_artifacts`，可直接用已打开的句柄取证。
`artifact_triage` 可把已脱敏候选的 `dex_entry` 和 `string_index` 传给字符串引用查询，
用 `include_string_values=false` 只取静态指令位置，不返回原字符串。
候选扫描在总预算内覆盖长字符串和重复命中，按 `next_offset` 续页。
每条结果保留 UTF-16 与 Unicode 码点范围；显式请求原值但无法内联时，`value_omitted` 标明原因。

`apk_get_signing_info` 默认只盘点签名容器，不需要 JVM。配置
`DROIDASC_MCP_APKSIGNER_JAR` 指向 Android SDK Build Tools 的 `lib/apksigner.jar`，并准备
JDK 17+（`DROIDASC_MCP_JAVA` 或 `PATH`），可用 `verify=true` 对不可变 APK 实际验签。
`min_sdk`、`max_sdk` 可限定 Android API 范围；未指定时沿用 apksig 默认值。
结果区分验签通过、失败和无法判定，返回已验证签名者的指纹，但不判断证书信任。
验证外置 APK v4 签名时，使用 `verify=true` 并通过 `v4_signature_path` 显式传入
允许目录内的 `.idsig` 文件，API 范围须覆盖 API 30 或更新版本。结果记录该文件的
SHA-256、大小和验证状态，不会自动读取同目录下的同名文件。

### 统一句柄接口

默认的 `artifact` 档案提供职责明确的 DEX 工具：
`apk_list_classes`、`apk_list_methods`、类结构、方法源码与反汇编、调用、引用、搜索和有界图。
全部接收 `load_artifact` 返回的 `analysis_id`。方法可用完整 `method_descriptor`，
或精确 `class_name`、`method_name` 加重载原型 `descriptor`；模糊或部分成员查询单独使用
`apk_search_references`。`apk_find_type_instructions` 默认按字面子串查显式类型操作数；
可用 `type_match="regex"` 搜索原始 Dalvik 描述符，例如 `^Lexample/(?:First|Second);$`。
宽类型关系仍使用 `apk_find_type_references`。指定非数组类描述符和索引关系，并传
`type_array_scope="include_components"`，也可找到以该类为元素的数组引用。平铺分页
保留原始描述符，以 `array_dimensions` 返回维数（标量为 0）。默认匹配和显式指令查询不变。
原通用查询工具仍可调用，但不重复展示。

`apk_list_classes` 也能用同一个不可变句柄分页查看纯 JVM 归档，包括 AAR 内第一层
JAR。混合归档默认仍走 DEX；传 `class_scope="all"` 同时查两类，或用 `"jvm"` 只查 JVM。
加 `prefix_case_sensitive=false` 可按字面前缀忽略大小写，不改变 `query` 的子串规则，也不改写结果中的原始类名。
同名但来源不同的条目不合并。用 `apk_diff(left_analysis_id, right_analysis_id)` 比较
两个不可变句柄中的类及其来源，按 `next_offset` 续页；不比较字节码内容或行为，也不反编译 JVM。
要查看 JVM 类的 Java 源码，配置可选 Vineflower 后端，把列表返回的精确物理路径
`path` 传给 `apk_get_jvm_class_source(analysis_id, path)`。
声明为 Multi-Release 的 JAR 按实际类名匹配各版本来源，`path` 保留原始条目，
`jvm_release` 标明版本目录，不推断运行时会加载哪一份。
要继续查 APK 中未提供定义的父类型，先显式加载库 JAR 或 Android SDK 的 `android.jar`，
再把它的句柄作为 `platform_analysis_id` 传给 APK 的
`apk_get_class_hierarchy(hierarchy_view="navigation")`。一次查询即可沿着 DEX 和 JAR
声明继续查，DEX 定义优先，续页时沿用两个句柄。只查 JAR 时，可用
`apk_get_jvm_class_outline(section="hierarchy")` 指定基础目录的 `.class` 路径。
两个视图都保留所用 JAR 类条目和 SHA-256；缺失定义标为外部类型，不查主机 classpath。
Manifest 组件较多时，响应可能因字节预算少于请求的行数；用 `next_offset` 继续取下一页。

`apk_get_class_hierarchy` 默认层级结果不变。传 `hierarchy_view="navigation"`，可按
`next_offset` 继续查看传递父类型、外部类、精确所属方法与直属内部类。该视图读取 DEX
系统注解，不根据类名里的 `$` 猜关系，并区分已提供的定义和外部声明；不推断运行时行为。

`apk_get_method_relationships` 接受完整 DEX 方法描述符，可分页查父类与接口声明、包内
已声明的重写和实现。返回类型参与匹配，桥接方法与协变返回方法保持独立。
`external_supertype` 表示父类型定义不在输入中；`candidate_override` 只是外部方法的候选关系，
并未确认重写或运行时分派。

调用操作数里的类没有声明该方法时，可把原始完整描述符交给
`apk_get_method_relationships(declaration_view="superclass")`。结果保留原始描述符，
返回最近一个已提供的类声明、完整签名、层数和 DEX 条目，可据此打开源码。
此视图不查接口或主机 classpath，也不推断运行时分派。

原始操作数的所属类型是接口时，用 `declaration_view="interfaces"` 分页查看已提供的
父接口精确声明及缺失的父接口。存在多个声明时保留各自证据，不自动选择调用目标。
所属类型是普通类时，用 `declaration_view="class_interfaces"` 查看该类及已提供父类所连接的
接口声明。缺失父类和缺失接口分别列出，不判断类方法与接口方法哪个优先。
反过来，从已提供的方法声明找调用点，可向 `apk_find_method_references` 传入完整方法描述符
和 `reference_view="declaration_candidates"`。精确引用仍保留；额外的继承候选单独标注，
不改写原始操作数、DEX 条目或指令偏移。平铺和分组都可续页，不推断运行时调用目标。

`apk_get_declaration_metadata` 无需反编译即可读取类、字段、方法和参数注解，以及明确写入
DEX 的静态字段初值。可用完整 `method_descriptor` 或 `field_descriptor` 选定一个成员。
分页保留值类型、父节点、注解可见性和 DEX 字节偏移；长字符串可用 `dex_entry` 和
`string_index` 交给 `apk_read_dex_string` 分页读完。未编码的默认值不会被当成初值返回。

只知道注解类型时，用 `apk_find_annotation_declarations` 跨 DEX 查直接标注的类、字段、
方法和参数。可按声明类型及 DEX 可见性过滤，再凭完整成员签名和原始 DEX 字节偏移去
`apk_get_declaration_metadata` 读值。反查只读注解头，不扫描指令，不把嵌套值或继承当作直接标注。
`dex_entry` 是当前句柄的分析条目标识；原始归档路径从对应 `sources` 记录的 `container_entry`
取，来源表较大时可用 `source_inventory` 分页。

只需组件清单时，调用 `apk_get_manifest(analysis_id, view="compact")`，可查看包与 SDK
信息、请求的权限名称，以及组件名称、声明的状态、权限和 Intent Action 名称。
默认最多取 1,000 行，仍受服务端行数和字节预算约束。默认 `view="detailed"` 仍为
100 行，保留原始声明、权限来源和解析状态、完整 Filter、metadata 与 Provider 路径规则。
紧凑视图不推断 Android 默认值。
严格查询遇到 Activity 重名时，组件页可以传 `allow_ambiguous_activities=True`。
详细、`combined`、紧凑视图都按原始顺序保留每条声明对应的行和 `source.component_index`，详细行
保留原始属性。重名声明和
指向重名目标的别名分别标注状态与数量。总数按整份 APK 清单或所选 AAB 模块计算，不受分页影响。
工具不替 Android 选择目标，也不判断样本能否安装或启动。
用 `apk_get_manifest(analysis_id, view="launchers")` 分页查看启动入口声明。仅当同一个
Intent Filter 内同时声明 `MAIN` 和 `LAUNCHER` 或 `LEANBACK_LAUNCHER` 时，才列出相应
Activity 或 alias。禁用入口仍保留，附原始组件和 Filter 顺序；同一清单中的 alias 目标会单独标注
及区分声明先后。`effective_enabled` 仅合并静态的应用和组件声明，不解析资源布尔值、不推断设备上实际显示的入口。
详细或 `combined` 视图可传 `resolve_intent_resources=True`，把 Intent `<data>` 的资源引用
关联到 APK 或所选 AAB 模块资源表中的静态值。原始声明不改写；每条 `resource_evidence`
用 `selector` 关联 `intent_resource_lookups`，可核对声明的配置和资源表 SHA-256。Android 15
URI 相对匹配组单独保留。主题、框架、动态引用和未追踪的资源别名会注明原因，不推断设备实际匹配。
组件续页继续传同一选项；多个组件超出字节预算时自动缩短当前页。单个超大值可用单独的资源值分页接口。
用 `view="combined"` 同时取详细组件和解码 XML，或用 `view="compact", include_xml=True`
同时取紧凑组件和解码 XML。XML 能放入响应时只在首个组件页返回；若 `xml_complete=false`，
省略 `view`，用 `include_xml=True` 从 `xml_next_offset` 开始分页读取 XML。
详细视图和紧凑视图都可用 `response_byte_limit=1048576` 申请更大的响应。默认仍为 256 KiB。
`combined` 可按服务端配置上限申请，组件续页保持同一预算；紧凑附带 XML 仍最多 1 MiB。
如果单行装不下，从 `offset=0` 改用 `include_xml=True, page_unit="characters"`，
或在分页 JSON Manifest 资源上设 `page_unit=characters`。保持同一分页单位按 `next_offset`
续读，直接拼接 `xml` 不加分隔符，并用 `xml_sha256` 校验完整 UTF-8 XML。
HTTP 下读取较大响应时，可用 `--transport streamable-http --http-json-response` 启动服务，
避免客户端的 SSE 单事件上限。默认仍为 SSE，使用默认响应预算并续页即可。
能直接读取 MCP `structuredContent` 的客户端可在 Manifest 和资源调用中显式传
`structured_only=True`，省掉成功响应中的重复文本。只读文本的客户端保持默认即可。

兼容模式可设置 `DROIDASC_MCP_TOOL_PROFILE=artifact_preview`。用 `load_artifact(path)`
打开文件后，同一 `analysis_id` 可调用 `apk_get_summary`、`apk_get_manifest`、
`apk_list_entries`、`apk_get_resource_content`、`apk_get_signing_info` 和
`apk_list_native_libraries`（按页返回 ABI、路径和大小）。
查询代码时将该值传给 `asc_query_dex_session.session_id`，首次代码查询才准备 DEX；
最后调用 `close_artifact`。元数据与代码共用不可变快照、原始哈希、容量配额和生命周期。

遇到方法重载歧义时，用响应中的 `candidate_lookup` 调用 `apk_search_members`，按方法名
精确匹配（`member_match="exact_name"`、`case_sensitive=true`）。按 `next_offset` 续页，取得
所需候选的 `descriptor` 后，以 `method_descriptor` 重试原工具。普通成员搜索仍默认忽略大小写、按名称子串匹配。

分析 APKS/XAPK 时，从 `apk_get_summary` 取得 `nested_apk` 的精确路径，
再调用 `apk_open_split(analysis_id, path)`。返回的子包句柄可独立查询 Manifest、
资源、签名清单和包内 DEX，并保留子包 SHA-256、外层容器 SHA-256 与 ZIP 原始路径。
子包和外层分别关闭。

若整包因重名类返回 `duplicate_class`，从 `apk_get_summary` 取 `kind="dex"` 的精确路径，
传给 `apk_open_dex_entry(analysis_id, path)`。独立子句柄只查选中的物理 DEX；`dex_origin`
记录父包 SHA-256、原始条目路径和成员 SHA-256，关闭父句柄后仍可查询。整包重名检查不变。
AAB 也可打开已选模块的 `assets/`、`res/`、`root/` 等目录下的物理 `.dex`；从
`apk_list_entries` 取精确路径，归档类别仍按所在目录显示。AAR 支持 `classes.jar!/` 下的
第一层条目。APKS/XAPK 先打开子 APK。

AAB 默认只准备所选模块 `dex/` 目录的代码。要联合搜索或对比普通和内嵌 DEX，调用
`load_artifact(path, module=..., include_embedded_dex=true)` 新开句柄。只纳入所选模块
已识别目录中的物理 `.dex`，不纳入其他模块、包级元数据或嵌套归档内的 DEX。
`apk_get_summary` 会列出实际 `dex_entries` 和覆盖范围；代码结果保留原始路径和模块。
遇到重名类仍可单独打开物理条目。静态分析不证明这些 DEX 会在运行时加载。

需要跨包查调用或引用时，把多个精确路径传给
`apk_open_split_set(analysis_id, paths=[...])`。返回的是独立的 DEX 句柄，可用于
`apk_get_method_calls`、`apk_find_method_references` 和 `apk_get_call_graph`。
每份 DEX 都保留原始子包路径、包内条目，以及子包和 DEX 的哈希。
此入口不会按设备选择安装集合，也不会合并 Manifest、资源或签名信息。
对于带二进制 `toc.pb` 的 APKS，可配置 `DROIDASC_MCP_BUNDLETOOL_JAR` 指向
[bundletool 1.18.3](https://github.com/google/bundletool/releases/tag/1.18.3) 的完整 JAR，
配合 JDK 17+，将完整的设备规格 JSON 对象传给 `apk_select_device_splits`。把返回的
`paths` 原样传给 `apk_open_split_set` 即可分析该设备匹配的 DEX。选择时不连接设备、
不解包 APK、不执行安装，XAPK 仍需显式选路径。

`apk_get_resource_content` 默认每页 128 KiB。ZIP 容器和独立 DEX 均可在打开句柄后用
`max_bytes` 显式请求最多 1 MiB；编码后若超过响应预算，按 `next_byte_offset` 继续取。
无句柄的旧工具仍最多 128 KiB。HTTP 读取大页时优先用 `--http-json-response`。
句柄接口的相对选择器也接受 Windows `\` 分隔符，返回仍为标准 ZIP 路径；原始 ZIP 条目校验不变。
`mime_type` 表示解码后的 XML 类型，或根据文件名推测的类型；来源见
`mime_type_source`。按文件名推测不代表验证过内容格式。
AAR 的 `apk_list_entries(kind="native")` 也会列出 `jni/<abi>/*.so` 和 ABI，
与专用原生库清单一致。清单响应可能因字节预算少于 `limit` 行，按 `next_offset` 续读。
可显式传 `response_byte_limit=1048576` 请求更大一页，仍受服务端响应预算约束。
客户端可直接读取 `structuredContent` 时，可设 `structured_only=true` 省去重复文本。

Linux 上，输入与临时目录位于支持 reflink 的同一文件系统时，服务创建独立 inode 的
写时复制快照；不支持、跨文件系统或普通 `/tmp` 为 tmpfs 时回退为字节复制。
两条路径都用整包 SHA-256 绑定快照并检查源文件是否变化，也按同样的逻辑字节计入配额。
如果 `/tmp` 不同盘，可在启动前把 `TMPDIR` 指向输入所在文件系统的私有临时目录。
标准 Python 安装包不包含实验性的 Linux x86-64 快照程序。

预览还保留状态、DEX 版本对比与候选密钥工具。全部旧工具和资源 URI 在所有模式下
继续可调用；需要恢复原工具列表时，显式选择 `legacy`。
句柄资源入口为 `droidasc://analysis/{analysis_id}/manifest` 和
`droidasc://analysis/{analysis_id}/class`，支持 `offset`、`limit` 和类入口的
`class_name` 查询参数；参数值须作 URI 编码。
较小的 DEX 会话结果仍内嵌 `sources`。结果返回 `source_inventory` 时，将同一个
会话 ID 或分析 ID 填入 `resource_template`，按 `next_offset` 续页并核对每页的 `input_id`。
`apk_get_summary` 返回 `dex_count` 而不内嵌 `dex_entries` 时，按 `next_offset` 读取
所有 `items` 中 `kind="dex"` 的条目，即可取得完整的所选 DEX 列表。
需要完整的解码 XML 或 Java 反编译文本时，使用
`droidasc://analysis/{analysis_id}/manifest.xml{?module,response_byte_limit}` 或
`droidasc://analysis/{analysis_id}/class.java{?class_name,response_byte_limit}`。
默认 worker 编码响应预算为 256 KiB；可显式传入 `response_byte_limit=1048576`，
仍受 `DROIDASC_MCP_MAX_OUTPUT_BYTES` 控制。通过 HTTP 读取大文档时建议使用
`--http-json-response`，或转用上述 JSON 分页入口。
需要让源码页同时带方法和字段链接时，调用
`apk_get_class_source(analysis_id, class_name, include_member_references=True)`。
它与 `apk_get_class_source_metadata` 使用同一分页渲染路径，响应过大时按字节预算
自动缩短本页，使用 `next_offset` 继续读取。链接位置按完整源码的
Unicode 码点计数，不是 DEX 指令偏移。
如果超长单行返回 `retry_page_unit=characters`，从 `offset=0` 改用
`page_unit="characters"`，之后保持模式不变，按 `next_offset` 续读并直接拼接
`source`。专用源码链接接口和分段 JSON 资源也接受该参数。
`source_sha256` 校验完整 UTF-8 源码；链接只在包含其起点的页返回一次，
即使跨页也保留原始起止坐标和成员身份。
若链接携带 `paged_fields`，将 `link_index` 和对应的 `link_field` 传给
`apk_get_class_source_metadata`，使用该字段自己的 `next_offset` 拼回 `link_value`。
DEX 声明和搜索列表出现 `page_limited_by=response_bytes` 时，本页会少于请求行数。
保持筛选条件不变，按 `next_offset` 继续，不要自行计算 `offset + limit`。

反汇编和方法体搜索都可设置 `operand_text_format="flat"`，用于复制匹配不带花括号的调用
和数组构造指令，例如 `v0, v1` 或 `v0 ... v4`。调用文本的参数描述符用空格分隔；
字段操作数也可按 `Lpkg/Type;->value I` 原样复制搜索。不改变默认输出、方法和字段选择器
或指令偏移。
`invoke-polymorphic` 和 `invoke-polymorphic/range` 的 `flat` 文本显示原指令编码的
方法索引和原型索引。`polymorphic_operands` 同时保留声明方法描述符和调用点原型；
索引只对应当前分析的 DEX 条目，不代表运行时目标。

反汇编遇到大型数组或 switch 表时，会返回预览并标记
`payload.inline_complete=false`。把该行的 `instruction_offset` 作为
`payload_at` 传回同一方法的反汇编接口，再按 `next_offset` 读取全部元素或跳转项。
方法正文搜索仍匹配完整文本；`payload_match_offset` 是首个命中在完整文本中的字符偏移。
数组元素同时返回原始十六进制位模式和有符号十进制字符串。switch 跳转量以引用它的
switch 指令为起点，不以表的位置为起点。

超长 DEX 字符串会标记 `value_truncated=true`，`value_preview` 仅供展示。
将同一分析句柄下返回的 `dex_entry` 和 `string_index` 传给 `apk_read_dex_string`，
后续每页用 `next_offset` 作为 `character_offset`。偏移按解码后的 Unicode 码点计数，
`value_sha256_utf16le` 是完整 UTF-16LE 码元序列（无 BOM）的 SHA-256。
普通页直接拼接文本；`chunk_encoding=utf16le_base64` 时先逐页 Base64 解码再拼接字节，
以原样保留孤立代理码元。同一组 DEX 标识也可传给 `apk_find_string_references` 精确找引用，
无需提交整条字符串；分组结果使用 `target_field=string_index`，不按预览去重。

AAB 的 `module` 默认仍选 `base`，也可传精确名称、`["base", "feature"]`
这样的显式列表，或 `"*"` 选择全部模块，适用于 `load_artifact`、
`asc_inspect_artifact` 和 `asc_open_artifact_session`。联合查询保留模块与原始 DEX
来源，重复类定义直接报错。多模块摘要返回逐模块 `manifests`，不拼接成虚假单一清单；
读取清单时，给 `apk_get_manifest` 指定一个已选 `module`，或使用
`droidasc://analysis/{analysis_id}/module/{module}/manifest?offset=0&limit=100`。
摘要、结构化清单和 XML 视图支持读取模块的 AAPT2 protobuf 清单。`apk_get_resource_content`
按带模块前缀的路径读取时，也能解码模块 `res/` 下的该格式 XML。外部资源引用保持原样，
不解析为实际值。指定 `decode_xml=false` 可读取条目原始字节。可用
不知道资源名或 ID 时，先用 `apk_list_resource_symbols` 枚举表内声明。可按
`package_name`、`resource_type` 和区分大小写的 `name_prefix` 筛选；翻页时保持句柄、模块和筛选项不变，使用 `next_offset`。
APK 中同一声明的多个配置合为一行，不猜测继承自其他表的名称；AAB 中未分配 ID 的声明不会返回 `resource_id`。
把结果中的 `resource_name` 或 `resource_id` 直接交给下面的查询。

`apk_lookup_resource_ids(analysis_id, resource_ids, module)` 批量查询一个已选模块里
声明的数字资源 ID（如 `@0x7f0902ad`）对应的名称。同一工具也支持普通 APK 的
`resources.arsc`，接受二进制 XML 输出的 `@7F0902AD` 等写法；APK 不传 `module`。
`resource_ids` 也可混入 `@com.example:xml/config`、`?com.example:attr/themeTarget`
等完整资源名。命名结果返回 `resource_name`，只有能确定 ID 才返回 `resource_id`；
匹配区分大小写，不猜测未指定的包名。
传入 `include_file_paths=true` 可列出资源表直接引用的 ZIP 路径，包括被重命名的条目和
不同配置下的文件。将状态为 `member_present` 的路径传给 `apk_get_resource_content` 即可读取；
`member_missing` 表示当前归档或所选模块缺少对应文件。传入 `include_references=true`
还可列出各配置下标量值直接声明的资源与属性引用，保留原始 ID、表中记录的名称和动态标记。
传入 `include_style_references=true` 可查询样式的直接父样式，以及值为引用的样式条目，
每个条目保留其属性键。传入 `include_configurations=true` 可列出每个资源声明的配置，
并在一同请求的路径和引用中返回 `configuration_indices`（从零开始，对应该资源的
`configurations` 数组）。配置记录保留已识别的限定项、原始配置摘要和未识别项。
传入 `include_values=true` 可查看各配置的声明值，包括文本、UTF-16 样式范围、
数值及单位、空值、文件路径和直接引用。复合值包括样式父项和条目、按顺序排列的数组元素、
复数数量类别，以及属性格式、整数约束和枚举或位标志。AAB 还可返回其表内声明的
`styleable` 成员及宏的原始文本，但不展开宏。整条查值超出响应上限时，把单个资源名或 ID
交给 `apk_get_resource_value_page`。在同一 `value_offset` 下用 `value_page.next_member_offset`
续读子项；读完后，用 `value_page.next_value_offset` 并将 `member_offset` 归零，继续下一个声明值。
若单个字符串、字符串子项或宏原文超限，保持原有偏移并传入 `value_part="text"`。
用 `value_page.part_page.next_offset` 作为 `part_offset` 续读，按顺序拼接 Unicode
码点片段，并用完整文本的 UTF-8 字节校验 `text_sha256`。富文本还需从 `part_offset=0`
开始读取 `value_part="spans"`；样式位置以 UTF-16 计数，终点不包含在范围内。分段模式
一次只读取一个子项，读完各部分再推进子项或配置。不支持分段的超大字段仍会报
`response_limit`，不会跳项。
要检查同表目标，另行查询其 ID 或完整名称。
查询不选择设备配置、不应用样式继承、不跟踪别名，也不读取外部资源表。
嵌套 split 重建仍不支持。

对两个已打开的 ZIP 类产物，可用 `apk_diff_archive_entries` 按实际归档路径比较文件。
工具校验解压后内容的 CRC，并返回新增、删除、修改文件的 SHA-256 证据。`repacked`
表示解压后的内容相同，但压缩方式或压缩后大小不同。保持句柄、`prefix` 和 `change`
不变，按 `next_offset` 续页。计数覆盖整个前缀，`change` 只筛选返回行。两侧各沿用
句柄的 `max_uncompressed_bytes` 预算。不递归比较嵌套归档、不选择设备配置，也不验证签名。
类身份仍由 `apk_diff` 比较。

## 从源码运行

在仓库根目录运行 `uv sync --locked --extra dev`，再用 `uv run droidasc-mcp` 启动。
需要 Python 3.10 或更高版本、Git 和 HTTPS 访问 GitHub 的权限。依赖来源见[源码记录](../third_party/droidasc_sourcefixes/PROVENANCE.md)。

`operation="find_string_refs"`：可将字符串搜索结果的 `value` 原样传入，
按字面子串查找 `const-string` 和 `const-string/jumbo` 使用位置，无需转义正则或构建索引。
保留全量扫描计数、全局分页、严格 Unicode 解码及原始代码偏移。

## MCP 客户端配置

```json
{
  "mcpServers": {
    "droidasc": {
      "command": "/droidasc-mcp绝对路径/.venv/bin/droidasc-mcp",
      "env": {
        "DROIDASC_MCP_ALLOWED_ROOTS": "/APK所在目录"
      }
    }
  }
}
```

也可以启动 Streamable HTTP：

```bash
DROIDASC_MCP_ALLOWED_ROOTS=/APK所在目录 \
  .venv/bin/droidasc-mcp --transport streamable-http --host 127.0.0.1 --port 8000
```

端点为 `http://127.0.0.1:8000/mcp`。没有认证和 TLS 反向代理时，不要监听公网地址。

## 调用示例

```text
asc_apk_info(apk_path="/samples/app.apk")
asc_manifest_summary(apk_path="/samples/app.apk", limit=20)
asc_list_apk_entries(apk_path="/samples/app.apk", kind="resource", limit=100)
asc_read_apk_entry(apk_path="/samples/app.apk", entry_path="res/xml/config.xml")
asc_list_classes(apk_path="/samples/app.apk", prefix="com.example", limit=100)
asc_find_refs(apk_path="/samples/app.apk", kind="string", value="Authorization")
asc_find_refs(apk_path="/samples/app.apk", kind="extends", value="android.app.Activity")
asc_find_refs(apk_path="/samples/app.apk", kind="impl", value="java.lang.Runnable")
asc_get_class_source(apk_path="/samples/app.apk", class_name="com.example.MainActivity")
```

### APK 内容与组件研判

三个归档工具均返回 `apk_sha256`，跨资源、组件和代码关联时先核对哈希。
清单支持分类和区分大小写的字面路径前缀；其中 CRC 是 ZIP 声明值，不代表校验完成。
native 条目仅提供路径和 ABI，不等同于 ELF 分析。

条目读取默认返回 16 KiB，最多 128 KiB，二进制内容使用 base64；完整 XML 输入上限为 4 MiB。
`decoded`、`decoding_status`、`decoding_warnings`、`truncated`、`content_complete` 和
`crc_verified` 分别说明解码、告警、输出截断、内容完整性和 CRC 校验情况，不在文件系统解包。
资源 ID 尚不解析。正常的新 Android 属性也可能触发解码库告警，告警会保留，不直接判为加固。

结构化 Manifest 保留原始命名空间属性、组件顺序、Intent Filter、metadata、Provider 路径规则和
URI 授权规则，并标明权限来源。显式空权限清除继承要求；alias 未声明权限时不继承目标 Activity
或 application 权限。缺省 exported 和依赖资源的值保持未解析，不据此判定运行时可达或存在漏洞。
通过 `next_offset` 翻页；出现 `response_limit` 时降低页大小。
详见 [能力边界与验收](ARCHIVE_WORKFLOW.md)。

分页结果包含 `total`、`offset`、`limit`、`truncated` 和 `next_offset`。下一页直接使用
`next_offset`，为 `null` 时结束。响应预算可能缩短页面，不能直接加请求的 `limit`。
单行过大时明确报错，不静默丢弃。

引用结果来自 CLI 文本的尽力解析，字符串内换行可能拆分记录，`total` 是输出行数而非语义
引用数量。`--help` 等值作为查询数据而非 CLI 选项；匹配仍遵循 ASC 语义，字符串和类型查询
支持正则表达式，无效表达式明确报错。上游 CLI 在参数解析前保留了精确值 `--gui`，
因此该值会明确报错。方法和字段的精确类名支持 Java 名称和 Dalvik 描述符，模糊类名保留原语义。

`extends`、`impl` 查询只返回**直接**父类或接口声明，包括接口继承接口。
依赖要求已提高到 Droid ASC 0.1.2.post3，包含精确方法 Smali 和调试信息输出。
通过 `value` 传入 Java 类名或 Dalvik 描述符，这两类查询不接受类名过滤参数。
记录包含 `dex`、`class_name`、`relation`、`target`、`raw`，并标记
`relation_scope="direct"`；不代表传递继承关系或运行时分派图。无法识别的文本只保留
`raw`。`asc_analyze_dex(operation="find_refs", ...)` 也支持这两类查询。

解码与排序仅做一次，之后直接对快照分页。结果缓存 60 秒、最多 8 条，合计按解码
后的字符串和元组指针内存计费；同一查询合并执行，不同查询和缓存命中不再等待全局计算锁。
缓存以查询、
文件身份、大小和时间戳标识，不是内容寻址证据库。翻页期间不要修改 APK。

## 裸 DEX 分析

v0.2.3 提供。输入为允许目录内的 1-64 个 `.dex`
文件路径，总大小受 `DROIDASC_MCP_MAX_APK_BYTES` 限制。本工具不接收目录、APK 或 CompactDex。
支持 DEX 041 容器，所有输入合计最多 64 个逻辑 DEX 文件。

```text
asc_analyze_dex(dex_paths=["/samples/classes.dex", "/samples/classes2.dex"])
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="list_classes", prefix="com.example")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="get_class_source", class_name="com.example.Main")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="find_refs", kind="string", value="Authorization")
```

默认操作为 `info`。成功结果包含 `status="ok"` 和 `sources` 来源表，记录原路径、SHA-256、
文件大小、类数量及内部 `dex_entry`。类列表和源码返回 `dex_entry`，引用沿用尽力解析的
`dex` 字段。内部条目名称按输入顺序分配；翻页时保持顺序和原文件不变，并核对返回哈希。
每次调用重新导入与分析，不复用 APK 工具的跨请求缓存。

导入时校验标准小端 DEX 头（035/037/038/039/040）、固定 ID 表边界、文件大小、SHA-1
签名和 Adler-32 校验和。校验通过不代表方法体或运行时代码完整。原文件保持不变，仅在
私有临时目录中生成分析容器，在受监管进程内调用 ASC 公共模块入口；容器不是可安装 APK。
成功、失败、超时和取消后均清理临时文件。临时磁盘占用可能接近输入总大小的两倍，加 ZIP 开销。

DEX 041 的类清单、精确引用、发现、结构视图和索引直接按逻辑 header 读取原始物理字节，不需要 Java。
各逻辑条目共用一份物理快照；`snapshot_entry`、`stored_size_bytes`、`logical_header_offset` 和
`logical_size_bytes` 区分实际存储与逻辑归属。`sha256`/`container_sha256` 始终标识原始物理字节。
支持引用后续逻辑文件的共享池；发布会话前校验每个逻辑 header、签名与校验和。

ASC 类源码、方法伪代码与 Smali 在需要时使用临时选中 header 视图，`source_view` 单独记录该视图的哈希。
Baksmali 读取 DEX 041 时通过 dexlib2 临时转换为独立文件，优先使用
`DROIDASC_MCP_DEXLIB_HOME`，未配置时使用 `DROIDASC_MCP_SMALI_HOME` 中的 dexlib2。
旧 `operation="find_refs"` 适配器转换 DEX 041 需要显式配置
`DROIDASC_MCP_DEXLIB_HOME` 和 JDK 17+；无需 JVM 的查询请使用
精确引用操作。转换视图最多按原始物理字节的七倍加元数据预留磁盘，不替换原始快照。

重复类返回 `status="error", code="duplicate_class"`，最多展示 20 项冲突，不静默择一。
`get_manifest` 返回 `status="not_applicable", code="no_manifest"`。
输入、查询及引擎错误提供诊断码；成功但无引用为 `status="ok", total=0`。
路径策略、进程启动、超时、内存和外层输出限额失败仍为 MCP 工具错误。调用方需同时检查
MCP 错误和结构化 `status`。

本工具用于导出后的静态分析，不自动脱壳、不修复 DEX、不恢复缺失代码或运行时加密的方法体，
也不重建原始 Manifest 和资源。覆盖范围固定为 `supplied_files_only`，运行时完整性为
`unknown`。分析不可信 dump 仍需使用隔离环境。

## DEX 会话与精确方法

用 `asc_open_dex_session(dex_paths=[...])` 创建会话，再把返回的 `session_id` 传给
`asc_query_dex_session`。查询参数与 `asc_analyze_dex` 一致，结束时调用 `asc_close_dex_session`。
`input_id` 绑定按输入顺序排列的 DEX SHA-256、Schema 和 ASC 版本；UUID 会话标识不依赖全局当前样本。
原文件修改或删除不会改变已有会话，查询参数每次重新执行。复用的是已验证容器，**不是常驻反编译引擎**。

默认最多 4 个打开或准备中的会话，空闲 1800 秒过期，最多每 30 秒清理一次；容量不足时淘汰最久未用的
空闲会话。正在查询的文件不会被淘汰。关闭会话后禁止新查询，已有查询结束再清理，返回字段
`cleanup_pending` 标明是否仍等待。MCP 正常退出会清理文件，进程被强杀时仍可能留下系统临时目录。
未知或过期 ID 返回 `session_not_found`，不会自动重新加载已变化的原文件。

当前 Python 开发版的精确 DEX 查询、发现、结构视图和索引均不依赖 Java。
`get_method_source` 与 `apk_get_method_source` 的格式选择如下：

| `source_format` | 结果 |
| --- | --- |
| `auto`（默认）、`smali` | ASC 精确方法 Smali。需要 `debug_info=true` 时显式选 `smali`。 |
| `pseudocode` | ASC/DAD 按重建后的 DEX 方法身份生成伪代码，不需要 JVM，不保证可以编译。 |
| `baksmali` | 使用独立 Google Smali 和 JDK 17+，支持 `debug_info=true`。 |
| `java` | 仅保留旧参数，返回 `java_unavailable`，不自动切换格式。请改用 `pseudocode` 或 `smali`。 |

例如：`apk_get_method_source(analysis_id="...", method_descriptor="Lcom/example/Main;->check(I)Z", source_format="pseudocode")`。
按原选择器和 `next_offset` 续页，`source_sha256` 标识完整伪代码。

**可选组件。** 在仓库根目录显式运行以下脚本，下载并校验独立的 Smali 组件和 Vineflower。
把脚本输出的路径设为服务进程的环境变量。Smali 桥需要完整 JDK；Vineflower 仅用于
JAR 或 AAR 中指定物理路径的 JVM `.class`，不处理 DEX。两者都不是 ASC 伪代码的依赖。
通过 `DROIDASC_MCP_JAVA` 指定 JDK 的 `java` 可执行文件，也可以使用 `PATH`。

```sh
python scripts/setup_smali.py
export DROIDASC_MCP_SMALI_HOME="$PWD/artifacts/standalone-smali"
export DROIDASC_MCP_VINEFLOWER_JAR="$PWD/artifacts/vineflower-1.12.0.jar"
# 仅旧版 find_refs 转换 DEX 041 时需要
export DROIDASC_MCP_DEXLIB_HOME="$DROIDASC_MCP_SMALI_HOME"
```

要读取整类 Smali，调用
`apk_get_class_source(analysis_id="...", class_name="Lpkg/C;", source_format="baksmali")`。
此模式复用同一可选后端，从选定 DEX 输出类声明、字段、注解和全部已声明方法；可按原参数使用
`next_offset` 续页，行分页和字符分页均可拼回原文本并核对 `source_sha256`。传入
`debug_info=true` 可包含已编码的调试行号和局部变量。默认仍返回 ASC 文本，只有默认模式支持
`include_member_references=true`。

```text
asc_query_dex_session(session_id="...", operation="list_methods", class_name="com.example.Main")
asc_query_dex_session(session_id="...", operation="get_method_source", method_descriptor="Lcom/example/Main;->check(I)Z")
asc_analyze_dex(dex_paths=["/samples/classes.dex"], operation="get_method_source", method_descriptor="Lcom/example/Main;->check(I)Z", source_format="smali")
```

方法清单原生读取 DEX 定义，包含构造函数、synthetic/bridge、native/abstract 方法、完整参数和
返回类型，按完整描述符排序分页。建议直接给出 `L类;->方法(参数)返回类型`。
仅用所属类和方法名查询时必须精确匹配一个声明；遇到重载时可按返回的
`candidate_lookup` 查找完整描述符。不存在的重载返回 `method_not_found`。

方法源码结果包含 `format`、`fell_back`、`fallback_reason`、后端版本、原始哈希和
`dex_entry`。请求 Baksmali 或 Vineflower 但未配置对应后端时返回
`backend_unavailable`。原 `find_refs` 仍保留 ASC 的名称级尽力解析结果。

新增 `find_field_refs`，通过完整 `field_descriptor`（如 `Lcom/example/Config;->enabled:Z`）
精确定位字段；`field_access` 可选 `all`（默认）、`read` 或 `write`。每条记录返回完整调用方法、
字段描述符、读写类型、静态/实例访问、指令、DEX 来源及方法内 code-unit 偏移。先过滤再分页，
同名不同类型字段不会混在一起；未使用或不存在的字段返回零匹配，外部字段引用保留空的目标 DEX。
定义查找按字面描述符进行，不解析继承字段；反射、JNI、方法句柄目标和编码初始值不计为直接读写。
该操作使用原生指令扫描器，不依赖 Java，同时支持单次分析和 DEX 会话。

```python
asc_query_dex_session(
    session_id="...",
    operation="find_field_refs",
    field_descriptor="Lcom/example/Config;->enabled:Z",
    field_access="write",
)
```

新增 `find_method_refs`（谁引用该方法）和 `get_method_calls`（该方法引用谁），均要求完整方法描述符，
支持 DEX 文件和会话，使用原生指令扫描器。每条结果包含完整 `caller`、`callee`、调用者 `dex_entry`、
`opcode` 和 `instruction_offset`。偏移单位是从方法首条指令起算的 **16 位 code unit**，不是文件偏移。
`target_resolution`、`target_dex_entry` 表明操作数所指的方法是否定义在输入中。入向查询可查外部方法；
出向查询要求该方法存在。分页顺序固定为 DEX entry、类、调用者描述符和指令位置。

开发分支可选 `reference_format="grouped"`：按调用方法返回 `groups`，每组包含
`caller`、`dex_entry`、`target_field`、按首次出现顺序去重的 `matches` 和完整的
`evidence`。证据中的 `target_index` 引用 `matches`，还原时将目标写回 `target_field`
指定的字段；可选的 `offset_unit` 从组头补回。默认仍是平铺格式。
分组模式下 `limit` 限制调用方法组数，`total`、`offset`、`next_offset`、`returned_sites`
仍按引用位置计数；单个大方法可以跨页。使用 `cursor=next_cursor`、相同查询条件和
`offset=0` 续取，允许调整 `limit`。游标绑定会话、查询和输入准备及运行时代码身份，
会话关闭或过期后失效。按组和证据的返回顺序补回 `caller`、`dex_entry`，可还原全部
平铺记录，包括重复命中。

```text
asc_query_dex_session(session_id="...", operation="find_method_refs", method_descriptor="Lcom/example/Main;->check(I)Z")
asc_query_dex_session(session_id="...", operation="get_method_calls", method_descriptor="Lcom/example/Main;->check(I)Z")
```

结果统计扫描方法数、指令数、无代码声明、未定义操作数和动态调用位置；多态调用保留调用点原型，
动态位置最多返回 20 条诊断。`instruction_scan_complete` 仅指指定范围的指令解码完成，不代表完整运行时
调用图。虚调用分派、反射、JNI 和动态加载仍未解析；未知指令或解码失败直接报错，不返回伪完整结果。

可选 Smali 桥和 JVM 类源码渲染器受工作进程的超时、内存、输出和取消清理约束。方法分页包含 `total`、
`offset`、`limit`、`next_offset`、`truncated` 和 `has_more`，超大结果明确报错而不是静默截断。

会话限制可通过 `DROIDASC_MCP_MAX_DEX_SESSIONS`、`DROIDASC_MCP_DEX_SESSION_TTL_SECONDS`、
`DROIDASC_MCP_MAX_DEX_SESSION_BYTES` 配置，默认分别为 `4`、`1800`、`4294967296`。
磁盘预算包含已有文件及并发准备阶段的预留空间；所有会话只属于当前服务进程，不跨重启恢复。

### 索引与目标发现

`operation="get_call_graph"` 根据完整 `method_descriptor` 探索多跳静态调用图。
`direction=incoming|outgoing|both`，默认双向；`depth=1..5`，默认 2；
`max_nodes=1..500`，默认 200；`max_edges=1..1000`，默认 500。
没有已有会话索引时，按有界 BFS 前沿扫描，同时完整校验指令，不再先物化整包调用点。
该路径返回 `backend="native-dex-frontier"`，不返回 `index`；精确结果页复用由
`query_cache.hit` 标识，不伪称创建或复用了索引。已有调用关系或完整索引仍可复用。
显式配置持久化 xref 缓存时，保留原有调用索引构建及跨会话恢复路径。
前沿过密时回退到原子发布的有界磁盘调用索引，不额外构建字段和类型索引。
准备、扫描或建库成本均计入冷查询，不隐藏在就绪信号之后。
节点保留最短跳数及定义 DEX；边保留每个独立调用点，重复调用、opcode、偏移及目标来源均保留。
循环和递归不会无限展开，外部方法操作数也可以作为根节点。
图内容另有 128 KiB 预算，`truncation_reasons` 分别报告深度、节点、边及输出字节边界。
`traversal_complete_within_depth` 只描述指定深度内的静态邻域。
如需取回指定深度内的完整静态图，使用 `apk_get_call_graph(graph_format="paged")`，
保持根方法、方向和深度不变，按 `next_offset` 继续。该模式构建或复用会话调用索引，
每行保留一处调用指令及两端的最短跳数，字节预算只影响单页，不截断图的总节点或总边。
动态调用位点只计数，不推断运行时目标。
可提高预算或以边界方法为新根继续探索；`offset` 必须为零，普通 `limit` 不控制图大小。
动态调用诊断仅统计返回节点，最多附 20 个示例；`invoke-custom` 不伪造目标边，虚调用运行时分派仍未解析。

`build_xref_index` 完整扫描所提供 DEX，成功后原子发布 SQLite 索引。之后精确方法/字段引用查询
无需再次扫描指令。`find_type_refs` 自动建库或复用，`type_relation` 可选 `instruction`、
`declaration`、`annotation`、`all`，覆盖声明和嵌套注解类型值；数组按完整描述符匹配，不展开元素类型。

```python
asc_query_dex_session(session_id="...", operation="search_members", kind="method", value="->check(")
asc_query_dex_session(
    session_id="...",
    operation="find_type_refs",
    type_descriptor="Lcom/example/Main;",
    type_relation="annotation",
)
```

`search_members` 发现方法或字段声明，`kind` 必须为 `method` 或 `field`。`value` 是完整描述符的
区分大小写字面子串，不是正则；`class_name` 可限定精确所属类。返回的描述符可直接用于精确引用和
Smali 查询，不必猜重载。它不是 DEX 字符串池搜索，也不是运行时使用证明。
成员发现只读取声明，不再触发完整索引。`operation="search_strings", value="https://"` 搜索
DEX 字符串池，使用区分大小写的字面子串，返回 `dex_entry`、`string_index` 和 `value`；
字符串池中存在不等于代码使用。两种发现操作均返回 `instruction_scan_complete=false`。

`search_refs` 单次扫描返回匹配引用的并集，无需先枚举声明或完整建库：

```python
asc_query_dex_session(
    session_id=sid,
    operation="search_refs",
    kind="method",
    class_name="java.lang",
    fuzzy_class=True,
    value="equal",
    member_match="name",
)
asc_query_dex_session(
    session_id=sid,
    operation="search_refs",
    kind="field",
    class_name="android.os.Build",
    target_descriptor="Ljava/lang/String;",
    access="read",
)
```

`member_match` 可选 `name`（名称字面子串）、`exact_name`、`prototype`（方法原型子串）或 `descriptor`（完整描述符字面子串）。
`case_sensitive` 默认 true；`fuzzy_class` 使用所属类字面子串，不是正则。可省略 `value` 查询所属类，
但名称与所属类不能同时为空。`target_descriptor` 精确筛选方法原型或字段类型。
`matched_targets` 统计实际被引用的身份，不含未使用声明；分页覆盖完整并集，保留精确身份和指令边界。

打开会话时，服务创建快照、校验文件并读取类目录，通过 MCP 报告进度。首次查询需要索引时才会建索引。

每会话最多 32 页、4 MiB 的常驻序列化页缓存，单页上限 256 KiB，命中时无需启动工作进程。
实现、引擎或索引文件身份变化后失效，不常驻 DEX 解析对象和工作进程。全部 18 个工具提供
MCP 类型化输出 Schema，覆盖嵌套结果行与诊断字段。

建库有前置时间和磁盘成本。`DROIDASC_MCP_MAX_XREF_INDEX_BYTES` 默认 512 MiB（磁盘，不是内存），从会话磁盘总额预留；
大应用可能需要显式调整索引配额、会话总额和超时。取消、配额耗尽和解码失败不会发布部分索引。
索引绑定输入哈希、Schema 和后端文件，会话关闭/过期或服务退出即删除工作副本；默认单次查询索引也是临时的。

需要跨会话和服务重启复用时，显式设置 `DROIDASC_MCP_XREF_CACHE_DIR` 到专用私有目录
（POSIX 权限 0700，Windows 配置私有 ACL）。持久缓存保留派生标识和关系，不保留原始 APK；
身份包含有序输入哈希、Schema、索引范围和原生解析源码哈希。重新打开仍验证输入 DEX，
匹配的完整索引经校验和验证后复制进新会话。精确引用和成员发现会恢复已有索引，但缓存未命中
不触发完整建库。`index.durable_cache` 区分 `stored`、`restored`、`not_accessed`、`disabled`
和 `too_large`；工作副本本身仍为 `session_lifetime`。

持久缓存默认总额 1 GiB（`DROIDASC_MCP_MAX_XREF_CACHE_BYTES`）、最多 64 项、闲置七天
（`DROIDASC_MCP_XREF_CACHE_TTL_SECONDS`），独立于会话配额。跨进程串行读写，访问时执行
TTL/LRU 清理，校验和及原子发布防止使用中断写入结果；淘汰不影响已恢复的会话副本。
大型索引需要同时满足两处配额。手动删除专用缓存目录前先停止服务。

服务增加初始化指引、`droidasc://analysis-guide` 资源以及 `triage_apk` / `trace_exact_method` prompts。
样本字符串和反编译结果始终是非可信数据。与竞品的实测差距见[源码对比](AIMARD_COMPARISON.md)。

### 可选 Rust ASC

安装 Rust 后执行 `uv run python scripts/setup_rust.py`，将 `DROIDASC_MCP_RUST_ASC` 设置为构建出的
`artifacts/rust_ASC/target/release/rust_ASC`，Windows 为 `rust_ASC.exe`。脚本固定源码与 radguard 提交。
Manifest、类列表、类源码和 APK 引用查询可显式选择 `backend="rust_asc"`；默认仍为 Python ASC，不静默切换。
Rust 路径不提供我们的精确 DEX 索引/Smali 查询或 `extends`/`impl`。上游引用扫描可能丢弃单个 DEX 的错误，
因此明确标记覆盖范围未核验，空结果不能证明没有引用。两种后端共享路径、并发和进程树预算。
详见[后端说明](RUST_BACKEND.md)。

## 安全边界

- `DROIDASC_MCP_ALLOWED_ROOTS`：允许读取的根目录。多目录在 Linux/macOS 用 `:` 分隔，
  Windows 用 `;` 分隔；未设置时仅允许服务当前工作目录。
- 不提供任意命令执行工具，不调用 shell。
- 路径经过真实路径解析后再检查，符号链接不能逃逸允许目录。
- 默认单次任务超时 180 秒、最多并行 2 个任务、单页最多 1000 行。
- `DROIDASC_MCP_MAX_WORKER_MEMORY_BYTES` 默认 `2147483648`。Windows 对整个 Job
  进程树限制提交内存；POSIX 在导入 ASC 前设置可继承的单进程 `RLIMIT_AS`，并每 50 ms
  检查进程树合计 RSS，越界时终止整棵树。
- stdout 在采集期间限制大小，stderr 上限 64 KiB；不再写入无上限的临时结果文件。
- 页内容保守限制在 256 KiB 预算内；APK 信息和哈希也在受监管的独立进程中执行。
- POSIX 下无论父进程是否已经退出，结束时都会清理进程组；排队和进程等待均有超时。
- Windows 在运行 ASC 前将工作进程加入 Job Object；结束时一并清理子孙进程，不依赖父进程
  仍然存活。Job 设置失败则不启动分析。原生 CI 覆盖孤儿清理、输出超限及重复调用资源释放。
- MCP 请求取消会传递到排队、共享快照等待和运行中的同步工具；服务端退出被取消任务前会清理
  对应进程树，同一会话随后仍可继续使用。
- 捕获缓冲区、正在构建的快照和活跃页面可与缓存同时存在；缓存预算不等于 MCP Host 总 RSS
  硬上限。POSIX 的单进程地址空间上限由内核强制，进程树 RSS 合计限制是采样 watchdog。

ASC 及其依赖仍会解析不可信二进制数据。分析恶意 APK 时，应在无网络的容器或一次性虚拟机
中运行。本项目提供的是受控进程边界，不是完整恶意软件沙箱。

## 开发验证

参见 [验收记录](VALIDATION.md)：包含真实进程清理、输出限额、分页对照，以及 stdio/HTTP
实包验证的命令和证据边界。设置 `ASC_TEST_APK` 才会执行实包测试；没有样本时明确跳过。

```bash
uv sync --locked --extra dev
uv run ruff check .
uv run pytest --cov --cov-report=term-missing
uv run python scripts/validate_corpus.py /APK路径/one.apk /APK路径/two.apk
uv run python scripts/stability_check.py /APK路径/one.apk --duration 300 --workers 2
uv build
# 使用 Python 3.12+ 验证源码包和 wheel：
uv run python scripts/verify_dist.py dist/droidasc_mcp-0.2.5.tar.gz dist/*.whl
```

## 许可证

Apache License 2.0。Droid ASC 是独立上游项目，其代码和版权归原作者所有。
