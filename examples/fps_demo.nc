// FPS demo built on engine/engine.nc
// 操作: マウス 視点移動（左右旋回＋上下ピッチ。画面端に寄せると
//       その方向へ回り続ける）, W/S 前後, A/D 横移動,
//       ←/→・Q/E 旋回, Shift ダッシュ,
//       Space/クリック 射撃, R リロード（ゲームオーバー時も R で再開）
import "../engine/engine.nc";

sprite Main {
    let px: number = 1.5;
    let py: number = 1.5;
    let ang: number = 0;
    let hp: int = 100;
    let score: int = 0;
    let ammo: int = 12;
    let cooldown: int = 0;
    let reload_t: int = 0;
    let hurt_t: int = 0;
    let flash_t: int = 0;
    let bob: number = 0;
    // マウス視点移動。前フレームのマウス座標との差分で回す
    // （Scratch にはカーソルを中央へ戻す手段がないため）。
    let prev_mx: number = 0;
    let prev_my: number = 0;
    let mouse_ready: int = 0;
    let pitch: number = 0;
    let mouse_sens: number = 0.18;      // 旋回: 度 / マウス 1px
    let pitch_sens: number = 0.45;      // ピッチ: 水平線 px / マウス 1px
    let edge_turn: number = 2.5;        // 画面端での旋回速度（度/フレーム）
    // 描画解像度（列数）。描画関数は @noyield なので描画途中に
    // 譲歩が入らずちらつかない。重い場合は下げる。
    let render_cols: int = 160;
    let map_s: string = "1111111111111110000000000001101110011100011000100000100110001022001001100000200000011011000000110110000033000001100110000110011000000000000110001100110001100010000010011000000000000111111111111111";

    // Literal PlaySound("....wav") mentions embed the file; after that the
    // sound can be played by stem name through eng_sfx.  This function is
    // never called -- it only declares the kill sound.
    fn declare_sounds() -> int {
        PlaySound("sounds/kill.wav");
        return 0;
    }

    fn spawn_enemy() -> int {
        let done: int = 0;
        while done == 0 {
            let x: number = eng_rand_int(1, 12) + 0.5;
            let y: number = eng_rand_int(1, 12) + 0.5;
            if !eng_ray_solid(x, y) && eng_dist(x, y, px, py) > 4 {
                eng_ent_spawn(1, x, y, 0, 0, 3, 0);
                done = 1;
            }
        }
        return 0;
    }

    // マウス移動量で視点を回す。カーソルが画面端に張り付いたら
    // その方向へ一定速度で回し続ける（端で旋回が止まらないように）。
    fn mouse_look() -> int {
        let mx: number = eng_mouse_x();
        let my: number = eng_mouse_y();
        if mouse_ready == 0 {
            // 初回は前回値を現在値に合わせて跳ねを防ぐ
            prev_mx = mx;
            prev_my = my;
            mouse_ready = 1;
        }
        if hp > 0 {
            ang += (mx - prev_mx) * mouse_sens;
            // マウスを上へ動かすと上を向く＝水平線が下がる
            pitch -= (my - prev_my) * pitch_sens;
            if mx > 220 { ang += edge_turn; }
            if mx < 0 - 220 { ang -= edge_turn; }
            if my > 160 { pitch -= 2; }
            if my < 0 - 160 { pitch += 2; }
            pitch = eng_clamp(pitch, 0 - 90, 90);
            eng_ray_pitch_set(pitch);
        }
        prev_mx = mx;
        prev_my = my;
        return 0;
    }

    fn reset_game() -> int {
        px = 1.5;
        py = 1.5;
        ang = 0;
        pitch = 0;
        eng_ray_pitch_set(0);
        hp = 100;
        score = 0;
        ammo = 12;
        cooldown = 0;
        reload_t = 0;
        eng_ent_clear();
        for i in 0..8 { spawn_enemy(); }
        return 0;
    }

    fn shoot() -> int {
        if cooldown > 0 || reload_t > 0 { return 0; }
        if ammo <= 0 {
            reload_t = 45;
            return 0;
        }
        ammo -= 1;
        PlaySound("sounds/shot.wav");
        cooldown = 9;
        flash_t = 3;
        eng_shake(1.5);
        let wall_d: number = eng_ray_cast(px, py, ang);
        let best: int = 0 - 1;
        let best_d: number = 1000;
        for i in 0..eng_ent_slots() {
            if eng_ent_is_alive(i) {
                let ex: number = eng_ent_get_x(i);
                let ey: number = eng_ent_get_y(i);
                let dist: number = eng_dist(px, py, ex, ey);
                let ea: number = Atan((ey - py) / (ex - px));
                if ex < px { ea += 180; }
                let rel: number = Abs(eng_angle_norm(ea - ang));
                let tol: number = eng_clamp(14 / dist, 0, 8);
                if rel < tol && dist < wall_d && dist < best_d {
                    best = i;
                    best_d = dist;
                }
            }
        }
        if best >= 0 {
            eng_ent_damage(best, 1);
            PlaySound("sounds/hit.wav");
            score += 10;
            if !eng_ent_is_alive(best) {
                score += 90;
                eng_sfx("kill");
                eng_part_spawn(eng_ent_get_x(best), eng_ent_get_y(best),
                               14, 0.05, 24, "#ffcf3f", 5);
                eng_shake(3);
                spawn_enemy();
            }
        }
        if ammo <= 0 {
            reload_t = 45;
            PlaySound("sounds/reload.wav");
        }
        return 0;
    }

    fn update_enemies() -> int {
        for i in 0..eng_ent_slots() {
            if eng_ent_is_alive(i) {
                let ex: number = eng_ent_get_x(i);
                let ey: number = eng_ent_get_y(i);
                let dist: number = eng_dist(px, py, ex, ey);
                if dist < 0.75 {
                    if hurt_t <= 0 {
                        hp -= 7;
                        PlaySound("sounds/hurt.wav");
                        hurt_t = 28;
                        eng_shake(5);
                    }
                } else {
                    eng_ray_try_move(ex, ey,
                                     (px - ex) / dist * 0.022,
                                     (py - ey) / dist * 0.022, 0.25);
                    eng_ent_set_pos(i, eng_mx, eng_my);
                }
            }
        }
        return 0;
    }

    @noyield
    fn draw_gun() -> int {
        let bob_y: number = Sin(bob) * 4;
        eng_line(30, -180 + bob_y, 12, -95 + bob_y, "#1c1c22", 10);
        eng_line(12, -95 + bob_y, 4, -70 + bob_y, "#33333d", 16);
        eng_line(4, -70 + bob_y, 0, -58 + bob_y, "#888899", 5);
        if flash_t > 0 {
            eng_line(0, -58 + bob_y, -18, -38 + bob_y, "#ffd23f", 8);
            eng_line(0, -58 + bob_y, 18, -38 + bob_y, "#ffd23f", 8);
            eng_line(0, -58 + bob_y, 0, -30 + bob_y, "#ffd23f", 8);
        }
        eng_line(-12, 0, -4, 0, "#ffffff", 3);
        eng_line(4, 0, 12, 0, "#ffffff", 3);
        eng_line(0, -12, 0, -4, "#ffffff", 3);
        eng_line(0, 4, 0, 12, "#ffffff", 3);
        return 0;
    }

    // 敵ビルボードをまとめて描く。main（@unwarp）側でループすると
    // 描画途中に再描画が入ってちらつくため、@noyield 関数に寄せる。
    @noyield
    fn draw_enemies() -> int {
        for i in 0..eng_ent_slots() {
            if eng_ent_is_alive(i) {
                eng_ray_billboard(eng_ent_get_x(i), eng_ent_get_y(i),
                                  px, py, ang, 190, "#d63a2f", "#f2c14e");
            }
        }
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        eng_ray_map_set(map_s, 14, 14);
        reset_game();
        while true {
            eng_frame_begin();
            mouse_look();
            if hp > 0 {
                if eng_key_down("left arrow") || eng_key_down("q") { ang -= 3.2; }
                if eng_key_down("right arrow") || eng_key_down("e") { ang += 3.2; }
                let sp: number = 0.075;
                if eng_key_down("shift") { sp = 0.12; }
                let moving: int = 0;
                if eng_key_down("w") || eng_key_down("up arrow") {
                    eng_ray_try_move(px, py, Cos(ang) * sp, Sin(ang) * sp, 0.18);
                    px = eng_mx; py = eng_my; moving = 1;
                }
                if eng_key_down("s") || eng_key_down("down arrow") {
                    eng_ray_try_move(px, py, 0 - Cos(ang) * sp, 0 - Sin(ang) * sp, 0.18);
                    px = eng_mx; py = eng_my; moving = 1;
                }
                if eng_key_down("a") {
                    eng_ray_try_move(px, py, Cos(ang - 90) * sp, Sin(ang - 90) * sp, 0.18);
                    px = eng_mx; py = eng_my; moving = 1;
                }
                if eng_key_down("d") {
                    eng_ray_try_move(px, py, Cos(ang + 90) * sp, Sin(ang + 90) * sp, 0.18);
                    px = eng_mx; py = eng_my; moving = 1;
                }
                if moving == 1 { bob += 14; }
                if eng_key_down("space") || eng_mouse_down() { shoot(); }
                if eng_key_pressed("r") && reload_t <= 0 && ammo < 12 { reload_t = 45; }
                if cooldown > 0 { cooldown -= 1; }
                if flash_t > 0 { flash_t -= 1; }
                if hurt_t > 0 { hurt_t -= 1; }
                if reload_t > 0 {
                    reload_t -= 1;
                    if reload_t <= 0 { ammo = 12; }
                }
                update_enemies();
            } else {
                if eng_key_pressed("r") { reset_game(); }
            }
            eng_part_update(0);
            eng_ray_render(px, py, ang, render_cols, 66);
            draw_enemies();
            eng_part_draw3d(px, py, ang);
            eng_ray_minimap(px, py, ang, -236, 172, 5);
            draw_gun();
            eng_text(-110, 172, 3, "#ffffff",
                     Join("HP ", Join(ToString(hp), Join(" SCORE ", ToString(score)))));
            if reload_t > 0 {
                eng_text(-70, -140, 3, "#ffd23f", "RELOADING");
            } else {
                eng_text(-70, -140, 3, "#ffffff", Join("AMMO ", ToString(ammo)));
            }
            if hp <= 0 {
                eng_text(-110, 40, 6, "#ff4444", "GAME OVER");
                eng_text(-90, -10, 3, "#ffffff", "PRESS R");
            }
        }
        return 0;
    }
}
