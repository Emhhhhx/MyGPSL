# MHX v0.3 黑盒覆盖索引

一键入口为 `python tools/test.py`。在有工具链的环境加 `--require-native`，同时验证通用、自动和原生模式。测试经 `python -m mhx` 运行，核对退出状态、完整标准输出、错误类别及错误码、源文件位置和指定探针的执行计数。

| 行为 | 代表夹具 |
| --- | --- |
| 带符号十进制、判空、严格转换、分词与子串、数组切片和混合元素查找 | `text_arrays`、`parse_type`、`parse_nonnull`、`invalid_decimal`、`split_empty_type`、`slice_bool`、`slice_empty_type`、`contains_type`、`examples/commands.mhx` |
| 浅复制、嵌套记录与已有只读视图 | `text_arrays`、`slice_nested`、`slice_existing` |
| 位置、具名和混合构造、求值顺序、共享来源隔离、默认值作用域与定型 | `defaults`、`default_*`、`named_*`、`examples/player.mhx` |
| 新内置与记录的计算门禁 | `compute_parse_int`、`compute_trim`、`compute_split`、`compute_slice`、`compute_contains`、`compute_record` |
| `--check` 无执行、静态错误、语法错误、文件读取错误、统计抑制 | `stats`、`default_type`、`eof_syntax`、不存在的 `missing_file.mhx` |
| `--stats` 任务排序、同名 total、总计、解释调用、原生互调、两类溢出、自动降级、失败无统计 | `stats`、`empty`、`compute_array_alias`、`compute_zero` |
| 冷编译、进程内复用、跨进程磁盘加载 | `cache_checks()` 在临时工作副本中连续两次用原生模式执行 `stats`，保留仓库缓存 |
| 分隔符、多行定界符、表达式、字符串、EOF | `basics`、`contracts`、`empty`、`eof_input`、`eof_syntax`、`no_final_newline`、`no_separator`、`unknown_escape` |
| 比较和严格布尔、短路、取反优先级 | `contracts`、`native_bool_result`、`chain_comparison`、`invalid_equality`、`and_type`、`or_type`、`not_type`、`when_type`、`while_dynamic_type` |
| 块级作用域、控制流、返回及 `none` | `control`、`contracts`、`scope`、`global_var`、`outside_return`、`break_outside`、`continue_outside`、`return_*`、`missing_result`、`none_*` |
| 动态与定型边界、严格整数下标、复合赋值 | `annotated_*`、`arg_type`、`constructor_type`、`field_type`、`result_type`、`index_*`、`array_element_type`、`contracts` |
| 深度只读、`mut`、克隆和别名 | `readonly_*`、`let_*`、`for_immutable`、`missing_mut`、`unexpected_mut`、`records`、`contracts` |
| 计算门禁、数组输入边界与求值顺序 | `compute_alias_write`、`compute_alias_reset`、`compute_mut`、`compute_param_write`、`compute_io`、`compute_array_late_change`、`compute_native_order` |
| 溢出、除零、数组越界、普通错误定位 | `compute_wide`、`compute_fallback_error`、`compute_index`、`compute_write_index`、`compute_nested_error`、`compute_zero`、`compute_negative` |
| 独立定型数组返回、空数组、互调、完整回退、多次调用 | `arrays_return`、`array_result_type` |
| 原生不可用时的公开 CLI 行为 | 用不存在的 `CXX` 运行夹具，检查自动模式仍有输出，强制原生返回 2 |
| 推箱子全程交互与课程行数 | `sokoban-demo.in`、`sokoban-demo.out`、`apps/sokoban/main.mhx` |

另运行 `python -m unittest discover -s tests -v` 检查 `tests/test_enhancements.py`，覆盖共享可变结果、循环引用、只读权限、静态检查提前退出和分派计数。
