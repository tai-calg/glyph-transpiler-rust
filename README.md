# Glyph

Glyphは、ソフトウェア設計のうち、**型、判断、状態、外部境界、資源、安全条件**を短いコードへまとめ、同じ意味モデルから次を生成する設計DSLです。
設計・図・Rustコードの生成に加え、純粋な状態遷移の一部を自動解析し、計算量を削減するネイティブ実行エンジン（研究版）を備えています。
AIがコーディングをする時代を見据えて、「実装だけが先に進み開発後期で設計が破綻する、ないしは人間がコードを把握できなくなる」という課題意識から、実装前に大まかな振る舞いや境界や型を記述して設計できる言語が欲しいという動機で開発しました。
10分程度のコーディングで状態遷移図などのシステム設計図をレンダリング可能なコンパイラ・トランスパイラアプリケーションを目指しています。Rustのtauriフレームワークを用い、WebアプリおよびMacデスクトップアプリを構成しており、型、条件分岐、状態遷移、外部入出力のcallee/caller関数名を一つのDSLに記述し、解析結果からIRを介して、主にRustコード、状態遷移図、I/O構成図を生成可能です。

Glyphはアプリケーションの細部をすべて実装する言語ではありません。OS、デバイス、通信、実時計測、GPU処理などはHost実装（トランスパイル後のモックのRustコード）へ残し、設計レビューで確認したい構造を明示します。

> 現在のバージョンは`0.4.0`、開発段階はAlphaです。本番システムへ導入する場合は、生成コードとHost実装を必ずレビューしてください。

## 0. Glyphが提供する二つの機能

Glyphは設計記述・可視化を核とし、純粋な状態遷移については**検証付き高速実行エンジン**も提供する。前者は多様なソフトウェアの設計を対象とする。後者は形式的に扱える特定の処理領域を対象とし、任意のアプリケーションを100倍にする機能ではない。以下の高速実行は研究版V274（Linux x86-64、2027-01-02）で検証した。パッケージの製品版番号とは別の研究版識別子である。

~~~text
                同じ .glyph 設計記述
                         │
                   型・意味解析
                         │
          ┌──────────────┴─────────────────┐
          │                                │
    設計・実装の生成                純粋な計算の解析
    Rust / 状態遷移図 / I/O図      状態・入力・依存関係・観測条件
          │                                │
    人間・AIによるHost実装      構造ごとに検証・計算変換・合成
                                           │
                               ┌───────────┼───────────┐
                               │           │           │
                          数値region     GF(2)      有限状態
                          区間・周期     行列累乗   軌道・周期
                               └───────────┼───────────┘
                                  ネイティブ実行器
                                 結果・証明・観測
                                           │
                                独立した元ソース検証
~~~

### 0.1 実際に書くコード

次の[実行可能なサンプル](examples/readme/mixed_control.glyph)は、タイマー、小型シフトレジスタ、ラッチを一つの制御モデルに記述したものである。各コンポーネントは自身の旧状態と入力だけを読む。

~~~glyph
+TimerMode=Running|Done
*Timer(mode:TimerMode,count:u32)
*TimerInput(enable:B,reset:B)
>timer_step(s:Timer,x:TimerInput):Timer
  x.reset >> Timer(Running,0)
  s.mode==Running&s.count>=1000000 >> Timer(Done,s.count)
  s.mode==Running&x.enable&s.count<1000000 >> Timer(Running,s.count+1)
  _ >> s

*Register(b0:B,b1:B,b2:B,b3:B)
*RegisterInput(enable:B)
>register_step(s:Register,x:RegisterInput):Register
  x.enable >> Register(s.b1,s.b2,s.b3,s.b0!=s.b1)
  _ >> s

+Phase=Idle|Active|Held
*Latch(phase:Phase,latched:B)
*LatchInput(enable:B,clear:B)
>latch_step(s:Latch,x:LatchInput):Latch
  x.clear >> Latch(Idle,false)
  s.phase==Idle&x.enable >> Latch(Active,true)
  s.phase==Active >> Latch(Held,s.latched)
  _ >> s

*State(timer:Timer,reg:Register,latch:Latch)
*Input(timer:TimerInput,reg:RegisterInput,latch:LatchInput)
>step(s:State,x:Input):State
  _ >> State(timer_step(s.timer,x.timer),register_step(s.reg,x.reg),latch_step(s.latch,x.latch))
~~~

### 0.2 コンパイラが行う変換

上のソースを100,000,000 logical ticks、全入力を保持して実行する。普通の逐次実行なら、毎tickに3つの関数を評価する。高速エンジンは状態と入力の型・依存関係を検査したうえで、次のように異なる計算方法を選択する。

| コンポーネント | 元ソースの性質 | 導出される実行方式 | 使用用途 |
|---|---|---|---|
| Timer | 有限モードと境界付き整数加算 | ガードの真偽が不変な区間を抽出し、境界までまとめて計算 | ソフトウェアタイマー、状態機械の長期検証 |
| Register | Boolean XORで表せる線形変換 | GF(2)上の行列やアフィン作用として合成・累乗 | LFSR、CRC、ビット演算の仮想試験 |
| Latch | 小規模な有限型の組合せ | 遷移関係を列挙し、周期・固定点に達した後の反復を省略 | 制御状態、デジタル論理の反復試験 |

- Timerの場合、保持入力の下で count が1,000,000に達するまでは count←count+n と等価な区間にまとめられる。その次のtickでDoneへ移行し、その後状態は変化しない。境界や入力変更を飛び越えない。
- Registerの場合、enableがtrueのとき [b0,b1,b2,b3]ᵀ → [b1,b2,b3,b0⊕b1]ᵀ である。行列Aを構成し、保持区間の状態は A^n s になる。実際の観測に必要な最初の成立・不成立時刻も別途正確に計算する。
- Latchの場合、Idle → Active → Held → Held ... と遷移する。周期または固定点を使い、各状態の出現回数と最初の時刻を復元する。

これらは変換の概念説明であり、ネイティブ実装コードそのものではない。エンジンは観測条件、演算の型、入力変更、境界、オーバーフロー、依存関係を検証し、許容できない構造では未検証の高速化を行わない。外部作用を伴う処理はこの例の対象外である。

### 0.3 実行方法と実際の結果

V274配布物にはビルド済み共有ライブラリと独立検証用Pythonパッケージを含む。信頼した配布物のハッシュは SHA256SUMS で照合する。ソースを展開したディレクトリで実行する。以下はV274の配布バイナリに対するコマンドであり、別のビルドでは正当性を確認したハッシュを使用する。

~~~bash
PYTHONPATH=. python examples/readme/run_mixed.py /path/to/libglyph-direct.so \
  d4c392bb2b07d92ba95d1014480b209125ac51e122a8335fab58da620c1cc096
~~~

[Python呼び出し例](examples/readme/run_mixed.py)では、元のソースと観測条件を渡すだけで、region・affine・finiteの構成を自動選択する。入力は型付きのスナップショットとして指定できる。最終状態、観測結果、assertion、実行成果物と選択receiptを取得し、元のソースと入力を用いて独立に再検証する。

実機ではなく、この100,000,000論理tickの純粋な仮想実行で得られた[実際のJSON](examples/readme/expected.json)は以下のとおり。

| 項目 | 確認値 |
|---|---:|
| Timer最終状態 | Done, count=1,000,000 |
| TimerがDoneになった最初のtick | 1,000,001 |
| Doneの状態観測回数 | 99,000,000 |
| Register最終状態 b0,b1,b2,b3 | true,false,true,true |
| Registerのhead条件の初成立 / 初不成立 | 0 / 1 |
| LatchがHeldになった最初のtick | 2 |
| Heldかつlatched=trueの観測回数 | 99,999,999 |
| 4件のassertion / 独立検証 | 合格 / verified=true |

初期状態（tick 0）を含めて観測するので、全観測点は100,000,001。charged_workはエンジン固有の計上量であり、CPU命令数や実時間を意味しない。

### 0.4 どのくらい速いか

別途、より大きな数値・有限状態・GF(2)の混合モデルについて、同じシナリオと観測内容で最適化済み通常C++ / Rust、および高速アルゴリズムを手書きしたC++と比較した。以下は上の小さなサンプルの速度ではなく、V274正式版の実測である。起動・入力読込・証明・実行の中央値（5回交互）。型付き入力は事前準備済み。独立第三者検証の実行時間は含まない。

| 条件 | Glyph V274 | C++ -O3 | Rust -O | 手書き高速C++ |
|---|---:|---:|---:|---:|
| 長期混合遷移 | 16.361ms | 2746.990ms | 4549.692ms | 5.507ms |
| 密入力・混合bank | 43.576ms | 54.866ms | 9.132ms | 39.304ms |

長期混合の通常C++比約168倍 / Rust比約278倍。一方、手書き高速C++と密入力Rustには負ける。密入力での100倍高速化や実アプリ全体の100倍高速化は未達である。準備済み・直接入力生成を含む比較は[全比較表・再現条件](docs/research/runtime-benchmark-v274-ja.md)を参照。別計測で密入力bankの独立元ソース検証は約6.22秒、native実行は約27.30msであった。第三者検証までを含むライフサイクルには未解決の負担があり、上表の速度倍率に含めていない。

### 0.5 保証範囲と使い所

対象は純粋で型付きの状態遷移・データフローで、観測とassertionを明示した仮想実行である。制御ロジックの長期状態検証、論理回路の機能シミュレーション、繰返し演算が有力である。組込みソフトウェアへの転用は次の研究方向であり、現時点の物理デバイス実装・実時間制御の保証ではない。ハッシュは入力と成果物を拘束するために使用し、それだけで意味の等価性を証明したことにはしない。現在は元ソースの独立証明と参照観測を検査するが、一般的なx86機械語の全意味を形式証明する製品ではない。

実行機能の操作・証明範囲: [高速化Quickstart](docs/research/verified-acceleration-quickstart.md) / [混合実行の仕様](docs/research/native-mixed-product.md)。

---

## 目次

0. [検証付き高速実行：コード例・変換・実測](#0-glyphが提供する二つの機能)
1. [Glyph Studio](#1-glyph-studio)
2. [Glyphで解決する問題](#2-glyphで解決する問題)
3. [最短で試す](#3-最短で試す)
4. [最初のGlyphコード](#4-最初のGlyphコード)
5. [Glyph文法の全体像](#5-glyph文法の全体像)
6. [型とデータ](#6-型とデータ)
7. [記号を読むための補足](#7-記号を読むための補足)
8. [関数、分岐、パイプライン](#8-関数分岐パイプライン)
9. [Rust実装、外部入力、外部作用](#9-rust実装外部入力外部作用)
10. [System境界](#10-system境界)
11. [状態機械](#11-状態機械)
12. [Machine Assembly](#12-machine-assembly)
13. [時間制約](#13-時間制約)
14. [マクロ](#14-マクロ)
15. [CapabilityとResource](#15-capabilityとresource)
16. [旧構文からの移行](#16-旧構文からの移行)
17. [理論的基盤と保証範囲](#17-理論的基盤と保証範囲)
18. [生成物](#18-生成物)
19. [Glyph Studioの操作](#19-glyph-studioの操作)
20. [よくある間違い](#20-よくある間違い)
21. [開発とテスト](#21-開発とテスト)
22. [文書一覧](#22-文書一覧)
23. [ライセンス](#23-ライセンス)

---

## 1. Glyph Studio

左側でGlyphコードを編集し、右側でコンパイラが導出した図を確認できます。図は手書きのメタデータではなく、検証済みの型、関数、`system`、`machine`から生成されます。

### 状態遷移図

Motor Safetyの実入力条件、ガード、Action、遷移先状態を一画面へ表示しています。遷移ラベルは`Input [Guard] ➞ Action`の形で、状態名とは別に描画されます。

![Glyph Studioの状態遷移図](docs/images/top_layout.png)

### I/O構成図

Door Controllerの入力、代表関数、戻り値、外部作用を、コード上の型と呼出し根拠に基づいて表示しています。

![Glyph StudioのI/O構成図](docs/images/io_diagram_layout.png)

---

## 2. Glyphで解決する問題

背景として、一般的な設計資料では、図、文章、実装コードが別々に管理されます。実装を変更しても図が更新されず、資料とコードが一致しなくなることがあります。

その問題意識に基づき、Glyphでは設計を一つの`.glyph`ファイルへまとめます。

```text
Glyphソース
   ├── 型とデータ構造
   ├── 純粋な計算
   ├── 条件分岐
   ├── 外部入力と外部作用
   ├── システム境界
   ├── 状態遷移
   ├── 資源・所有・Protocol
   └── 時間制約
          ↓
   Rust / 図 / JSON / 診断 / witness
```

**純粋な計算**: 外部への影響を与えずかつ受けず、入力のみから出力を計算する処理。ファイル書込み、ネットワーク通信、GPIO操作などを行わない関数が該当。

**外部作用**: プログラム外部の状態を変更し得る処理。モーター駆動、ファイル保存、通信送信などが該当。

---

## 3. 最短で試す

### 3.1 必要な環境

- Python 3.10以上
- Rustコードをビルドする場合はRust toolchain
- Desktop版を開発する場合はNode.jsとTauriの開発環境

### 3.2 起動

```bash
git clone https://github.com/tai-calg/glyph-transpiler-rust.git
cd glyph-transpiler-rust
python3 glyph.py
```

ファイルを指定せず起動すると、`.glyph/workspace.glyph`を開きます。ファイルが存在しない場合だけサンプルを作成し、既存ファイルは上書きしません。

既存ファイルを開く場合:

```bash
python3 glyph.py examples/acceptance/door_controller.glyph
```

開発用インストール:

```bash
python3 -m pip install -e .
glyphc design.glyph --check
```

Rustと図を生成:

```bash
python3 glyphc.py design.glyph \
  -o build/generated.rs \
  --host-output build/host.generated.rs \
  --diagram-dir build/diagrams \
  --ast-json build/typed-ast.json
```

### 3.3 Desktop版

```bash
cd desktop
npm install
npm run dev
```

macOSの配布用アプリをビルドする場合は、リポジトリ直下から次を実行します。

```bash
./desktop/scripts/build_macos_app.sh
```

---

## 4. 最初のGlyphコード

```glyph
*Input(badge_valid,request_open,forced_open:B)

+Action=KeepLocked|Unlock|RaiseAlarm
+Mode=Locked|Unlocked|Alarmed

*DoorState(mode:Mode,action:Action)

>decide(input:Input):Action
  input.forced_open >> RaiseAlarm
  input.badge_valid & input.request_open >> Unlock
  _ >> KeepLocked

>step(state:DoorState,input:Input):DoorState
  action := decide(input)
  next :=
    action == RaiseAlarm >> DoorState(Alarmed,RaiseAlarm)
    action == Unlock >> DoorState(Unlocked,Unlock)
    _ >> DoorState(Locked,KeepLocked)
  next
```

読み方:

1. `*Input(...)`で入力データを定義する
2. `+Action=...`と`+Mode=...`で取り得る選択肢を定義する
3. `>decide(...)`で入力から操作を選ぶ
4. `>step(...)`で現在状態と入力から次状態を計算する
5. ガード列は上から評価し、最初に成立した`条件 >> 値`を選ぶ
6. `_`は、それまでの条件に一致しなかった場合を表す
7. `:=`は一度だけ値を束縛するローカル定義、`==`は等値比較(詳細は8.1節)

完全な例は[`examples/acceptance/door_controller.glyph`](examples/acceptance/door_controller.glyph)を参照してください。

---

## 5. Glyph文法の全体像

Glyphの文法は、設計対象を次の順序で記述するように構成されています。

1. **型とデータ**で、システムが扱う値の形を定義する
2. **関数と分岐**で、入力から出力を得る判断や変換を定義する
3. **外部境界**で、システム外からの入力と外部への作用を分離する
4. **SystemとMachine**で、処理全体と状態遷移の境界を定義し、必要なら**Assembly**でMachine同士を接続する
5. 必要に応じて、**時間制約、Resource**を追加する

最初にすべての記号を暗記する必要はありません。通常は`*`、`+`、`>`、`>>`、`:=`、`ext`、`!`、`system`、`machine`、`assembly`まで理解すれば、基本的な設計を記述できます。

| 重要度 | 記法 | 名前 | 役割 | 導入目的 |
|---:|---|---|---|---|
| 1 | `*Name(...)` | 積型 | 複数の値を一つのデータへまとめる | Rustのstruct型と対応。入力、状態、結果を意味のある単位として扱うため |
| 2 | `+Name=A\|B` | 直和型 | 値が取り得る選択肢を列挙する | RustのEnum型と対応。不正な状態や命令を型で排除するため |
| 3 | `>name(...):T` | Glyph関数 | 入力から出力を計算する | 判断や変換を明示し、図とRustへ変換するため |
| 4 | `condition >> value` | ordered guard | 条件に応じて返す値を選ぶ | if thenに対応。分岐規則を上から読める形で表すため |
| 5 | `name := expression` | 不変束縛 | 中間値を一度だけ定義する | 可変代入を増やさず処理を段階化するため |
| 6 | `T\|E` / `expression?` | 型付き失敗 | 成功値と失敗値、失敗伝播を表す | エラー経路を関数契約から落とさないため |
| 7 | `ext name(...)` | 外部入力 | システム外から値を取得する | センサーやDBなど、外部依存を純粋計算から分離するため |
| 8 | `!name(...)` | 外部作用 | システム外へ作用を要求する | 保存、送信、駆動などの作用点を特定するため |
| 9 | `system Name` | System境界 | entry、source、sinkを宣言する | 実際のcall graphからシステム構成を導出するため |
| 10 | `machine Name(...)` | 状態機械 | 初期状態と次状態計算を宣言する | 通常の関数変換と状態遷移を区別するため |
| 11 | `assembly Name` | Machine Assembly | Machine instanceを名前付きで配置し、既存の`!`作用を別Machineの入力へ接続する | 独立した状態機械を明示的な型付き経路で合成するため |
| 12 | `?name(...)=...` | 時間制約 | 実行履歴に対する安全条件や期限を表す | 単一関数では表せない時間的要求を設計へ含めるため |
| 13 | `resource Name[...]` | 状態付き資源 | 資源の所有形態と状態を表す | 二重使用や不正な状態遷移を静的に検査するため |
| 15 | `@NAME=...` / `@name(x)=...` | マクロ | 定型式や構文を再利用する | 重複を減らし、同じ設計規則を再利用するため |
| 16 | `=Name=Type` | 型別名 | 既存型へ別名を付ける | 型表現へ設計上の名前を与えるため |
| 17 | `~name(...)` | Rust実装関数 | 型契約だけGlyphへ置く | 既存ライブラリや複雑な処理をHost側へ残すため |

以降では、この表の順序に沿って、まず型とデータから説明します。

---

## 6. 型とデータ

### 6.1 基本型

整数、浮動小数点数、真偽値、文字列はRustの型名をそのまま使用します。

| Glyph | 意味 |
|---|---|
| `u8`, `u16`, `u32`, `u64` | 符号なし整数 |
| `i8`, `i16`, `i32`, `i64` | 符号付き整数 |
| `f32`, `f64` | 浮動小数点数 |
| `bool` | 真偽値 |
| `String` | 文字列 |

コンテナ型は次の3つで、それぞれRustの`Result`、`Option`、`Vec`に相当します。

| Glyph | Rust相当 |
|---|---|
| `R<T,E>` | `Result<T,E>` |
| `O<T>` | `Option<T>` |
| `V<T>` | `Vec<T>` |

短縮型:

| 短縮 | 正規型 |
|---|---|
| `U` | `u16` |
| `I` | `i32` |
| `F` | `f32` |
| `D` | `f64` |
| `B` | `bool` |
| `S` | `String` |

### 6.2 積型

複数の値を一つの構造体としてまとめます。Rustでは概ね`struct`に対応します。

```glyph
*SensorInput(value:F,valid:B,count:U)
*Point(x,y:F)
```

同じ型が続く場合は、`Point`のようにまとめて記述できます。

関数引数ではfieldを展開できます。

```glyph
*Sample(value:F,valid:B)
>check(*Sample):B=valid
```

### 6.3 直和型

```glyph
+Mode=Idle|Running|Faulted
+Command=Stop|Run(U)
+Event=Started{time:U}|Failed{code:U,message:S}
```

### 6.4 Result短縮

型シグネチャ最上位の`T|E`は`Result<T,E>`です。

```glyph
>parse(text:S):Value|ParseError
```

`T/E`と`T?E`は使用しません。

---

## 7. 記号を読むための補足

Glyphでは、同じ記号が置かれた位置によって役割を変える場合があります。ただし、これは最初に理解すべき中心概念ではありません。型、関数、外部境界を理解した後で、コードを正確に読むための参照表として利用してください。

### 7.1 時間制約の分解

```glyph
?lock_deadline(*Input) =
  @A(unlocked >> @E 500ms locked)
```

| 部分 | 分類 | 意味 |
|---|---|---|
| `?` | 予約記号 | 時間制約宣言の開始 |
| `lock_deadline` | ユーザー定義名 | 制約名 |
| `*Input` | 予約記号＋ユーザー定義型 | `Input`のfieldを観測式へ展開 |
| `=` | 予約記号 | 宣言と定義式の区切り |
| `@A` | 予約演算子 | always |
| `unlocked` | ユーザー定義field | `Input.unlocked`に由来する観測値 |
| `>>` | 予約演算子 | 左が成立した場合に右へ進む |
| `@E` | 予約演算子 | eventually |
| `500ms` | 時間リテラル | 500ミリ秒以内 |
| `locked` | ユーザー定義field | `Input.locked`に由来する観測値 |

この式は次を意味します。

```text
常に、
unlockedが観測されたなら、
500ms以内にlockedが成立しなければならない。
```

`unlocked`や`locked`は予約語ではありません。この例では、次の型で設計者が定義したfieldです。

```glyph
*Input(unlocked,locked:B)
```

### 7.2 `>>`の共通意味

`>>`は、どの文脈でも**左側が成立・完了した場合に右側へ進む**ことを表します。

```glyph
# ガード列: 条件が成立したら右側の値を選ぶ
input.forced_open >> RaiseAlarm

# 時間制約: 左の命題が成立したら右の命題を要求する
forced_open >> alarmed

# Protocol / Handler: 左の手順の後に右の手順へ進む
send_request >> receive_response
```

文脈ごとの違いは右側の種類です。

| 文脈 | 左側 | 右側 | 評価 |
|---|---|---|---|
| ガード列 | bool条件 | 任意型の結果 | 上から最初に成立した行を選ぶ |
| 時間制約 | 命題 | 命題 | 論理含意として評価する |
| Protocol / Handler | 手順 | 次の手順 | 順序関係を表す |

同じ記号を使う根拠は`if / then`または「次へ進む」という共通した読み方です。文法上の意味が完全に同一という主張ではありません。

### 7.3 文脈で役割が決まる記号

| 記号 | 使用位置 | 意味 |
|---|---|---|
| `?` | 行頭の`?name(...)` | 時間制約宣言 |
| `?` | 式の後ろ`call()?` | Resultの失敗伝播 |
| `*` | 行頭`*Input(...)` | 積型宣言 |
| `*` | 引数位置`*Input` | 積型fieldの展開 |
| `*` | Protocol内`*P` | 手順Pの繰返し |
| `\|` | `+Mode=A\|B` | 直和variantの区切り |
| `\|` | 戻り値`T\|E` | `Result<T,E>`の短縮 |
| `\|` | 式`P\|Q` | 論理和 |
| `\|` | `\|x\| expr` | ラムダ引数の囲み |
| `\|` | Protocol内`P\|Q` | 手順の選択 |
| `=` | 宣言・定義位置 | 名前と定義の区切り |
| `==` | 式 | 等値比較 |
| `!` | 行頭`!write(...)` | 外部作用宣言 |
| `!` | 式`!condition` | 論理否定 |
| `@` | `@MAX`, `@limit(...)` | raw / ASTマクロ宣言 |
| `@A`, `@E` | 時間制約 | always / eventually |
| `-> T`, `<- T` | Protocol内 | 送信方向 / 受信方向* |
| `Name` | 通常位置 | 型・関数・値などのObject名 |

※ * は開発段階の追加機能のため、理解しなくても基本的なGlyphコードを記述できます。

## 8. 関数、分岐、パイプライン

### 8.1 純粋関数

```glyph
>double(x:U):U=x*2

>finish(x:I):I
  y := x + 1
  y*2
```

最後の式が戻り値です。`return`という予約語は使用しません。

`:=`は可変代入ではなく、一度だけ定義するローカル束縛です。

### 8.2 ordered guard

```glyph
+Sign=Negative|Zero|Positive

>classify(x:I):Sign
  x < 0 >> Negative
  x == 0 >> Zero
  _ >> Positive
```

1. 上から条件を評価する
2. 最初に成立した行の値を返す
3. `_`はelseでの使用でもfallbackでの使用でも可
4. `_`は最後に置く

variantのpayloadも取り出せます。

```glyph
+Command=Stop|Run(U)

>speed(command:Command):U
  command == Stop >> 0
  command == Run(value) >> value
```

### 8.3 エラー伝播

```glyph
>control():Receipt|ControlError
  input := sensor()?
  next := step(input)
  apply(next)
```

式後置の`?`は成功値を取り出し、失敗時は関数全体からエラーを返します。

### 8.4 パイプラインとラムダ

```glyph
>run(value:U):U
  value
  /> normalize
  /> |x| x + 1
  /> clamp
```

`/>`は左側の値を右側の関数へ順番に渡します。Resultを返す段階には`?`を付けられます。

```glyph
input /> validate? /> decide
```

現在のパイプラインラムダは、一引数・一式・外側の実行時変数をcaptureしない純粋な範囲です。

---

## 9. Rust実装、外部入力、外部作用

```glyph
~shortest_path(graph:Graph,start:U,goal:U):Path

ext sensor():Input
ext database(query:Query):Record|DatabaseError

!write_motor(command:Command):Receipt|MotorError
!save_file(data:Data):Receipt|FileError
```

| 記法 | 本体 | 契約 |
|---|---|---|
| `>` | Glyph | 純粋 |
| `~` | `manual.rs` | 純粋であることをHost側（コンパイル後のRustコードを本実装する側）が保証 |
| `ext` | Host | outside → system |
| `!` | Host | system → outside、外部状態を変更し得る |

`manual.rs`は利用者が編集する安定した置換点です。自動生成される`generated.rs`は直接編集しません。

---

## 10. System境界

`system`は値や型や矢印を再宣言せず、外部境界となる関数名だけを宣言します。

```glyph
system MotorSafety
  entry cycle
  source sensor
  sink write_motor
```

- `entry`は外部からinvokeされるSystem内部の`>`関数
- `source`はSystemが呼び出して値を取得する`ext`関数
- `sink`はSystemが呼び出して外部作用を要求する`!`関数

関数の引数と完全な戻り型がSystemの入出力契約です。`Receipt|ControlError`の失敗側を境界から落としません。

```glyph
ext sensor():Input|SensorError
!write_motor(command:Command):Receipt|MotorError

>cycle(state:MotorState):Receipt|ControlError
  input := sensor()?
  command := decide(state,input)
  write_motor(command)
```

コンパイラは`entry`から実コードのcall graphを辿り、次を検査します。

- entry、source、sinkが宣言種別と一致する
- 宣言したsourceとsinkへentryから到達できる
- 到達可能なsourceとsinkの宣言漏れがない
- 未宣言関数への呼出しがない
- 正常型と失敗型を含む完全な関数シグネチャが保持される

System図のノードは関数だけ、矢印は常に関数呼出しだけです。値と型は関数ノードの引数・戻り値として表示します。通常の`>`関数と`~`のRust実装純粋関数は、entryから到達すれば`INTERNAL`として自動収集されます。

```text
[ENTRY] cycle(state: MotorState) -> Receipt | ControlError
    calls -> [SOURCE] sensor() -> Input | SensorError
    calls -> [INTERNAL] decide(state, input) -> Command
    calls -> [SINK] write_motor(command) -> Receipt | MotorError
```

<!-- 旧`in`、`out`、System内の`a -> b`は移行用に読み込める場合がありますが、正規のArchitecture IRや図を定義しません。 -->

---

## 11. 状態機械

```glyph
machine Motor(state:MotorState,input:Input)
  select=state.mode
  init=MotorState(Stopped,Stop)
  next=step(state,input)
  success=Stopped
  failure=Faulted
```

| 項目 | 意味 |
|---|---|
| `select` | 状態を表すfieldまたは式 |
| `init` | 初期状態 |
| `next` | 次状態を計算する式 |
| `success` | 正常終了として強調する状態 |
| `failure` | 失敗として強調する状態 |

状態遷移図には、初期状態、状態、遷移、入力、ガード、作用、成功・失敗経路、到達不能状態、静的解析警告が表示されます。

`machine`が存在しない場合、型名や関数名から状態機械を推測しません。

---

## 12. Machine Assembly

`assembly`は、既存の`machine`を**名前付きinstanceとして配置し、あるMachineの`!`作用を別Machineの入力へ接続する**ための構文です。Machine本体へ専用の送信構文を追加せず、既存の入力と`!`作用をそのまま再利用します。

```glyph
assembly DoorControl
  door=Door
  safety=Safety
  motor=Motor

  door.notify_safety -> safety.input
  safety.request_motor -> motor.input
```

この例では、`door`、`safety`、`motor`がそれぞれMachine instanceです。`door.notify_safety -> safety.input`は、`door`内で実行された既存の`!notify_safety(...)`のpayloadを、`safety`の既存入力`input`へ渡します。

v1の基本規則:

- `instance=Machine`でMachine instanceへ名前を付ける
- `source.effect -> target.input`でMachine間routeを宣言する
- 接続された`!`はHostへ出ず、宣言位置でtarget Machineへ**即時・depth-first**に配送される
- source Machineの反応はtarget Machineの反応が完了するまでそのcall pointで中断し、その後sourceへ戻る
- 接続されていない`!`は従来どおりHost向けの外部作用として扱う
- v1の内部routeはpayload引数1個、戻り値`()`のone-way operationに限定する
- 暗黙queue、broadcast、whole-Assembly同期cycleは導入しない

接続される作用は、たとえば次のように既存の`!`宣言として書きます。

```glyph
!notify_safety(event:SafetyInput):()
```

Assembly全体のtop-level causal reactionが成功した場合だけ、各instanceの次状態をまとめてcommitします。途中のMachine、route、Host、型検証などが失敗した場合、Machine stateはtop-level reaction開始前の状態へrollbackします。ただし、すでに実行されたHost側の外部作用そのものは取り消せません。

> 現在、Assemblyの解析、型検証、Studio/図/JSON出力、Python reference runtimeは利用できますが、Machine instanceを考慮したRust loweringは未実装です。Assemblyを含むRustコード生成は誤ったコードを出さずfail-closedします。

詳細仕様は[`docs/machine-assembly.md`](docs/machine-assembly.md)を参照してください。実例は[`examples/machine_assembly_immediate.glyph`](examples/machine_assembly_immediate.glyph)にあります。

---

## 13. 時間制約

この機能は現在開発中でありalpha版の機能です。時相論理をglyph上で組み込む目的で導入しています。現時点ではglyphコード上で時間制約を表現して設計のためのコードとしての完成度を上げるだけの文法に過ぎず、コンパイル後への反映が甘く、どのようにこの制約をRustコード上で保証させるかは未決定です。

時間制約は、「常に安全である」「ある事象の後、期限内に応答する」といった、単一の関数呼出しだけでは表せない実行履歴上の要求を記述するために導入されています。

Glyphは対応する時相式を解析し、有限trace評価、streaming monitor、検証要求IRなどへ変換します。ただし、式を書くだけで実機のdeadlineが保証されるわけではありません。実時間の計測、イベント供給、monitorの実行、違反後の復旧はHost実装の責任です。対応する式と生成物もAlpha段階の部分集合であり、一般的な時相論理やWCET解析を完全に実装しているわけではありません。

| 記法 | 意味 |
|---|---|
| `!P` | Pではない |
| `P & Q` | PかつQ |
| `P \| Q` | PまたはQ |
| `P >> Q` | PならばQ |
| `@A P` | Pが常に成立する |
| `@E P` | Pがいつか成立する |
| `@E 500ms P` | Pが500ms以内に成立する |
| `P U Q` | Qが成立するまでPが成立し、Qは必ず成立する |
| `P W Q` | Qが成立するまでPが成立する。Qが成立しなくてもよい |
| `@A@E 1s P` | 常に、1秒以内に再びPが成立する |
| `@E@A P` | いつか以降、常にPが成立する |


実時計測、イベント供給、周期実行、違反後の復旧はHost側（コンパイル後のRustコードを本実装する側）の責任です。

次の例では、ドアの物理状態を観測する`Input`に対する関数へ時間制約を与える記述を行います。

```glyph
*Input(forced_open,alarmed,unlocked,locked:B)

?forced_open_safe(*Input) =
  @A(forced_open >> alarmed)

?lock_deadline(*Input) =
  @A(unlocked >> @E 500ms locked)
```

---

## 14. マクロ

### rawマクロ

```glyph
@MAX=100
@CONTROL=write_motor(step(state,input).command)

>cap(value:U):U=min(value,MAX)
>run(state:MotorState,input:Input):Receipt|MotorError=CONTROL
```

rawマクロは、マクロ名と一致する完全な識別子を、定義した式へ置換します。上の`run`はコンパイル前に次の式へ展開されます。

```glyph
>run(state:MotorState,input:Input):Receipt|MotorError=
  write_motor(step(state,input).command)
```

`IN`というマクロを定義しても、`Input`や`MIN`の一部は置換しません。rawマクロは単純な定数や、引数を必要としない定型式に向いています。

複数行:

```glyph
@NORMALIZE
  normalized := input.raw
  normalized /> |x| min(x,MAX)
@end

>prepare(input:Input):U
  NORMALIZE
```

複数行rawマクロは、関数ブロック内へ複数の文を挿入する用途に使います。展開後も`:=`の一意束縛、最終式、型整合性など通常の関数ブロック規則に従います。

### ASTマクロ

ASTマクロは、引数を受け取る式テンプレートです。

```glyph
@limit(x,high)=min(x,high)
>run(x:U):U=limit(x,100)
```

この例では、`limit(x,100)`を構文木上で`min(x,100)`へ展開します。rawマクロと異なり、引数へ渡した式の構造を保ったまま置換するため、演算子の結合順序を壊しにくい形式です。

ASTマクロの基本規則:

1. `@name(parameter,...)=expression`の形で定義する
2. 呼出し側では通常の関数と同じく`name(argument,...)`と書く
3. 引数の個数は定義と一致させる
4. マクロ展開はコンパイル前に行われ、展開後の式を通常どおり型検査する
5. 自分自身または相互参照による循環展開はエラーになる

マクロはコード生成時の関数呼出しではありません。共通処理を独立した関数として残したい場合は、マクロではなく`>`関数を使用します。

---

## 15. CapabilityとResource

CapabilityとResourceは、値の型だけでなく、**誰がその値を保持できるか**、**どの状態の資源へどの操作を許可するか**を設計へ含めるために導入されています。

通常の型だけでは、同じバッファを二重に送信する、解放済みResourceを再利用する、排他操作中の値を別の処理から変更するといった誤りを十分に表現できません。Glyphでは所有形態をCapability、資源の状態をResourceとして分離し、対応範囲で静的に検査します。

この機能はAlpha段階です。コンパイラはCapabilityの移動・借用、Resource状態、symbolic identityなどの構造を検査し、IRやRust型へ反映します。一方、実際のメモリ配置、thread間同期、device ownership、破棄処理、Rust borrow checkerとの完全な意味一致までは保証しません。実行時の資源管理は生成コードとHost実装で確認する必要があります。

### Capability

| 記法 | 意味 |
|---|---|
| `own T` | 一つの所有者が保持する |
| `share T` | 複数箇所から共有できる |
| `link T` | 所有せず参照先を指す |
| `&T` | 一時的に読み取る |
| `&mut T` | 一時的に排他的に書き換える |

```glyph
>checksum(buffer:&Buffer):U
>clear(buffer:&mut Buffer):B
```

明示的なCapability変換（`as`）は削除されました。所有権の移動と借用は維持されます。

### Resource

```glyph
resource Buffer[Allocated|Ready|InFlight|Used|Retired]

!submit(buffer:own Buffer[Ready]):own Buffer[InFlight]
```

失敗経路でも所有Resourceを失わない場合、エラー値へ資源を含めます。

```glyph
*WriteError(buffer:own Buffer[Ready],cause:Error)
!write(buffer:own Buffer[Ready]):own Buffer[Used]|WriteError
```

---

## 16. 旧構文からの移行

Contract（World、Protocol、Handler、Law、Bundle）とその適用、およびCapability変換 `as` は削除されました。旧ソースはコンパイル時に明示的なエラーになります。詳細は [移行ガイド](docs/REMOVED_SYNTAX.md) を参照してください。

---

## 17. 理論的基盤と保証範囲

Glyphは複数の理論を一つの設計体験へ接続しています。ただし、**理論に由来する構造を実装していること**と、**Glyphコンパイラや生成システム全体が形式証明済みであること**は同じではありません。

### 17.1 実装状況の読み方

| 表記 | 意味 |
|---|---|
| 実装 | コンパイラが構文・型・構造を検査する |
| 部分実装 | 対応可能な部分集合だけを保守的に解析する |
| 設計基盤 | 言語・IR設計の根拠だが、一般法則は証明しない |
| Host依存 | 実行時の保証をHost実装が担う |
| 未対応 | 現在の保証範囲外 |

### 17.2 分野別の対応

| 分野 | 理論的な基盤 | 現在の実装 | まだカバーしない範囲 |
|---|---|---|---|
| 積型・直和型 | 代数的データ型 | 型宣言、型検査、Rust struct / enum生成 | 一般再帰型の完全解析、ABI同値性 |
| Result / Option | 型付き失敗・部分性 | 型検査、`?`伝播、Rust生成 | 一般的なeffect system |
| 型代数 | 型の和・積を半環として扱う考え方 | 対応可能な有限型の正規化、要素数、構造変換、witness | field名の業務意味、浮動小数、再帰型、所有権を含む一般同型 |
| 純粋関数と作用境界 | 純粋計算とeffectの分離 | `>` / `~` / `ext` / `!`の境界 | `~`やHost実装の純粋性証明 |
| 状態機械 | FSM / labelled transition system | 初期状態、遷移IR、guard coverage、到達可能性、scenario witness | 階層状態、直交状態、fairness、一般的な無限状態model checking |
| 時間制約 | LTL系の時相論理、有限trace semantics | `@A`, `@E`, bounded eventually, `U`, `W`, 三値判定、streaming monitorの部分集合 | `X`、一般formula progression、無限trace完全検証、WCET |
| Capability / Resource | affine・linear type、ownership、typestate | move / borrow / state / symbolic identityの静的検査 | Rust borrow checkerの完全代替、soundness theorem、deadlock検査 |
| Protocol | session type / communicating processの考え方 | 方向、順序、choice、parallel構造の検査・IR | transport実行、distributed conformance、通信障害の完全検証 |
| モノイダル構造 | tensor、独立な合成 | 積構造、複数Capability、純粋で独立と判断できるlaneのIR | thread・async・GPU並列実行の保証、圏の法則の一般証明 |
| System境界 | typed call graph / effect boundary | entry/source/sink検査、到達可能call graph、完全な関数signature、図生成 | 外部装置・network・driverの正しさ |
| Rust・図・IR生成 | 意味保存変換の工学的設計 | 同一validated modelからの決定的生成、回帰試験 | compiler correctnessや完全なsemantic preservationの形式証明 |

### 17.3 強く裏付けられている範囲

現在、比較的明確に理論と実装が対応しているのは次です。

- 積型・直和型とRustのstruct / enum
- Result / Optionと型付き失敗経路
- 有限な積・和型の半環的な正規化
- 明示された状態機械の遷移構造
- 対応可能な有限・整数領域のcoverageと到達可能性
- 有限trace上の一部時相式
- Capability、Resource、Typestateの静的な構造検査
- entryから導出した完全な関数実行境界
- 同一意味モデルからの決定的なRust・IR・図生成

### 17.4 部分対応またはHost依存の範囲

次は理論的な方向性がありますが、Glyphだけでは完結しません。

- 実時間deadlineの物理的達成
- async、thread、scheduler、queue
- transport、timeout、retry、rollback、compensation
- Lawへのruntime event供給
- Resourceの実際の格納・破棄・device ownership
- `~`で実装したRust、GPU kernel、`unsafe`
- センサー、actuator、driver、OS、hardwareの正しさ
- 並列候補を実際に並列実行するschedule

### 17.5 現在主張できること

- 対応構文の型・名前・境界整合性を検査する
- 純粋計算と外部作用の境界を明示する
- 状態遷移を構造化し、対応範囲でcoverageと到達可能性を解析する
- 対応する時相式を有限traceまたはruntime monitor用に変換する
- Capability、Resource要求を機械処理可能なIRへする
- 同じvalidated modelからRust、JSON、図を決定的に生成する
- 生成物とwitnessを継続的な回帰試験へかける

### 17.6 現在主張できないこと

- Glyphコードのコンパイル後のシステム全体にバグがない
- 全状態・全入力・全無限実行が検証済み
- deadlineを実機で必ず守る
- race、deadlock、starvationが存在しない
- 外部装置・network・driverが正しい
- compiler自体が形式証明済み
- Glyphと生成Rustの意味保存が機械証明済み
- ASIL、SIL、DO-178C等の認証要件を自動的に満たす
- 圏論、線形型、時相論理の一般法則をすべて証明する

Glyph 0.4は、**形式手法の考え方を実用的な設計、生成、診断へ接続するAlpha段階のツール**です。形式証明済み言語や認証済み開発環境として扱わないでください。

---

## 18. 生成物

設定と使用構文に応じて、次のファイルを生成します。

```text
generated.rs
host.generated.rs
manual.rs
architecture.mmd
architecture-ir.json
execution.mmd
execution-ir.json
machine-<name>.mmd
temporal.mmd
typed-ast.json
source-map.json
io-state-views.json
capability-ir.json
resource-flow-ir.json


verification-report.json
type-algebra-ir.json
type-algebra-tooling.json
machine-coverage.generated.rs
machine-scenarios.generated.rs
```

すべてのファイルが常に生成されるわけではありません。対応する構文を使用した場合だけ生成されるIRがあります。

---

## 19. Glyph Studioの操作

### 編集

| 操作 | 意味 |
|---|---|
| `コンパイル` | 保存せず現在のコードを検査し、図を更新する |
| `保存` | ファイルへ保存して再コンパイルする |
| 自動プレビュー | 入力停止後に図を更新する |
| 診断欄 | 構文・型エラー、警告を表示する |

### 図

| 操作 | 結果 |
|---|---|
| 空白ドラッグ | キャンバス移動 |
| タッチパッドのピンチ | 拡大・縮小 |
| `−` / `＋` | 10%刻みの縮小・拡大 |
| `全体表示` | 図全体を表示領域へ収める |
| `表示を戻す` | 100%と初期位置へ戻す |
| ノードドラッグ | ノード位置を変更する |
| ラベルドラッグ | 遷移ラベル位置を調整する |
| ラベルをダブルクリック | 自動位置へ戻す |
| `Auto layout` | 保存位置を消して自動配置する |

倍率は25%から300%です。表示倍率はSVG、PNG、PDFの出力座標へ影響しません。


---

## 20. よくある間違い

### 比較に`=`を使う

```glyph
x = 0   # 誤り
x == 0  # 正しい
```

### 演算子を詰めて読みづらくする

```glyph
@A(forced_open>>alarmed)     # 受理される場合があるが標準例では使用しない
@A(forced_open >> alarmed)   # 推奨
```

### 観測fieldを予約語だと思う

```glyph
*Input(unlocked,locked:B)
?deadline(*Input)=@A(unlocked >> @E 500ms locked)
```

`unlocked`と`locked`は`Input`で設計者が定義したfieldです。

### ガードの最後の`_`を省略する

```glyph
# 誤り: どの条件にも一致しない場合の返り値がない
>sign(x:I):I
  x < 0 >> -1

# 正しい: `_`でfallbackを明示する
>sign(x:I):I
  x < 0 >> -1
  _ >> 1
```

### 時相演算子へ`@`を付けない

```text
@A safe       正しい
@E 1s ready   正しい
A safe        使用しない
◇ ready       使用しない
```

### `system`へ値や手書き矢印を書く

```glyph
system Wrong
  in input:Input
  out receipt:Receipt
  input -> control
  control -> receipt
```

Systemには関数境界だけを書きます。

```glyph
system Correct
  entry control
  source sensor
  sink actuator
```

値、型、正常・失敗戻り、関数呼出しは実コードから導出されます。

---

## 21. 開発とテスト

Python:

```bash
python3 -m unittest discover -s tests -v
```

Rust:

```bash
cargo test
```

主要CI:

- Pythonコンパイラテスト
- Glyph 0.4 stabilization / compatibility gate
- Rust生成、format、test、Clippy
- Public UI SDK
- Desktopビルド
- I/O図・状態遷移図のChromium回帰試験
- SVG、PNG、PDF出力
- Zoom、Fit、Reset
- ノード・ラベル編集と永続化

---

## 22. 文書一覧

| 目的 | 文書 |
|---|---|
| 言語仕様全体 | [`docs/LANGUAGE.md`](docs/LANGUAGE.md) |
| Machine Assembly | [`docs/machine-assembly.md`](docs/machine-assembly.md) |
| 時間制約 | [`docs/TEMPORAL.md`](docs/TEMPORAL.md) |
| 削除構文の移行 | [`docs/REMOVED_SYNTAX.md`](docs/REMOVED_SYNTAX.md) |
| I/O図と状態遷移図 | [`docs/IO_STATE_APP.md`](docs/IO_STATE_APP.md) |
| 図の編集と出力 | [`docs/DIAGRAM_EDITOR.md`](docs/DIAGRAM_EDITOR.md) |
| パイプラインとラムダ | [`docs/PIPELINE_DESIGN.md`](docs/PIPELINE_DESIGN.md) |
| rawマクロ | [`docs/PREPROCESSOR.md`](docs/PREPROCESSOR.md) |
| コンパイル処理と生成物 | [`docs/COMPILATION_PIPELINE.md`](docs/COMPILATION_PIPELINE.md) |
| 全文書の索引 | [`docs/README.md`](docs/README.md) |

---

## 23. ライセンス

MIT License。詳細は[`LICENSE`](LICENSE)を参照してください。
### Experimental verified virtual simulation / verification (isolated native backend)

The ordinary Glyph compiler and Studio still use their existing pathways. For pure, explicitly typed state-transition functions, the opt-in `glyph-sim` command compiles a restricted transition fragment into a verified virtual observation engine, avoiding unnecessary sequential simulation when its preconditions are established. This is a prototype, not a general-purpose runtime or physical controller.

```sh
# From this checkout (no installation required):
python -m glyph.verified_sim_cli examples/verified_drift_work_pause.glyph \
  examples/verified_temporal_query_scenarios.json --function step --output result.json
# After package installation, the equivalent command is glyph-sim.
# Repeated runs can explicitly share a private local native build cache:
python -m glyph.verified_sim_cli examples/verified_drift_work_pause.glyph \
  examples/verified_temporal_query_scenarios.json --function step --output result2.json \
  --cache-dir .glyph-native-cache
```

Input scenario format selects the proof backend (numeric region, finite, affine, coupled, multi-control, or typed graph composition); an incompatible explicit backend/engine is an error. See [verified acceleration quickstart](docs/research/verified-acceleration-quickstart.md) for mixed graph, active-time compression, certificate checks, native fallback, and reproducible comparisons. The result contains exact first-occurrence and count observations, final state and pass/fail assertions, prepare/build/execute timings, and cache hit status. The finite backend admits independent or closed overlapping directed projections and typed pair predicates; the region backend admits guarded unsigned counter translations and conjunctions of mode/counter conditions. Results are sampled at every logical tick (including initial tick zero). Larger or effectful unsupported fragments are rejected rather than silently approximated. A C++20 compiler (`g++`) is required for native execution; interpreted proved-plan execution does not require it. Use `glyph-verify-compile --help` to emit/recheck the source-bound certificate and native code. The optional local cache is private and verifies content/identity, but is not an adversarial executable sandbox.

See [verified temporal observations and independent measurements](docs/research/verified-temporal-observations.md) for proof conditions, actual performance, amortization, and limitations.

The affine backend targets coupled linear Boolean systems: canonical ANF and a bounded control cover split nonlinear control bits from held linear data bits, then certify GF(2) state-map powers and exact parity first-hit/first-miss (not hit counts).

```sh
python -m glyph.verified_sim_cli examples/verified_affine_wide_bank.glyph \
  examples/verified_affine_wide_scenarios.json --function step --output affine-result.json
# Optional independently verified native representation:
# --affine-layout augmented
```

The result identifies the automatically selected control and data fields. The example has 63 state bits and 63 external input bits but only four certified control modes. See the research report for experimental baselines and limits.

For a separate restricted machine-code experiment on x86-64, inspect a certified affine mode's direct linear kernel:

```sh
python -m glyph.verified_x86_cli examples/verified_affine_wide_bank.glyph \
  --function step --mode 2 --kernel state --assembly kernel.S --certificate kernel.json
python -m glyph.verified_x86_cli examples/verified_affine_wide_bank.glyph \
  --function step --verify kernel.json
# Optional --linked <ELF executable> checks its named symbol's exact bytes.
```

The kernel uses System V AMD64 ABI, fixed shift/mask/XOR instructions only. It is an independently checked research kernel, not a full verified machine-code compiler or a replacement for the ordinary Glyph simulator. The input-offset kernel returns the linear part separately from its certificate's constant bias.

### Experimental synthesizable Boolean RTL

The optional `glyph-rtl` compiler emits synthesizable SystemVerilog for
pure Boolean products and ordered next-state functions, including nested
products and acyclic function calls. It independently derives a canonical
source Boolean reference; Yosys can prove combinational equivalence and
synchronous load/base and equal-prestate induction, including after generic
gate synthesis. See [RTL quickstart and proof limits](docs/research/verified-rtl-quickstart.md).
Normal Glyph/Rust generation is unchanged.
