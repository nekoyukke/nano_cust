// 2D platformer demo built on engine/engine.nc
// 操作: A/D・←/→ 移動, Space/W/↑ ジャンプ, R リスタート
// コインを集めて旗（ゴール）へ。敵は踏むと倒せる。
import "../engine/engine.nc";

sprite Main {
    let map_s: string = "00000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000001110000000000000000000000000000000000000000000000000111000000000000000000000000000000000000000000000000000111000001110000000001111111110000000000000000000000000000000000000000000000000000000000000000000000000000000000011111000000001111111111000111111111111111100011111111111111111100011111111111111110001111111111111111111111111111111111111111111111111111111111111111111111111111111111111111";
    let markers: string = "..................................................................................................................................C......................................###..........C......................................###........C...........C..............E...............###.....###.........#########............................................C......E......P....C..........C........#####....G...##########...################...##################...################...########################################################################################";
    let px: number = 80;
    let py: number = 200;
    let vx: number = 0;
    let vy: number = 0;
    let face: int = 1;
    let on_ground: int = 0;
    let coyote: int = 0;
    let hp: int = 3;
    let score: int = 0;
    let invuln: int = 0;
    let cleared: int = 0;
    let goal_x: number = 0;
    let goal_y: number = 0;
    let start_x: number = 80;
    let start_y: number = 200;

    fn reset_game() -> int {
        hp = 3;
        score = 0;
        cleared = 0;
        invuln = 0;
        vx = 0;
        vy = 0;
        eng_ent_clear();
        for gy in 0..14 {
            for gx in 0..40 {
                let ch: string = LetterOf(gy * 40 + gx + 1, markers);
                let wx: number = gx * 32 + 16;
                let wy: number = (14 - 1 - gy) * 32 + 16;
                if ch == "P" {
                    start_x = wx;
                    start_y = wy;
                }
                if ch == "C" { eng_ent_spawn(2, wx, wy, 0, 0, 1, 0); }
                if ch == "E" { eng_ent_spawn(3, wx, wy, 1.2, 0, 1, 0); }
                if ch == "G" {
                    goal_x = wx;
                    goal_y = wy;
                }
            }
        }
        px = start_x;
        py = start_y;
        eng_cam_set(px, py + 40);
        return 0;
    }

    fn hurt() -> int {
        if invuln > 0 || cleared == 1 { return 0; }
        hp -= 1;
        invuln = 60;
        eng_shake(6);
        eng_part_spawn(px, py, 12, 4, 24, "#ff4444", 5);
        if hp <= 0 {
            reset_game();
        } else {
            vy = 8;
            vx = 0 - face * 5;
        }
        return 0;
    }

    fn update_player() -> int {
        let accel: number = 0.7;
        if eng_key_down("a") || eng_key_down("left arrow") {
            vx -= accel;
            face = 0 - 1;
        }
        if eng_key_down("d") || eng_key_down("right arrow") {
            vx += accel;
            face = 1;
        }
        if !eng_key_down("a") && !eng_key_down("d") &&
           !eng_key_down("left arrow") && !eng_key_down("right arrow") {
            vx = eng_approach(vx, 0, 0.8);
        }
        vx = eng_clamp(vx, 0 - 5.5, 5.5);
        vy -= 0.85;
        if vy < 0 - 16 { vy = 0 - 16; }
        if on_ground == 1 { coyote = 7; } else {
            if coyote > 0 { coyote -= 1; }
        }
        if (eng_key_pressed("space") || eng_key_pressed("w") ||
            eng_key_pressed("up arrow")) && coyote > 0 {
            vy = 13.5;
            coyote = 0;
            PlaySound("sounds/jump.wav");
            eng_part_spawn(px, py - 14, 6, 2, 16, "#ffffff", 4);
        }
        eng_move_collide(px, py, 11, 14, vx, vy);
        px = eng_mx;
        py = eng_my;
        if eng_hit_x == 1 { vx = 0; }
        if eng_hit_y == 1 { vy = 0; }
        on_ground = eng_on_ground;
        if py < 0 - 60 { hurt(); px = start_x; py = start_y; }
        if invuln > 0 { invuln -= 1; }
        return 0;
    }

    fn update_entities() -> int {
        for i in 0..eng_ent_slots() {
            if eng_ent_is_alive(i) {
                let type: int = eng_ent_get_type(i);
                let ex: number = eng_ent_get_x(i);
                let ey: number = eng_ent_get_y(i);
                if type == 3 {
                    let evx: number = eng_ent_get_vx(i);
                    let evy: number = eng_ent_get_vy(i) - 0.85;
                    eng_move_collide(ex, ey, 13, 12, evx, evy);
                    ex = eng_mx;
                    ey = eng_my;
                    if eng_hit_x == 1 { evx = 0 - evx; }
                    if eng_on_ground == 1 {
                        evy = 0;
                        if !eng_map_solid_px(ex + eng_sign(evx) * 18, ey - 20) {
                            evx = 0 - evx;
                        }
                    }
                    eng_ent_set_pos(i, ex, ey);
                    eng_ent_set_vel(i, evx, evy);
                }
                if eng_overlap(px, py, 22, 28, ex, ey, 26, 24) {
                    if type == 2 {
                        eng_ent_kill(i);
                        PlaySound("sounds/coin.wav");
                        score += 100;
                        eng_part_spawn(ex, ey, 10, 3, 20, "#ffd23f", 5);
                    }
                    if type == 3 {
                        if vy < 0 - 1 && py > ey + 12 {
                            eng_ent_kill(i);
                            PlaySound("sounds/stomp.wav");
                            score += 200;
                            vy = 10;
                            eng_shake(3);
                            eng_part_spawn(ex, ey, 16, 4, 26, "#d63a2f", 6);
                        } else {
                            hurt();
                        }
                    }
                }
            }
        }
        if cleared == 0 && eng_overlap(px, py, 22, 28, goal_x, goal_y, 24, 64) {
            cleared = 1;
            PlaySound("sounds/goal.wav");
            score += 500;
            eng_part_spawn(goal_x, goal_y + 30, 40, 6, 40, "#2f9e6e", 6);
        }
        return 0;
    }

    fn draw() -> int {
        eng_clear("#87b5d6");
        eng_map_draw();
        // goal flag
        eng_wline(goal_x, goal_y - 32, goal_x, goal_y + 44, "#333333", 4);
        eng_wrect(goal_x + 14, goal_y + 32, 28, 18, "#2f9e6e");
        for i in 0..eng_ent_slots() {
            if eng_ent_is_alive(i) {
                let ex: number = eng_ent_get_x(i);
                let ey: number = eng_ent_get_y(i);
                if eng_ent_get_type(i) == 2 {
                    let bob_y: number = Sin(eng_frame() * 6 + i * 40) * 4;
                    eng_wcircle(ex, ey + bob_y, 9, "#ffd23f");
                    eng_wcircle(ex, ey + bob_y, 5, "#c9962e");
                }
                if eng_ent_get_type(i) == 3 {
                    eng_wrect(ex, ey, 28, 24, "#d63a2f");
                    eng_wrect(ex - 6, ey + 4, 6, 6, "#ffffff");
                    eng_wrect(ex + 6, ey + 4, 6, 6, "#ffffff");
                    eng_wrect(ex - 6, ey + 4, 3, 3, "#14141c");
                    eng_wrect(ex + 6, ey + 4, 3, 3, "#14141c");
                }
            }
        }
        eng_part_draw2d();
        // player (blink while invulnerable)
        if invuln <= 0 || eng_frame() % 6 < 3 {
            eng_wrect(px, py, 22, 28, "#2f6fd6");
            eng_wrect(px + face * 5, py + 6, 7, 7, "#ffffff");
            eng_wrect(px + face * 7, py + 6, 3, 3, "#14141c");
            eng_wrect(px, py + 16, 24, 6, "#d63a2f");
        }
        eng_text(-230, 172, 3, "#ffffff",
                 Join("HP ", Join(ToString(hp), Join(" SCORE ", ToString(score)))));
        if cleared == 1 {
            eng_text(-90, 60, 6, "#ffffff", "CLEAR!");
            eng_text(-80, 10, 3, "#ffffff", "PRESS R");
        }
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        eng_map_set(map_s, 40, 14, 32);
        eng_map_color(1, "#5a67b8");
        reset_game();
        while true {
            eng_frame_begin();
            if eng_key_pressed("r") { reset_game(); }
            if cleared == 0 {
                update_player();
                update_entities();
            }
            eng_part_update(0 - 0.25);
            eng_cam_follow(px, py + 40, 0.12);
            eng_cam_x = eng_clamp(eng_cam_x, 240, 40 * 32 - 240);
            eng_cam_y = eng_clamp(eng_cam_y, 180, 14 * 32 - 180);
            draw();
        }
        return 0;
    }
}
