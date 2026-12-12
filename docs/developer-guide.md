# MHX v0.4 开发指南

语言行为由 [v0.4 规范](language-v0.3.md) 定义。仓库根目录下使用 `python -m mhx [--engine=auto|interp|native] [--check] [--profile] [--stats] <file.mhx>`。MHX 文件及标准输入输出使用 UTF-8。`--check` 在预检后直接返回。`--stats` 只在执行成功时向 `stderr` 输出计算任务计数与总计，字段定义见规范第八节。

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

`Checker.expression()` 将推断结果存入 `types`。Python `None` 表示静态未知，字符串 `"none"` 表示已知的空值类型。解释器执行时用 Python `None` 表示 MHX 空值。`read_line` 只在 `BUILTINS` 注册零参数签名，与 `parse_int` 一样不指定固定结果类型，也不加入计算白名单。

普通代码未标注的 `var` 保持未知。`check_type()` 复用已经访问过的表达式类型，检查字段默认值、构造实参、普通任务返回值、定型数组元素写入及一元负号。数组字面量会先获得上下文类型，因此还需逐项检查已知元素。`check_operation()` 统一检查算术、大小比较和复合赋值。判等与逻辑运算走各自的分支。字段查找在基对象的记录类型已知时检查字段名，写入和 `mut` 传参仍先检查权限。

例如 `record P { hp: int }` 后的 `P(false)` 在执行前报 `E_TYPE_MISMATCH`。改为 `var value = false` 再调用 `P(value)`，预检通过，构造时才报 `E_RUNTIME_TYPE`。排查这类差异时可以分别运行 `python -m mhx --check tests/constructor_dynamic.mhx` 和 `python -m mhx tests/constructor_dynamic.mhx`。

数组字面量默认为动态数组。显式数组契约接受元素全部匹配的动态数组，包括空字面量。普通绑定、字段、参数与返回边界定型时保留同一存储及现有只读属性。计算函数将需要定型的动态实参复制为定型输入，以保持纯计算边界。实参从左到右求值，再检查当前数组内容。普通代码借同一存储的另一可写引用更新元素时，从只读视图可观察到该更新。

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

## 从 CLI 回放推箱子

```powershell
Get-Content -Encoding UTF8 tests/sokoban-demo.in | python -m mhx apps/sokoban/main.mhx
python tools/test.py
```

应用的地形与箱子分层保存，撤销栈的元素类型是 `Move`，关卡布局由顶层 `let` 提供。游戏接收到空输入行时退出，因为 `read()` 在输入结束时同样返回空串。完整回放逐行比较标准输出。
