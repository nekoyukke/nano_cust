// Black hole simulation built on engine/engine.nc
// 降着円盤パーティクルが逆二乗重力で周回する。描画は傾いた円盤への
// 投影＋重力レンズ風の上下リング（奥側粒子の写像）。
// 操作: マウスドラッグで粒子を投げ入れる / クリックで軌道投入
//       W/S 質量, A/D 円盤の傾き, 1/2/3 粒子数, L レンズ切替,
//       Space 一時停止, R リセット
import "../engine/engine.nc";

sprite Main {
    // ---- 調整可能パラメータ ----
    let particle_count: int = 260;   // 140 / 260 / 400 (キー1/2/3)
    let mass: number = 1;            // 重力の強さ倍率
    let tilt: number = 0.32;         // 円盤の y 圧縮率 (小さいほど真横)
    let lens_on: int = 1;
    let paused: int = 0;

    // ---- 物理定数（画面ピクセル / フレーム単位） ----
    let horizon_r: number = 34;      // 事象の地平面の半径
    let mu_base: number = 520;       // G*M (mass=1 のとき)
    let softening: number = 12;      // ソフトニング長

    // ---- 粒子 ----
    let bx: list number;
    let by: list number;
    let bvx: list number;
    let bvy: list number;
    let eaten: int = 0;              // 地平面に吸い込まれた累計
    let escaped: int = 0;            // 逃げて再生成された累計
    let throw_i: int = 0;            // 投げ入れで置き換える粒子インデックス

    // ---- 星 ----
    let star_x: list number;
    let star_y: list number;
    let star_b: list int;

    // ---- マウスドラッグ ----
    let drag_on: int = 0;
    let drag_x: number = 0;
    let drag_y: number = 0;
    let mouse_prev: int = 0;

    fn mu() -> number { return mu_base * mass; }

    // 半径 r の円軌道速度
    fn circ_speed(r: number) -> number {
        return Sqrt(mu() / r);
    }

    // 粒子 i を半径 r のランダムな角度に円軌道寄りで配置する
    fn place_particle(i: int, r: number) -> int {
        let a: number = eng_rand(0, 360);
        let ca: number = Cos(a);
        let sa: number = Sin(a);
        bx[i] = ca * r;
        by[i] = sa * r;
        let sp: number = circ_speed(r) * eng_rand(0.84, 1.06);
        // 反時計回りの接線方向 + わずかな動径方向のばらつき
        let vr: number = sp * eng_rand(0 - 0.1, 0.1);
        bvx[i] = 0 - sa * sp + ca * vr;
        bvy[i] = ca * sp + sa * vr;
        return 0;
    }

    fn respawn_outer(i: int) -> int {
        place_particle(i, eng_rand(175, 225));
        return 0;
    }

    fn init_particles() -> int {
        bx.clear(); by.clear(); bvx.clear(); bvy.clear();
        // NOTE: chunked for + 関数呼び出しは256回で止まるため while を使う
        let i: int = 0;
        while i < particle_count {
            bx.push(0); by.push(0); bvx.push(0); bvy.push(0);
            // 内側にやや密な半径分布
            let u: number = eng_rand(0, 1);
            let r: number = 44 + 179 * (u * 0.55 + u * u * 0.45);
            place_particle(i, r);
            i += 1;
        }
        eaten = 0;
        escaped = 0;
        throw_i = 0;
        return 0;
    }

    fn init_stars() -> int {
        star_x.clear(); star_y.clear(); star_b.clear();
        for i in 0..40 {
            star_x.push(eng_rand(0 - 238, 238));
            star_y.push(eng_rand(0 - 178, 178));
            star_b.push(eng_rand_int(0, 2));
        }
        return 0;
    }

    // 半陰的オイラー、1フレームを2サブステップで積分する
    @noyield
    fn step_physics() -> int {
        let m: number = mu();
        let eps2: number = softening * softening;
        for sub in 0..2 {
            let dt: number = 0.5;
            let i: int = 0;
            while i < bx.length() {
                let x: number = bx[i];
                let y: number = by[i];
                let r2: number = x * x + y * y + eps2;
                let r: number = Sqrt(x * x + y * y);
                if r < horizon_r {
                    eaten += 1;
                    respawn_outer(i);
                } elif r > 340 {
                    escaped += 1;
                    respawn_outer(i);
                } else {
                    // a = -mu * r_vec / (r^2 + eps^2)^(3/2)
                    let inv: number = 1 / (r2 * Sqrt(r2));
                    bvx[i] += 0 - m * x * inv * dt;
                    bvy[i] += 0 - m * y * inv * dt;
                    bx[i] += bvx[i] * dt;
                    by[i] += bvy[i] * dt;
                }
                i += 1;
            }
        }
        return 0;
    }

    // 半径とビーミング（近づく側が明るい）で色を選ぶ。
    // 円盤は反時計回りで、左側が観測者に近づく側として vx<0 を明るくする。
    fn particle_color(r: number, vx: number, ghost: int) -> string {
        let heat: number = (175 - r) / 130;
        let beam: number = eng_clamp(0 - vx * 0.16, 0 - 0.45, 0.45);
        heat += beam;
        if ghost == 1 { heat -= 0.55; }
        if heat > 0.95 { return "#ffffff"; }
        if heat > 0.72 { return "#d8ecff"; }
        if heat > 0.5 { return "#ffe3a3"; }
        if heat > 0.3 { return "#ffb35c"; }
        if heat > 0.12 { return "#ff7f3f"; }
        if heat > 0 - 0.08 { return "#d65433"; }
        return "#8f3a2e";
    }

    // 粒子1個を軌跡線で描く。far=1 は奥側、ghost=1 はレンズ像。
    @noyield
    fn draw_particle(i: int, ghost: int, bottom: int) -> int {
        let x: number = bx[i];
        let y: number = by[i];
        let r: number = Sqrt(x * x + y * y);
        let sx: number = x;
        let sy: number = y * tilt;
        let tx: number = x - bvx[i] * 2.4;
        let ty: number = (y - bvy[i] * 2.4) * tilt;
        let size: number = 2;
        if r < 90 { size = 3; }
        if ghost == 1 {
            // 奥側粒子を光子リング半径の円周上下へ写像する。
            // 中心奥 (x~0) は真上/真下、左右端はリングの左右に来る。
            let ring: number = horizon_r + 17;
            let gx: number = eng_clamp(x * ring / r, 0 - ring, ring);
            let gy: number = Sqrt(ring * ring - gx * gx);
            if bottom == 1 { gy = 0 - gy; }
            // 軌跡も同じ写像で近似する
            let tr: number = Sqrt(tx * tx + (y - bvy[i] * 2.4) * (y - bvy[i] * 2.4));
            let gtx: number = eng_clamp(tx * ring / tr, 0 - ring, ring);
            let gty: number = Sqrt(ring * ring - gtx * gtx);
            if bottom == 1 { gty = 0 - gty; }
            sx = gx; sy = gy; tx = gtx; ty = gty;
            size = 2;
        }
        eng_line(tx, ty, sx, sy, particle_color(r, bvx[i], ghost), size);
        return 0;
    }

    @noyield
    fn draw_stars() -> int {
        for i in 0..star_x.length() {
            let c: string = "#3a4358";
            if star_b[i] == 1 { c = "#6b7a99"; }
            if star_b[i] == 2 { c = "#aebbd6"; }
            eng_line(star_x[i], star_y[i], star_x[i] + 1, star_y[i], c, 2);
        }
        return 0;
    }

    // 塗りつぶし円（走査線）
    @noyield
    fn filled_circle(cx: number, cy: number, r: number, color: string) -> int {
        let yy: number = 0 - r;
        while yy <= r {
            let half: number = Sqrt(r * r - yy * yy);
            eng_line(cx - half, cy + yy, cx + half, cy + yy, color, 5);
            yy += 5;
        }
        return 0;
    }

    // 輪郭円（線分近似）
    @noyield
    fn ring_circle(cx: number, cy: number, r: number, color: string,
                   size: number) -> int {
        let prev_x: number = cx + r;
        let prev_y: number = cy;
        for k in 1..37 {
            let a: number = k * 10;
            let nx: number = cx + Cos(a) * r;
            let ny: number = cy + Sin(a) * r;
            eng_line(prev_x, prev_y, nx, ny, color, size);
            prev_x = nx;
            prev_y = ny;
        }
        return 0;
    }

    @noyield
    fn draw_blackhole() -> int {
        // グロー（外側から淡く）
        ring_circle(0, 0, horizon_r + 24, "#16233f", 7);
        ring_circle(0, 0, horizon_r + 15, "#27406e", 5);
        // 光子リング
        ring_circle(0, 0, horizon_r + 6, "#ffdf9e", 3);
        ring_circle(0, 0, horizon_r + 3, "#fff3d6", 2);
        // 事象の地平面
        filled_circle(0, 0, horizon_r, "#000000");
        return 0;
    }

    @noyield
    fn draw_scene() -> int {
        eng_clear("#05070d");
        draw_stars();
        // 奥側 (y>0) を先に描き、ブラックホールに隠れる部分を潰す
        let i: int = 0;
        while i < bx.length() {
            if by[i] > 0 { draw_particle(i, 0, 0); }
            i += 1;
        }
        draw_blackhole();
        // レンズ像: 奥側円盤が上下に回り込んで見えるリング
        if lens_on == 1 {
            let j: int = 0;
            while j < bx.length() {
                if by[j] > 0 {
                    draw_particle(j, 1, 0);
                    draw_particle(j, 1, 1);
                }
                j += 1;
            }
            // リングの芯を地平面で再度締める
            ring_circle(0, 0, horizon_r + 5, "#ffe9b0", 2);
            filled_circle(0, 0, horizon_r - 2, "#000000");
        }
        // 手前側 (y<=0) は地平面の上に重なる
        let k: int = 0;
        while k < bx.length() {
            if by[k] <= 0 { draw_particle(k, 0, 0); }
            k += 1;
        }
        // ドラッグ中の照準線
        if drag_on == 1 {
            eng_line(drag_x, drag_y, eng_mouse_x(), eng_mouse_y(),
                     "#7fd4ff", 2);
            ring_circle(drag_x, drag_y, 6, "#7fd4ff", 2);
        }
        draw_hud();
        return 0;
    }

    @noyield
    fn draw_hud() -> int {
        let lens_s: string = "OFF";
        if lens_on == 1 { lens_s = "ON"; }
        eng_text(0 - 232, 172, 2, "#d8ecff",
                 Join("MASS ", Join(ToString(Round(mass * 10) / 10),
                      Join("  N ", Join(ToString(particle_count),
                           Join("  LENS ", lens_s))))));
        eng_text(0 - 232, 156, 2, "#8fa3c4",
                 Join("EATEN ", ToString(eaten)));
        if paused == 1 {
            eng_text(0 - 36, 100, 3, "#ffd27a", "PAUSED");
        }
        eng_text(0 - 232, 0 - 166, 1.5, "#8fa3c4",
                 "DRAG:THROW W/S:MASS A/D:TILT 1/2/3:N L:LENS R:RESET");
        return 0;
    }

    // ドラッグ終了時に粒子をまとめて投げ入れる。
    // ほぼクリックなら、その位置の円軌道速度で投入する。
    fn throw_particles(sx: number, sy: number, ex: number, ey: number) -> int {
        let px0: number = sx;
        let py0: number = sy / tilt;
        let r: number = Sqrt(px0 * px0 + py0 * py0);
        if r < horizon_r + 6 { return 0; }
        let dvx: number = (ex - sx) * 0.045;
        let dvy: number = (ey - sy) / tilt * 0.045;
        let drag_len: number = Sqrt((ex - sx) * (ex - sx) +
                                     (ey - sy) * (ey - sy));
        for k in 0..14 {
            let i: int = throw_i;
            throw_i += 1;
            if throw_i >= bx.length() { throw_i = 0; }
            bx[i] = px0 + eng_rand(0 - 4, 4);
            by[i] = py0 + eng_rand(0 - 4, 4);
            if drag_len < 8 {
                let sp: number = circ_speed(r);
                bvx[i] = 0 - py0 / r * sp + eng_rand(0 - 0.08, 0.08);
                bvy[i] = px0 / r * sp + eng_rand(0 - 0.08, 0.08);
            } else {
                bvx[i] = eng_clamp(dvx, 0 - 6, 6) + eng_rand(0 - 0.15, 0.15);
                bvy[i] = eng_clamp(dvy, 0 - 6, 6) + eng_rand(0 - 0.15, 0.15);
            }
        }
        return 0;
    }

    fn handle_input() -> int {
        if eng_key_pressed("w") || eng_key_pressed("up arrow") {
            mass = eng_clamp(mass + 0.1, 0.3, 2.5);
        }
        if eng_key_pressed("s") || eng_key_pressed("down arrow") {
            mass = eng_clamp(mass - 0.1, 0.3, 2.5);
        }
        if eng_key_pressed("a") || eng_key_pressed("left arrow") {
            tilt = eng_clamp(tilt - 0.04, 0.12, 0.85);
        }
        if eng_key_pressed("d") || eng_key_pressed("right arrow") {
            tilt = eng_clamp(tilt + 0.04, 0.12, 0.85);
        }
        if eng_key_pressed("1") { particle_count = 140; init_particles(); }
        if eng_key_pressed("2") { particle_count = 260; init_particles(); }
        if eng_key_pressed("3") { particle_count = 400; init_particles(); }
        if eng_key_pressed("l") {
            if lens_on == 1 { lens_on = 0; } else { lens_on = 1; }
        }
        if eng_key_pressed("space") {
            if paused == 1 { paused = 0; } else { paused = 1; }
        }
        if eng_key_pressed("r") {
            mass = 1;
            tilt = 0.32;
            init_particles();
        }
        // マウスドラッグ
        if eng_mouse_down() && mouse_prev == 0 {
            drag_on = 1;
            drag_x = eng_mouse_x();
            drag_y = eng_mouse_y();
        }
        if !eng_mouse_down() && mouse_prev == 1 && drag_on == 1 {
            throw_particles(drag_x, drag_y, eng_mouse_x(), eng_mouse_y());
            drag_on = 0;
        }
        if eng_mouse_down() { mouse_prev = 1; } else { mouse_prev = 0; }
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        eng_watch_key("l");
        init_stars();
        init_particles();
        while true {
            eng_frame_begin();
            handle_input();
            if paused == 0 { step_physics(); }
            draw_scene();
        }
        return 0;
    }
}
