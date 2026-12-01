# 用 MHX 编程

在仓库根目录运行以下命令。Python 3.12 已包含通用解释器所需的全部库。

```powershell
python -m mhx examples/hello.mhx
'小明' | python -m mhx examples/player.mhx
python tools/test.py
```

## 编写一个小程序

用 UTF-8 保存 `demo.mhx`。下面读一行，构造记录，用可变参数更新记录，再用默认只读参数产生显示文本。

```mhx
record Counter { label: str, value: int }

task advance(mut counter: Counter) {
    set counter.value = counter.value + 1
}

task report(counter: Counter) -> str {
    return counter.label + "=" + text(counter.value)
}

let counter = Counter(read(), 0)
while counter.value < 2 {
    advance(mut counter)
}
when not (counter.value == 0) {
    print(report(counter))
}
```

执行 `'计数' | python -m mhx demo.mhx`，应输出 `计数=2`。如果改为 `advance(counter)`，诊断会定位到调用中的实参。每行一句，也可用分号分隔。同一个块内使用 `let` 声明新绑定，再用 `set` 更新。数组可混合存放不同类型，从 0 开始索引，`len` 返回长度，`push(mut list, value)` 和 `pop(mut list)` 改变数组。

## 选择执行路径

```powershell
python tools/build_native.py
python -m mhx --engine=interp benchmarks/sieve.mhx
python -m mhx --engine=native --profile benchmarks/sieve.mhx
python tools/test.py --require-native
```

筛法脚本等待一行非负十进制输入，例如输入 `1000` 后应显示 `168`。默认是 `auto`。性能分析写到标准错误，`native` 是 C++ 成功调用次数，`fallback` 是从函数入口精确重算的次数。只有 `compute task` 会进入 C++。函数参数可用 `int`、`bool`、`int[]`，返回类型是 `int`。可用 `buffer(size, fill)` 创建可写的局部整数数组。

## 定位常见错误

| 诊断 | 检查 |
| --- | --- |
| `expected statement separator` | 同一行的相邻语句之间加分号。检查上一个括号是否闭合。 |
| `expected bool` | 用 `when len(items) > 0` 这样的比较。 |
| `argument requires mut` | 函数声明和调用都标记 `mut`。 |
| `cannot modify a read-only object` | 追踪对象从哪个参数、字段、索引或返回值取得。 |
| `index … out of bounds` | 检查下标是否满足 `0 <= i and i < len(items)`。 |
| `end of input` | 为脚本的每个 `read()` 提供一行输入。 |
| `native backend unavailable` | 先运行构建命令，再用 `--engine=native --profile` 确认路径。 |

先读错误输出的行列，再用小输入复现。需要排查计算函数时，用相同脚本和输入对比两种 `--engine`。v0.1 脚本以单个入口文件运行，完整语法见 [语言规范](language.md)。

终端程序可以用输入文件复现操作。推箱子的记录仅存放有类型注解的字段，箱子和历史数组以独立参数传给规则函数。渲染读取这些数组，移动与撤销才通过 `mut` 修改它们。
