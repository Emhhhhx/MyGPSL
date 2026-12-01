# CLI 黑盒测试覆盖

`python tools/test.py` 通过 `python -m mhx` 启动各个脚本，核对进程退出码、完整 stdout 和关键 stderr。预期有分析输出时，也检查脚本函数的调用、命中和回退次数。`--require-native` 将 DLL 缺失视为失败。

| 规范范围 | 用例 |
| --- | --- |
| 词法、字符、转义、注释、括号内换行和语句分隔 | `basics`、`unknown_escape`、`no_separator` |
| EOF、空脚本、末行无换行、Unicode、空输入行与输入末行 | `eof_syntax`、`eof_input`、`empty`、`no_final_newline`、`examples/player.mhx` |
| 任意精度、运算优先级、异类型相等、负商负余数、除零 | `basics`、`divide_zero` |
| 控制流、短路、布尔条件、块作用域、遮蔽、重复声明 | `basics`、`control`、`when_type`、`while_type`、`not_type`、`and_type`、`or_type`、`scope`、`duplicate_binding` |
| 前向调用、递归、实参从左到右、返回和调用诊断 | `control`、`arg_type`、`result_type`、`missing_result`、`outside_return`、`unknown_callable` |
| 数组、索引、字符串索引不可写、赋值目标 | `basics`、`control`、`records`、`index_negative`、`index_end`、`index_bool`、`string_write`、`pop_empty`、`invalid_target` |
| 记录构造及写入、变量注解、构造参数和字段声明错误 | `records`、`annotated_bool`、`annotated_update`、`field_type`、`constructor_type`、`duplicate_field` |
| 对象权限经字段、索引、别名、转传、返回、容器及内置方法传播 | `missing_mut`、`unexpected_mut`、`readonly_*`、`records`、`examples/player.mhx` |
| 计算子集、禁止全局访问与副作用、普通参数与数组类型检查 | `compute_external`、`compute_global_write`、`compute_io`、`compute_other_task`、`compute_param_write`、`compute_bad_result`、`compute_missing_annotation`、`compute_mut`、`compute_local_type`、`compute_bool_condition`、`compute_array_alias`、`compute_array_type`、`compute_array_late_change` |
| 两条路径的输出一致、C++ 实际命中、本地缓冲区、溢出精确回退 | `compute_ok`、`compute_wide` |
| 普通执行错误、越界、除零、负缓冲区长度和回退后的真实错误 | `compute_index`、`compute_write_index`、`compute_negative`、`compute_zero`、`compute_fallthrough`、`compute_fallback_error` |
| 推箱子选关、无效输入、撞墙、行走与推箱撤销、重开、通关切换 | `sokoban-demo.in`、`sokoban-demo.out` |
