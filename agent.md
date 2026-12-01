# MHX 项目协作说明

MHX 是一门解释型通用脚本语言，也是本仓库的课程设计项目。Python 实现通用解释器，C++ 为符合约束的 `compute task` 提供数值执行路径。本文件指导维护 MHX 项目的 Agent。面向使用 MHX 写程序的 Agent 的指南放在 `skills/mhx/SKILL.md`。

## 协作约定

- 默认使用简体中文交流。修改前先查看 Git 状态和相关文件，保留用户已有修改，按当前任务范围实现并验证。
- 做审查或分析时只读。大范围重构、破坏兼容性、数据删除、发布部署和系统级变更按用户的授权范围处理。
- 关键语言行为以 `docs/language.md` 为准。语法或语义变更要同步更新规范、示例、黑盒测试和 Agent 指南。
- 使用 Git 记录实质开发进度，按可独立验证的阶段提交。提交前核对改动范围与验证结果。外部发布、推送以及使用子代理需有用户明确授权。
- 报告分别说明实际运行的验证、未验证的事项和阻塞原因。开发记录、计时数据和 Git 历史使用真实结果。

## v0.1 已确定的语言约定

```text
let set when otherwise while task return compute record mut true false and or not
```

- 以上是候选方案评审后确定的 15 个关键字。分支、循环和函数体统一使用 `{ }`。分支写作 `when 条件 { … } otherwise { … }`，`otherwise` 可省略。循环写作 `while 条件 { … }`。`#` 开始行注释。
- 支持整数、字符串、布尔值、从零开始索引的数组和固定字段的记录。`int`、`str`、`bool` 是内置类型名。`read()` 读取一行文本，`print(value)` 输出，`len(value)` 取长度。
- `let` 声明，`set` 更新。类型标注可选，标注后在初始化、赋值、传参、返回或字段写入等对应边界检查。布尔值与整数是不同类型。
- 数组和记录参数默认只读。声明和调用都写 `mut` 时，可通过原本可写的实参修改对象。只读访问权限沿字段、索引、局部别名和再次传参保留。内置修改操作使用相同规则，例如 `push(mut items, value)`。
- `when`、`while` 和 `not` 要求布尔值。`and`、`or` 短路，实际求值的操作数必须为布尔值。
- `compute task` 显式标记受限计算函数。快路径按有符号 64 位整数执行，输入或中间结果超出该范围时，从函数入口用通用执行器以任意精度重算。计算函数只接受受控输入、操作局部数据并返回结果。两条路径应有一致的可观察语义。

```mhx
record Player { name: str, hp: int }

task heal(mut player: Player, amount: int) {
    set player.hp = player.hp + amount
}

let player: Player = Player("小明", 50)
when not (player.hp >= 60) {
    heal(mut player, 10)
}
print(player.hp)
```

## 代码与验收入口

下列是 v0.1 的计划位置和入口，首次实现任务按 [PROMPT-v0.1.md](PROMPT-v0.1.md) 建立。

| 位置 | 用途 |
| --- | --- |
| `mhx/`、`native/` | Python 解释器与 C++ 执行器 |
| `examples/`、`tests/` | MHX 示例、黑盒测试输入和期望结果 |
| `benchmarks/`、`tools/` | 对等的性能脚本、构建和验证命令 |
| `apps/sokoban/` | 用 MHX 编写的终端推箱子 |
| `docs/`、`skills/mhx/` | 语言规范、指南、性能报告、开发记录、PPT 与 MHX 编程技能 |

- `python -m mhx examples/hello.mhx` 运行语言示例。
- `python tools/test.py` 通过公开 CLI 执行 MHX 黑盒用例，核对标准输入输出、错误和退出码。
- `python tools/build_native.py` 构建 C++ 执行器。`python tools/benchmark.py` 核对输出后计时。
- 运行验证同时覆盖通用路径、实际命中 C++ 的路径和大整数回退路径。性能结论写明负载、规模和计时边界。
