# MHX v0.4 黑盒覆盖索引

一键入口为 `python tools/test.py`。在有工具链的环境加 `--require-native`，同时验证通用、自动和原生模式。测试经 `python -m mhx` 运行，核对退出状态、完整标准输出、错误类别及错误码、源文件位置和指定探针的执行计数。

| 行为 | 代表夹具 |
| --- | --- |
| 七类负载的固定小输入、计算入口计数、阶乘正常命中及溢出回退 | `tools/test.py` 的 `benchmark_checks`，在私有缓存运行 `benchmarks/*.mhx` |
| 可空标量、枚举、记录和数组、动态契约、别名及默认值 | `nullable`、`nullable_dynamic`、`nullable_typed`、`examples/nullable.mhx` |
| 非法类型标注和 `mut` 限制 | `nullable_nested`、`nullable_none`、`nullable_element`、`nullable_mut`、`nullable_mismatch` |
| 非空参数、字段、定型数组、索引和内置函数 | `nullable_argument`、`nullable_field`、`nullable_push`、`nullable_index`、`nullable_builtin` |
| 分支和循环守卫、部分退出、变量遮蔽、收窄恢复 | `nullable_guards`、`nullable_partial`、`nullable_var`、`nullable_shadow`、`nullable_restore` |
| `??` 优先级、右结合、单次求值、短路、非法操作数和只读权限 | `coalesce`、`coalesce_nonnull`、`coalesce_mismatch`、`coalesce_alias`、`nullable_readonly`、`nullable_param_write` |
| 计算任务禁用可空签名、局部变量和空值合并 | `compute_nullable_param`、`compute_nullable_return`、`compute_nullable_local`、`compute_coalesce` |
| 枚举分隔方式、标注、函数、记录默认值、可写数组、限定显示、`contains` 及 `clone` | `enums`、`examples/game_result.mhx` |
| 空声明、缺少分隔、重复成员、重名、遮蔽、未知成员及诊断位置 | `enum_empty`、`enum_separator`、`enum_duplicate`、`enum_name_conflict`、`enum_shadow`、`enum_unknown` |
| 枚举类型契约、定型数组与动态对照 | `enum_mismatch`、`enum_argument`、`enum_return`、`enum_default`、`enum_array`、`enum_dynamic_type`、`enum_dynamic_array` |
| 成员赋值、`mut`、只读数组及别名 | `enum_write`、`enum_member_mut`、`enum_param_mut`、`enum_readonly`、`enum_alias` |
| 枚举判等、算术、大小比较、动态错误和计算门禁 | `enum_equality`、`enum_arithmetic`、`enum_order`、`enum_dynamic_op`、`compute_enum`、`compute_enum_array` |
| `read()` 兼容性、`read_line()` 空行、空白、末行与连续 EOF、参数数量、非空契约、计算门禁 | `examples/read_lines.mhx`、`read_line`、`eof_input`、`read_line_args`、`read_line_nonnull`、`compute_read_line` |
| 普通代码已知类型的合法构造、返回、字段、数组、运算及动态重绑 | `known_types`、`basics`、`contracts` |
| 位置、具名、混合与嵌套构造冲突和动态对照 | `constructor_type`、`constructor_named_type`、`constructor_nested_type`、`constructor_dynamic` |
| 返回值与数组字面量冲突和动态对照 | `result_type`、`result_array_type`、`result_dynamic` |
| 数组形参下标写入、字段数组追加、动态写入 | `array_index_type`、`array_field_push`、`array_element_type`、`array_index_dynamic`、`array_element_dynamic` |
| 函数返回记录及嵌套记录的字段读写、动态字段 | `field_missing_read`、`field_missing_write`、`field_missing_dynamic` |
| 算术、大小比较、负号、复合赋值和动态对照 | `operation_type`、`order_type`、`negate_type`、`compound_type`、`operation_dynamic` |
| 带符号十进制、判空、严格转换、分词与子串、数组切片和混合元素查找 | `text_arrays`、`parse_type`、`parse_nonnull`、`invalid_decimal`、`split_empty_type`、`slice_bool`、`slice_empty_type`、`contains_type`、`examples/commands.mhx` |
| 浅复制、嵌套记录与已有只读视图 | `text_arrays`、`slice_nested`、`slice_existing` |
| 位置、具名和混合构造、求值顺序、共享来源隔离、默认值作用域与定型 | `defaults`、`default_*`、`named_*`、`examples/player.mhx` |
| 新内置与记录的计算门禁 | `compute_parse_int`、`compute_trim`、`compute_split`、`compute_slice`、`compute_contains`、`compute_record` |
| `--check` 无执行、静态错误、语法错误、文件读取错误、统计抑制 | `stats`、`default_type`、`eof_syntax`、不存在的 `missing_file.mhx` |
| `--emit-cpp` 单入口、排序、独立单元、支撑代码、重复调用去重、未调用入口、C ABI | `benchmarks/sieve.mhx`、`inspect_compute`、`stats` |
| `--explain` 参数、返回类型、空列表、嵌套条件和循环中的数组、工具链不可用 | `inspect_compute`、不存在的 `CXX` |
| 查看开关互斥、预检优先、统计抑制、强制原生、无计算任务、静态拒绝 | `inspection_checks()` 检查 `inspect_compute`、`examples/hello.mhx`、`compute_read_line`、`eof_syntax` |
| `--stats` 任务排序、同名 total、总计、解释调用、原生互调、两类溢出、自动降级、失败无统计 | `stats`、`empty`、`compute_array_alias`、`compute_zero` |
| 冷编译、进程内复用、跨进程磁盘加载 | `cache_checks()` 在临时副本中查询并执行 `stats` 两次。只有 `total` 从 `miss` 变为 `hit`，其依赖 `inc` 及超范围输入的 `alpha` 均保持 `miss`。同时检查目录、产物修改时间和实际编译、加载、回退计数。 |
| 分隔符、多行定界符、表达式、字符串、EOF | `basics`、`contracts`、`empty`、`eof_input`、`eof_syntax`、`no_final_newline`、`no_separator`、`unknown_escape` |
| 比较和严格布尔、短路、取反优先级 | `contracts`、`native_bool_result`、`chain_comparison`、`invalid_equality`、`and_type`、`or_type`、`not_type`、`when_type`、`while_dynamic_type` |
| 块级作用域、控制流、返回及 `none` | `control`、`contracts`、`scope`、`global_var`、`outside_return`、`break_outside`、`continue_outside`、`return_*`、`missing_result`、`none_*` |
| 动态与定型边界、严格整数下标、复合赋值 | `annotated_*`、`arg_type`、`constructor_type`、`field_type`、`result_type`、`index_*`、`array_element_type`、`contracts` |
| 深度只读、`mut`、克隆和别名 | `readonly_*`、`let_*`、`for_immutable`、`missing_mut`、`unexpected_mut`、`records`、`contracts` |
| 计算门禁、数组输入边界与求值顺序 | `compute_alias_write`、`compute_alias_reset`、`compute_mut`、`compute_param_write`、`compute_io`、`compute_array_late_change`、`compute_native_order` |
| 溢出、除零、数组越界、普通错误定位 | `compute_wide`、`compute_fallback_error`、`compute_index`、`compute_write_index`、`compute_nested_error`、`compute_zero`、`compute_negative` |
| 独立定型数组返回、空数组、互调、完整回退、多次调用 | `arrays_return`、`array_result_type` |
| 原生不可用时的公开 CLI 行为 | 用不存在的 `CXX` 运行夹具，检查自动模式仍有输出，强制原生返回 2 |
| 推箱子 `GameResult` 状态转换与三关完整回放 | `sokoban-demo.in`、`sokoban-demo.out`、`apps/sokoban/main.mhx` |

`parse_int` 和 `read_line` 的返回类型升级后，`parse_nonnull`、`default_dynamic` 和 `read_line_nonnull` 都在预检阶段报 `E_NULLABLE_USE`。`parse_nonnull_dynamic`、`default_nonnull_dynamic` 和 `read_line_nonnull_dynamic` 通过普通未标注 `var` 验证运行时 `E_RUNTIME_TYPE`。最后一项同时验证输入非空文本时可以正常返回。

`tests/test_nullable.py` 直接检查 `??` 的 AST 结合方向、静态类型表、符号身份、跨作用域隔离、数组定型、零装箱值和只读视图，并覆盖动态回退值类型冲突及 `false`、`0`、空串的短路。

`tests/test_enums.py` 覆盖各类分隔符及位置、前向引用、不可遮蔽名称、冻结标量、数组和记录复制、动态重绑、比较与短路、读写权限、错误码和计算任务隔离。

`tests/test_inspection.py` 逐字节比较导出单元和 JIT 源码，检查互递归依赖、旧缓存键兼容性与缺失信息。用不可加载的占位文件验证 `hit` 只看文件是否存在，并监测输入读取、解释器创建、启动子进程、加载动态库和创建目录等操作。

`tests/test_benchmark.py` 覆盖参数筛选、错误结果拒绝、批次归一化、中位数、计数解析、临时缓存隔离和计时前后的转译源码一致性。快速解释模式实跑全部小输入并读取 JSON。发布数据测试复核[原始样本](benchmark-results.json)中的原生计数、阶乘精确结果和数组分段。`python tools/benchmark.py --quick` 另行实跑四组实现及探针，正式复测去掉 `--quick`。各项只校验结果、路径与测量完整性，不设加速比门槛。

`constructor_type`、`result_type`、`array_element_type` 从运行时错误迁移为静态错误，分别由同前缀的 `_dynamic` 夹具保留原运行时断言。`field_type`、`array_result_type`、`split_empty_type`、`slice_empty_type` 和 `default_typed` 均通过未标注的 `var` 访问，仍断言运行时错误。五类静态失败都有前置 `print` 的用例，黑盒测试要求整个脚本的标准输出为空。

另运行 `python -m unittest discover -s tests -v`。`tests/test_enhancements.py` 覆盖共享可变结果、循环引用、只读权限、静态检查提前退出和分派计数。`tests/test_precheck.py` 用原始字节验证 CLI 混合 LF、CRLF 和单独回车，另检查静态未知与 `none`、权限优先级、五类预检及其动态对照和短路求值。
