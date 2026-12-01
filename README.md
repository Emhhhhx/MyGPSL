# MHX v0.1

MHX 是一门用 Python 实现的脚本语言。它支持任意精度整数、字符串、布尔值、数组、记录和递归函数。受限的 `compute task` 可用 C++ 执行，超出有符号 64 位表示范围时会从函数入口精确重算。

## 环境和运行

获取仓库后，在根目录使用 Python 3.12。通用路径只使用标准库，无需安装 Python 包。原生路径额外需要与 Python 架构匹配的 GNU 风格 C++17 编译器，例如 Windows x64 的 MinGW-w64 g++。工具默认从 PATH 查找编译器，也可用 `--compiler` 或环境变量 `CXX` 指定可执行文件。下面的中文管道示例使用 PowerShell 7。

```powershell
python -m mhx examples/hello.mhx
'小明' | python -m mhx examples/player.mhx
python tools/test.py
python tools/build_native.py
python tools/test.py --require-native
python tools/benchmark.py
```

若 MinGW 在 Codex 沙箱里报“无效的系统 DLL 重定位”，在普通 Windows PowerShell 中执行构建命令。DLL 生成在 `build/`，构建器使用 `ctypes` 冒烟调用验证产物。

```powershell
'1000' | python -m mhx --engine=interp --profile benchmarks/sieve.mhx
'1000' | python -m mhx --engine=native --profile benchmarks/sieve.mhx
python -m mhx --engine=native --profile tests/compute_wide.mhx
```

两次筛法都应输出 `168`。默认使用 `--engine=auto`，库可用时将计算函数交给 C++。分析结果写入 stderr，`native` 为原生成功次数，`fallback` 为精确回退次数。

## 推箱子演示

```powershell
python -m mhx apps/sokoban/main.mhx
Get-Content tests/sokoban-demo.in | python -m mhx apps/sokoban/main.mhx
```

输入 `1`、`2` 或 `3` 选择关卡。每次输入一个命令并回车。W/A/S/D 移动，U 撤销，R 重开，M 返回菜单，Q 退出。可重放输入依次展示无效操作、撞墙、撤销、重开和三关通关。

## 提交材料

- [语言规范](docs/language.md) 和 [开发指南](docs/developer-guide.md)
- [测试覆盖](docs/test-coverage.md)
- [性能报告](docs/performance.md) 和 [原始计时数据](docs/benchmark-results.json)
- [Agent 开发记录](docs/agent-development-log.md) 和 [MHX 编程技能](skills/mhx/SKILL.md)
