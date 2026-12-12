---
name: mhx
description: 编写、运行和调试 MHX v0.4 程序，处理严格类型、只读权限和 compute task 的 C++ 执行路径。
---

# 使用 MHX v0.4

写脚本前查看 [语言规范](../../docs/language-v0.3.md)。在仓库根目录执行 `python -m mhx <file.mhx>`。

| 操作 | 写法 |
| --- | --- |
| 声明与更新 | `let` 深度只读，`var` 可重绑和修改可写对象。普通代码未标注的 `var` 保持动态，需要预检字段和元素时显式标注类型。用 `=`、`+=`、`-=` 更新。 |
| 结构与流程 | `record Player { name: str, hp: int = 100, tags: str[] = [] }`。函数、循环、条件分支用 `do … end`，分支可以有 `elif` 与 `else`。 |
| 枚举 | 顶层声明 `enum GameResult { Quit, Restart, Won, Menu }`。成员用逗号、分号或换行分隔，允许尾随逗号。写 `GameResult.Won`，变量和参数不可遮蔽类型名。 |
| 遍历 | `for x in range(start, end) do … end`，上界不含在内。迭代变量为 `let`。 |
| 返回 | 省略返回类型等同于 `-> none`。`-> T` 和 `-> T?` 均须覆盖所有可达退出路径并写出返回表达式。可空任务允许 `return none`。 |
| 可空类型 | `int?`、`str?`、`bool?`、`Player?`、`GameResult?` 及 `int[]?` 可接收对应类型或 `none`。数组整体可空，不支持 `int?[]`、`int??`、`none?` 或可空 `mut` 形参。 |
| 默认值 | `let n = parse_int(read()) ?? 0`。只有 `none` 触发右侧，`false`、`0`、`""` 原样保留。`a ?? b ?? c` 右结合，`x ?? 0 >= 60` 先合并再比较。 |
| 权限 | 形参和实参均写 `mut` 才可经该参数修改对象。非 `mut` 参数和 `let` 的嵌套访问保持只读。用 `clone()` 取得独立可修改副本。 |
| 数组 | `var xs: int[] = []` 从空数组开始定型。用 `push(mut xs, 1)` 或 `xs[0] = 2` 写入。 |
| 运算 | `//` 向零截断，`%` 与被除数同号。严格使用布尔值。优先级依次为比较、`not`、`and`、`or`。 |
| 逐行输入 | `read()` 遇空行和 EOF 均返回空串。`read_line()` 遇空行返回空串，EOF 返回 `none`，只移除 LF 或 CRLF。需要区分时先判断 `line == none`，再判断 `line == ""`。见 [逐行读取示例](../../examples/read_lines.mhx)。 |
| 整数解析 | `int(s)` 与 `parse_int(s)` 均要求字符串，去首尾空白后接受可选正负号和 ASCII 十进制数字。非法文本前者报错，后者返回 `none`。`read_line()` 返回 `str?`，`parse_int()` 返回 `int?`。 |
| 文本 | `trim(s)` 去除两端空格、`\t`、`\r`、`\n`。`split(s, "")` 按连续空白分词，`split(s, ",")` 精确切分并保留空字段。空结果也为 `str[]`。 |
| 切片 | `slice(x, start, end)` 将整数边界截到 `[0, len(x)]`，取左闭右开的字符或元素。数组浅复制保留元素类型，外层可写，从只读视图取出的复合元素及原有只读元素仍只读。 |
| 查找 | `contains(text, part)` 判断子串。`contains(xs, item)` 跳过复合元素和异类型标量，可查 `none`。`bool` 与 `int` 分开匹配，枚举需类型和成员均一致。 |
| 计算 | `compute task` 显式标注参数、返回类型。允许数组、整数和布尔运算，纯内置调用限于 `len`、`range`、`buffer`。计算返回的数组按值交付。 |

枚举可用作普通任务参数、返回值、记录字段、默认值或数组元素。用 `result == GameResult.Won` 判断状态，只能与同类型值或 `none` 判等。`str()` 和 `print()` 显示限定名。枚举不支持算术、大小比较、标量 `mut` 或进入 `compute task`。可用 `mut history: GameResult[]` 修改数组。参见[状态示例](../../examples/game_result.mhx)。

只有 `record` 接受具名参数，例如 `Player("小明", tags: ["A"])`、`Player(hp: 90, name: "小明")`。位置参数在前，具名参数顺序不限，字段不可重复或漏传必填项。显式参数从左到右求值并保留引用。缺省项按字段顺序在文件作用域独立求值，可以引用枚举成员，读取顶层变量时只允许已初始化的 `let`。复合默认结果先深拷贝再定型，保留已有只读权限。所有默认表达式都会预检。

在普通代码中完成字符串处理、`parse_int`、`slice`、`contains` 和记录构造，先解包再向 `compute task` 传值。计算任务内部禁用可空标注和 `??`。参见[命令解析示例](../../examples/commands.mhx)与[成绩示例](../../examples/nullable.mhx)。

遇到 `E_NULLABLE_USE` 时，可用 `??` 提供同类型默认值，或直接对 `let` 和非 `mut` 形参判空。`when x != none` 的真分支和 `when x == none` 的假分支可以按非空类型使用 `x`。空值路径必然 `return`、`continue` 或 `break` 时，后续同一块也可按非空类型使用。收窄和 `??` 都保留只读权限。`var`、字段、下标与调用结果先存入 `let`，复合条件拆成简单分支。

```mhx
task read_score() -> int? do
    let line = read_line()
    when line == none do return none end
    return parse_int(line)
end
print(read_score() ?? 0)
```

```mhx
record Counter { value: int }

task tick(mut counter: Counter) do
    counter.value += 1
end

var counter = Counter(0)
for i in range(2) do
    tick(mut counter)
end
print(str(counter.value))
```

## 评估计算任务

用 `python tools/benchmark.py --quick` 核对七类负载。用 `python tools/benchmark.py --only sum bigint --output build/measure.json` 测量数组传输及溢出重算。可选名称还有 `sieve matrix merge gcd bfs`。无编译器时可加 `--interp-only`，此时仅测 Python 和解释路径。

用 `clock_ms()` 前先预热，再重复调用到累计毫秒足够大，最后除以次数。输入、输出和字符串格式化放在区间外。任务分派、数组编组及结果交付仍在区间内。用 `--engine=native --stats` 确认缓存、原生成功和精确重算，勿把溢出重算计作 `cpp_hits`。详见[测量方法](../../docs/performance.md)。

## 排错

查看计算任务时，在 `--explain` 和 `--emit-cpp` 中选一个。二者均在预检后按名称输出所有计算入口，不运行脚本、不读输入、不编译、不加载库、不写缓存或输出统计。加上 `--check` 会只做预检。

- `python -m mhx --explain benchmarks/sieve.mhx` 显示原生资格、参数、返回类型、嵌套块内的局部数组和溢出策略。`yes` 表示通过静态检查。`hit` 表示库文件存在，`miss` 表示缺少该文件，`unknown` 时检查编译器配置和支撑文件。
- `python -m mhx --emit-cpp tests/inspect_compute.mhx` 按入口展示完整源码。每对 `BEGIN MHX ENTRY` 与 `END MHX ENTRY` 标记之间的内容可独立编译。多个入口共用导出函数名，请分开处理。

先运行 `python -m mhx --check <file.mhx>`。此模式不执行、不读输入、不编译，也不输出统计。用 `python -m mhx --stats --profile <file.mhx>` 执行并查看 `stderr`。正常结束后的 `stats task` 行按名称排序，`stats total` 为总计。`calls` 排除原生内部互调和溢出重算内部调用。`cpp_hits` 表示交付成功，`overflow_fallbacks` 与 `unavailable_fallbacks` 分别表示整数越界重算和自动降级。`cache_hit` 与 `compiled` 只计磁盘加载成功和本进程编译成功，进程内复用不计。

1. 从诊断中的文件、行、列定位表达式，修复后用相同输入重跑。
2. `E_IMMUTABLE_VAR` 检查 `let` 或迭代变量，`E_READONLY_PARAM` 检查形参。若绑定可写但持有只读视图，`E_READONLY_VIEW` 表明修改前需要合适的可写入口或 `clone()`。
3. `E_MUT_MISMATCH` 对照签名和调用处，`E_RETURN_TYPE` 核对返回表达式与声明类型（含数组元素和 `none`），`E_MISSING_RETURN` 检查分支是否可能落到 `end`。
4. `E_UNDECLARED` 检查名称和记录字段。`E_TYPE_MISMATCH` 检查字面量、构造实参、定型数组写入、算术与大小比较。运行时遇到 `E_RUNTIME_TYPE` 或 `E_ARRAY_ELEM_TYPE` 时检查动态值，`E_STRICT_BOOL` 检查条件和逻辑运算。
5. `E_COMPUTE_IMPURE` 检查外部访问、返回类型、调用目标和参数写入。通过 `python -m mhx --engine=native --profile <file.mhx>` 确认是否原生执行或重算。用 `python tools/test.py --require-native` 回归两条路径。
