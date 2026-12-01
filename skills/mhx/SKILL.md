---
name: mhx
description: 编写、运行和调试 MHX v0.3 程序，处理严格类型、只读权限和 compute task 的 C++ 执行路径。
---

# 使用 MHX v0.3

写脚本前查看 [语言规范](../../docs/language-v0.3.md)。在仓库根目录执行 `python -m mhx <file.mhx>`。

| 操作 | 写法 |
| --- | --- |
| 声明与更新 | `let` 深度只读，`var` 可重绑和修改可写对象。用 `=`、`+=`、`-=` 更新。 |
| 结构与流程 | `record Player { name: str, hp: int }`。函数、循环、条件分支用 `do … end`，分支可以有 `elif` 与 `else`。 |
| 遍历 | `for x in range(start, end) do … end`，上界不含在内。迭代变量为 `let`。 |
| 返回 | 省略返回类型等同于 `-> none`。具体类型需要覆盖所有可达的退出路径。裸 `return` 与表达式用换行或分号隔开。 |
| 权限 | 形参和实参均写 `mut` 才可经该参数修改对象。非 `mut` 参数和 `let` 的嵌套访问保持只读。用 `clone()` 取得独立可修改副本。 |
| 数组 | `var xs: int[] = []` 从空数组开始定型。用 `push(mut xs, 1)` 或 `xs[0] = 2` 写入。 |
| 运算 | `//` 向零截断，`%` 与被除数同号。严格使用布尔值。优先级依次为比较、`not`、`and`、`or`。 |
| 输入输出 | `read()` 返回文本，输入结束返回空串。用 `int()` 和 `str()` 显式转换，`print()` 换行。 |
| 计算 | `compute task` 显式标注参数、返回类型。允许数组、整数和布尔运算，纯内置调用限于 `len`、`range`、`buffer`。计算返回的数组按值交付。 |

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

## 排错

1. 从诊断中的文件、行、列定位表达式，修复后用相同输入重跑。
2. `E_IMMUTABLE_VAR` 检查 `let` 或迭代变量，`E_READONLY_PARAM` 检查形参。若绑定可写但持有只读视图，`E_READONLY_VIEW` 表明修改前需要合适的可写入口或 `clone()`。
3. `E_MUT_MISMATCH` 对照签名和调用处，`E_RETURN_TYPE` 检查 `none` 契约，`E_MISSING_RETURN` 检查分支是否可能落到 `end`。
4. `E_TYPE_MISMATCH` 检查直接字面量，`E_RUNTIME_TYPE` 检查动态值在接口处的类型，`E_ARRAY_ELEM_TYPE` 检查写入元素，`E_STRICT_BOOL` 检查条件和逻辑运算。
5. `E_COMPUTE_IMPURE` 检查外部访问、返回类型、调用目标和参数写入。通过 `python -m mhx --engine=native --profile <file.mhx>` 确认是否原生执行或重算。用 `python tools/test.py --require-native` 回归两条路径。
