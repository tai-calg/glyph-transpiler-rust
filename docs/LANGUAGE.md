# Glyph Language 0.4

Glyph is a compact Rust system-design DSL. Glyph 0.4 preserves the existing plain syntax and adds opt-in Capability and Resource layers.

## 1. Design principles

1. A symbol has one meaning in a given syntactic position.
2. Plain Glyph remains valid and keeps the legacy Rust generation path.
3. Capability and Resource checks apply only when their syntax is used.
4. Removed syntax is rejected rather than silently erased.
5. Static guarantees, temporal/runtime monitoring, and trusted Host obligations are reported separately.
6. Concrete threads, executors, transports, timers, Arc/Weak storage, drivers, and physical rollback remain Host responsibilities.
7. `=` defines; `==` compares.
8. Temporal syntax is ASCII and uses `@A` / `@E`.

## 2. Identifiers

Names are ordinary Glyph identifiers. Apostrophe-prefixed Contract declarations and references are no longer supported.

## 3. Raw expression macros

```glyph
@NAME=expression
```

Example:

```glyph
@LOW=10
@MAX=1000
@BLOCK=s.v<LOW|s.t>80|s.r==0
@LOWER=min

>cap(x:U):U=LOWER(x,MAX)
```

Rules:

- replacement matches complete identifier tokens
- definitions apply to the whole file
- macros may reference other macros
- macros replace expressions, not types or declarations
- duplicate, cyclic, empty, or excessively expanded definitions are rejected
- `A` and `E` are reserved from macro names because `@A` and `@E` are temporal operators

## 4. Plain declarations

### Product type

```glyph
*Point(x,y:F)
```

### Sum type

```glyph
+State=Idle|Run(U)|Fault{code:u8,msg:S}
```

### Type alias

```glyph
=Output=U|Error
```

### Pure function

Single expression:

```glyph
>double(x:U):U=x*2
```

Block expression:

```glyph
>finish(x:I):I
  y := x+1
  y*2
```

The final expression is the return value.

### Guard function

```glyph
>sign(x:I):I
  x<0>>-1
  x==0>>0
  _>>1
```

The fallback `_` clause is explicit and last.

### External input and effect boundaries

```glyph
ext sensor():Input|SensorError
!send(x:u8):u8|Error
```

`ext` is a pull-style external source called by the System. `!` is an outbound external effect. A prototype implementation may be attached to an effect:

```glyph
!send(x:u8):u8|Error=Ok(x)
```

### System boundary

```glyph
system Controller
  entry control
  source sensor
  sink send
```

`entry` names a `>` function invoked from outside. `source` names a reachable `ext` function. `sink` names a reachable `!` function. Function signatures define all request, response, success, and failure types. System edges are derived calls; values and types are not System nodes. Reachable `>` and `~` functions are internal nodes and are not listed in the System block.

## 5. Plain types

Long forms:

```text
u8 u16 u32 u64
i8 i16 i32 i64
f32 f64 bool String
R<T,E>  Result<T,E>
O<T>    Option<T>
V<T>    Vec<T>
S       String
```

Short forms:

```text
F -> f32
D -> f64
U -> u16
I -> i32
B -> bool
T|E -> Result<T,E>
```

A product row can be expanded into function parameters.

```glyph
*S(v,t:F,r:U)
>decode(*S):S|Error
```

## 6. Capability types

Capability syntax is opt-in.

```glyph
own T
share T
link T
&T
&mut T
```

| Syntax | Meaning |
|---|---|
| `own T` | unique affine ownership |
| `share T` | strong shared ownership |
| `link T` | persistent non-owning link |
| `&T` | temporary read borrow |
| `&mut T` | temporary exclusive write borrow |

Plain `T` is not implicitly `own T`.

### Move

Assignment and by-value calls move affine values.

```glyph
next := owner
```

Using `owner` after this move is rejected.

### Borrow

```glyph
digest := checksum(&buffer)
clear(&mut buffer)
```

Temporary borrows cannot be stored in a binding, field, variant, or return value. `share` and `link` cannot yield `&mut`.

Explicit capability conversion with `as` is removed.

## 7. Resource types

A Resource declaration defines legal states.

```glyph
resource Buffer[Allocated|Ready|InFlight|Retired]
```

Each Resource use requires both a Capability and a state.

```glyph
own Buffer[Ready]
share Buffer[Ready]
link Buffer[Ready]
```

The following are rejected:

```glyph
Buffer
own Buffer
own Buffer[Missing]
```

Only `own Resource[S]` may transition to another state. The symbolic identity is preserved across the transition.

```glyph
!submit(buffer:own Buffer[Ready]):own Buffer[InFlight]
```

An owned Resource is an obligation. Every control-flow exit must return, transfer, transition, publish, consume, or explicitly recover it.

Failure types must preserve owned Resources.

```glyph
resource Buffer[Ready|Used]
+E=Bad

*WriteError(
  buffer:own Buffer[Ready],
  cause:E
)

!write(
  buffer:own Buffer[Ready]
):own Buffer[Used]|WriteError
```

Aggregate fields are tracked as places such as `pair.left` and `pair.right`, so partial moves remain independent.

## 8–13. Removed syntax

See [migration guide](REMOVED_SYNTAX.md) for the removed Contract and capability-conversion syntax.

## 14. Expressions and variant patterns

Expressions include:

```text
name
number
true false
f(x,y)
x.field
expr?
!expr
-expr
a+b a-b a*b a/b
a<b a>b a<=b a>=b a==b a!=b
cond1|cond2
cond1&cond2
```

Variant guard example:

```glyph
+Command=Stop|Run(U)

>transition(system:System,command:Command):System
  command==Run(system.sequence)>>same_speed(system,command)
  command==Run(speed)>>new_speed(system,speed)
  command==Stop>>stop(system)
  _>>system
```

## 15. Built-in constructors and functions

```text
Ok(x)
Err(e)
Some(x)
None
min(a,b)
max(a,b)
finite(x)
```

`Failed`, `GiveUp`, `Retry`, `Stream`, `Latest`, and similar names are not language keywords. They may be normal identifiers.

## 16. Public IR and guarantee classes

Glyph 0.4 syntax conditionally emits:

```text
capability-ir.json
resource-flow-ir.json
verification-report.json
```

Guarantee classes:

```text
static   compiler proof/check
model    temporal/model analysis
runtime  generated or Host event monitor
trusted  Host adapter or designer proof obligation
```

Sources that do not use Glyph 0.4 syntax do not gain these keys or files.

## 17. Compatibility

No file-level mode is introduced. Existing macros, types, functions, guards, effects, machines, diagrams, and temporal syntax remain valid. Legacy System `in` / `out` / `->` blocks may be read during migration, but only `entry` / `source` / `sink` and the executable call graph define the canonical System architecture.

The Glyph 0.4 stabilization gate compares legacy source outputs and diagnostics against `main` byte-for-byte. See `GLYPH04_COMPLIANCE.md`.

## 18. Grammar overview

```text
program              := (macro | declaration | system | temporal-spec | resource)*
macro                := "@" Name "=" expr
declaration          := product | sum | alias | function | opaque | source | effect
product              := "*" Name "(" compact-fields? ")"
sum                  := "+" Name "=" variant ("|" variant)*
alias                := "=" Name "=" compact-type
function             := ">" signature ("=" expr | NEWLINE block)
opaque               := "~" signature
source               := "ext" signature
effect               := "!" signature ("=" expr)?
system               := "system" Name NEWLINE INDENT system-entry system-source* system-sink*
system-entry         := "entry" Name
system-source        := "source" Name
system-sink          := "sink" Name
resource             := "resource" Name "[" State ("|" State)* "]"
capability-type      := ("own" | "share" | "link" | "&" | "&mut") type
block                := INDENT (binding | expr)+
binding              := Name ":=" expr
guard                := INDENT (expr | "_") ">>" expr
temporal-spec        := "?" Name "(" temporal-params? ")" "=" formula
formula              := implication
implication          := or-formula (">>" implication)?
or-formula           := and-formula ("|" and-formula)*
and-formula          := until-formula ("&" until-formula)*
until-formula        := unary-formula (("U" | "W") unary-formula)*
unary-formula        := "!" unary-formula
                      | "@A" unary-formula
                      | "@E" duration? unary-formula
                      | "(" formula ")"
                      | atom
```
