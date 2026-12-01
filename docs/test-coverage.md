# MHX v0.3 黑盒覆盖索引

一键入口为 `python tools/test.py`。在有工具链的环境加 `--require-native`，同时验证通用、自动和原生模式。测试经 `python -m mhx` 运行，核对退出状态、完整标准输出、错误类别及错误码、源文件位置和指定探针的执行计数。

| 行为 | 代表夹具 |
| --- | --- |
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
