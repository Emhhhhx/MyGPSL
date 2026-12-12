# MHX v0.4 开发指南

语言行为由 [v0.4 规范](language-v0.3.md) 定义。仓库根目录下使用 `python -m mhx [--engine=auto|interp|native] [--check] [--emit-cpp | --explain] [--profile] [--stats] <file.mhx>`。MHX 文件及标准输入输出使用 UTF-8。`--check` 在预检后直接返回。`--stats` 只在执行成功时向 `stderr` 输出计算任务计数与总计，字段定义见规范第八节。

## 从源码到执行

| 模块 | 职责 |
| --- | --- |
| `mhx/syntax.py` | 保留行列的词法分析和递归下降。比较、`not`、`and`、`or` 分属不同解析层。 |
| `mhx/checker.py` | 解析作用域、校验权限、检查返回与循环控制。为计算函数检查类型、借入数组的别名写入和可调用目标。 |
| `mhx/runtime.py` | 以任意精度整数执行 AST。数组存储携带元素类型，`ReadOnlyView` 在读取嵌套对象时延伸。复合赋值先确定地址，再求右值。 |
| `mhx/jit_cpp.py` | 生成入口及其依赖的计算函数源码，构建和缓存动态库，由 `ctypes` 编组参数和结果。 |
| `native/jit_runtime.hpp` | 提供有符号 64 位算术、数组存储、状态码和 C ABI 缓冲区释放函数。 |

静态错误在执行顶层语句之前报告。错误格式为 `[StaticError] file:line:col (CODE) message` 或 `[RuntimeError] file:line:col (CODE) message`，退出码为 1。原生工具链不可用且指定了 `--engine=native` 时退出码为 2。

## 输入与普通代码预检

`read()` 和 `read_line()` 共用输入流。两者遇到空行都返回 `""`，到达 EOF 时分别返回 `""` 和 `none`。`read_line()` 只去掉 LF 或 CRLF。Windows CLI 保留原始行尾，使 `read()` 沿用原来的分行方式，`read_line()` 可以重新拼接被单独回车分开的文本。可用 `@('first', '', 'last') | python -m mhx examples/read_lines.mhx` 查看区别。

`Checker.expression()` 将推断结果存入 `types`。Python `None` 表示静态未知，字符串 `"none"` 表示已知的空值类型，`"int?"` 等字符串表示可空类型。`BUILTIN_RESULTS` 中 `read_line` 返回 `str?`，`parse_int` 返回 `int?`，`read` 仍返回 `str`。

普通代码未标注的 `var` 保持未知。`check_type()` 复用已经访问过的表达式类型，检查字段默认值、构造实参、普通任务返回值、定型数组元素写入及一元负号。数组字面量会先获得上下文类型，因此还需逐项检查已知元素。`check_operation()` 统一检查算术、大小比较和复合赋值。判等与逻辑运算走各自的分支。字段查找在基对象的记录类型已知时检查字段名，写入和 `mut` 传参仍先检查权限。

例如 `record P { hp: int }` 后的 `P(false)` 在执行前报 `E_TYPE_MISMATCH`。改为 `var value = false` 再调用 `P(value)`，预检通过，构造时才报 `E_RUNTIME_TYPE`。排查这类差异时可以分别运行 `python -m mhx --check tests/constructor_dynamic.mhx` 和 `python -m mhx tests/constructor_dynamic.mhx`。

数组字面量默认为动态数组。显式数组契约接受元素全部匹配的动态数组，包括空字面量。普通绑定、字段、参数与返回边界定型时保留同一存储及现有只读属性。计算函数将需要定型的动态实参复制为定型输入，以保持纯计算边界。实参从左到右求值，再检查当前数组内容。普通代码借同一存储的另一可写引用更新元素时，从只读视图可观察到该更新。

## 可空契约与守卫

- `Parser.annotation()` 在可选的 `[]` 之后最多接受一个 `?`。词法先识别 `??`，`Parser.coalesce()` 在加法层与比较层之间递归解析右操作数。计算任务对可空标注和合并表达式都报 `E_COMPUTE_IMPURE`。
- `is_nullable()`、`non_nullable()` 和 `is_assignable()` 管理带后缀的类型字符串。`check_boundary()` 处理声明、重绑和实参中的可空与枚举契约。`check_type()` 还检查数组字面量中的元素。非空位置使用未收窄的值报 `E_NULLABLE_USE`。
- `Checker.nonnull_paths()` 只识别只读名称和 `none` 的直接比较。`when()` 为真、假分支各自保存非空符号编号，用现有控制流出口判断哪些路径能到达下一条语句，并取这些路径的共同信息。`sequence()` 在离开语句块时恢复进入时的集合。同名新绑定使用不同的 `Symbol.key`，原符号的类型与权限保持不变。
- 运行时使用原值或 Python `None`。`conform()` 对空值直接放行，对非空值复用底层类型约束。`??` 的左操作数只求值一次，非空就返回，右侧按需求值。左侧有可空契约时，右侧选中的值也要满足该契约。已有数组和记录保留引用及 `ReadOnlyView`。

调试示例可运行 `python -m mhx --check tests/parse_nonnull.mhx` 与 `python -m mhx tests/parse_nonnull_dynamic.mhx`，分别观察 `E_NULLABLE_USE` 和 `E_RUNTIME_TYPE`。查看 `examples/nullable.mhx` 中的提前返回和默认值写法。

## 枚举从声明到求值

1. `Parser.top_item()` 解析 `enum`，用 `Enum` 节点保存类型名和成员 Token。花括号内换行仍被词法分析器忽略。没有逗号或分号时，解析器比较相邻成员的 `site.line`。空枚举和同行空格分隔报 `E_SYNTAX`。
2. `Checker` 先收集文件内所有类型与任务。`enums` 保存各类型的成员名，`declare()` 阻止绑定遮蔽枚举类型。`Color.Red` 沿用 `Field` 节点。若基名是枚举类型，检查成员后将该引用记入 `enum_refs`，否则按普通记录字段解析。`paint.color` 可以返回枚举值，但访问本身仍遵守记录权限。
3. 枚举及其数组的静态类型包括 `"Color"`、`"Color?"`、`"Color[]"` 和 `"Color[]?"`。普通未标注 `var` 继续用 Python `None` 表示未知。计算任务签名、局部类型和成员表达式均受纯度门禁约束。
4. 解释器把成员引用求值为冻结的 `EnumValue(enum_name, member)`。`value_type()` 返回枚举名，`conform()` 和 `element_check()` 据此检查契约。`display()` 输出限定名。成员不包装只读视图，`clone()` 复制容器时可以复用不可变标量。直接跨枚举判等会报错，`contains()` 则跳过其他枚举的成员。

可运行 `python -m mhx examples/game_result.mhx` 检查默认字段和定型数组。对比 `tests/enum_equality.mhx` 和 `tests/enum_dynamic_op.mhx`，前者在预检时报 `E_TYPE_MISMATCH`，后者执行时才报 `E_INVALID_OP`。

## 只读查看 C++ 和执行路径

```powershell
python -m mhx --explain benchmarks/sieve.mhx
python -m mhx --emit-cpp benchmarks/sieve.mhx
python -m mhx --explain tests/inspect_compute.mhx
```

CLI 在 `Checker` 完成后依次处理 `--check`、查看模式和正常执行。查看模式跳过 `Backend` 和 `Interpreter` 的创建。`--emit-cpp` 与 `--explain` 互斥，和其中一个同时使用 `--check` 时没有查看输出。即使指定 `--engine=native --profile --stats` 也不会执行、编译或输出统计。

`Generator.source(entry)` 把支撑头文件原始字节、一个 LF 和 `translate(entry)` 的 UTF-8 字节拼成完整源码。`--emit-cpp` 在各单元外加含入口名的起止标记。检查多入口文件时按标记分别取出源码，每份都有独立的 `mhx_run`。`dependencies()` 对传递依赖按名称去重，互递归函数也只定义一次。

`--explain` 用 `walk()` 遍历当前任务的 AST，读取 `Checker.symbols` 中各个声明的类型，保留嵌套块里同名的独立声明。数组参数只出现在参数列表。`tests/inspect_compute.mhx` 中的 `unused` 即使未被调用，也会列出 `flags`、`sample`、`empty` 和 `work`。

`build_plan()` 为缓存查询和 `Backend.build()` 提供相同的编译器、参数、源码和产物路径。缓存键仍对平台、指针宽度、编译器路径、文件大小、纳秒修改时间及参数列表构成的元组取 `repr`，编码后追加零字节和完整源码，再计算 SHA-256。仅构建路径创建目录、编译和加载库。

`Cache: hit` 仅说明文件存在，`miss` 表示键已知但文件不存在。`unknown` 时可检查 `CXX`、编译器路径和头文件读取权限。原生资格由静态检查决定。要确认动态库确实加载并交付了计算结果，请在正常执行时核对 `--stats` 中的 `cache_hit` 和 `cpp_hits`。

## 调试 C++ 与回退

```powershell
python -m mhx --engine=interp tests/arrays_return.mhx
python -m mhx --engine=native --profile --stats tests/arrays_return.mhx
python tools/test.py --require-native
python -m unittest discover -s tests -v
```

共享库缓存键包含转译入口及依赖的源码、ABI 支撑代码、编译选项、平台与编译器标识。Windows 使用 `-std=c++17 -O3 -shared -static-libgcc -static-libstdc++`，Linux 使用 `-std=c++17 -O3 -shared -fPIC`。macOS 构建选项使用 `-dynamiclib -fPIC`。可用 `CXX` 指定兼容的编译器可执行文件。

调用剖析中，`native` 统计成功的原生入口，`fallback` 统计整数范围导致的入口重算。原生函数之间的调用在同一动态库内执行。内部计算溢出时重算最外层入口，普通运行错误保留抛出点。计算数组返回为独立定型值。宿主复制对应的缓冲区，并在成功或失败时调用该库的释放函数。空数组无需分配结果缓冲区。

当默认 Windows 沙箱不能启动本机编译器时，可以使用可正常启动该编译器的终端生成缓存，然后在默认终端重跑验证。只验证通用路径时可显式指定 `--engine=interp`。

## 性能基准的维护与复现

```powershell
python tools/benchmark.py --help
python tools/benchmark.py --quick
python tools/benchmark.py --only sieve gcd bfs --rounds 3
python tools/benchmark.py --limits 100000 1000000 --only sieve --interp-only
python tools/benchmark.py --output build/benchmark.json
```

`--only` 接受空格分隔的 `sieve matrix merge gcd bfs sum bigint`，`--limits` 只覆盖筛法，支持 1000、100000、1000000、5000000。`--interp-only` 只运行 Python 和 MHX 解释器。正式模式每组默认三轮，每个进程内有效批次至少 200 ms。快速模式一轮、至少 10 ms。显式 `--rounds` 覆盖轮数。编译器由 `build_plan` 选择。缺少工具链、执行超时、输出或计数不符会终止运行，成功后才写 JSON。

每个 `benchmarks/*.mhx` 读取一行规模，末行 `print(入口调用)`。`tools/benchmark.py` 保留任务和输入准备，临时生成 `timed()` 普通任务替代末行。计时变量放在计算任务之后，避免改变转译变量编号和缓存键。计时循环外打印批次数、总毫秒和最终结果。新增入口时同步更新 `SIZES`、`QUICK`、入口名、直接数组校验、`baseline.py` 和 `baseline.cpp`。校验不能依赖计时快慢。

冷热进程均从临时副本加载 `mhx` 和 `native`。冷样本各用新目录，热样本复用校验目录。`--stats` 中每个原生入口只应首次编译或加载一次。求和的 `make_array` 只运行一次，批量 GCD 只应看到 `batch_gcd`。`cache_load.py` 在新进程拆分缓存键准备和首次加载。`boundary.py` 仅在私有副本内编译带时钟的转译单元，使用实际的 `load`、`snapshot`、`deliver` 与 `mhx_release`。修改 ABI、任务导出或编组时需同步核对探针。复测方法、数据解释及局限见[性能报告](performance.md)。

## 从 CLI 回放推箱子

```powershell
Get-Content -Encoding UTF8 tests/sokoban-demo.in | python -m mhx apps/sokoban/main.mhx
python tools/test.py
```

应用的地形与箱子分层保存，撤销栈的元素类型是 `Move`，关卡布局由顶层 `let` 提供。`play() -> GameResult` 返回 `Quit`、`Restart`、`Won` 或 `Menu`，由 `run_game()` 判断下一步。输入命令与界面文本仍使用字符串。游戏接收到空输入行时退出，因为 `read()` 在输入结束时同样返回空串。完整回放逐行比较标准输出。
