# MHX v0.4

MHX 是一门带静态预检的脚本语言。Python 执行通用代码，`compute task` 可以转译为 C++。原生计算发生有符号 64 位整数溢出时，从计算函数入口按任意精度重算。

## 运行

需要 Python 3.11 或更新版本。在仓库根目录执行：

```powershell
python -m mhx examples/hello.mhx
python -m mhx examples/game_result.mhx
@('Ada', '60') | python -m mhx examples/nullable.mhx
'小明' | python -m mhx examples/player.mhx
'move +3 -4' | python -m mhx examples/commands.mhx
@('first', '', 'last') | python -m mhx examples/read_lines.mhx
python -m mhx --check examples/commands.mhx
python -m mhx --explain benchmarks/sieve.mhx
python -m mhx --emit-cpp benchmarks/sieve.mhx
python -m mhx --stats --profile tests/compute_ok.mhx
python -m mhx apps/sokoban/main.mhx
```

推箱子使用关卡编号选关，W/A/S/D 移动，U 撤销，R 重开，M 返回菜单，Q 退出。完整三关回放输入和期望输出保存在 [tests/sokoban-demo.in](tests/sokoban-demo.in) 与 [tests/sokoban-demo.out](tests/sokoban-demo.out)。

## 枚举状态

[推箱子](apps/sokoban/main.mhx) 的 `play()` 返回 `GameResult`，`run_game()` 据此处理退出、重开、通关和返回菜单。枚举适合表达这类取值有限的状态。

```mhx
enum GameResult { Quit, Restart, Won, Menu }
var history: GameResult[] = []
push(mut history, GameResult.Won)
print(history[0])  # GameResult.Won
```

成员必须带类型名。枚举值只能与同一枚举的成员或 `none` 判等。`str()` 和 `print()` 保留类型名前缀。枚举标量不可修改，普通任务可以用 `mut` 接收枚举数组。枚举只用于普通代码，详见[会话状态示例](examples/game_result.mhx)。

`--check` 只做词法、语法和静态预检，不运行脚本、读取程序输入或编译，优先于统计开关。`--stats` 在正常结束后向 `stderr` 输出按名称排序的计算任务行和总计，区分原生成功、溢出重算、后端不可用、磁盘缓存命中和编译。`stdout` 保留给程序。

## 查看计算任务

`--explain` 按名称列出所有 `compute task`，包括尚未调用的任务。可查看参数、返回类型、局部数组、整数溢出策略和磁盘缓存状态。`yes` 表示通过静态检查。`hit` 表示对应的库文件存在，`miss` 表示尚无该文件，`unknown` 表示编译器或其他必要信息缺失。实际执行次数可用 `--stats` 查看。

`--emit-cpp` 为每个入口输出一份独立的 C++ 源码，含运行时支撑代码、所需计算函数和 C ABI。多入口时按 `BEGIN MHX ENTRY` 和 `END MHX ENTRY` 标记分开编译，每个单元都有自己的 `mhx_run`。

两个开关互斥。它们在预检通过后直接输出到标准输出，即使指定 `--engine=native` 也不运行脚本、不读程序输入、不编译、不加载库、不写缓存或输出统计。`--check` 和其中一个同时使用时只做预检。

## 可空类型与默认值

`T?` 可以存放 `T` 或 `none`。`parse_int(s)` 返回 `int?`，`read_line()` 返回 `str?`。用 `??` 指定缺省值，只有左侧为 `none` 时才求值右侧。`0`、`false` 和空字符串都会原样保留。

```mhx
let name = read_line() ?? "anonymous"
let score: int? = parse_int(read())
print(name)
print(score ?? 0 >= 60)
```

`Player?`、`GameResult?` 和 `int[]?` 分别表示可空记录、枚举和数组。问号只修饰整个类型，不能写 `int?[]`。需要区分缺失值时，对 `let` 或非 `mut` 形参直接判空。普通 `var`、字段和调用结果不会自动收窄，先保存为 `let` 或使用 `??`。参见[读取成绩示例](examples/nullable.mhx)。

## 普通代码示例

逐行处理输入时，用 `read_line()` 区分空行（`""`）和输入结束（`none`）。它只去掉行尾的 LF 或 CRLF，保留空格、制表符和没有换行符的末行。见 [逐行读取示例](examples/read_lines.mhx)。原有 `read()` 遇到空行和 EOF 都返回 `""`。

```mhx
record Player { name: str, hp: int = 100, tags: str[] = [] }
var p = Player("小明", tags: split("red blue", ""))
var q = Player(hp: 80, name: "小红")
let n = parse_int(trim(read()))
when n != none do
    when contains(p.tags, "red") do
        p.hp += n
    end
end
var first = slice(p.tags, 0, 1)
```

构造时位置参数在前，具名参数顺序不限。显式实参从左到右求值，省略的默认项按声明顺序在文件作用域求值。默认表达式可引用枚举成员，读取顶层变量时只允许已初始化的 `let`。复合默认值独立深拷贝并保留只读权限。显式传入的对象保留引用。

预检会在执行第一条语句前拒绝已知的构造参数、返回值、定型数组写入和运算类型冲突，也会指出已知记录上不存在的字段。普通代码中，`var p = Player("小明")` 的类型保持动态，`var p: Player = Player("小明")` 则可静态检查 `p.hp` 等字段。直接把未解包的 `T?` 用在要求非空值的位置会报 `E_NULLABLE_USE`。

`parse_int` 接受带可选正负号的十进制字符串，非法文本返回 `none`，`int` 仍报错。`trim` 去掉两端空格、制表符和换行符（含回车）。`split` 返回 `str[]`，空分隔符按空白分词，非空分隔符保留空字段。`slice` 按截断后的左闭右开区间切片，数组外层独立可写，元素类型和只读权限保留。`contains` 查找子串或同类型标量及 `none`，跳过复合元素。以上五个内置函数与记录构造均不可用于 `compute task`。

## 测试与基准

```powershell
python tools/test.py
python tools/test.py --require-native
python -m unittest discover -s tests -v
python tools/benchmark.py --quick
python tools/benchmark.py --only sieve gcd bfs
python tools/benchmark.py --output build/benchmark-v04.json
```

原生模式需要支持 GNU 溢出内建函数的 C++17 编译器，例如 GCC 或 Clang。可用环境变量 `CXX` 指定编译器可执行文件。首次执行计算函数时按需构建共享库，缓存放在 `build/jit/`。

基准在临时目录独立构建，保留项目缓存。默认运行筛法、矩阵乘法、归并排序、批量 GCD、网格 BFS、数组求和和阶乘。先核对 Python、MHX 解释器、MHX 原生和手写 C++17 的结果，再分开测量冷启动、热缓存新进程、进程内调用及数组传输。正式模式每组默认 3 轮，百万筛法的解释执行会耗时数分钟。`--quick` 用于检查流程，`--interp-only` 可在无编译器时比较前两组。见[实测报告](docs/performance.md)和[原始样本](docs/benchmark-results.json)。

`--engine=auto` 是默认模式，原生不可用时执行通用路径。`--engine=interp` 跳过原生，`--engine=native` 要求可原生执行的调用成功进入 C++，工具链不可用时退出码为 2。超出 64 位整数范围时两个原生模式均按规范重算。可加 `--profile` 查看各函数的 `native` 和 `fallback` 计数。

- [语言规范](docs/language-v0.3.md)
- [开发指南](docs/developer-guide.md)
- [编程 Agent 指南](skills/mhx/SKILL.md)
- [黑盒覆盖索引](docs/test-coverage.md)
- [性能报告](docs/performance.md)
- [开发记录](docs/agent-development-log.md)
