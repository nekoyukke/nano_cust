# nano_cust 言語仕様

## 1. 概要

nano_cust は Scratch 3（`.sb3`）へコンパイルする静的型付き言語です。ソースファイルのトップレベルには `class`、`sprite`、`import` を記述できます。`sprite Main` の `main` 関数が、Scratch の緑の旗を押したときの開始点です。

この文書は、現在のコンパイラで利用できる構文を説明します。

## 2. コンパイル

```powershell
python main.py program.nc
python main.py program.nc -o game.sb3
python main.py program.nc --check
```

- 出力先を省略すると、入力ファイルと同じ場所に `.sb3` を作ります。
- `--check` は出力を作らず、構文と型を検証します。
- エラー時は標準エラー出力に診断を表示し、終了コード `1` を返します。
- `--force-type` は Scratch の型変換を許可するための上級者向けオプションです。

## 3. 最小プログラム

```text
sprite Main {
    fn main() -> int {
        Move(10, 20);
        return 0;
    }
}
```

`Main` Sprite は必須です。関数の本体はすべての実行経路で `return` する必要があります。

## 4. 字句・コメント

- 識別子は英字、`_`、または日本語（ひらがな・カタカナ・漢字）で始まり、英数字、`_`、日本語を続けられます。
- 整数、小数、二重引用符で囲んだ文字列、`true` / `false` を使えます。
- `//` から行末までと、`/* ... */` の範囲はコメントです。
- 文の終わりには `;` を置きます。ブロックは `{` と `}` で囲みます。

```text
// プレイヤーの初期位置
let title: string = "nano_cust";
let score: int = 0;
```

## 5. 型と変数

| 表記 | 内容 | 初期値 |
| --- | --- | --- |
| `int` / `number` | Scratch の数値 | `0` |
| `string` | 文字列 | `""` |
| `boolean` | `true` / `false`、比較・論理演算の結果 | `false` |
| `list T` | 要素型 `T` を持つ可変リスト | 空リスト |
| `ClassName` | ユーザー定義クラスへの参照 | `0`（null 相当） |

変数と引数には型注釈が必要です。`int` は `number` の別名です。

```text
let score: int = 0;
let name: string = "Player";
let positions: list number;
let player: Player = new Player;
```

内部では null 相当のオブジェクト参照を `0` として表現します。現時点で `null` はソースのリテラルとしては使えないため、未初期化のオブジェクト参照を利用する前には必ず `new` で生成してください。

## 6. 式と代入

```text
let x: int = 1;
x = x + 2;
```

| 種類 | 演算子 |
| --- | --- |
| 単項 | `+x`, `-x`, `!x`（boolean の否定） |
| 算術 | `+`, `-`, `*`, `/`, `%` |
| 比較 | `<`, `<=`, `>`, `>=`, `==`, `!=` |
| 論理 | `&&`, `||` |
| 代入 | `=`, `+=`, `-=`, `*=`, `/=`, `%=` |

演算子の優先順位は、呼び出し・添字・メンバー参照、単項、乗除算、加減算、比較、等価比較、`&&`、`||`、代入の順です。算術演算は数値型、論理演算は boolean 型に適用します。代入先にできるのは変数、リスト要素、オブジェクトのフィールドです。複合代入は数値型どうしに使え、`+=` は文字列の連結にも使えます。代入（複合代入を含む）は式としても使え、その値は代入後の値です。boolean 型の変数や関数の戻り値も、そのまま `if` / `while` の条件に使えます。

`&&` と `||` は短絡評価です。左辺で結果が決まる場合（`false && ...`、`true || ...`）、右辺は評価されません。関数呼び出しなどの副作用も起きないため、`i < xs.length() && xs[i] > 0` のようなガード条件が書けます。

## 7. 制御構文

```text
if score >= 100 {
    score = 0;
} elif score >= 50 {
    score = score + 1;
} else {
    score = score + 2;
}

while score < 10 && score != 5 {
    score = score + 1;
}
```

`if` と `while` の条件には boolean 型の式が必要です。各分岐とループ本体には、単一文またはブロックを置けます。`while` の条件は反復のたびに再評価されます。条件の中の関数呼び出しも毎回呼ばれます。

### リストの反復

```text
for value in values {
    Move(value, 0);
}
```

`for` の右辺は `list T` でなければなりません。名前付きリストのほか、ネストしたリストの要素や、リストを返す関数の呼び出しも右辺に書けます。反復変数の型は要素型 `T` です。反復回数はループ開始時のリスト長で決まるため、ループ中に要素を追加しても、その追加分は同じループでは処理されません。

## 8. 関数

```text
fn add(left: int, right: int) -> int {
    return left + right;
}
```

- 引数と戻り値には型注釈が必要です。
- 呼び出し時の引数の個数と型は宣言に一致させます。
- 同じ Sprite 内の関数は前方参照と再帰呼び出しをサポートします。再帰呼び出しでは、ローカル変数とローカルリスト・リスト引数の中身が呼び出しごとに保持されます。
- 別 Sprite の関数は `SpriteName.functionName(...)` の形で同期呼び出しできます。リスト引数も渡せ、相手側での変更は呼び出し元に反映されます。リストの戻り値も受け取れます。ただしネストしたリストは外側のレベルだけが転送され、内側の要素（ハンドル）は相手 Sprite のものとして解釈できないため、Sprite 間では平らなリストを使ってください。
- `return` の後の文は到達不能として生成されません。名前解決と型検査は行われるため、未定義名などのエラーは通常通り報告されます。

Scratch のカスタムブロックには戻り値がないため、コンパイラは内部のスタックと戻り値領域を使って関数呼び出しを実現します。

## 9. リスト

```text
let values: list int;
values.push(10);
values[0] = 20;
let last: int = values.pop();
let count: int = values.length();
```

| 操作 | 説明 |
| --- | --- |
| `values[index]` | 要素を読む |
| `values[index] = value` | 要素を書き換える |
| `values.push(value)` | 末尾に要素を追加する |
| `values.pop()` | 末尾の要素を取り出して削除する |
| `values.length()` | 現在の要素数を返す |
| `values.insert(index, value)` | `index` の位置に要素を挿入する |
| `values.remove(index)` | `index` の要素を削除する |
| `values.contains(value)` | 要素を含むか（`boolean`） |
| `values.indexOf(value)` | 要素の添字。なければ `-1` |
| `values.clear()` | 全要素を削除する |

添字は **0 始まり**です。Scratch のリストは 1 始まりですが、コンパイラが変換します。範囲外アクセスと空リストへの `pop()` は避けてください。

リストは値として扱えます。関数の引数に渡したリストをさらに別の関数へ渡すこと、リスト変数への代入（`zs = ys;`、要素がコピーされます）、初期値としてのリスト（`let ys: list int = make();`）、リストを返す関数の戻り値をそのまま引数に渡すことが可能です。引数として渡したリストへの変更は、呼び出し元にも反映されます。

ネストしたリストも使えます。`xss.push(xs);` のあと `xss[0][1]`、`xss[0].length()`、`xss[0][1] = 42;`、`for inner in xss { inner.length(); }` のように操作できます。ただし、同じリストを複数の場所から参照している場合（別名関係）、一方の変更がもう一方から見えるタイミングは保証されません。

## 10. クラスとオブジェクト

```text
class Counter {
    let value: int;

    fn increment() -> int {
        value = value + 1;
        return value;
    }
}

sprite Main {
    fn main() -> int {
        let counter: Counter = new Counter;
        return counter.increment();
    }
}
```

- `new ClassName` でオブジェクトを生成します。
- フィールドは `object.field` で読み書きします。フィールドに初期値（`let value: int = 42;`）を書くと、`new` のたびに宣言順に評価されて設定されます。初期値式では、同じオブジェクトの他のフィールド（宣言順で先のものは初期化済み、後のものはデフォルト値）、`this`、自クラスのメソッド呼び出し、組み込み関数、別のオブジェクトの生成が使えます。Sprite の関数や Sprite フィールドはクラス本体のスコープにないため、初期値式からは参照できません（未定義名エラーになります）。
- メソッドは `object.method(...)` で呼び出します。メソッド本体ではフィールド名を直接参照できます。`this` で自分自身を参照できるので、`return this;` としてメソッドチェーンも書けます。
- フィールドの値は Scratch のリストに保存されます。

継承、コンストラクタ、アクセス修飾子、GC はありません。クラスのリスト型フィールドも未対応です。

## 11. Sprite と Scratch の組み込み関数

各 `sprite Name { ... }` は、出力 `.sb3` の 1 つの Sprite になります。`Main.main` には緑の旗イベントが付与されます。

Sprite にはフィールド（`let`）を持たせられます。フィールドはその Sprite の全関数から名前で参照でき、ゲームの状態を保持するのに使えます。初期値は緑の旗を押したときに、`main` の開始前に設定されます（他 Sprite のフィールドも同様です）。初期値式では同じ Sprite の関数や他のフィールドも参照できます。ローカル変数や引数が同名の場合は、そちらが優先されます。

```text
sprite Main {
    let counter: int = 5;
    let scores: list int = 0..3;

    fn bump() -> int {
        counter += 1;
        return counter;
    }

    fn main() -> int {
        return bump();
    }
}
```

| 関数 | 引数 | Scratch での動作 |
| --- | --- | --- |
| `Move(x, y)` | `number, number` | 指定座標へ移動 |
| `MoveSteps(steps)` | `number` | 指定歩数だけ動く |
| `TurnRight(degrees)` | `number` | 右に回す |
| `TurnLeft(degrees)` | `number` | 左に回す |
| `SetDirection(direction)` | `number` | 向きを設定 |
| `PenDown()` | なし | ペンを下ろす |
| `PenUp()` | なし | ペンを上げる |
| `PenColor(color)` | `string` | ペンの色を設定 |
| `PenSize(size)` | `number` | ペンの太さを設定 |
| `ClearPen()` | なし | ペンの描画を消す |
| `KeyPressed(key)` | `string` | 指定キーが押されているか（`boolean`） |
| `MousePressed()` | なし | マウスボタンが押されているか（`boolean`） |
| `MouseX()` | なし | マウスポインタの X 座標 |
| `MouseY()` | なし | マウスポインタの Y 座標 |
| `Sin(degrees)` | `number` | 指定角度の正弦 |
| `Cos(degrees)` | `number` | 指定角度の余弦 |
| `Tan(degrees)` | `number` | 指定角度の正接 |
| `Asin(value)` / `Acos(value)` / `Atan(value)` | `number` | 逆三角関数（結果は度数法） |
| `Abs(value)` | `number` | 絶対値 |
| `Floor(value)` / `Ceil(value)` | `number` | 切り捨て／切り上げ |
| `Round(value)` | `number` | 四捨五入 |
| `Sqrt(value)` | `number` | 平方根 |
| `Ln(value)` / `Log(value)` | `number` | 自然対数／常用対数 |
| `Exp(value)` / `Exp10(value)` | `number` | `e^value` / `10^value` |
| `Random(min, max)` | `number, number` | 範囲内の乱数 |
| `Join(left, right)` | `string, string` | 文字列を連結 |
| `ToString(value)` | `number` | 数値を文字列へ変換（`Say(ToString(score))` のように使う） |
| `ToNumber(text)` | `string` | 文字列を数値へ変換 |
| `LetterOf(index, text)` | `number, string` | 指定位置の1文字（Scratchと同じ1始まり） |
| `TextLength(text)` | `string` | 文字列の長さ |
| `Contains(text, part)` | `string, string` | 部分文字列を含むか（`boolean`） |

ペン関数を使うと、出力プロジェクトには Pen 拡張が自動的に追加されます。

入力は毎フレーム、またはループ内で読むのが基本です。例えば次のように書けます。

```text
if KeyPressed("ArrowRight") { Move(MouseX(), MouseY()); }
```

三角関数と逆三角関数の角度はラジアンではなく、Scratchと同じ**度数法**です。例えば `Sin(30)` は `0.5` になります。通常の数値演算は演算子 `+`、`-`、`*`、`/`、`%`、比較は `==`、`!=`、`<`、`<=`、`>`、`>=`、論理演算は `&&`、`||` を使用します。

## 12. 最適化アノテーション

関数の直前に `@name` を置けます。複数指定も可能です。

```text
@inline
@pure
fn twice(value: number) -> number { return value * 2; }
```

| アノテーション | 用途 |
| --- | --- |
| `@inline` | 直線的で末尾 return の関数を呼び出し位置へ展開 |
| `@leaf` | 組み込み関数以外を呼ばない関数の明示（通常は自動判定されるため不要）。呼び出し時のフレームを省略 |
| `@pure` | 外部状態を変更しない関数。戻り値を使わない呼び出しを削除 |
| `@warp` | 「再描画せずに実行」を明示する（デフォルトでも有効） |
| `@unwarp` | 「再描画せずに実行」を外す |
| `@noyield` | その関数内のループへの自動譲歩（Wait(0)）を無効化する。**危険**：下記参照 |

関数はデフォルトで Scratch の「再描画せずに実行」（warp）が有効です。計算中心の関数はこれで高速に実行され、1 回のループ実行が 256 回を超えた場合だけ自動で 1 フレーム譲るため、画面が固まり続けることはありません。短いループを何度も呼ぶ場合（描画の列ごとの計算など）は譲歩が描画途中に割り込まないよう、カウンタはループに入るたびにリセットされます。

`@noyield` を付けた関数では、この自動譲歩が一切入りません（`while` / `for` / `save` 内部など譲歩が入る全箇所）。1 フレーム分の描画のように「途中で再描画されると半分描いた画面が見えてちらつく」処理に使うためのものです。ただし**危険なアノテーション**です：無限ループや重い処理に付けると、画面が更新されないまま固まります。必ず短時間で終わることが保証できる関数にだけ付けてください。`@unwarp` は毎回再描画するので譲歩自体が無く、併用しても意味がないためエラーになります。なお `@noyield` はその関数内のループにだけ効き、呼び出し先の関数には伝播しません。描画経路で呼ばれる関数には個別に付ける必要があります。

呼び出しのフレーム（戻り値スタックへの保存）は、再帰・相互再帰で呼び出し元へ再入しうる場合にだけ生成されます。他のユーザー関数を呼ばない関数は `@leaf` を書かなくても自動で判定され、通常の呼び出しでもフレームは省略されます。`@inline` の呼び出しもフレームを持ちません。

生成ブロック数を減らすため、メソッドの `this` とフィールドアドレスは、必要な場合だけ隠し引数（`__nc_this__` / `__nc_addr__`）としてカスタムブロックに渡されます。クラスが1つだけのプログラムではオブジェクトのアドレステーブルも生成されません。また、呼び出し箇所が1つだけの小さい直線的関数は `@inline` がなくても自動で展開され、`@unwarp` の `main` は緑の旗スクリプトに直接展開されます。生成される `.sb3` は通常のブロック形式のままで、Scratch GUI で開いて編集できます。

一方、毎フレーム入力を読んで動くゲームループのような関数は、`@unwarp` を付けてください。warp のままでは 1 フレームに何百回もループが回ってしまいます。

```text
@unwarp
fn main() -> int {
    while true {
        if KeyPressed("ArrowRight") { MoveSteps(5); }
    }
    return 0;
}
```

## 13. 待機・見た目・追加の動き・タイマー

| 関数 | 動作 |
| --- | --- |
| `Wait(seconds)` | 指定秒数待機 |
| `Say(text)` / `SayFor(text, seconds)` | 吹き出しを表示 |
| `Think(text)` / `ThinkFor(text, seconds)` | 考え中の吹き出しを表示 |
| `Show()` / `Hide()` | スプライトを表示／非表示 |
| `NextCostume()` | 次のコスチュームへ切替 |
| `SetSize(size)` / `ChangeSize(delta)` | 大きさを変更 |
| `ClearEffects()` | 見た目エフェクトを消去 |
| `SetX(x)` / `SetY(y)` | X / Y 座標を設定 |
| `ChangeX(dx)` / `ChangeY(dy)` | X / Y 座標を相対移動 |
| `GlideTo(seconds, x, y)` | 指定座標へ滑らかに移動 |
| `ResetTimer()` / `Timer()` | Scratchタイマーをリセット／取得 |

## 14. 数値範囲

`start..end` は終端を含まない数値範囲です。`for` と組み合わせると、リストを確保せずカウンタループへ直接変換されます。

```text
for i in 1..10 {
    // i は 1 から 9
}
```

数値リストの初期値にも使えます。`let values: list int = 0..10;` は `0` から `9` を持つリストを作ります。リストを空にするには `values.clear();` を使います。

## 15. `save` と `unsave`

```text
save object;
unsave object;
```

これらはオブジェクト参照を内部の保持登録から外す／登録する低レベル操作です。オブジェクトの解放や自動寿命管理は行いません。通常のプログラムでは使用不要です。

## 16. import

```text
import "../engine/engine.nc";
```

- `import "path.nc";` はトップレベルにだけ書けます。パスは import するファイルのあるディレクトリからの相対パスです。
- import は名前空間を持つモジュールではなく、単純なマージです。import 先のトップレベルの `class` / `sprite` 宣言が、import の位置にそのまま差し込まれ、名前はすべて同じ名前空間に入ります。
- 同名の `sprite` 宣言は 1 つに統合されます（フィールドと関数が連結されます）。これにより、ライブラリ側がゲーム側の `sprite Main` にフィールドや関数を追加できます。同名の `class` や、統合後の同名フィールド・関数は重複宣言エラーになります。
- 同じファイルを複数回 import しても（菱形 import を含む）読み込まれるのは 1 回だけです。循環 import はエラーになり、循環の経路が表示されます。import 先が存在しない場合もエラーになります。
- 制約: import 先ファイル内のエラー位置は、そのファイルの行・列で表示されますが、ソースの抜粋表示はメインのファイル基準になるため、ずれる場合があります。

## 17. 音

音楽（Scratch の音楽拡張ブロック）と、wav ファイルの再生の両方があります。
音楽ブロックを使うと、生成プロジェクトに音楽拡張が自動で有効化されます
（ペン拡張と同じ仕組みです）。

| 関数 | 引数 | Scratch での動作 |
| --- | --- | --- |
| `PlayNote(note, beats)` | `number, number` | ノートを拍数だけ鳴らす。note は MIDI ノート番号（60 が中央のド）。鳴らし終わるまで待つ |
| `PlayDrum(drum, beats)` | `number, number` | ドラムを拍数だけ鳴らす |
| `Rest(beats)` | `number` | 拍数だけ休む |
| `SetInstrument(n)` | `number` | 楽器を設定 |
| `SetTempo(bpm)` / `ChangeTempo(delta)` | `number` | テンポを設定／変更 |
| `Tempo()` | なし | 現在のテンポ |
| `PlaySound(pathOrName)` | `string` | 音を鳴らす（待たない） |
| `PlaySoundWait(pathOrName)` | `string` | 鳴らし終わるまで待つ |
| `StopSounds()` | なし | すべての音を止める |
| `SetVolume(percent)` / `ChangeVolume(delta)` | `number` | 音量を設定／変更（0〜100） |
| `Volume()` | なし | 現在の音量 |

```text
SetTempo(120);
SetInstrument(1);
PlayNote(60, 1);
PlayNote(64, 1);
PlayNote(67, 2);
```

### wav ファイルの埋め込み

`PlaySound("sounds/shot.wav")` のように、`.wav` で終わる文字列リテラルを
書くと、コンパイラがそのファイルを読み込んで `.sb3` に音声アセットとして
埋め込みます。パスは**メインのソースファイルのあるディレクトリからの
相対パス**です。音の名前はファイル名の語幹（`sounds/shot.wav` なら
`shot`）になり、埋め込んだ後は `PlaySound("shot")` や、変数に `"shot"` を
入れて鳴らすこともできます。

- 同じファイルを何回書いても埋め込みは 1 回だけです。語幹が同じ別ファイル
  （`a/shot.wav` と `b/shot.wav`）は名前が衝突するのでエラーになります。
- ファイルが存在しない、または wav として読めない場合はコンパイルエラーに
  なります（`--check` でも確認されます）。
- リテラルがプログラムのどこかにあれば埋め込まれます。呼ばれない関数に
  宣言として書いておき、実際の再生は名前で行う、という使い方ができます。
- 対応形式は wav のみです（mp3 は未対応）。

## 18. 現在の制約

- トップレベルに置けるのは `class`、`sprite`、`import` だけです。
- `null` / `none` は予約されていますが、ソースのリテラルとしては未実装です。
- クラスのリスト型フィールド、継承、コンストラクタ、GC は未実装です。
- 再帰呼び出しではローカル変数・ローカルリスト・リスト引数の中身が保持されますが、Sprite フィールドは共有されます。特に数値などの Sprite フィールドは、再帰呼び出しから戻ると呼び出し前の値に巻き戻ります（フレーム保存の副作用）。Sprite フィールドのリストやオブジェクトのフィールドは巻き戻りません。
