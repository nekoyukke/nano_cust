# nano_cust game engine

`engine.nc` は nano_cust 用の単一ファイル・ゲームエンジンです。
`import` して使うだけで、エンティティ・入力・2D 物理・タイルマップ・
レイキャスト 3D・パーティクル・HUD テキストが使えます。

## 最小例

```text
import "../engine/engine.nc";

sprite Main {
    let x: number = 0;

    @unwarp
    fn main() -> int {
        eng_init();
        while true {
            eng_frame_begin();
            if eng_key_down("right arrow") { x += 4; }
            if eng_key_down("left arrow") { x -= 4; }
            eng_clear("#87b5d6");
            eng_rect(x, 0, 40, 40, "#d63a2f");
            eng_text(-230, 172, 3, "#ffffff", "HELLO");
        }
        return 0;
    }
}
```

エンジンは `sprite Main` への部分宣言としてマージされます
（同名 sprite の統合）。エンジンのフィールド・関数はすべて
`eng_` 接頭辞を持つので、ゲーム側の名前と衝突しにくい作りです。
座標系は Scratch と同じ（x 右、y 上、画面 480x360、中心が原点）。
物理量は「1 フレームあたり」の単位が基本です。

## API 一覧

### コア
| 関数 | 説明 |
| --- | --- |
| `eng_init()` | 初期化（最初に 1 回） |
| `eng_frame_begin()` | 毎フレーム最初に呼ぶ。入力・dt・画面揺れ更新 |
| `eng_frame()` / `eng_dt()` / `eng_time()` | フレーム数 / 前フレームとの秒差 / 経過秒 |
| `eng_shake(amount)` | 画面揺れ（描画全体にオフセット、自動減衰） |

### 数学・乱数
`eng_clamp(v, lo, hi)` / `eng_lerp(a, b, t)` / `eng_sign(v)` /
`eng_approach(v, target, step)` / `eng_dist(x1, y1, x2, y2)` /
`eng_angle_norm(a)` / `eng_rand(lo, hi)` / `eng_rand_int(lo, hi)` /
`eng_chance(p)`

### 入力
| 関数 | 説明 |
| --- | --- |
| `eng_key_down(name)` | 押されている間 true |
| `eng_key_pressed(name)` | 押した瞬間のフレームだけ true |
| `eng_key_released(name)` | 離した瞬間のフレームだけ true |
| `eng_watch_key(name)` | 監視対象キーを追加（pressed/released 用） |
| `eng_mouse_x()` / `eng_mouse_y()` | マウス座標 |
| `eng_mouse_down()` / `eng_mouse_clicked()` | 押下中 / クリックした瞬間 |

キー名は Scratch 形式（`"w"`, `"space"`, `"left arrow"`, `"shift"` など）。
主要キーは最初から監視対象です。

### 2D 描画（画面座標）
`eng_clear(color)` / `eng_line(x1, y1, x2, y2, color, size)` /
`eng_rect(x, y, w, h, color)`（中心指定）/
`eng_rect_outline(x, y, w, h, color, size)` / `eng_circle(x, y, r, color)`

### カメラ・ワールド描画
`eng_cam_set(x, y)` / `eng_cam_follow(tx, ty, k)` /
`eng_wline(...)` / `eng_wrect(x, y, w, h, color)` / `eng_wcircle(x, y, r, color)`
（`w` 付きはカメラ座標系）

### タイルマップ
文字列の行優先マップ（`'0'` が空、それ以外がタイル種別）。

| 関数 | 説明 |
| --- | --- |
| `eng_map_set(s, w, h, tile)` | マップ設定（tile は 1 マスの px） |
| `eng_map_color(type, color)` | 種別ごとの色 |
| `eng_map_tile_at(gx, gy)` | タイル種別（範囲外は 1） |
| `eng_map_solid_px(x, y)` | ワールド座標が壁か |
| `eng_map_draw()` | カメラ範囲内を描画 |

タイル `(gx, gy)` は x: `[gx*tile, (gx+1)*tile)`、
y: `[(h-1-gy)*tile, (h-gy)*tile)` を占めます（y 上向き）。

### 物理・衝突
| 関数 | 説明 |
| --- | --- |
| `eng_overlap(ax, ay, aw, ah, bx, by, bw, bh)` | AABB 同士の重なり（中心指定） |
| `eng_move_collide(x, y, hw, hh, dx, dy)` | タイルマップへの軸分離移動。結果は `eng_mx` / `eng_my`、衝突は `eng_hit_x` / `eng_hit_y` / `eng_on_ground` |

### エンティティ
| 関数 | 説明 |
| --- | --- |
| `eng_ent_spawn(type, x, y, vx, vy, hp, grav)` | 生成して id を返す（死んだスロット再利用） |
| `eng_ent_kill(id)` / `eng_ent_clear()` | 削除 / 全削除 |
| `eng_ent_slots()` | スロット数（走査用） |
| `eng_ent_is_alive(id)` / `eng_ent_get_type(id)` | 生存 / 種別 |
| `eng_ent_get_x/y/vx/vy/hp(id)` | 取得 |
| `eng_ent_set_pos(id, x, y)` / `eng_ent_set_vel(id, vx, vy)` | 設定 |
| `eng_ent_damage(id, dmg)` | hp を減らし、0 以下で死亡 |
| `eng_ent_count(type)` | 生存数（type < 0 で全部） |
| `eng_ent_update()` | 全エンティティを速度＋重力で進める |

コールバックが無い言語なので、更新・描画は
`for i in 0..eng_ent_slots() { if eng_ent_is_alive(i) { ... } }`
の形でゲーム側が走査します。

### パーティクル
`eng_part_spawn(x, y, n, speed, life, color, size)` /
`eng_part_update(grav)` / `eng_part_draw2d()`（カメラ座標）/
`eng_part_draw3d(px, py, ang)`（3D 空間の点を投影）

### レイキャスト 3D
| 関数 | 説明 |
| --- | --- |
| `eng_ray_map_set(s, w, h)` | 文字列マップ設定（1 マス = 1 単位） |
| `eng_ray_palette(type, near, side, far)` | 壁種別ごとの色（近/側面/遠） |
| `eng_ray_sky(sky1, sky2, sky3, floor1, floor2, floor3)` | 天井・床のグラデーション色 |
| `eng_ray_cast(px, py, ang)` | DDA レイキャスト。距離を返し `eng_ray_hit_type` / `eng_ray_hit_side` / `eng_ray_hit_u` を設定 |
| `eng_ray_render(px, py, ang, cols, fov)` | 画面全体を描画（cols が解像度。描画経路は `@noyield` なので 160 でも描画途中に譲歩が入らずちらつかない。重い場合は下げる） |
| `eng_ray_pitch_set(pitch)` / `eng_ray_pitch_get()` | 水平線の画面 Y オフセット px（正で水平線が上がる＝下向き、負で上向き。±90 にクランプ）。壁・天井床・ビルボード・3D パーティクルに反映。既定 0。引数ではなくフィールドで持つので既存の描画呼び出しはそのまま使える |
| `eng_ray_billboard(x, y, px, py, ang, scale, body, head)` | z バッファ付きビルボード。scale は距離 1 での画面高さ px |
| `eng_ray_solid(x, y)` | マップ座標が壁か |
| `eng_ray_try_move(px, py, dx, dy, radius)` | 壁ずり移動。結果は `eng_mx` / `eng_my` |
| `eng_ray_minimap(px, py, ang, ox, oy, scale)` | ミニマップ描画 |

角度は度数法で、0 度が +x 方向、反時計回りが正です。

### 音
| 関数 | 説明 |
| --- | --- |
| `eng_note(note, beats)` | ノート再生（MIDI 番号、60 が中央のド。鳴り終わるまで待つ） |
| `eng_drum(drum, beats)` / `eng_rest(beats)` | ドラム / 休符 |
| `eng_instrument(n)` / `eng_tempo(bpm)` | 楽器 / テンポ設定 |
| `eng_sfx(name)` / `eng_sfx_wait(name)` | 埋め込み wav を名前で再生（待たない / 待つ） |
| `eng_volume(percent)` / `eng_stop_sounds()` | 音量設定 / 全停止 |

wav はゲーム側で `PlaySound("sounds/shot.wav")` のようにリテラルで
書くと `.sb3` に埋め込まれ、語幹（`shot`）が音の名前になります。
`eng_sfx("shot")` のように名前で鳴らす場合は、リテラルをどこか
（呼ばれない宣言用関数でも可）に書いて埋め込んでおいてください。
パスはメインの `.nc` ファイル基準です。

### テキスト
`eng_text(x, y, size, color, text)` — 3x5 ピクセルフォント。
大文字・数字・記号のみ（小文字は空白扱い）。左上座標指定。
読みやすさのため `size` は 2 以上を推奨（高さ10px）。
`eng_text_width(text, size)` で幅が取れます。

## デモ

- `examples/fps_demo.nc` — レイキャスト FPS（敵 8 体、射撃、リロード、
  ミニマップ、パーティクル、画面揺れ、効果音）
- `examples/platformer_demo.nc` — 2D プラットフォーマー（重力・ジャンプ・
  コヨーテタイム、コイン、踏める敵、カメラ追従、ゴール）

デモの効果音 wav は生成物なので git には入っていません。clone 後は
先に生成してください。

```powershell
python examples/sounds/make_sounds.py
python main.py examples/fps_demo.nc -o fps_demo.sb3
python main.py examples/platformer_demo.nc -o platformer_demo.sb3
```

## 制限

- セーブデータは未対応。音は音楽ノートと wav 再生に対応（mp3 は未対応）。
- テキストは大文字・数字・記号のみ。日本語フォントは無い。
- エンティティにコールバックは無い（走査はゲーム側）。
- 描画はすべてペン。スプライトの見た目（コスチューム）は使わない。
- 物理は AABB とタイル衝突のみ（回転・摩擦モデルは簡易）。
