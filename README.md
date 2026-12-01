# MHX v0.3

MHX 是一门带静态预检的脚本语言。Python 执行通用代码，`compute task` 可以转译为 C++。原生计算发生有符号 64 位整数溢出时，从计算函数入口按任意精度重算。

## 运行

需要 Python 3.11 或更新版本。在仓库根目录执行：

```powershell
python -m mhx examples/hello.mhx
'小明' | python -m mhx examples/player.mhx
python -m mhx apps/sokoban/main.mhx
```

推箱子使用关卡编号选关，W/A/S/D 移动，U 撤销，R 重开，M 返回菜单，Q 退出。完整三关回放输入和期望输出保存在 [tests/sokoban-demo.in](tests/sokoban-demo.in) 与 [tests/sokoban-demo.out](tests/sokoban-demo.out)。

## 测试与基准

```powershell
python tools/test.py
python tools/test.py --require-native
python tools/benchmark.py --output build/benchmark-v03.json
```

原生模式需要支持 GNU 溢出内建函数的 C++17 编译器，例如 GCC 或 Clang。可用环境变量 `CXX` 指定编译器可执行文件。首次执行计算函数时按需构建共享库，缓存放在 `build/jit/`。

`--engine=auto` 是默认模式，原生不可用时执行通用路径。`--engine=interp` 跳过原生，`--engine=native` 要求可原生执行的调用成功进入 C++，工具链不可用时退出码为 2。超出 64 位整数范围时两个原生模式均按规范重算。可加 `--profile` 查看各函数的 `native` 和 `fallback` 计数。

- [语言规范](docs/language-v0.3.md)
- [开发指南](docs/developer-guide.md)
- [编程 Agent 指南](skills/mhx/SKILL.md)
- [黑盒覆盖索引](docs/test-coverage.md)
- [性能报告](docs/performance.md)
- [开发记录](docs/agent-development-log.md)
