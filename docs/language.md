# MHX v0.1 语言规范

源码使用 UTF-8。标识符匹配 `[A-Za-z_][A-Za-z_0-9]*`，区分大小写。保留字为 `let set when otherwise while task return compute record mut true false and or not`。整数是十进制数字串，负号是单目运算符。字符串使用双引号，支持 `\n`、`\r`、`\t`、`\\`、`\"`，可直接书写 Unicode 字符，须在同一行闭合。空格和制表符分隔记号，`#` 至行末是注释。CRLF 和 LF 都产生换行。

## 语法

```ebnf
program    = { separator | top-item separator } [ top-item ] EOF ;
top-item   = record | function | statement ;
separator  = newline | ";" ;
record     = "record" name "{" { newline }
             field { "," { newline } field } [ "," ] { newline } "}" ;
field      = name ":" type ;
function   = [ "compute" ] "task" name "(" [ param { "," param } ] ")"
             [ "->" type ] block ;
param      = [ "mut" ] name [ ":" type ] ;
type       = name [ "[" "]" ] ;
block      = "{" { separator | statement separator } [ statement ] "}" ;
statement  = "let" name [ ":" type ] "=" expr
           | "set" postfix "=" expr
           | "when" expr block [ { newline } "otherwise" block ]
           | "while" expr block
           | "return" [ expr ]
           | expr ;
expr       = or-expr ;
or-expr    = and-expr { "or" and-expr } ;
and-expr   = not-expr { "and" not-expr } ;
not-expr   = "not" not-expr | equality ;
equality   = ordering { ( "==" | "!=" ) ordering } ;
ordering   = sum { ( "<" | "<=" | ">" | ">=" ) sum } ;
sum        = product { ( "+" | "-" ) product } ;
product    = unary { ( "*" | "/" | "%" ) unary } ;
unary      = ( "+" | "-" ) unary | postfix ;
postfix    = primary { "[" expr "]" | "." name } ;
primary    = integer | string | "true" | "false" | name
           | name "(" [ argument { "," argument } ] ")"
           | "(" expr ")" | "[" [ expr { "," expr } ] "]" ;
argument   = [ "mut" ] expr ;
```

换行或分号分隔相邻语句。块末的 `}` 和文件末尾也结束前一条语句。圆括号和方括号内部忽略换行，花括号内部保留换行。记录字段以逗号分隔，允许在字段后的逗号处换行。`otherwise` 紧随对应的块，可跨空行，分号会结束该分支语句。文件可以为空，最后一行可以省略换行。缺失右括号、右花括号或操作数时，在实际遇到的记号处报错，包括 EOF。

运算符从高到低分为索引和字段访问、单目 `+ -`、`* / %`、`+ -`、`< <= > >=`、`== !=`、`not`、`and`、`or`。单目运算符向右结合，二元运算符向左结合。比较不做链式展开。

## 类型、变量与作用域

- `int` 是任意精度整数。`bool` 有 `true`、`false` 两个值，与整数是不同类型。`str` 是 Unicode 字符串，长度和索引按 Unicode 码点计算。
- 数组用 `[a, b]` 构造，可存放不同类型和嵌套对象。下标从零开始，必须是整数，负数及超出长度的索引均报错。字符串可索引读取。记录具有声明时确定的字段和字段顺序，以 `Name(...)` 按顺序构造，字段用点号读取或更新。
- `let` 在当前作用域建立绑定并要求初始化。同一作用域不能重复声明，内层可以遮蔽外层。每次进入块时建立新的作用域，包括每一次循环迭代。右侧先求值，随后建立绑定。`set` 更新已有绑定，或写入数组索引、记录字段。更新时先解析左侧对象与位置，再求右侧，最后检查新值并写入。字符串不可写。
- `int`、`str`、`bool` 和已声明的记录类型可用于普通注解。在变量初始化和更新、参数绑定、函数返回、记录构造和字段写入时检查对应注解。未注解的绑定允许更换类型。
- 算术要求整数，`+` 也允许两个字符串连接。排序比较支持两个整数或两个字符串。整数 `a / b` 向下取整，`a % b = a - (a / b) * b`，非零余数与除数同号。除数为零报错。`==` 与 `!=` 按值比较同类型标量，数组和记录按对象身份比较，异类型值不相等。
- `when`、`while`、`not` 只接受布尔值。`and`、`or` 从左到右短路，每个实际求值的操作数都必须是布尔值。其余二元运算按从左到右求值。

## 函数和对象权限

记录和函数只在顶层声明，名称共用一个命名空间，内置名称和内置类型名已保留在该命名空间。声明在脚本开始时注册，函数可以前向调用、递归调用。全局变量在顶层按语句顺序初始化。函数的外层作用域是全局作用域。调用目标是函数名、记录名或内置名。普通函数可省略返回注解，可用 `return value` 返回值。裸 `return` 和落到函数末尾得到空值，显示为 `none`。声明了返回类型的函数在这两种情况下报错。`return` 只允许在函数体内使用。

调用先解析目标及参数个数，再从左到右求值并检查各实参。`int[]` 在所有实参求值后检查，以涵盖后续实参对早先数组的修改。默认参数对数组或记录只提供只读访问。沿字段、索引、别名、再次传参、存入容器、返回或内置操作取得该对象时，只读权限会保留。调用与声明都写 `mut` 时，实参须提供原本可写的数组或记录访问权限。普通函数的参数绑定可在函数内重新赋值，权限随新值而定，调用者的变量绑定保持原值。

| 内置函数 | 行为 |
| --- | --- |
| `read()` | 读取一行，去掉行终止符。空行返回空串，EOF 报运行时错误。 |
| `print(value)` | 显示值并追加换行，字符串不加引号，布尔值显示为 `true` 或 `false`。 |
| `text(value)` | 返回与 `print` 相同的显示文本。 |
| `len(value)` | 返回字符串或数组长度。 |
| `push(mut array, value)` | 在可写数组末尾追加一个元素，返回空值。 |
| `pop(mut array)` | 从可写数组末尾移除并返回一个元素，空数组报错。 |
| `buffer(size, fill)` | 创建长度为非负整数 `size` 的可写数组，元素初始化为整数 `fill`。 |

## 计算函数

`compute task` 的参数都要有 `int`、`bool` 或 `int[]` 注解，返回类型必须为 `int`。`int[]` 只用于计算参数，调用时逐一验证元素为整数，参数只读。计算函数可使用整数和布尔局部变量、整数运算和比较、布尔逻辑、分支、循环以及 `len(array)`。局部变量保持初始化时的类型，可选的标量注解须与初值一致。`let name = buffer(size, fill)` 创建局部可写整数缓冲区，可通过索引读写。数组绑定本身不能重新赋值、复制给新绑定或返回。函数调用限于 `len` 和用于初始化局部缓冲区的 `buffer`。计算函数不能读取或更新外部变量，不能执行 I/O 或其他外部副作用。限制在执行顶层语句前检查，包括不可达分支。

`--engine=interp` 用通用执行器执行所有代码。`--engine=auto` 在可加载 C++ 后端时用它执行计算函数。`--engine=native` 要求 C++ 后端能加载。若整数参数、数组元素或执行中的整数结果超出有符号 64 位表示范围，从函数入口用任意精度整数重新执行。除零、越界、负缓冲区长度等普通错误直接报告。`--profile` 将每个已调用函数的调用次数、累计耗时（含子调用）、C++ 成功次数和精确回退次数写入标准错误。

## 诊断与退出

语言错误报告文件、从 1 开始的行列、类别和描述。词法、语法、声明及计算子集检查在执行前完成。其他类型错误、越界、未定义名称、参数权限错误、错误数量的参数、除零、EOF 输入和资源不足均导致运行失败。脚本成功退出为 `0`，语言或执行错误为 `1`，CLI 用法及必需原生后端不可用为 `2`。已输出的内容保留。
