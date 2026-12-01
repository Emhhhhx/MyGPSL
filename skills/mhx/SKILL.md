---
name: mhx
description: Write, run, or debug MHX v0.1 scripts in the LanguageMHX repository, including terminal programs and compute tasks. Use for .mhx source files and MHX runtime diagnostics.
---

# MHX

从仓库根目录执行命令。阅读 `docs/language.md` 核对边界语义，参考 `docs/developer-guide.md` 的程序与调试命令。

## 编写脚本

- 用 UTF-8 保存 `.mhx`，语句以换行或分号分隔，分支和循环使用花括号。
- `let x = value` 声明并初始化。用 `set x = value` 或 `set items[i] = value` 更新。
- `when`、`while`、`not`、`and`、`or` 要求实际求值的条件为布尔值。用 `len(items) > 0` 判断数组非空。
- `task name(args) -> type { … }` 定义函数。需要改动参数对象时同时写 `task edit(mut xs)` 和 `edit(mut items)`。只读来源的别名仍是只读。
- 用 `record Point { x: int, y: int }` 声明固定字段，以 `Point(1, 2)` 构造。需要存放数组的状态可把数组作为独立参数传递。普通字段注解支持 `int`、`bool`、`str` 和已声明的记录。
- `read()` 每次取一行，EOF 报错。两种整数运算 `/` 和 `%` 分别采用向下取整商和配套余数。用 `text(value)` 将值转换为显示文本。

## 验证脚本

```powershell
python -m mhx examples/hello.mhx
'Ada' | python -m mhx examples/player.mhx
python tools/test.py
```

交互脚本保存可重放的输入，并核对输出和退出码。遇到错误时，先看 stderr 中的文件、行和列，再缩小输入。用 `print` 检查关键状态。

数值循环可用 `compute task name(n: int) -> int { … }`。参数类型限于 `int`、`bool`、`int[]`。用 `let scratch = buffer(size, 0)` 建立本地可写数组。把 I/O 和全局状态放在普通脚本代码中。运行 `python tools/build_native.py`，再以 `--engine=native --profile` 验证 C++ 命中。用 `--engine=interp` 核对同一输入，溢出时两条路径都应得到精确整数结果。
