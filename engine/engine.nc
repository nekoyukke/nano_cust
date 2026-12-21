// nano_cust game engine (engine.nc)
//
// import して使う単一ファイルのゲームエンジン。
//   import "../engine/engine.nc";
//   sprite Main {
//       @unwarp
//       fn main() -> int {
//           eng_init();
//           while true {
//               eng_frame_begin();
//               // ゲームの更新と描画
//           }
//           return 0;
//       }
//   }
//
// エンジンは sprite Main への部分宣言としてマージされる（同名 sprite の
// 統合）。そのためエンジン関数は通常の関数として直接呼べ、Sprite 間
// broadcast のオーバーヘッドがない。エンジンのフィールド/関数はすべて
// eng_ 接頭辞を持つので、ゲーム側の名前と衝突しにくい。
//
// 座標系: Scratch と同じ（x 右、y 上、画面 480x360、中心が原点）。
// 物理量は「1 フレームあたり」の単位を基本とする（dt は eng_dt() で取得可）。

sprite Main {
    // ---- core ----
    let eng_ready: int = 0;
    let eng_frame_no: int = 0;
    let eng_dt_s: number = 0;
    let eng_last_t: number = 0;
    let eng_shake_amt: number = 0;
    let eng_shake_x: number = 0;
    let eng_shake_y: number = 0;

    // ---- input ----
    let eng_key_names: list string;
    let eng_key_now: list int;
    let eng_key_prev: list int;
    let eng_mouse_prev: int = 0;
    let eng_mouse_clicked_flag: int = 0;

    // ---- camera (2D) ----
    let eng_cam_x: number = 0;
    let eng_cam_y: number = 0;

    // ---- tilemap (2D) ----
    let eng_map_s: string = "";
    let eng_map_w: int = 0;
    let eng_map_h: int = 0;
    let eng_map_tile: number = 32;
    let eng_map_colors: list string;

    // ---- physics result ----
    let eng_mx: number = 0;
    let eng_my: number = 0;
    let eng_hit_x: int = 0;
    let eng_hit_y: int = 0;
    let eng_on_ground: int = 0;

    // ---- entities ----
    let eng_ent_type: list int;
    let eng_ent_x: list number;
    let eng_ent_y: list number;
    let eng_ent_vx: list number;
    let eng_ent_vy: list number;
    let eng_ent_hp: list number;
    let eng_ent_grav: list number;
    let eng_ent_alive: list int;

    // ---- particles ----
    let eng_part_x: list number;
    let eng_part_y: list number;
    let eng_part_vx: list number;
    let eng_part_vy: list number;
    let eng_part_life: list int;
    let eng_part_color: list string;
    let eng_part_size: list number;

    // ---- raycast (3D) ----
    let eng_ray_s: string = "";
    let eng_ray_w: int = 0;
    let eng_ray_h: int = 0;
    let eng_ray_cols: int = 0;
    let eng_ray_fov: number = 66;
    // 水平線の画面 Y オフセット（px）。正で水平線が上がる＝下を向く。
    // eng_ray_pitch_set() で設定（±90 にクランプ）。既定 0 は従来通り。
    let eng_ray_pitch: number = 0;
    let eng_zbuf: list number;
    let eng_ray_hit_type: int = 0;
    let eng_ray_hit_side: int = 0;
    let eng_ray_hit_u: number = 0;
    let eng_ray_pal_near: list string;
    let eng_ray_pal_side: list string;
    let eng_ray_pal_far: list string;
    let eng_ray_sky1: string = "#a8cdea";
    let eng_ray_sky2: string = "#87b5d6";
    let eng_ray_sky3: string = "#6d9cc4";
    let eng_ray_floor1: string = "#55483a";
    let eng_ray_floor2: string = "#453a2e";
    let eng_ray_floor3: string = "#33291f";

    // ---- text ----
    let eng_font_charset: string = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 .:/+-!?%'()<>=,_*";
    let eng_font: list int;

    // ================= core =================

    fn eng_init() -> int {
        if eng_ready == 1 { return 0; }
        eng_ready = 1;
        ResetTimer();
        eng_last_t = 0;
        eng_watch_key("w");
        eng_watch_key("a");
        eng_watch_key("s");
        eng_watch_key("d");
        eng_watch_key("q");
        eng_watch_key("e");
        eng_watch_key("r");
        eng_watch_key("f");
        eng_watch_key("z");
        eng_watch_key("x");
        eng_watch_key("c");
        eng_watch_key("v");
        eng_watch_key("space");
        eng_watch_key("shift");
        eng_watch_key("left arrow");
        eng_watch_key("right arrow");
        eng_watch_key("up arrow");
        eng_watch_key("down arrow");
        eng_watch_key("1");
        eng_watch_key("2");
        eng_watch_key("3");
        eng_watch_key("enter");
        // tilemap palette (type 0 = empty)
        eng_map_colors.push("#000000");
        eng_map_colors.push("#5a67b8");
        eng_map_colors.push("#c96a35");
        eng_map_colors.push("#2f9e6e");
        eng_map_colors.push("#b83a5a");
        eng_map_colors.push("#8a8a99");
        // raycast palette (index = wall type)
        eng_ray_palette(0, "#000000", "#000000", "#000000");
        eng_ray_palette(1, "#5a67b8", "#39406e", "#232946");
        eng_ray_palette(2, "#c96a35", "#8a4a26", "#5a2d1a");
        eng_ray_palette(3, "#2f9e6e", "#22664c", "#173d2e");
        eng_ray_palette(4, "#b83a5a", "#7e2740", "#4a1626");
        eng_ray_palette(5, "#c9b458", "#8a7a35", "#574d20");
        eng_font.push(11245);
        eng_font.push(27566);
        eng_font.push(14627);
        eng_font.push(27502);
        eng_font.push(31143);
        eng_font.push(31140);
        eng_font.push(14699);
        eng_font.push(23533);
        eng_font.push(29847);
        eng_font.push(4714);
        eng_font.push(23861);
        eng_font.push(18727);
        eng_font.push(24557);
        eng_font.push(23901);
        eng_font.push(11114);
        eng_font.push(27556);
        eng_font.push(11123);
        eng_font.push(27573);
        eng_font.push(14478);
        eng_font.push(29842);
        eng_font.push(23407);
        eng_font.push(23402);
        eng_font.push(23549);
        eng_font.push(23213);
        eng_font.push(23186);
        eng_font.push(29351);
        eng_font.push(31599);
        eng_font.push(11415);
        eng_font.push(25255);
        eng_font.push(25230);
        eng_font.push(23497);
        eng_font.push(31118);
        eng_font.push(14762);
        eng_font.push(29330);
        eng_font.push(10922);
        eng_font.push(10958);
        eng_font.push(0);
        eng_font.push(2);
        eng_font.push(1040);
        eng_font.push(4772);
        eng_font.push(1488);
        eng_font.push(448);
        eng_font.push(9346);
        eng_font.push(25251);
        eng_font.push(21157);
        eng_font.push(9216);
        eng_font.push(5265);
        eng_font.push(17556);
        eng_font.push(5393);
        eng_font.push(17492);
        eng_font.push(3640);
        eng_font.push(20);
        eng_font.push(7);
        eng_font.push(21824);
        PenUp();
        return 0;
    }

    // 毎フレーム最初に呼ぶ。入力更新・dt・画面揺れの減衰を行う。
    fn eng_frame_begin() -> int {
        eng_frame_no += 1;
        let t: number = Timer();
        eng_dt_s = t - eng_last_t;
        eng_last_t = t;
        if eng_dt_s < 0 { eng_dt_s = 0; }
        if eng_dt_s > 0.1 { eng_dt_s = 0.1; }
        for i in 0..eng_key_names.length() {
            eng_key_prev[i] = eng_key_now[i];
            if KeyPressed(eng_key_names[i]) {
                eng_key_now[i] = 1;
            } else {
                eng_key_now[i] = 0;
            }
        }
        eng_mouse_clicked_flag = 0;
        if MousePressed() {
            if eng_mouse_prev == 0 { eng_mouse_clicked_flag = 1; }
            eng_mouse_prev = 1;
        } else {
            eng_mouse_prev = 0;
        }
        if eng_shake_amt > 0.1 {
            eng_shake_x = Random(0 - 100, 100) / 100 * eng_shake_amt;
            eng_shake_y = Random(0 - 100, 100) / 100 * eng_shake_amt;
            eng_shake_amt = eng_shake_amt * 0.85;
        } else {
            eng_shake_amt = 0;
            eng_shake_x = 0;
            eng_shake_y = 0;
        }
        return 0;
    }

    fn eng_frame() -> int { return eng_frame_no; }
    fn eng_dt() -> number { return eng_dt_s; }
    fn eng_time() -> number { return Timer(); }
    fn eng_shake(amount: number) -> int {
        if amount > eng_shake_amt { eng_shake_amt = amount; }
        return 0;
    }

    // ================= math / random =================

    fn eng_clamp(v: number, lo: number, hi: number) -> number {
        if v < lo { return lo; }
        if v > hi { return hi; }
        return v;
    }
    fn eng_lerp(a: number, b: number, t: number) -> number {
        return a + (b - a) * t;
    }
    fn eng_sign(v: number) -> number {
        if v > 0 { return 1; }
        if v < 0 { return 0 - 1; }
        return 0;
    }
    fn eng_approach(v: number, target: number, step: number) -> number {
        if v < target {
            v += step;
            if v > target { v = target; }
        } else {
            v -= step;
            if v < target { v = target; }
        }
        return v;
    }
    fn eng_dist(x1: number, y1: number, x2: number, y2: number) -> number {
        let dx: number = x2 - x1;
        let dy: number = y2 - y1;
        return Sqrt(dx * dx + dy * dy);
    }
    @noyield
    fn eng_angle_norm(a: number) -> number {
        let r: number = a;
        while r > 180 { r -= 360; }
        while r < 0 - 180 { r += 360; }
        return r;
    }
    fn eng_rand(lo: number, hi: number) -> number {
        return Random(lo * 1000, hi * 1000) / 1000;
    }
    fn eng_rand_int(lo: int, hi: int) -> int {
        return Floor(Random(lo, hi + 1));
    }
    fn eng_chance(p: number) -> boolean {
        return Random(0, 1000) / 1000 < p;
    }

    // ================= input =================

    // 監視対象キーを追加する（eng_init の前後どちらでもよい）。
    fn eng_watch_key(name: string) -> int {
        if eng_key_names.indexOf(name) < 0 {
            eng_key_names.push(name);
            eng_key_now.push(0);
            eng_key_prev.push(0);
        }
        return 0;
    }
    fn eng_key_down(name: string) -> boolean {
        let i: int = eng_key_names.indexOf(name);
        if i < 0 { return KeyPressed(name); }
        return eng_key_now[i] == 1;
    }
    // 押した瞬間のフレームだけ true。監視対象キーでのみ有効。
    fn eng_key_pressed(name: string) -> boolean {
        let i: int = eng_key_names.indexOf(name);
        if i < 0 { return false; }
        return eng_key_now[i] == 1 && eng_key_prev[i] == 0;
    }
    fn eng_key_released(name: string) -> boolean {
        let i: int = eng_key_names.indexOf(name);
        if i < 0 { return false; }
        return eng_key_now[i] == 0 && eng_key_prev[i] == 1;
    }
    fn eng_mouse_x() -> number { return MouseX(); }
    fn eng_mouse_y() -> number { return MouseY(); }
    fn eng_mouse_down() -> boolean { return MousePressed(); }
    fn eng_mouse_clicked() -> boolean { return eng_mouse_clicked_flag == 1; }

    // ================= 2D drawing (screen coords) =================

    fn eng_clear(color: string) -> int {
        ClearPen();
        PenSize(360);
        PenColor(color);
        eng_line(0 - 240, 0, 240, 0, color, 360);
        return 0;
    }
    fn eng_line(x1: number, y1: number, x2: number, y2: number, color: string, size: number) -> int {
        PenSize(size);
        PenColor(color);
        PenUp();
        Move(x1 + eng_shake_x, y1 + eng_shake_y);
        PenDown();
        Move(x2 + eng_shake_x, y2 + eng_shake_y);
        PenUp();
        return 0;
    }
    // 中心 (x, y)、幅 w、高さ h の塗りつぶし矩形。
    fn eng_rect(x: number, y: number, w: number, h: number, color: string) -> int {
        eng_line(x - w / 2, y, x + w / 2, y, color, h);
        return 0;
    }
    fn eng_rect_outline(x: number, y: number, w: number, h: number, color: string, size: number) -> int {
        eng_line(x - w / 2, y + h / 2, x + w / 2, y + h / 2, color, size);
        eng_line(x - w / 2, y - h / 2, x + w / 2, y - h / 2, color, size);
        eng_line(x - w / 2, y - h / 2, x - w / 2, y + h / 2, color, size);
        eng_line(x + w / 2, y - h / 2, x + w / 2, y + h / 2, color, size);
        return 0;
    }
    fn eng_circle(x: number, y: number, r: number, color: string) -> int {
        let yy: number = 0 - r;
        while yy <= r {
            let half: number = Sqrt(r * r - yy * yy);
            eng_line(x - half, y + yy, x + half, y + yy, color, 4);
            yy += 4;
        }
        return 0;
    }

    // ================= camera + world drawing =================

    fn eng_cam_set(x: number, y: number) -> int {
        eng_cam_x = x;
        eng_cam_y = y;
        return 0;
    }
    fn eng_cam_follow(tx: number, ty: number, k: number) -> int {
        eng_cam_x = eng_lerp(eng_cam_x, tx, k);
        eng_cam_y = eng_lerp(eng_cam_y, ty, k);
        return 0;
    }
    fn eng_wline(x1: number, y1: number, x2: number, y2: number, color: string, size: number) -> int {
        eng_line(x1 - eng_cam_x, y1 - eng_cam_y, x2 - eng_cam_x, y2 - eng_cam_y, color, size);
        return 0;
    }
    fn eng_wrect(x: number, y: number, w: number, h: number, color: string) -> int {
        eng_rect(x - eng_cam_x, y - eng_cam_y, w, h, color);
        return 0;
    }
    fn eng_wcircle(x: number, y: number, r: number, color: string) -> int {
        eng_circle(x - eng_cam_x, y - eng_cam_y, r, color);
        return 0;
    }

    // ================= tilemap =================
    // 文字列の行優先マップ。'0' が空、それ以外がタイル種別（数字）。
    // タイル (gx, gy) は x: [gx*tile, (gx+1)*tile)、
    // y: [(h-1-gy)*tile, (h-gy)*tile) を占める（y 上向き）。

    fn eng_map_set(s: string, w: int, h: int, tile: number) -> int {
        eng_map_s = s;
        eng_map_w = w;
        eng_map_h = h;
        eng_map_tile = tile;
        return 0;
    }
    fn eng_map_color(type: int, color: string) -> int {
        while eng_map_colors.length() <= type {
            eng_map_colors.push("#ff00ff");
        }
        eng_map_colors[type] = color;
        return 0;
    }
    fn eng_map_tile_at(gx: int, gy: int) -> int {
        if gx < 0 || gy < 0 || gx >= eng_map_w || gy >= eng_map_h { return 1; }
        return ToNumber(LetterOf(gy * eng_map_w + gx + 1, eng_map_s));
    }
    fn eng_map_solid_px(x: number, y: number) -> boolean {
        let gx: int = Floor(x / eng_map_tile);
        let gy: int = eng_map_h - 1 - Floor(y / eng_map_tile);
        return eng_map_tile_at(gx, gy) != 0;
    }
    fn eng_map_draw() -> int {
        let gx0: int = Floor((eng_cam_x - 240) / eng_map_tile);
        let gx1: int = Floor((eng_cam_x + 240) / eng_map_tile);
        let gy_top: int = eng_map_h - 1 - Floor((eng_cam_y + 180) / eng_map_tile);
        let gy_bot: int = eng_map_h - 1 - Floor((eng_cam_y - 180) / eng_map_tile);
        if gx0 < 0 { gx0 = 0; }
        if gy_top < 0 { gy_top = 0; }
        if gx1 >= eng_map_w { gx1 = eng_map_w - 1; }
        if gy_bot >= eng_map_h { gy_bot = eng_map_h - 1; }
        for gy in gy_top..gy_bot + 1 {
            for gx in gx0..gx1 + 1 {
                let t: int = eng_map_tile_at(gx, gy);
                if t != 0 {
                    let cx: number = gx * eng_map_tile + eng_map_tile / 2;
                    let cy: number = (eng_map_h - 1 - gy) * eng_map_tile + eng_map_tile / 2;
                    let color: string = "#ff00ff";
                    if t < eng_map_colors.length() { color = eng_map_colors[t]; }
                    eng_wrect(cx, cy, eng_map_tile, eng_map_tile, color);
                    eng_wrect(cx, cy + eng_map_tile / 2 - 3, eng_map_tile, 6, "#ffffff");
                }
            }
        }
        return 0;
    }

    // ================= physics / collision =================

    // 中心座標・幅高さの AABB 同士が重なっているか。
    fn eng_overlap(ax: number, ay: number, aw: number, ah: number,
                   bx: number, by: number, bw: number, bh: number) -> boolean {
        return Abs(ax - bx) * 2 < aw + bw && Abs(ay - by) * 2 < ah + bh;
    }

    // タイルマップに対して軸分離で移動する。結果は eng_mx / eng_my、
    // 衝突フラグは eng_hit_x / eng_hit_y / eng_on_ground に入る。
    fn eng_move_collide(x: number, y: number, hw: number, hh: number,
                        dx: number, dy: number) -> int {
        eng_hit_x = 0;
        eng_hit_y = 0;
        eng_on_ground = 0;
        let nx: number = x + dx;
        if eng_map_solid_px(nx + hw, y + hh - 1) || eng_map_solid_px(nx + hw, y - hh + 1) ||
           eng_map_solid_px(nx - hw, y + hh - 1) || eng_map_solid_px(nx - hw, y - hh + 1) {
            eng_hit_x = 1;
            nx = x;
        }
        let ny: number = y + dy;
        if eng_map_solid_px(nx + hw - 1, ny + hh) || eng_map_solid_px(nx - hw + 1, ny + hh) ||
           eng_map_solid_px(nx + hw - 1, ny - hh) || eng_map_solid_px(nx - hw + 1, ny - hh) {
            eng_hit_y = 1;
            if dy < 0 { eng_on_ground = 1; }
            ny = y;
        }
        eng_mx = nx;
        eng_my = ny;
        return 0;
    }

    // ================= entities =================

    fn eng_ent_spawn(type: int, x: number, y: number, vx: number, vy: number,
                     hp: number, grav: number) -> int {
        for i in 0..eng_ent_type.length() {
            if eng_ent_alive[i] == 0 {
                eng_ent_type[i] = type;
                eng_ent_x[i] = x;
                eng_ent_y[i] = y;
                eng_ent_vx[i] = vx;
                eng_ent_vy[i] = vy;
                eng_ent_hp[i] = hp;
                eng_ent_grav[i] = grav;
                eng_ent_alive[i] = 1;
                return i;
            }
        }
        eng_ent_type.push(type);
        eng_ent_x.push(x);
        eng_ent_y.push(y);
        eng_ent_vx.push(vx);
        eng_ent_vy.push(vy);
        eng_ent_hp.push(hp);
        eng_ent_grav.push(grav);
        eng_ent_alive.push(1);
        return eng_ent_type.length() - 1;
    }
    fn eng_ent_kill(id: int) -> int {
        if id >= 0 && id < eng_ent_alive.length() { eng_ent_alive[id] = 0; }
        return 0;
    }
    fn eng_ent_clear() -> int {
        for i in 0..eng_ent_alive.length() { eng_ent_alive[i] = 0; }
        return 0;
    }
    fn eng_ent_slots() -> int { return eng_ent_type.length(); }
    fn eng_ent_is_alive(id: int) -> boolean {
        return id >= 0 && id < eng_ent_alive.length() && eng_ent_alive[id] == 1;
    }
    fn eng_ent_get_type(id: int) -> int { return eng_ent_type[id]; }
    fn eng_ent_get_x(id: int) -> number { return eng_ent_x[id]; }
    fn eng_ent_get_y(id: int) -> number { return eng_ent_y[id]; }
    fn eng_ent_get_vx(id: int) -> number { return eng_ent_vx[id]; }
    fn eng_ent_get_vy(id: int) -> number { return eng_ent_vy[id]; }
    fn eng_ent_get_hp(id: int) -> number { return eng_ent_hp[id]; }
    fn eng_ent_set_pos(id: int, x: number, y: number) -> int {
        eng_ent_x[id] = x;
        eng_ent_y[id] = y;
        return 0;
    }
    fn eng_ent_set_vel(id: int, vx: number, vy: number) -> int {
        eng_ent_vx[id] = vx;
        eng_ent_vy[id] = vy;
        return 0;
    }
    fn eng_ent_damage(id: int, dmg: number) -> int {
        eng_ent_hp[id] -= dmg;
        if eng_ent_hp[id] <= 0 { eng_ent_alive[id] = 0; }
        return 0;
    }
    fn eng_ent_count(type: int) -> int {
        let n: int = 0;
        for i in 0..eng_ent_type.length() {
            if eng_ent_alive[i] == 1 && (type < 0 || eng_ent_type[i] == type) {
                n += 1;
            }
        }
        return n;
    }
    // 全エンティティを速度で進める（重力は各エンティティの grav を vy に加算）。
    fn eng_ent_update() -> int {
        for i in 0..eng_ent_type.length() {
            if eng_ent_alive[i] == 1 {
                eng_ent_vy[i] += eng_ent_grav[i];
                eng_ent_x[i] += eng_ent_vx[i];
                eng_ent_y[i] += eng_ent_vy[i];
            }
        }
        return 0;
    }

    // ================= particles =================

    fn eng_part_spawn(x: number, y: number, n: int, speed: number,
                      life: int, color: string, size: number) -> int {
        for k in 0..n {
            let a: number = Random(0, 360);
            let sp: number = eng_rand(0.2, 1) * speed;
            eng_part_x.push(x);
            eng_part_y.push(y);
            eng_part_vx.push(Cos(a) * sp);
            eng_part_vy.push(Sin(a) * sp);
            eng_part_life.push(Floor(eng_rand(0.5, 1) * life));
            eng_part_color.push(color);
            eng_part_size.push(size);
        }
        return 0;
    }
    fn eng_part_update(grav: number) -> int {
        let i: int = 0;
        while i < eng_part_x.length() {
            eng_part_life[i] -= 1;
            eng_part_vy[i] += grav;
            eng_part_x[i] += eng_part_vx[i];
            eng_part_y[i] += eng_part_vy[i];
            if eng_part_life[i] <= 0 {
                eng_part_x.remove(i);
                eng_part_y.remove(i);
                eng_part_vx.remove(i);
                eng_part_vy.remove(i);
                eng_part_life.remove(i);
                eng_part_color.remove(i);
                eng_part_size.remove(i);
            } else {
                i += 1;
            }
        }
        return 0;
    }
    fn eng_part_draw2d() -> int {
        for i in 0..eng_part_x.length() {
            eng_wrect(eng_part_x[i], eng_part_y[i], eng_part_size[i], eng_part_size[i], eng_part_color[i]);
        }
        return 0;
    }
    // 3D 空間のパーティクルを点として投影描画する（座標はマップ単位）。
    @noyield
    fn eng_part_draw3d(px: number, py: number, ang: number) -> int {
        for i in 0..eng_part_x.length() {
            let dx: number = eng_part_x[i] - px;
            let dy: number = eng_part_y[i] - py;
            let dist: number = Sqrt(dx * dx + dy * dy);
            if dist > 0.2 {
                let ea: number = Atan(dy / dx);
                if dx < 0 { ea += 180; }
                let rel: number = eng_angle_norm(ea - ang);
                if rel > 0 - eng_ray_fov / 2 && rel < eng_ray_fov / 2 {
                    let sx: number = rel / eng_ray_fov * 480;
                    let sy: number = eng_ray_pitch + eng_rand(0 - 30, 30) / dist;
                    eng_rect(sx, sy, eng_part_size[i], eng_part_size[i], eng_part_color[i]);
                }
            }
        }
        return 0;
    }

    // ================= text (3x5 pixel font) =================

    @noyield
    fn eng_char_index(ch: string) -> int {
        for i in 0..TextLength(eng_font_charset) {
            if LetterOf(i + 1, eng_font_charset) == ch { return i; }
        }
        return 0 - 1;
    }
    fn eng_text_width(text: string, size: number) -> number {
        return TextLength(text) * 4 * size;
    }
    // 左上 (x, y) から size 倍で描く。大文字・数字・記号のみ（小文字は空白扱い）。
    // ピクセルは中心同士を結ぶ線で描き、太さは size の 0.72 倍に抑える。
    // ペンの丸キャップが隣のピクセルまで食うと文字の内側（0や8の穴）が
    // 潰れて読めなくなるため、ピクセル間に必ず隙間を残す。
    @noyield
    fn eng_text(x: number, y: number, size: number, color: string, text: string) -> int {
        let thick: number = size * 0.72;
        for ci in 0..TextLength(text) {
            let ch: string = LetterOf(ci + 1, text);
            let gi: int = eng_char_index(ch);
            if gi >= 0 {
                let bits: int = eng_font[gi];
                for row in 0..5 {
                    let run: int = 0;
                    for col in 0..3 {
                        let bit: int = Floor(bits / 16384);
                        bits = bits - bit * 16384;
                        bits = bits * 2;
                        if bit == 1 {
                            run += 1;
                        } else {
                            if run > 0 {
                                eng_line(x + (ci * 4 + col - run) * size + size / 2,
                                         y - row * size - size / 2,
                                         x + (ci * 4 + col - 1) * size + size / 2,
                                         y - row * size - size / 2,
                                         color, thick);
                                run = 0;
                            }
                        }
                    }
                    if run > 0 {
                        eng_line(x + (ci * 4 + 3 - run) * size + size / 2,
                                 y - row * size - size / 2,
                                 x + (ci * 4 + 2) * size + size / 2,
                                 y - row * size - size / 2,
                                 color, thick);
                    }
                }
            }
        }
        return 0;
    }

    // ================= raycast 3D =================

    fn eng_ray_map_set(s: string, w: int, h: int) -> int {
        eng_ray_s = s;
        eng_ray_w = w;
        eng_ray_h = h;
        return 0;
    }
    // 水平線の画面 Y オフセット（px）を設定する。正で水平線が上がる
    // （下を向く）、負で下がる（上を向く）。±90 にクランプ。
    // 壁・天井床・ビルボード・3D パーティクルに反映される。
    // 引数ではなくフィールドで持つのは、既存の eng_ray_render 等の
    // 呼び出しを壊さないため（設定しなければ 0 = 従来通り）。
    fn eng_ray_pitch_set(pitch: number) -> int {
        eng_ray_pitch = eng_clamp(pitch, 0 - 90, 90);
        return 0;
    }
    fn eng_ray_pitch_get() -> number { return eng_ray_pitch; }
    fn eng_ray_palette(type: int, near: string, side: string, far: string) -> int {
        while eng_ray_pal_near.length() <= type {
            eng_ray_pal_near.push("#ff00ff");
            eng_ray_pal_side.push("#ff00ff");
            eng_ray_pal_far.push("#ff00ff");
        }
        eng_ray_pal_near[type] = near;
        eng_ray_pal_side[type] = side;
        eng_ray_pal_far[type] = far;
        return 0;
    }
    fn eng_ray_sky(sky1: string, sky2: string, sky3: string,
                    floor1: string, floor2: string, floor3: string) -> int {
        eng_ray_sky1 = sky1;
        eng_ray_sky2 = sky2;
        eng_ray_sky3 = sky3;
        eng_ray_floor1 = floor1;
        eng_ray_floor2 = floor2;
        eng_ray_floor3 = floor3;
        return 0;
    }
    fn eng_ray_solid(x: number, y: number) -> boolean {
        let gx: int = Floor(x);
        let gy: int = Floor(y);
        if gx < 0 || gy < 0 || gx >= eng_ray_w || gy >= eng_ray_h { return true; }
        return ToNumber(LetterOf(gy * eng_ray_w + gx + 1, eng_ray_s)) != 0;
    }
    // DDA レイキャスト。距離を返し、eng_ray_hit_type/side/u を設定する。
    @noyield
    fn eng_ray_cast(px: number, py: number, a: number) -> number {
        let dx: number = Cos(a);
        let dy: number = Sin(a);
        let gx: int = Floor(px);
        let gy: int = Floor(py);
        let step_x: int = 1;
        let step_y: int = 1;
        if dx < 0 { step_x = 0 - 1; }
        if dy < 0 { step_y = 0 - 1; }
        let ddx: number = 1000000;
        let ddy: number = 1000000;
        if dx != 0 { ddx = Abs(1 / dx); }
        if dy != 0 { ddy = Abs(1 / dy); }
        let sdx: number = 1000000;
        let sdy: number = 1000000;
        if dx > 0 { sdx = (gx + 1 - px) * ddx; }
        if dx < 0 { sdx = (px - gx) * ddx; }
        if dy > 0 { sdy = (gy + 1 - py) * ddy; }
        if dy < 0 { sdy = (py - gy) * ddy; }
        let dist: number = 0;
        let side: int = 0;
        let hit: int = 0;
        let guard: int = 0;
        while hit == 0 && guard < 128 {
            guard += 1;
            if sdx < sdy {
                dist = sdx;
                sdx += ddx;
                gx += step_x;
                side = 0;
            } else {
                dist = sdy;
                sdy += ddy;
                gy += step_y;
                side = 1;
            }
            if gx < 0 || gy < 0 || gx >= eng_ray_w || gy >= eng_ray_h {
                hit = 1;
                eng_ray_hit_type = 1;
            } else {
                let t: int = ToNumber(LetterOf(gy * eng_ray_w + gx + 1, eng_ray_s));
                if t != 0 {
                    hit = 1;
                    eng_ray_hit_type = t;
                }
            }
        }
        eng_ray_hit_side = side;
        if side == 0 {
            eng_ray_hit_u = py + dist * dy;
        } else {
            eng_ray_hit_u = px + dist * dx;
        }
        eng_ray_hit_u = eng_ray_hit_u - Floor(eng_ray_hit_u);
        if dist < 0.05 { dist = 0.05; }
        return dist;
    }
    fn eng_ray_wall_color(t: int, side: int, d: number) -> string {
        if t < 0 || t >= eng_ray_pal_near.length() { return "#ff00ff"; }
        if d > 6 { return eng_ray_pal_far[t]; }
        if side == 1 { return eng_ray_pal_side[t]; }
        return eng_ray_pal_near[t];
    }
    // 画面全体にレイキャスト描画する。cols が解像度（160 でも @noyield で
    // 描画途中に譲歩が入らないのでちらつかない。重い場合は下げる）。
    // 天井・床のグラデーションは全幅バンド6本を先に描き、列ごとは壁1本だけにする。
    // 列ごとに天井/床まで描くと線の本数が7倍になり、1フレームの描画が
    // 画面更新に間に合わずちらつくため。
    @noyield
    fn eng_ray_render(px: number, py: number, ang: number, cols: int, fov: number) -> int {
        eng_ray_cols = cols;
        eng_ray_fov = fov;
        ClearPen();
        // バンドは水平線（eng_ray_pitch）基準。最外段は高さ 240 にして
        // ピッチが ±90 でも画面端まで隙間なく覆う。
        eng_rect(0, eng_ray_pitch + 240, 480, 240, eng_ray_sky1);
        eng_rect(0, eng_ray_pitch + 90, 480, 60, eng_ray_sky2);
        eng_rect(0, eng_ray_pitch + 30, 480, 60, eng_ray_sky3);
        eng_rect(0, eng_ray_pitch - 30, 480, 60, eng_ray_floor1);
        eng_rect(0, eng_ray_pitch - 90, 480, 60, eng_ray_floor2);
        eng_rect(0, eng_ray_pitch - 240, 480, 240, eng_ray_floor3);
        eng_zbuf.clear();
        let width: number = 480 / cols;
        PenSize(width + 0.5);
        for col in 0..cols {
            let off: number = (col - cols / 2) * fov / cols;
            let d: number = eng_ray_cast(px, py, ang + off);
            let corr: number = d * Cos(off);
            if corr < 0.05 { corr = 0.05; }
            eng_zbuf.push(corr);
            let h: number = 250 / corr;
            if h > 340 { h = 340; }
            let x: number = 0 - 240 + width / 2 + col * width;
            let top: number = h / 2;
            let stripe: number = eng_ray_hit_u * 4;
            stripe = stripe - Floor(stripe);
            let color: string = eng_ray_wall_color(eng_ray_hit_type, eng_ray_hit_side, corr);
            if stripe < 0.12 || eng_ray_hit_u < 0.03 || eng_ray_hit_u > 0.97 {
                color = "#14141c";
            }
            eng_line(x, eng_ray_pitch + top, x, eng_ray_pitch - top, color, width + 0.5);
        }
        return 0;
    }
    // ビルボード（常にカメラを向く板）を z バッファ付きで描く。
    // scale は距離 1 での画面上の高さ（px）。body=胴、head=頭の色。
    @noyield
    fn eng_ray_billboard(x: number, y: number, px: number, py: number,
                         ang: number, scale: number, body: string, head: string) -> int {
        let dx: number = x - px;
        let dy: number = y - py;
        let dist: number = Sqrt(dx * dx + dy * dy);
        if dist <= 0.2 { return 0; }
        let ea: number = Atan(dy / dx);
        if dx < 0 { ea += 180; }
        let rel: number = eng_angle_norm(ea - ang);
        if rel < 0 - eng_ray_fov / 2 - 10 || rel > eng_ray_fov / 2 + 10 { return 0; }
        let sx: number = rel / eng_ray_fov * 480;
        let size: number = scale / dist;
        if size > 320 { size = 320; }
        let w: number = size * 0.45;
        let width: number = 480 / eng_ray_cols;
        let cx: number = sx - w / 2;
        while cx < sx + w / 2 {
            let col: int = Floor((cx + 240) / width);
            if col >= 0 && col < eng_ray_cols {
                if dist < eng_zbuf[col] {
                    eng_line(cx, eng_ray_pitch + size * 0.28, cx,
                             eng_ray_pitch - size / 2, body, width + 0.5);
                    eng_line(cx, eng_ray_pitch + size / 2, cx,
                             eng_ray_pitch + size * 0.3, head, width + 0.5);
                    if Abs(cx - sx) < size * 0.12 {
                        eng_line(cx, eng_ray_pitch + size * 0.42, cx,
                                 eng_ray_pitch + size * 0.36, "#14141c", width + 0.5);
                    }
                }
            }
            cx += width;
        }
        return 0;
    }
    // 軸分離の壁ずり移動。結果は eng_mx / eng_my。
    fn eng_ray_try_move(px: number, py: number, dx: number, dy: number, radius: number) -> int {
        let nx: number = px + dx;
        if eng_ray_solid(nx + radius, py) || eng_ray_solid(nx - radius, py) {
            nx = px;
        }
        let ny: number = py + dy;
        if eng_ray_solid(nx, ny + radius) || eng_ray_solid(nx, ny - radius) {
            ny = py;
        }
        eng_mx = nx;
        eng_my = ny;
        return 0;
    }
    @noyield
    fn eng_ray_minimap(px: number, py: number, ang: number,
                       ox: number, oy: number, scale: number) -> int {
        // 壁セルは行ごとに連続区間を1本の線にまとめる（線の本数を減らす）
        for gy in 0..eng_ray_h {
            let gx: int = 0;
            while gx < eng_ray_w {
                let t: int = ToNumber(LetterOf(gy * eng_ray_w + gx + 1, eng_ray_s));
                if t != 0 {
                    let start: int = gx;
                    while gx < eng_ray_w &&
                          ToNumber(LetterOf(gy * eng_ray_w + gx + 1, eng_ray_s)) != 0 {
                        gx += 1;
                    }
                    eng_rect(ox + (start + gx) * scale / 2, oy - gy * scale,
                             (gx - start) * scale, scale, "#222222");
                } else {
                    gx += 1;
                }
            }
        }
        eng_rect(ox + px * scale, oy - py * scale, 4, 4, "#ff0000");
        eng_line(ox + px * scale, oy - py * scale,
                 ox + (px + Cos(ang) * 1.2) * scale, oy - (py + Sin(ang) * 1.2) * scale,
                 "#ff0000", 2);
        return 0;
    }

    // ================= sound =================
    // Music notes use the Scratch music extension: note numbers are MIDI
    // numbers (60 = middle C), durations are beats at the current tempo,
    // and playing a note waits for its duration.  Sound effects play .wav
    // files embedded by the compiler: mention PlaySound("sounds/x.wav")
    // with a string literal somewhere in the game to embed the file, then
    // play it by its stem name ("x") from anywhere, including here.
    fn eng_note(note: number, beats: number) -> int {
        PlayNote(note, beats);
        return 0;
    }
    fn eng_drum(drum: number, beats: number) -> int {
        PlayDrum(drum, beats);
        return 0;
    }
    fn eng_rest(beats: number) -> int {
        Rest(beats);
        return 0;
    }
    fn eng_instrument(instrument: number) -> int {
        SetInstrument(instrument);
        return 0;
    }
    fn eng_tempo(bpm: number) -> int {
        SetTempo(bpm);
        return 0;
    }
    fn eng_sfx(name: string) -> int {
        PlaySound(name);
        return 0;
    }
    fn eng_sfx_wait(name: string) -> int {
        PlaySoundWait(name);
        return 0;
    }
    fn eng_volume(percent: number) -> int {
        SetVolume(percent);
        return 0;
    }
    fn eng_stop_sounds() -> int {
        StopSounds();
        return 0;
    }
}
