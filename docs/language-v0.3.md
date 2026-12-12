# MHX 编程语言正式设计规范（v0.4）

> **核心理念：外层 Python，边界与核心 C++**
> MHX 是一门解释型通用脚本语言。日常胶水代码保持 Python 式的低噪音动态写法，接口与数据结构执行 C++ 式的严格契约，计算密集型热点通过 `compute task` 下沉至原生 64 位快路径执行，并在溢出时自动无损回退至任意精度解释器重算。

---

本文定义仓库当前实现的 MHX v0.4。

## 一、三层架构定位

| 层次 | 对应代码区间 | 设计目标 | 核心机制 |
| :--- | :--- | :--- | :--- |
| **外层（胶水层）** | 顶层脚本、普通 `task` 内部逻辑 | **Python 的便捷** | 可选类型标注、自动内存管理、任意精度整数、`for ... in` 遍历、复合赋值运算符 |
| **边界层（契约层）** | `record` 定义、函数签名与调用、条件判断、`let` 绑定 | **C++ 的规范** | 固定字段结构、`let` 与非 `mut` 参数统一深度只读、双向显式 `mut`、严格布尔、非空契约与禁止隐式转换 |
| **核心层（算力层）** | `compute task` 函数体 | **C++ 的性能与严谨** | 强制静态类型、纯函数隔离、`buffer()` 局部定长数组、C++ 64 位整数快路径 + 溢出回退重算 |

---

## 二、类型系统与数据模型

### 1. 基础类型与空值契约

*   **`int`**：任意精度有符号整数。日常运算永不溢出；进入 `compute task` 快路径时采用有符号 64 位整数（`int64_t`）运算，溢出时自动回退至通用解释器重算。
*   **`str`**：不可变 UTF-8 字符串。禁止与非字符串隐式拼接，需显式调用 `str(x)` 转换。
*   **`bool`**：仅包含字面量 `true` 与 `false`。与 `int` 完全独立，严禁隐式互换。
*   **`none`**：空值类型，唯一字面量为 `none`。
    *   用于无返回值 `task` 的默认返回结果，也可用于初始化无类型动态变量（如 `var res = none`）、判等（`x == none`）或输出（`print(none)`）。
    *   **非空安全边界**：`none` 不能赋给声明为非空类型的变量、字段或参数。`var s: str = none` 报错，`var s: str? = none` 合法。

### 2. 可空类型与收窄

`T?` 接受非空的 `T`、`none` 或同类型的 `T?`。适用于普通变量、非 `mut` 形参、任务返回值、记录字段和默认值。`int?`、`str?`、`bool?`、`Player?`、`GameResult?` 和 `int[]?` 都是合法类型。`T[]?` 的问号只修饰数组整体，非空数组仍遵守原有的定型、元素、别名和只读规则。禁止 `int??`、`none?`、`int?[]` 和 `mut p: Player?`。不同底层类型的可空值不能隐式互转。

未解包的 `T?` 不能直接写入要求非空值的变量、字段、定型数组或返回位置，也不能用于需要非空值的参数、算术、负号、大小比较、布尔条件、字段访问、下标、索引目标及遍历。预检统一报 `E_NULLABLE_USE`。`print`、`str`、无类型普通形参及动态数组仍可接收空值。动态未知值进入 `T?` 时，运行时只接受 `none` 或符合底层类型的值，否则报 `E_RUNTIME_TYPE`。

`==` 和 `!=` 可在任一侧使用 `none` 判空。`int`、`bool`、`str` 和同一种枚举支持 `T?` 与 `T` 或 `T?` 判等。可空数组和记录只能与 `none` 判空。下例中 `x` 在守卫之后具有静态类型 `int`。

```mhx
task increment(x: int?) -> int do
    when x == none do return 0 end
    return x + 1
end
let score = parse_int(read())
print(increment(score))
```

仅文件级或块级 `let` 与非 `mut` 形参参与收窄。只识别名称与字面量 `none` 的直接比较，左右顺序均可。

- `when x != none` 的真分支、`when x == none` 的假分支中，`x` 收窄为 `T`。
- 空值路径必然通过 `return` 或循环中合法的 `break`、`continue` 退出时，后续同一作用域内可以按 `T` 使用。仍有空值路径可到达下一条语句时，恢复原类型。
- 收窄不改变只读权限，不影响同名的新绑定或其他任务。`var`（包括已标注的变量）、字段、数组元素、调用和复合条件不自动收窄。需要时先用 `let` 保存结果或用 `??` 指定回退值。

### 3. 枚举标量

```mhx
enum GameResult { Quit, Restart, Won, Menu }
record Session { result: GameResult = GameResult.Menu }

task result() -> GameResult do
    return GameResult.Won
end

var history: GameResult[] = []
push(mut history, result())
print(history[0])  # GameResult.Won
```

`enum` 在文件顶层声明一组非空、名称唯一的成员。类型名与 `record`、`task`（含计算任务）、其他枚举、内置函数及保留类型名不能重名。变量、形参和迭代变量不能遮蔽枚举类型名。记录字段属于记录自身，可以与类型同名。声明在文件中可前向引用。

成员用 `EnumName.Member` 引用。成员名不引入独立变量，枚举类型名本身也不能作为值或构造函数。每个成员是携带枚举类型和成员名的不可变标量。`var` 可以重新绑定到同类型的另一个成员；未标注的普通 `var` 仍可动态改变类型。成员本身不能赋值、复合赋值或作为 `mut` 实参。禁止 `mut x: GameResult`，允许 `mut xs: GameResult[]`。

同一枚举可以用 `==` 和 `!=` 比较，也可在任一侧与 `none` 判等。不同枚举的同名成员具有不同类型，直接比较会报错。枚举不参与算术、一元负号、大小比较或隐式整数、字符串及布尔转换。`str(GameResult.Won)` 和 `print(GameResult.Won)` 均显示 `GameResult.Won`。

枚举可用于普通变量、形参、返回值、记录字段和默认值，以及上述位置的数组元素类型。包含枚举的数组和记录沿用传递式只读、显式传参和默认值隔离规则。`clone` 可以复制含枚举的复合对象，直接传入枚举标量仍报 `E_INVALID_ARG`。

### 4. 复合类型

*   **动态数组（`any[]`）与定型数组（`T[]`）**：有序可变序列，下标从 `0` 开始。
    *   无类型标注的字面量（如 `var a = [1, "hi"]`、`var empty = []`）创建动态数组 `any[]`。
    *   标注了元素类型的声明（如 `var a: int[] = [1, 2]`、`var empty: int[] = []`）或通过 `buffer(size, init)` 创建的数组为定型数组 `T[]`，运行时持续约束写入元素的类型。
*   **记录（`record`）**：固定字段的具名复合类型。每个字段必须声明类型，可以提供默认表达式。运行时不能增删字段。

### 5. 记录构造与默认值

```mhx
record Player { name: str, hp: int = 100, score: int = 0, tags: str[] = [] }
var a = Player("小明", 80, 10)
var b = Player(score: 10, name: "小明")
var c = Player("小明", score: 10)
push(mut a.tags, "队长")
assert(len(b.tags) == 0, "independent tags")
```

位置参数从第一个字段开始按声明顺序绑定。其后可按任意顺序写 `字段名: 表达式`。每个字段只能提供一次，所有无默认值的字段都必须提供，即使它排在可选字段之后。只有记录构造接受具名参数。`task` 和内置函数只接受位置参数。

所有默认表达式都在执行前预检，包括未构造的记录和每次都显式传值的字段。默认表达式按普通 `task` 的文件作用域查找名称，可引用枚举成员，读取顶层变量时只允许已初始化的 `let`。调用者的局部变量和字段名不会引入绑定。访问顶层 `var` 静态报 `E_GLOBAL_VAR`，构造时读取尚未初始化的顶层 `let` 运行时报 `E_UNDECLARED`。

显式实参先按书写顺序从左到右求值，保留原有引用和权限。随后按字段声明顺序求值省略项，每次构造都重新求值。每个复合默认结果先独立深拷贝，保留内部别名和只读视图，再应用字段类型约束。即使函数返回共享数组，定型也只影响副本。`tags` 的默认值是独立的空 `str[]`。动态结果不符合字段类型时触发 `E_RUNTIME_TYPE`。

---

## 三、可变性与只读权限模型

MHX 将变量声明与函数参数统一在同一套**传递式深度只读（Transitive Deep Read-Only）**权限模型下，彻底消除“禁止重绑但允许暗改内部字段”的语义割裂。

### 1. `let` 与 `var` 绑定规则

*   **`let`（深度只读绑定）**：初始化后既禁止重新赋值，也禁止修改其内部字段或数组元素，且禁止作为 `mut` 实参传出。
*   **`var`（可变绑定）**：允许通过 `=`、`+=`、`-=` 更新绑定本身，允许修改其指向的可变复合对象，允许作为 `mut` 实参传出。
*   **循环迭代变量**：`for x in seq do ... end` 中的迭代变量 `x` 隐式为局部 `let` 只读绑定。

### 2. 权限矩阵对照表

| 操作示例 | `var p = Player(...)` / `mut p: Player` | `let p = Player(...)` / 非 `mut` 参数 `p: Player` |
| :--- | :--- | :--- |
| 重新绑定 `p = ...` | 允许（`var` 局部绑定） | **静态报错** `E_IMMUTABLE_VAR` / `E_READONLY_PARAM` |
| 修改直接字段 `p.total = 1` | 允许 | **静态报错** `E_IMMUTABLE_VAR` / `E_READONLY_PARAM` |
| 修改嵌套元素 `p.scores[0] = 9` | 允许 | **静态报错**（可静态判定）或**运行时报错** `E_READONLY_VIEW` |
| 传入可变参数 `push(mut p.scores, 1)` | 允许 | **静态报错** `E_IMMUTABLE_VAR` / `E_READONLY_PARAM` |
| 获取可写副本 `var p2 = clone(p)` | 允许（返回独立深拷贝） | 允许（返回独立深拷贝） |

### 3. 只读视图传染与别名规则

1.  **运行时视图传染**：当复合对象绑定至 `let` 变量或传入非 `mut` 形参时，解释器为其包裹轻量只读代理视图 `ReadOnlyView(obj)`。读取该视图的嵌套字段或数组元素时，若结果仍为复合对象，自动继续返回只读视图。
2.  **防赋值绕过**：若将只读对象赋给新的 `var` 变量（如 `let a = [1, 2]; var b = a`），`b` 本身可重新绑定至其他对象，但其当前持有的仍是只读视图，执行 `b[0] = 9` 会在运行时触发 `E_READONLY_VIEW`。
3.  **显式解绑**：`clone(obj)` 生成可写的独立深拷贝。`slice` 只复制数组外层，从只读数组取得的复合元素以及原本只读的元素仍传递式只读。
4.  **别名语义**：若同一次调用中同时传入只读引用与 `mut` 引用指向同一底层对象，遵循 C++ `const&` 语义——只读参数仅禁止经由自身入口写入，不禁止底层对象经由另一 `mut` 参数被修改。

---

## 四、词法规则与完整 EBNF 文法

### 1. 词法与语句分隔规则

*   **注释**：`#` 开始至行尾为单行注释。
*   **语句分隔符 `SEP`**：语句以换行符 `NEWLINE` 或分号 `;` 分隔，连续多个 `NEWLINE` / `;` 折叠为单个 `SEP`。
*   **定界符内忽略换行**：在圆括号 `( ... )`、方括号 `[ ... ]`、花括号 `{ ... }` 内部，词法分析器忽略所有 `NEWLINE`，允许长表达式、多行数组、多行参数列表及 `record` 字段跨行书写。
*   **枚举成员分隔**：可使用逗号、分号或换行，允许尾随逗号。`enum Color { Red; Green; Blue }` 合法，`enum Color { Red Green Blue }` 非法。文法中的 `LINE_BREAK` 表示相邻成员标识符的源码行号不同，由解析器判断，不产生新 Token。
*   **定界符外换行即断句**：在上述三类括号之外，遇到 `NEWLINE` 即结束当前语句。

### 2. 裸 `return` 边界与 `-> none` 契约

*   **同行绑定原则**：`return` 与其返回值表达式必须位于**同一逻辑行**。解析器读到 `return` 后立即前瞻下一个非空白 Token：
    *   若为 `SEP`（`NEWLINE` 或 `;`）、`elif`、`else` 或 `end`，立即归约为**裸 `return`**，不会吞并下一行表达式。
    *   否则在同一逻辑行内解析 `Expr`（需跨行返回长表达式时，用圆括号 `return (\n ... \n)` 包裹）。
*   **返回类型匹配规则**：
    *   函数省略 `-> Type` 等价于显式声明 `-> none`。
    *   返回类型为 `-> none` 时，允许执行至 `end` 隐式返回 `none`，允许裸 `return` 或 `return none`。已知非 `none` 的返回值静态报 `E_RETURN_TYPE`。
    *   `-> T` 与 `-> T?` 都要求返回表达式，裸 `return` 报 `E_RETURN_TYPE`，遗漏返回路径报 `E_MISSING_RETURN`。`-> T` 禁止返回 `none`，`-> T?` 可显式写 `return none`。

### 3. 正式 EBNF 文法（适配递归下降解析器）

```ebnf
Program        := SEP? (TopItem (SEP TopItem)*)? SEP? EOF
TopItem        := EnumDecl | RecordDecl | TaskDecl | Stmt

EnumDecl       := "enum" IDENT "{" IDENT (EnumSep IDENT)* ","? "}"
EnumSep        := "," | ";" | LINE_BREAK

RecordDecl     := "record" IDENT "{" (FieldDecl (","? FieldDecl)*)? "}"
FieldDecl      := IDENT ":" Type ("=" Expr)?

TaskDecl       := "compute"? "task" IDENT "(" ParamList? ")" ("->" Type)?
                  "do" SEP? Block "end"
ParamList      := Param ("," Param)*
Param          := "mut"? IDENT (":" Type)?

Block          := (Stmt (SEP Stmt)*)? SEP?
Stmt           := VarDecl
                | AssignStmt
                | WhenStmt
                | WhileStmt
                | ForStmt
                | ReturnStmt
                | BreakStmt
                | ContinueStmt
                | ExprStmt

VarDecl        := ("let" | "var") IDENT (":" Type)? "=" Expr
AssignStmt     := LValue ("=" | "+=" | "-=") Expr
LValue         := IDENT ("." IDENT | "[" Expr "]")*

WhenStmt       := "when" Expr "do" SEP? Block
                  ("elif" Expr "do" SEP? Block)*
                  ("else" SEP? Block)?
                  "end"

WhileStmt      := "while" Expr "do" SEP? Block "end"
ForStmt        := "for" IDENT "in" Expr "do" SEP? Block "end"

# Parser 约定：return 后仅当同行下一个 Token 非 SEP / elif / else / end 时解析 Expr
ReturnStmt     := "return" Expr?
BreakStmt      := "break"
ContinueStmt   := "continue"
ExprStmt       := Expr

Type           := NonNullType "?"?                           # none 不能加问号
NonNullType    := ("int" | "str" | "bool" | "none" | IDENT) ("[" "]")?

Expr           := OrExpr
OrExpr         := AndExpr ("or" AndExpr)*
AndExpr        := NotExpr ("and" NotExpr)*
NotExpr        := "not" NotExpr | CompareExpr
CompareExpr    := CoalesceExpr (("==" | "!=" | "<" | "<=" | ">" | ">=") CoalesceExpr)?
CoalesceExpr   := AddExpr ("??" CoalesceExpr)?
AddExpr        := MulExpr (("+" | "-") MulExpr)*
MulExpr        := UnaryExpr (("*" | "//" | "%") UnaryExpr)*
UnaryExpr      := "-" UnaryExpr | PostfixExpr
PostfixExpr    := PrimaryExpr ("." IDENT | "[" Expr "]" | "(" ArgList? ")")*  # EnumName.Member 也使用点号
ArgList        := PosArg ("," PosArg)* ("," NamedArg)* | NamedArg ("," NamedArg)*
PosArg         := "mut"? Expr
NamedArg       := IDENT ":" Expr     # 仅用于 record 构造，构造实参不接受 mut
PrimaryExpr    := INT | STRING | "true" | "false" | "none" | IDENT
                | ArrayLiteral | "(" Expr ")"
ArrayLiteral   := "[" (Expr ("," Expr)*)? "]"

SEP            := (NEWLINE | ";")+
```

### 4. 运算符语义与作用域规则

| 优先级（由高到低） | 表达式 |
| :--- | :--- |
| 1 | 括号分组、字段访问 `.`、索引 `[]`、函数调用 |
| 2 | 一元 `-` |
| 3 | `*`、`//`、`%` |
| 4 | 二元 `+`、`-` |
| 5 | `??`（右结合） |
| 6 | `==`、`!=`、`<`、`<=`、`>`、`>=` |
| 7 | `not` |
| 8 | `and` |
| 9 | `or` |

`??` 优先于单个 `?` 被词法识别。`a ?? b + 1` 等价于 `a ?? (b + 1)`，`x ?? 0 >= 60` 等价于 `(x ?? 0) >= 60`，`a ?? b ?? c` 等价于 `a ?? (b ?? c)`。

左侧只求值一次。仅当结果为 `none` 时求值右侧。`false`、`0` 和 `""` 都是有效值。选中的数组和记录保留原引用及只读视图。已知非空的左侧或已知不兼容的底层类型报 `E_TYPE_MISMATCH`。

| 左侧 | 右侧 | 结果 |
| --- | --- | --- |
| `T?` | `T` | `T` |
| `T?` | `T?` 或 `none` | `T?` |
| `none` | `T`、`T?` 或 `none` | 右侧类型 |

任一侧静态未知且无法确定结果时，结果保留静态未知。左侧已知为 `T?` 时，选中的动态回退值须符合 `T?` 契约，数组字面量按对应元素类型检查。未选中的回退表达式仍会静态预检。

`not` 比比较运算优先级低，比 `and`、`or` 优先级高，对右侧布尔表达式取反。连续的 `not` 从右向左结合。`not 1 == 2` 等价于 `not (1 == 2)`，结果为 `true`。`not true and false` 等价于 `(not true) and false`，结果为 `false`。`not 1` 因操作数类型错误而失败。`and` 和 `or` 短路，只有实际求值的操作数需要通过布尔类型检查。

*   **整除 `//` 与取余 `%`（向零截断，严格对齐 C++）**：
    *   `a // b` 向零截断（如 `-7 // 2 == -3`），确保通用解释器与 C++ `int64_t` 快路径结果严格一致。
    *   `a % b` 与被除数 `a` 同号（如 `-7 % 2 == -1`），恒满足 $a = (a \mathbin{//} b) \times b + (a \bmod b)$。
    *   除数为 `0` 触发运行时错误 `E_DIV_ZERO`。
*   **复合赋值**：`target += expr` 与 `target -= expr` 仅对 `target` 地址求值一次，运算语义与 `+` / `-` 保持一致（`+` 仅支持 `int + int` 与 `str + str`；`-` 仅支持 `int - int`）。
*   **比较运算**：不支持链式比较（如 `1 < x < 5` 为语法错误）。`==` 与 `!=` 支持同类基础类型、同一枚举类型及 `none` 比较。大小比较仅支持 `int` 与 `int` 或 `str` 与 `str`。
*   **词法块级作用域**：文件顶层、每个 `task`、`when`/`elif`/`else` 分支、`while` 和 `for` 循环体均为独立作用域。`enum`、`record` 与 `task` 仅允许在文件顶层定义。同一作用域块内禁止重复声明同名变量。普通 `task` 可读取顶层 `let` 常量，禁止读写顶层 `var` 变量。`compute task` 严禁访问任何外层变量。

---

## 五、静态预检与运行时检查分工

MHX 解释器采用两阶段执行管线：先完成词法分析、语法分析与**运行前静态预检**，任一失败即拒绝启动；全部通过后再由**运行时检查**兜底动态语义与安全边界。

普通代码中，静态类型信息来自字面量、可推断的 `let`、显式类型标注、记录字段、已知返回类型的调用和运算结果。未标注的 `var` 始终按未知类型处理，即使初值来自定型数组、记录构造或可空调用。`var x = 1` 后仍可依次执行 `x = "hello"` 和 `x = true`。`let line = read_line()` 的类型为 `str?`，`let n = parse_int(read())` 的类型为 `int?`。未知类型的值在运行时接受契约检查，包括 `-> none` 的返回值检查。

### 阶段一：运行前静态预检（启动前拦截）

| 检查类别 | 具体拦截规则 | 错误码 |
| :--- | :--- | :--- |
| **语法与块结构** | 词法非法、括号未闭合、`when`/`while`/`for`/`task` 缺少配对 `end` 或多余 `end`。 | `E_SYNTAX` |
| **名称与作用域** | 引用未声明的变量、函数或 `record`；同块内重复声明变量；顶层重复定义同名 `task`/`record`；在 `task` 内读写顶层 `var`。 | `E_UNDECLARED` / `E_REDECLARED` / `E_GLOBAL_VAR` |
| **控制流合法性** | `return` 出现在函数体外；`break` 或 `continue` 出现在循环体外。 | `E_CONTROL_FLOW` |
| **枚举声明与引用** | 空枚举或缺少分隔符、重名或遮蔽、成员不存在。 | `E_SYNTAX` / `E_REDECLARED` / `E_UNDECLARED` |
| **枚举类型与权限** | 已知枚举类型冲突、非法运算、返回类型冲突、写入成员或将成员作为可写入口、枚举标量形参标注 `mut`。 | `E_TYPE_MISMATCH` / `E_RETURN_TYPE` / `E_IMMUTABLE_VAR` / `E_MUT_MISMATCH` |
| **记录构造** | 未知字段、重复赋值、位置参数过多或缺少必填字段、具名参数后接位置参数或在非构造调用中具名。位置参数、具名参数和默认值均检查已知的类型冲突，包括数组字面量中的元素与嵌套构造。 | `E_UNDECLARED` / `E_REDECLARED` / `E_ARG_COUNT` / `E_SYNTAX` / `E_TYPE_MISMATCH` |
| **字段访问** | 在已知记录上读写未声明的字段，包括嵌套路径和函数返回的记录。 | `E_UNDECLARED` |
| **返回契约检查** | 普通任务返回已知与声明不兼容的值，包括定型数组字面量中的错误元素。`T` 和 `T?` 均禁止裸 `return` 和遗漏返回的路径，`T?` 可显式返回 `none`。 | `E_RETURN_TYPE` / `E_MISSING_RETURN` |
| **可空类型** | 需要非空值的位置直接使用未解包的 `T?`（包括返回位置）。 | `E_NULLABLE_USE` |
| **可空契约与合并** | 非法可空语法、可空 `mut` 形参、底层类型冲突或 `??` 左侧已知非空。 | `E_SYNTAX` / `E_MUT_MISMATCH` / `E_TYPE_MISMATCH` |
| **定型数组写入** | 下标赋值和 `push(mut xs, value)` 向已知 `T[]` 写入已知不匹配的元素。`any[]` 元素类型留到运行时检查。 | `E_TYPE_MISMATCH` |
| **算术和大小比较** | 已知操作数违反第四节的运算规则，包括一元负号、`+=` 和 `-=`。判等与布尔短路规则保持不变。 | `E_TYPE_MISMATCH` |
| **`let` 深度不可变契约** | 对 `let` 变量或其字段/下标执行赋值，或将其（或其子路径）作为 `mut` 实参传出。 | `E_IMMUTABLE_VAR` |
| **`mut` 双向对称性** | 实参数量不匹配；形参要求 `mut` 但调用处漏写 `mut`；形参未标 `mut` 但调用处多写 `mut`。 | `E_ARG_COUNT` / `E_MUT_MISMATCH` |
| **只读参数直接写入** | 函数体内直接对非 `mut` 形参或其字段/下标赋值，或将其作为 `mut` 实参转发。 | `E_READONLY_PARAM` |
| **静态显式类型冲突** | 显式标注类型的声明赋入明显冲突的字面量（如 `let x: int = "a"`、`var s: str = none`）；已知非布尔字面量作为条件。 | `E_TYPE_MISMATCH` |
| **`compute task` 严格门禁** | 参数或返回值未标类型；使用允许子集之外的类型；含 `mut` 参数；修改数组形参；调用普通 `task`、I/O 或 `push`/`pop`；访问外部变量；内部类型不匹配。 | `E_COMPUTE_IMPURE` |

### 阶段二：运行时动态检查（执行期兜底）

| 检查类别 | 具体拦截规则 | 错误码 |
| :--- | :--- | :--- |
| **动态边界类型检查** | 动态值写入带类型标注的 `let`/`var`、`record` 字段、带类型形参或带类型返回值时类型不匹配（含将 `none` 写入非空类型）。 | `E_RUNTIME_TYPE` |
| **严格布尔条件** | 动态表达式作为 `when`/`elif`/`while` 条件，或参与 `and`/`or`/`not` 时结果不是 `bool`。 | `E_STRICT_BOOL` |
| **动态运算合法性** | 动态值执行算术、大小比较或 `+` 拼接时两侧类型不合法。 | `E_INVALID_OP` |
| **动态枚举值** | 动态值在类型边界或定型数组写入时不匹配，参与非法比较或作为 `mut` 标量实参。 | `E_RUNTIME_TYPE` / `E_ARRAY_ELEM_TYPE` / `E_INVALID_OP` / `E_MUT_MISMATCH` |
| **传递式只读视图拦截** | 经由只读视图（如 `let a = [1]; var b = a; b[0] = 2` 或嵌套只读参数）触发的任何写入或 `mut` 传递。 | `E_READONLY_VIEW` |
| **定型数组元素约束** | 向 `T[]` 数组执行下标写入或 `push` 时元素类型与 `T` 不符。 | `E_ARRAY_ELEM_TYPE` |
| **内存、参数与算术安全** | 下标越界；空数组 `pop`；`buffer` 传入负长度；访问不存在的字段；除数为 `0`；`int(s)` 转换失败；`assert` 失败。 | `E_INDEX_OOB` / `E_INVALID_ARG` / `E_DIV_ZERO` / `E_ASSERT_FAIL` |

---

## 六、`compute task` 算力核心与 `buffer()` 规范

### 1. 允许子集与局部数组权限

*   **允许类型**：`int`、`bool`、`int[]`、`bool[]`（返回值可为 `int`、`bool`、`int[]`、`bool[]` 或 `none`）。
    *   计算任务的签名和函数体都不能使用枚举类型、枚举数组、枚举成员、可空类型或 `??`，违反时报 `E_COMPUTE_IMPURE`。
*   **允许调用**：仅允许调用其他 `compute task` 以及纯内置函数 `len`、`range`、`buffer`。
    *   调用 `read`、`read_line`、`parse_int`、`trim`、`split`、`slice`、`contains` 或构造 `record` 均静态报 `E_COMPUTE_IMPURE`。
*   **局部可写数组（调用帧内隔离）**：
    *   允许使用 `buffer(size, init)` 或定型数组字面量创建局部 `var` 数组（如 `var flags: int[] = buffer(n + 1, 1)`）。
    *   允许对局部 `var` 数组执行下标读写（`flags[i] = 0`）。执行过程中，局部数组由当前调用帧持有。成功返回时按下一节的规则交付数组结果。
    *   **严禁**修改传入的数组形参，**严禁**调用 `push` / `pop` 改变数组长度（局部数组长度固定，便于 C++ 快路径直接映射为连续定长内存 `std::vector<int64_t>` / `std::vector<uint8_t>`）。

### 2. 数组返回值与所有权

`compute task` 声明返回 `int[]` 或 `bool[]` 时，先求值 `return` 表达式并检查返回类型，再按当时的元素顺序生成一个独立的定型数组作为结果。局部数组、只读参数和其他计算函数返回的数组适用同一规则。结果与来源数组各自持有元素，修改结果的元素不会影响输入或其他调用的结果。空数组也按元素类型检查，并保留该类型。

普通代码用 `var` 接收结果时，可按普通定型数组规则读写。用 `let` 接收时，结果遵循深度只读规则。另一个 `compute task` 接收结果时，其局部数组仍须遵守定长限制。实现可以在能保证独立所有权时转移局部数组的存储，以省去实际复制。

通过 C ABI 返回数组时，原生端在执行成功后交付元素类型、长度和数据指针。数据缓冲区由产生结果的动态库分配，其有效期延续至宿主调用该库提供的释放函数。宿主将数据复制成 MHX 定型数组，并在复制完成或失败时释放该缓冲区。空数组以长度 `0` 表示，允许数据指针为空。发生溢出或运行时错误时，原生端释放尚未交付的缓冲区，调用方只收到状态。

### 3. C++ 快路径与 64 位溢出回退协议

1.  **编译与缓存**：解释器将 `compute task` 的 AST 转译为独立 C++ 源码，按函数源码哈希缓存为 `.so`/`.dll` 动态库（`g++ -O3 -shared`），运行期通过 `ctypes` 调用。
2.  **溢出检测原语**：C++ 快路径中所有 `int64_t` 加减乘使用 `__builtin_add_overflow` / `__builtin_sub_overflow` / `__builtin_mul_overflow` 检测溢出；除法与取余额外检查 `a == INT64_MIN && b == -1` 溢出边界以及除零错误。
3.  **无损入口重算**：
    *   调用前校验输入整数及输入数组元素是否全部落在有符号 64 位范围 $[-2^{63}, 2^{63}-1]$ 内；
    *   任一输入超出 64 位整数表示范围，或计算过程中触发溢出标志时，立即中止原生快路径，丢弃局部状态和未交付的结果。原生计算函数互调时，溢出状态向上传到宿主，宿主从本次进入原生路径的外层计算函数入口用任意精度 `int` 重算。重算成功后按相同的数组返回规则交付完整结果。除零、数组下标越界等普通错误直接报告。

---

## 七、标准内置函数库

| 内置函数签名 | 说明 | `compute task` 可用 |
| :--- | :--- | :---: |
| `print(value)` | 输出任意值的字符串表示并换行，返回 `none`。 | 否 |
| `read()` | 从标准输入读取一行文本（去掉末尾换行符），遇空行或 EOF 均返回 `""`。 | 否 |
| `read_line() -> str?` | 零参数，读取一行 `str`，仅去掉行尾 `\r\n` 或 `\n`。空行返回 `""`，普通空格、制表符和没有换行符的末行完整保留。每次读到 EOF 都返回 `none`。传入位置参数报 `E_ARG_COUNT`。 | 否 |
| `len(x)` | 返回数组长度或字符串字符数（`int`）。 | 是（仅数组） |
| `buffer(size, init)` | 创建长度为 `size`、初值全为 `init` 的定型数组 `T[]`（`size` 小于 0 报错 `E_INVALID_ARG`）。 | 是（`init` 为 `int` 或 `bool`） |
| `range(end)` / `range(start, end)` | 生成半开区间 `[start, end)` 的整数序列，专用于 `for ... in` 遍历。 | 是 |
| `push(mut arr, val)` | 向可变数组末尾追加元素；若为定型数组则检查元素类型。 | 否 |
| `pop(mut arr)` | 弹出并返回数组末尾元素；空数组触发 `E_INDEX_OOB`。 | 否 |
| `clone(x)` | 返回数组或 `record` 的可变深拷贝，用于脱离只读视图。 | 否 |
| `str(x)` / `int(s)` | 显式类型转换；`int(s)` 无法解析十进制整数时触发 `E_INVALID_ARG`。 | 否 |
| `parse_int(s: str) -> int?` | 与 `int(s)` 同样要求 `str`，去掉首尾空白后只接受可选正负号和至少一个 ASCII 数字。返回任意精度整数，非法文本返回 `none`，可用 `== none` 或 `!= none` 判断。 | 否 |
| `trim(s)` | 去除字符串两端连续的空格、`\t`、`\r` 和 `\n`，保留内部字符。 | 否 |
| `split(s, sep)` | 两个参数均为 `str`。空分隔符按连续空白切分并忽略两端空白。非空分隔符按精确子串切分，保留首尾和相邻分隔符产生的空字段。始终返回新的 `str[]`，包括空数组。 | 否 |
| `slice(x, start, end)` | 两个 `int` 边界分别截断到 `[0, len(x)]`，取左闭右开区间，起点不小于终点时结果为空。字符串按索引使用的 Unicode 字符切片。数组返回保留元素类型和权限的浅拷贝。 | 否 |
| `contains(x, item)` | 返回 `bool`。字符串查找子串，要求 `item` 为 `str`。数组匹配同类型的 `int`、`bool`、`str`、同一枚举的相同成员或两个 `none`。跳过异类型与复合对象。 | 否 |
| `assert(cond, msg)` | 严格要求 `cond` 为 `bool`；为 `false` 时中止程序并输出 `msg`（`E_ASSERT_FAIL`）。 | 否 |
| `clock_ms()` | 返回单调递增毫秒时间戳 `int`（性能测试计时）。 | 否 |
| `rand(lo, hi)` | 返回闭区间 `[lo, hi]` 内的随机整数（应用与小游戏开发）。 | 否 |

---

`parse_int`、`trim`、`split`、`slice` 和 `contains` 均不修改实参。其中的数组操作接受动态数组、定型数组和它们的只读视图。类型错误报 `E_INVALID_ARG`，`bool` 不能充当整数。`parse_int` 与 `read_line` 返回的 `none` 仍受具体类型非空约束。

## 八、命令行与统一错误输出格式

```powershell
python -m mhx --check examples/commands.mhx
python -m mhx --emit-cpp benchmarks/sieve.mhx
python -m mhx --explain benchmarks/sieve.mhx
python -m mhx --engine=auto --stats --profile tests/compute_ok.mhx
```

`--check` 完成词法、语法和全部静态预检后退出，不创建解释器或原生后端、不读取程序输入、不编译。成功返回 0，静态错误返回 1 并输出 `[StaticError]`。文件读取错误仍返回 1 并输出 `[RuntimeError]`。同时指定 `--stats` 或 `--profile` 时均无统计输出。

### 计算任务查看模式

`--emit-cpp` 与 `--explain` 互斥。同时指定两者时由参数解析器拒绝，退出码为 2。`--check` 与任一查看开关组合时只做预检。两种查看模式都先预检整个文件，错误沿用现有诊断和退出码。通过后按名称升序向 `stdout` 输出所有计算任务，包括未调用的任务。没有计算任务时输出 `No compute tasks found.`，退出码为 0。

查看模式不执行顶层语句或任务，不读程序输入，不启动编译器，不加载动态库，不创建或修改编译缓存。`--engine` 不改变查看行为，`--stats` 和 `--profile` 不输出统计。

`--emit-cpp` 为每个入口输出完整的独立转译单元。`// ===== BEGIN MHX ENTRY: name =====` 和 `// ===== END MHX ENTRY: name =====` 之间是正常 JIT 使用的源码，包含运行时支撑代码、入口及其传递依赖和 C ABI。每个函数在一个单元内只定义一次。不同入口各自导出 `mhx_run`，多入口输出需要分别编译。

`--explain` 每个任务输出一组说明，各组用空行分隔。原生资格 `yes` 表示已通过计算子集静态检查。参数按声明顺序列出，返回类型按签名列出。局部数组按源码顺序列出本任务所有块内的数组声明，包括推断类型的声明和未执行的分支。参数与局部数组的空列表均写作 `(none)`。`checked int64` 表示原生整数运算检查溢出，`exact interpreter replay` 表示超出范围时按第六节从最外层计算入口重算。

| `Cache` | 查询结果 |
| --- | --- |
| `hit` | 当前缓存键对应的磁盘文件存在。查看时不验证其可加载性。 |
| `miss` | 能计算缓存键，磁盘上没有对应文件。 |
| `unknown` | 缺少编译器、支撑源码或其他必要信息，无法确定缓存状态。仍输出其余字段。 |

### 执行统计

`--stats` 在正常结束后将计算任务按名称排序写到 `stderr`，最后一行是总计。没有计算调用时也输出全零总计。程序输出仍写到 `stdout`，`--profile` 可同时使用并保留原有格式。示例格式如下。

```text
stats task sieve calls=3 cpp_hits=2 overflow_fallbacks=1 unavailable_fallbacks=0 cache_hit=1 compiled=0
stats total calls=3 cpp_hits=2 overflow_fallbacks=1 unavailable_fallbacks=0 cache_hit=1 compiled=0
```

| 字段 | 计数规则 |
| --- | --- |
| `calls` | 进入解释器分派的计算调用。C++ 库内部互调和溢出重算中的内部调用不另计。 |
| `cpp_hits` | 原生执行成功并交付结果。 |
| `overflow_fallbacks` | 输入超出有符号 64 位范围或计算溢出后从入口重算。 |
| `unavailable_fallbacks` | 自动模式下因后端不可用而降级。显式 `--engine=interp` 不计回退。 |
| `cache_hit` | 成功加载已有磁盘缓存产物。 |
| `compiled` | 本进程成功编译。复用进程内已加载的库不会增加编译或缓存命中计数。 |

### 诊断

所有静态与运行时错误均输出至 `stderr` 并以非零退出码终止，采用单行结构化格式，便于开发者和编程 Agent 自动解析定位：

```text
[StaticError] <file>:<line>:<col> (<error_code>) <message>
[RuntimeError] <file>:<line>:<col> (<error_code>) <message>
```

典型示例：

```text
[StaticError] app.mhx:14:5 (E_IMMUTABLE_VAR) Cannot mutate read-only 'let' binding 'p'.
[StaticError] app.mhx:22:9 (E_RETURN_TYPE) Function returning 'int' cannot use bare 'return'.
[StaticError] sieve.mhx:8:5 (E_COMPUTE_IMPURE) 'compute task' cannot call 'push'.
[RuntimeError] app.mhx:39:10 (E_STRICT_BOOL) Condition in 'when' must be 'bool', got 'int'.
[RuntimeError] app.mhx:45:5 (E_READONLY_VIEW) Cannot modify read-only view of array.
```

---

## 九、标准参考示例

### 示例 1：三层融合业务脚本（`record` + `mut` + `when/elif/else/end`）

```text
record Player {
    name: str
    scores: int[]
    total: int
}

compute task sum_scores(values: int[]) -> int do
    var acc: int = 0
    for v in values do
        acc += v
    end
    return acc
end

task refresh_total(mut p: Player) do
    p.total = sum_scores(p.scores)
end

let raw_name = read()
var p = Player(raw_name, [20, 25, 30], 0)
push(mut p.scores, 15)
refresh_total(mut p)

when p.total >= 80 do
    print(p.name + ": 优秀 (" + str(p.total) + ")")
elif p.total >= 60 do
    print(p.name + ": 达标 (" + str(p.total) + ")")
else
    print(p.name + ": 未达标 (" + str(p.total) + ")")
end
```

### 示例 2：埃拉托斯特尼筛法（`buffer()` 局部可写数组性能基准）

```text
compute task count_primes(n: int) -> int do
    when n < 2 do
        return 0
    end

    var is_prime: int[] = buffer(n + 1, 1)
    is_prime[0] = 0
    is_prime[1] = 0

    var p: int = 2
    while p * p <= n do
        when is_prime[p] == 1 do
            var j: int = p * p
            while j <= n do
                is_prime[j] = 0
                j += p
            end
        end
        p += 1
    end

    var count: int = 0
    for i in range(2, n + 1) do
        when is_prime[i] == 1 do
            count += 1
        end
    end
    return count
end

let t0 = clock_ms()
let ans = count_primes(1000000)
let t1 = clock_ms()
print("primes=" + str(ans) + ", elapsed_ms=" + str(t1 - t0))
```

### 示例 3：比较取反与数组返回

```mhx
compute task copy_values(values: int[]) -> int[] do
    return values
end

compute task make_flags(n: int) -> bool[] do
    var flags: bool[] = buffer(n, false)
    when n > 0 do
        flags[0] = not 1 == 2
    end
    return flags
end

compute task increment_value(value: int) -> int[] do
    var values: int[] = buffer(1, value)
    values[0] += 1
    return values
end

assert((not true and false) == false, "not must bind before and")
var source: int[] = [1, 2]
var result: int[] = copy_values(source)
result[0] = 9
assert(source[0] == 1, "returned array modified its input")
assert(result[0] == 9, "expected a writable returned array")

var flags: bool[] = make_flags(1)
assert(flags[0], "not must apply after comparison")
var empty: bool[] = make_flags(0)
assert(len(empty) == 0, "expected an empty bool[]")
var wide: int[] = increment_value(9223372036854775807)
assert(wide[0] == 9223372036854775808, "expected an exact array result after overflow")
```

---

## 十、课程作业落地与交付计划

1.  **解释器核心（任务 1）**：`mhx/syntax.py` 包含词法分析与递归下降解析，`mhx/checker.py` 做静态预检，`mhx/runtime.py` 解释 AST，`mhx/jit_cpp.py` 转译并加载动态库。
2.  **黑盒测试集（任务 2）**：`python tools/test.py` 通过公开 CLI 运行 `tests/*.mhx`，核对输出、错误码与退出状态。加入 `--require-native` 要求实际覆盖 C++ 路径。
3.  **性能对比基准（任务 3）**。`python tools/benchmark.py --quick` 对七类负载核对 Python、MHX 通用、MHX 原生和手写 C++17 的结果。省略 `--quick` 进行正式测量。`clock_ms()` 包围的计算调用包含任务分派、参数编组和结果交付。`--stats` 逐入口核对缓存和溢出重算。计时范围与实测结果见[性能报告](performance.md)。
4.  **Agent 指南与 200+ 行应用（任务 4 & 5）**：`skills/mhx/SKILL.md` 提供语言速查与排错方法，`apps/sokoban/main.mhx` 是可运行并回放验证的终端推箱子应用。
