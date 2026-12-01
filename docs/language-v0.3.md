# MHX 编程语言正式设计规范（v0.3）

> **核心理念：外层 Python，边界与核心 C++**
> MHX 是一门解释型通用脚本语言。日常胶水代码保持 Python 式的低噪音动态写法，接口与数据结构执行 C++ 式的严格契约，计算密集型热点通过 `compute task` 下沉至原生 64 位快路径执行，并在溢出时自动无损回退至任意精度解释器重算。

---

本文定义 v0.3。当前仓库中的 v0.1 实现参见 [v0.1 语言规范](language.md)。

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
    *   **非空安全边界**：`none` **不能**赋值给带具体类型的变量、字段或参数（如 `var s: str = none` 报错）。

### 2. 复合类型

*   **动态数组（`any[]`）与定型数组（`T[]`）**：有序可变序列，下标从 `0` 开始。
    *   无类型标注的字面量（如 `var a = [1, "hi"]`、`var empty = []`）创建动态数组 `any[]`。
    *   标注了元素类型的声明（如 `var a: int[] = [1, 2]`、`var empty: int[] = []`）或通过 `buffer(size, init)` 创建的数组为定型数组 `T[]`，运行时持续约束写入元素的类型。
*   **记录（`record`）**：固定字段的具名复合类型。每个字段必须声明具体类型，构造时按声明顺序传参，不允许在运行时动态增删字段。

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
3.  **显式解绑**：需要基于只读对象生成可修改副本时，必须显式调用 `clone(obj)`。
4.  **别名语义**：若同一次调用中同时传入只读引用与 `mut` 引用指向同一底层对象，遵循 C++ `const&` 语义——只读参数仅禁止经由自身入口写入，不禁止底层对象经由另一 `mut` 参数被修改。

---

## 四、词法规则与完整 EBNF 文法

### 1. 词法与语句分隔规则

*   **注释**：`#` 开始至行尾为单行注释。
*   **语句分隔符 `SEP`**：语句以换行符 `NEWLINE` 或分号 `;` 分隔，连续多个 `NEWLINE` / `;` 折叠为单个 `SEP`。
*   **定界符内忽略换行**：在圆括号 `( ... )`、方括号 `[ ... ]`、花括号 `{ ... }` 内部，词法分析器忽略所有 `NEWLINE`，允许长表达式、多行数组、多行参数列表及 `record` 字段跨行书写。
*   **定界符外换行即断句**：在上述三类括号之外，遇到 `NEWLINE` 即结束当前语句。

### 2. 裸 `return` 边界与 `-> none` 契约

*   **同行绑定原则**：`return` 与其返回值表达式必须位于**同一逻辑行**。解析器读到 `return` 后立即前瞻下一个非空白 Token：
    *   若为 `SEP`（`NEWLINE` 或 `;`）、`elif`、`else` 或 `end`，立即归约为**裸 `return`**（等价于 `return none`），不会吞并下一行表达式；
    *   否则在同一逻辑行内解析 `Expr`（需跨行返回长表达式时，用圆括号 `return (\n ... \n)` 包裹）。
*   **返回类型匹配规则**：
    *   函数省略 `-> Type` 等价于显式声明 `-> none`。
    *   返回类型为 `-> none` 时：允许执行至 `end` 隐式返回 `none`，允许裸 `return` 或 `return none`；返回非 `none` 表达式时静态报错 `E_RETURN_TYPE`。
    *   返回类型为具体类型 `-> T`（`T` 非 `none`）时：禁止裸 `return` 与 `return none`（静态报错 `E_RETURN_TYPE`），且所有控制流路径必须到达 `return`（缺失时静态报错 `E_MISSING_RETURN`）。

### 3. 正式 EBNF 文法（适配递归下降解析器）

```ebnf
Program        := SEP? (TopItem (SEP TopItem)*)? SEP? EOF
TopItem        := RecordDecl | TaskDecl | Stmt

RecordDecl     := "record" IDENT "{" (FieldDecl (","? FieldDecl)*)? "}"
FieldDecl      := IDENT ":" Type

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

Type           := ("int" | "str" | "bool" | "none" | IDENT) ("[" "]")?

Expr           := OrExpr
OrExpr         := AndExpr ("or" AndExpr)*
AndExpr        := NotExpr ("and" NotExpr)*
NotExpr        := "not" NotExpr | CompareExpr
CompareExpr    := AddExpr (("==" | "!=" | "<" | "<=" | ">" | ">=") AddExpr)?
AddExpr        := MulExpr (("+" | "-") MulExpr)*
MulExpr        := UnaryExpr (("*" | "//" | "%") UnaryExpr)*
UnaryExpr      := "-" UnaryExpr | PostfixExpr
PostfixExpr    := PrimaryExpr ("." IDENT | "[" Expr "]" | "(" ArgList? ")")*
ArgList        := Arg ("," Arg)*
Arg            := "mut"? Expr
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
| 5 | `==`、`!=`、`<`、`<=`、`>`、`>=` |
| 6 | `not` |
| 7 | `and` |
| 8 | `or` |

`not` 比比较运算优先级低，比 `and`、`or` 优先级高，对右侧布尔表达式取反。连续的 `not` 从右向左结合。`not 1 == 2` 等价于 `not (1 == 2)`，结果为 `true`。`not true and false` 等价于 `(not true) and false`，结果为 `false`。`not 1` 因操作数类型错误而失败。`and` 和 `or` 短路，只有实际求值的操作数需要通过布尔类型检查。

*   **整除 `//` 与取余 `%`（向零截断，严格对齐 C++）**：
    *   `a // b` 向零截断（如 `-7 // 2 == -3`），确保通用解释器与 C++ `int64_t` 快路径结果严格一致。
    *   `a % b` 与被除数 `a` 同号（如 `-7 % 2 == -1`），恒满足 $a = (a \mathbin{//} b) \times b + (a \bmod b)$。
    *   除数为 `0` 触发运行时错误 `E_DIV_ZERO`。
*   **复合赋值**：`target += expr` 与 `target -= expr` 仅对 `target` 地址求值一次，运算语义与 `+` / `-` 保持一致（`+` 仅支持 `int + int` 与 `str + str`；`-` 仅支持 `int - int`）。
*   **比较运算**：不支持链式比较（如 `1 < x < 5` 为语法错误）；`==` 与 `!=` 支持同类基础类型及 `none` 比较；大小比较仅支持 `int` 与 `int` 或 `str` 与 `str`。
*   **词法块级作用域**：文件顶层、每个 `task`、`when`/`elif`/`else` 分支、`while` 和 `for` 循环体均为独立作用域。`record` 与 `task` 仅允许在文件顶层定义。同一作用域块内禁止重复声明同名变量；普通 `task` 可读取顶层 `let` 常量，禁止读写顶层 `var` 变量；`compute task` 严禁访问任何外层变量。

---

## 五、静态预检与运行时检查分工

MHX 解释器采用两阶段执行管线：先完成词法分析、语法分析与**运行前静态预检**，任一失败即拒绝启动；全部通过后再由**运行时检查**兜底动态语义与安全边界。

### 阶段一：运行前静态预检（启动前拦截）

| 检查类别 | 具体拦截规则 | 错误码 |
| :--- | :--- | :--- |
| **语法与块结构** | 词法非法、括号未闭合、`when`/`while`/`for`/`task` 缺少配对 `end` 或多余 `end`。 | `E_SYNTAX` |
| **名称与作用域** | 引用未声明的变量、函数或 `record`；同块内重复声明变量；顶层重复定义同名 `task`/`record`；在 `task` 内读写顶层 `var`。 | `E_UNDECLARED` / `E_REDECLARED` / `E_GLOBAL_VAR` |
| **控制流合法性** | `return` 出现在函数体外；`break` 或 `continue` 出现在循环体外。 | `E_CONTROL_FLOW` |
| **返回契约检查** | `-> none` 返回非 `none` 值；`-> T` 使用裸 `return` / `return none` 或存在遗漏返回的控制流路径。 | `E_RETURN_TYPE` / `E_MISSING_RETURN` |
| **`let` 深度不可变契约** | 对 `let` 变量或其字段/下标执行赋值，或将其（或其子路径）作为 `mut` 实参传出。 | `E_IMMUTABLE_VAR` |
| **`mut` 双向对称性** | 实参数量不匹配；形参要求 `mut` 但调用处漏写 `mut`；形参未标 `mut` 但调用处多写 `mut`。 | `E_ARG_COUNT` / `E_MUT_MISMATCH` |
| **只读参数直接写入** | 函数体内直接对非 `mut` 形参或其字段/下标赋值，或将其作为 `mut` 实参转发。 | `E_READONLY_PARAM` |
| **静态显式类型冲突** | 显式标注类型的声明赋入明显冲突的字面量（如 `let x: int = "a"`、`var s: str = none`）；已知非布尔字面量作为条件。 | `E_TYPE_MISMATCH` |
| **`compute task` 严格门禁** | 参数或返回值未标类型；使用允许子集之外的类型；含 `mut` 参数；修改数组形参；调用普通 `task`、I/O 或 `push`/`pop`；访问外部变量；内部类型不匹配。 | `E_COMPUTE_IMPURE` |

### 阶段二：运行时动态检查（执行期兜底）

| 检查类别 | 具体拦截规则 | 错误码 |
| :--- | :--- | :--- |
| **动态边界类型检查** | 动态值写入带类型标注的 `let`/`var`、`record` 字段、带类型形参或带类型返回值时类型不匹配（含将 `none` 写入具体类型）。 | `E_RUNTIME_TYPE` |
| **严格布尔条件** | 动态表达式作为 `when`/`elif`/`while` 条件，或参与 `and`/`or`/`not` 时结果不是 `bool`。 | `E_STRICT_BOOL` |
| **动态运算合法性** | 动态值执行算术、大小比较或 `+` 拼接时两侧类型不合法。 | `E_INVALID_OP` |
| **传递式只读视图拦截** | 经由只读视图（如 `let a = [1]; var b = a; b[0] = 2` 或嵌套只读参数）触发的任何写入或 `mut` 传递。 | `E_READONLY_VIEW` |
| **定型数组元素约束** | 向 `T[]` 数组执行下标写入或 `push` 时元素类型与 `T` 不符。 | `E_ARRAY_ELEM_TYPE` |
| **内存、参数与算术安全** | 下标越界；空数组 `pop`；`buffer` 传入负长度；访问不存在的字段；除数为 `0`；`int(s)` 转换失败；`assert` 失败。 | `E_INDEX_OOB` / `E_INVALID_ARG` / `E_DIV_ZERO` / `E_ASSERT_FAIL` |

---

## 六、`compute task` 算力核心与 `buffer()` 规范

### 1. 允许子集与局部数组权限

*   **允许类型**：`int`、`bool`、`int[]`、`bool[]`（返回值可为 `int`、`bool`、`int[]`、`bool[]` 或 `none`）。
*   **允许调用**：仅允许调用其他 `compute task` 以及纯内置函数 `len`、`range`、`buffer`。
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
| `read()` | 从标准输入读取一行文本（去掉末尾换行符），遇 EOF 返回 `""`。 | 否 |
| `len(x)` | 返回数组长度或字符串字符数（`int`）。 | 是（仅数组） |
| `buffer(size, init)` | 创建长度为 `size`、初值全为 `init` 的定型数组 `T[]`（`size` 小于 0 报错 `E_INVALID_ARG`）。 | 是（`init` 为 `int` 或 `bool`） |
| `range(end)` / `range(start, end)` | 生成半开区间 `[start, end)` 的整数序列，专用于 `for ... in` 遍历。 | 是 |
| `push(mut arr, val)` | 向可变数组末尾追加元素；若为定型数组则检查元素类型。 | 否 |
| `pop(mut arr)` | 弹出并返回数组末尾元素；空数组触发 `E_INDEX_OOB`。 | 否 |
| `clone(x)` | 返回数组或 `record` 的可变深拷贝，用于脱离只读视图。 | 否 |
| `str(x)` / `int(s)` | 显式类型转换；`int(s)` 无法解析十进制整数时触发 `E_INVALID_ARG`。 | 否 |
| `assert(cond, msg)` | 严格要求 `cond` 为 `bool`；为 `false` 时中止程序并输出 `msg`（`E_ASSERT_FAIL`）。 | 否 |
| `clock_ms()` | 返回单调递增毫秒时间戳 `int`（性能测试计时）。 | 否 |
| `rand(lo, hi)` | 返回闭区间 `[lo, hi]` 内的随机整数（应用与小游戏开发）。 | 否 |

---

## 八、统一错误输出格式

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

1.  **解释器核心（任务 1）**：采用 Python 实现词法分析（`lexer.py`，含括号内换行忽略与行列追踪）、递归下降解析器（`parser.py`）、静态预检器（`checker.py`）、AST 解释器（`vm.py`，含 `ReadOnlyView` 与 `TypedArray`）及 C++ 动态库转译桥接（`jit_cpp.py`）。
2.  **黑盒测试集（任务 2）**：划分 `tests/pass/*.mhx`（利用 `assert` 覆盖全部语法、深只读、定型数组、`none`/`return`、筛法加速与 64 位溢出回退）与 `tests/fail/*.mhx`（校验静态与运行时错误码），由单个命令 `python3 run_tests.py` 一键执行并汇总报告。
3.  **性能对比基准（任务 3）**：以百万级埃氏筛、矩阵乘法等计算脚本对比 MHX 普通 `task`、`compute task`（C++ 快路径）与等价 CPython 脚本耗时，并附大数阶乘/斐波那契用例验证溢出无损回退。
4.  **Agent 指南与 200+ 行应用（任务 4 & 5）**：基于本文档提炼 `SKILL.md`（语法速查、与 Python 的关键差异避坑表、错误码对照），驱动编程 Agent 构建 250~350 行完整应用（如带 `compute task` AI 搜索的命令行棋类或回合制策略游戏），利用结构化错误输出实现自动调试闭环。
