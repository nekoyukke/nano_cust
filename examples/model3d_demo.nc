// MODEL3D - software polygon renderer / model viewer
// ペン描画による三角形ラスタライザ: 透視投影 + 背面カリング +
// フラットシェーディング（拡散 + スペキュラ + リム）+ 奥行きソート。
// 操作: マウスドラッグ 回転（慣性あり） / W,S ズーム
//       1-6 モデル切替 / Space ワイヤーフレーム / L 光源回転
//       A 自動回転 / Q 塗り解像度 / R リセット
import "../engine/engine.nc";

sprite Main {
    // ---- 調整可能パラメータ ----
    let fill_step: number = 3;      // スキャンライン間隔 px (Qで 2/3/4)
    let cam_dist: number = 4.6;     // カメラ距離
    let focal: number = 500;        // 焦点距離 px (zoom=1 のとき)
    let center_y: number = 14;      // モデル中心の画面Yオフセット
    let torus_u: int = 16;          // トーラス分割 (周方向)
    let torus_v: int = 9;           // トーラス分割 (チューブ方向)
    let knot_seg: int = 38;         // トーラス結び目の分割
    let knot_sides: int = 6;        // トーラス結び目の断面角数

    // ---- 状態 ----
    let model_id: int = 4;
    let model_name: string = "";
    let double_sided: int = 0;
    let model_zoom: number = 1;
    let wire_on: int = 0;
    let auto_on: int = 1;
    let light_spin: int = 0;
    let light_angle: number = 35;
    let yaw: number = 28;
    let pitch: number = -16;
    let vel_yaw: number = 0.7;
    let vel_pitch: number = 0.1;
    let zoom: number = 1;
    let zoom_target: number = 1;
    let dragging: int = 0;
    let prev_mx: number = 0;
    let prev_my: number = 0;
    let frame_no: int = 0;

    // ---- モデルデータ ----
    let vx: list number;
    let vy: list number;
    let vz: list number;
    let fa: list int;
    let fb: list int;
    let fc: list int;
    let fmat: list int;
    let vert_n: int = 0;
    let face_n: int = 0;

    // ---- マテリアル / パレット (24段階: 0-15 拡散, 16-23 白飛び) ----
    let mat_r: list number;
    let mat_g: list number;
    let mat_b: list number;
    let mat_spec: list number;
    let mat_amb: list number;
    let mat_rim: list number;
    let pal: list string;
    let hex_digits: string = "0123456789ABCDEF";

    // ---- 変換済み頂点 ----
    let tx: list number;
    let ty: list number;
    let tz: list number;
    let sx: list number;
    let sy: list number;
    let cos_yaw: number = 1;
    let sin_yaw: number = 0;
    let cos_pitch: number = 1;
    let sin_pitch: number = 0;
    let focal_eff: number = 500;

    // ---- 光源 (単位ベクトル) とハーフベクトル ----
    let lx: number = 0;
    let ly: number = 0;
    let lz: number = 0;
    let hx: number = 0;
    let hy: number = 0;
    let hz: number = 0;

    // ---- 可視面リストと奥行きソート用バケット ----
    let vis_face: list int;
    let vis_key: list int;
    let vis_level: list int;
    let vis_n: int = 0;
    let sorted_idx: list int;
    let bucket_count: list int;

    // ---- 背景 ----
    let star_x: list number;
    let star_y: list number;
    let star_b: list int;
    let bg_cols: list string;

    // ---- デバッグ用 (投影範囲) ----
    let dbg_min_sx: number = 0;
    let dbg_max_sx: number = 0;
    let dbg_min_sy: number = 0;
    let dbg_max_sy: number = 0;
    let dbg_vis: int = 0;

    fn clamp01(v: number) -> number {
        if v < 0 { return 0; }
        if v > 1 { return 1; }
        return v;
    }

    fn hex2(v: number) -> string {
        let iv: int = Floor(v);
        if iv < 0 { iv = 0; }
        if iv > 255 { iv = 255; }
        let hi: int = Floor(iv / 16);
        let lo: int = iv - hi * 16;
        return Join(LetterOf(hi + 1, hex_digits),
                    LetterOf(lo + 1, hex_digits));
    }

    fn add_mat(r: number, g: number, b: number,
               spec: number, amb: number, rim: number) -> int {
        mat_r.push(r);
        mat_g.push(g);
        mat_b.push(b);
        mat_spec.push(spec);
        mat_amb.push(amb);
        mat_rim.push(rim);
        return mat_r.length() - 1;
    }

    // マテリアルごとに24段階の色を事前計算する。
    // 0-15: 環境光から全拡散まで。16-23: 白へ寄せてハイライトにする。
    fn build_palette() -> int {
        pal.clear();
        let m: int = 0;
        while m < mat_r.length() {
            let lvl: int = 0;
            while lvl < 24 {
                let rr: number = 0;
                let gg: number = 0;
                let bb: number = 0;
                if lvl < 16 {
                    let s: number = 0.13 + 0.87 * (lvl / 15);
                    rr = mat_r[m] * s;
                    gg = mat_g[m] * s;
                    bb = mat_b[m] * s;
                } else {
                    let t: number = (lvl - 15) / 8;
                    rr = mat_r[m] + (255 - mat_r[m]) * t * 0.92;
                    gg = mat_g[m] + (255 - mat_g[m]) * t * 0.92;
                    bb = mat_b[m] + (255 - mat_b[m]) * t * 0.92;
                }
                pal.push(Join("#", Join(hex2(rr),
                              Join(hex2(gg), hex2(bb)))));
                lvl += 1;
            }
            m += 1;
        }
        return 0;
    }

    fn add_vert(x: number, y: number, z: number) -> int {
        vx.push(x);
        vy.push(y);
        vz.push(z);
        tx.push(0);
        ty.push(0);
        tz.push(0);
        sx.push(0);
        sy.push(0);
        return vx.length() - 1;
    }

    // 球面に正規化して頂点を追加 (icosphere 用)
    fn add_vert_norm(x: number, y: number, z: number, r: number) -> int {
        let len: number = Sqrt(x * x + y * y + z * z);
        return add_vert(x / len * r, y / len * r, z / len * r);
    }

    fn add_tri(a: int, b: int, c: int, mat: int) -> int {
        fa.push(a);
        fb.push(b);
        fc.push(c);
        fmat.push(mat);
        return 0;
    }

    fn add_quad(a: int, b: int, c: int, d: int, mat: int) -> int {
        add_tri(a, b, c, mat);
        add_tri(a, c, d, mat);
        return 0;
    }

    fn clear_model() -> int {
        vx.clear(); vy.clear(); vz.clear();
        tx.clear(); ty.clear(); tz.clear();
        sx.clear(); sy.clear();
        fa.clear(); fb.clear(); fc.clear(); fmat.clear();
        mat_r.clear(); mat_g.clear(); mat_b.clear();
        mat_spec.clear(); mat_amb.clear(); mat_rim.clear();
        pal.clear();
        double_sided = 0;
        model_zoom = 1;
        return 0;
    }

    // ================= モデル =================

    fn build_cube() -> int {
        model_name = "CUBE";
        model_zoom = 0.95;
        let s: number = 0.92;
        add_vert(0 - s, 0 - s, 0 - s);
        add_vert(s, 0 - s, 0 - s);
        add_vert(s, s, 0 - s);
        add_vert(0 - s, s, 0 - s);
        add_vert(0 - s, 0 - s, s);
        add_vert(s, 0 - s, s);
        add_vert(s, s, s);
        add_vert(0 - s, s, s);
        let m_front: int = add_mat(232, 72, 84, 0.35, 0.24, 0.04);
        let m_back: int = add_mat(240, 140, 52, 0.35, 0.24, 0.04);
        let m_right: int = add_mat(46, 196, 182, 0.35, 0.24, 0.04);
        let m_left: int = add_mat(66, 118, 240, 0.35, 0.24, 0.04);
        let m_top: int = add_mat(250, 204, 64, 0.35, 0.24, 0.04);
        let m_bot: int = add_mat(150, 88, 230, 0.35, 0.24, 0.04);
        add_quad(4, 5, 6, 7, m_front);
        add_quad(1, 0, 3, 2, m_back);
        add_quad(5, 1, 2, 6, m_right);
        add_quad(0, 4, 7, 3, m_left);
        add_quad(7, 6, 2, 3, m_top);
        add_quad(0, 1, 5, 4, m_bot);
        return 0;
    }

    fn add_mid(a: int, b: int, r: number) -> int {
        return add_vert_norm((vx[a] + vx[b]) / 2,
                             (vy[a] + vy[b]) / 2,
                             (vz[a] + vz[b]) / 2, r);
    }

    fn build_icosphere() -> int {
        model_name = "ICOSPHERE";
        model_zoom = 0.92;
        let r: number = 1.28;
        let t: number = (1 + Sqrt(5)) / 2;
        add_vert_norm(0 - 1, t, 0, r);
        add_vert_norm(1, t, 0, r);
        add_vert_norm(0 - 1, 0 - t, 0, r);
        add_vert_norm(1, 0 - t, 0, r);
        add_vert_norm(0, 0 - 1, t, r);
        add_vert_norm(0, 1, t, r);
        add_vert_norm(0, 0 - 1, 0 - t, r);
        add_vert_norm(0, 1, 0 - t, r);
        add_vert_norm(t, 0, 0 - 1, r);
        add_vert_norm(t, 0, 1, r);
        add_vert_norm(0 - t, 0, 0 - 1, r);
        add_vert_norm(0 - t, 0, 1, r);
        // 正二十面体の面 (外向き)
        let ba: list int;
        let bb: list int;
        let bc: list int;
        ba.push(0); bb.push(11); bc.push(5);
        ba.push(0); bb.push(5); bc.push(1);
        ba.push(0); bb.push(1); bc.push(7);
        ba.push(0); bb.push(7); bc.push(10);
        ba.push(0); bb.push(10); bc.push(11);
        ba.push(1); bb.push(5); bc.push(9);
        ba.push(5); bb.push(11); bc.push(4);
        ba.push(11); bb.push(10); bc.push(2);
        ba.push(10); bb.push(7); bc.push(6);
        ba.push(7); bb.push(1); bc.push(8);
        ba.push(3); bb.push(9); bc.push(4);
        ba.push(3); bb.push(4); bc.push(2);
        ba.push(3); bb.push(2); bc.push(6);
        ba.push(3); bb.push(6); bc.push(8);
        ba.push(3); bb.push(8); bc.push(9);
        ba.push(4); bb.push(9); bc.push(5);
        ba.push(2); bb.push(4); bc.push(11);
        ba.push(6); bb.push(2); bc.push(10);
        ba.push(8); bb.push(6); bc.push(7);
        ba.push(9); bb.push(8); bc.push(1);
        // 高さで色帯を分ける宝石風マテリアル
        let m_top: int = add_mat(120, 235, 255, 0.85, 0.2, 0.22);
        let m_mid: int = add_mat(52, 150, 250, 0.8, 0.18, 0.18);
        let m_bot: int = add_mat(128, 84, 240, 0.8, 0.18, 0.18);
        // 1回細分化して80面に
        let f: int = 0;
        while f < 20 {
            let a: int = ba[f];
            let b: int = bb[f];
            let c: int = bc[f];
            let mab: int = add_mid(a, b, r);
            let mbc: int = add_mid(b, c, r);
            let mca: int = add_mid(c, a, r);
            let cy: number = (vy[a] + vy[b] + vy[c]) / 3;
            let mat: int = m_mid;
            if cy > 0.42 { mat = m_top; }
            if cy < 0 - 0.42 { mat = m_bot; }
            add_tri(a, mab, mca, mat);
            add_tri(mab, b, mbc, mat);
            add_tri(mca, mbc, c, mat);
            add_tri(mab, mbc, mca, mat);
            f += 1;
        }
        return 0;
    }

    fn build_torus() -> int {
        model_name = "TORUS";
        let big_r: number = 0.95;
        let tube: number = 0.4;
        // 虹色6色 + チェッカー用の暗い変種6色
        add_mat(240, 80, 80, 0.55, 0.2, 0.08);
        add_mat(245, 160, 60, 0.55, 0.2, 0.08);
        add_mat(250, 220, 80, 0.55, 0.2, 0.08);
        add_mat(80, 210, 120, 0.55, 0.2, 0.08);
        add_mat(70, 160, 245, 0.55, 0.2, 0.08);
        add_mat(170, 100, 240, 0.55, 0.2, 0.08);
        add_mat(196, 62, 66, 0.55, 0.2, 0.08);
        add_mat(200, 128, 48, 0.55, 0.2, 0.08);
        add_mat(205, 178, 62, 0.55, 0.2, 0.08);
        add_mat(62, 172, 96, 0.55, 0.2, 0.08);
        add_mat(54, 128, 202, 0.55, 0.2, 0.08);
        add_mat(138, 78, 198, 0.55, 0.2, 0.08);
        let i: int = 0;
        while i <= torus_u {
            let u: number = i * 360 / torus_u;
            let cu: number = Cos(u);
            let su: number = Sin(u);
            let j: int = 0;
            while j <= torus_v {
                let v: number = j * 360 / torus_v;
                let ring: number = big_r + tube * Cos(v);
                add_vert(ring * cu, ring * su, tube * Sin(v));
                j += 1;
            }
            i += 1;
        }
        i = 0;
        while i < torus_u {
            let j: int = 0;
            while j < torus_v {
                let a: int = i * (torus_v + 1) + j;
                let b: int = (i + 1) * (torus_v + 1) + j;
                let mat: int = Floor(i * 6 / torus_u);
                if (i + j) % 2 == 1 { mat += 6; }
                add_quad(a, b, b + 1, a + 1, mat);
                j += 1;
            }
            i += 1;
        }
        return 0;
    }

    // 結晶1本: 六角柱 + 上下の錐。傾き(tilt_z)と向き(rot_y)を付けて配置。
    fn add_crystal(cx: number, cy: number, cz: number, scale: number,
                   tilt_z: number, rot_y: number, mat: int) -> int {
        // ローカル頂点: 0=下錐, 1-6=下リング, 7-12=上リング, 13=上錐
        let base: int = vx.length();
        let k: int = 0;
        while k < 14 {
            let px: number = 0;
            let py: number = 0;
            let pz: number = 0;
            if k == 0 {
                py = 0 - 0.95;
            } elif k == 13 {
                py = 1.5;
            } else {
                let idx: int = k - 1;
                let ring_r: number = 0.8;
                py = 0 - 0.3;
                if idx >= 6 {
                    idx -= 6;
                    ring_r = 1;
                    py = 0.52;
                }
                let th: number = idx * 60 + 30;
                px = ring_r * Cos(th);
                pz = ring_r * Sin(th);
            }
            px = px * scale;
            py = py * scale;
            pz = pz * scale;
            // Z軸傾き
            let x1: number = px * Cos(tilt_z) - py * Sin(tilt_z);
            let y1: number = px * Sin(tilt_z) + py * Cos(tilt_z);
            // Y軸回転
            let x2: number = x1 * Cos(rot_y) + pz * Sin(rot_y);
            let z2: number = 0 - x1 * Sin(rot_y) + pz * Cos(rot_y);
            add_vert(cx + x2, cy + y1, cz + z2);
            k += 1;
        }
        let i: int = 0;
        while i < 6 {
            let n: int = i + 1;
            if n >= 6 { n = 0; }
            let lo: int = base + 1 + i;
            let lon: int = base + 1 + n;
            let up: int = base + 7 + i;
            let upn: int = base + 7 + n;
            add_tri(lo, lon, base, mat);
            add_quad(lo, up, upn, lon, mat);
            add_tri(up, base + 13, upn, mat);
            i += 1;
        }
        return 0;
    }

    // 浮遊する小片 (正四面体)
    fn add_shard(cx: number, cy: number, cz: number, s: number,
                 rot_y: number, mat: int) -> int {
        let base: int = vx.length();
        let k: int = 0;
        while k < 4 {
            let px: number = s;
            let py: number = s;
            let pz: number = s;
            if k == 1 { px = 0 - s; pz = 0 - s; }
            if k == 2 { py = 0 - s; pz = 0 - s; }
            if k == 3 { px = 0 - s; py = 0 - s; }
            let x2: number = px * Cos(rot_y) + pz * Sin(rot_y);
            let z2: number = 0 - px * Sin(rot_y) + pz * Cos(rot_y);
            add_vert(cx + x2, cy + py, cz + z2);
            k += 1;
        }
        add_tri(base, base + 2, base + 1, mat);
        add_tri(base, base + 1, base + 3, mat);
        add_tri(base, base + 3, base + 2, mat);
        add_tri(base + 1, base + 2, base + 3, mat);
        return 0;
    }

    fn build_crystal() -> int {
        model_name = "CRYSTAL";
        let m_violet: int = add_mat(168, 92, 255, 0.95, 0.16, 0.4);
        let m_cyan: int = add_mat(80, 225, 255, 0.95, 0.16, 0.4);
        let m_magenta: int = add_mat(255, 92, 200, 0.95, 0.16, 0.4);
        let m_amber: int = add_mat(255, 186, 84, 0.9, 0.18, 0.32);
        add_crystal(0, 0 - 0.3, 0, 0.74, 6, 15, m_violet);
        add_crystal(0 - 0.78, 0 - 0.72, 0 - 0.25, 0.5, 0 - 24, 40, m_cyan);
        add_crystal(0.82, 0 - 0.78, 0.15, 0.44, 28, 0 - 30, m_magenta);
        add_crystal(0.45, 0 - 0.95, 0 - 0.55, 0.34, 14, 70, m_amber);
        add_crystal(0 - 0.42, 0 - 1.0, 0.5, 0.3, 0 - 12, 0 - 55, m_cyan);
        add_shard(1.18, 0.68, 0 - 0.4, 0.12, 30, m_cyan);
        add_shard(0 - 1.22, 0.42, 0.3, 0.1, 80, m_magenta);
        add_shard(0.9, 0.95, 0.5, 0.11, 10, m_amber);
        add_shard(0 - 0.95, 0.88, 0 - 0.55, 0.1, 55, m_violet);
        return 0;
    }

    fn build_ship() -> int {
        model_name = "STARFIGHTER";
        model_zoom = 1;
        double_sided = 1;
        let m_hull: int = add_mat(205, 216, 235, 0.7, 0.3, 0.12);
        let m_dark: int = add_mat(104, 118, 148, 0.6, 0.26, 0.1);
        let m_canopy: int = add_mat(64, 220, 255, 1, 0.3, 0.45);
        let m_accent: int = add_mat(255, 122, 48, 0.55, 0.22, 0.08);
        let m_glow: int = add_mat(120, 240, 255, 0.4, 0.95, 0.3);
        // 機首と胴体断面 (前 x=0.55 / 後 x=-0.95 の菱形)
        let nose: int = add_vert(1.6, 0, 0);
        let mt: int = add_vert(0.55, 0.28, 0);
        let mr: int = add_vert(0.55, 0, 0.34);
        let mb: int = add_vert(0.55, 0 - 0.24, 0);
        let ml: int = add_vert(0.55, 0, 0 - 0.34);
        let rt: int = add_vert(0 - 0.95, 0.34, 0);
        let rr: int = add_vert(0 - 0.95, 0.02, 0.46);
        let rb: int = add_vert(0 - 0.95, 0 - 0.3, 0);
        let rl: int = add_vert(0 - 0.95, 0.02, 0 - 0.46);
        let tail: int = add_vert(0 - 1.18, 0.05, 0);
        add_tri(nose, mt, mr, m_hull);
        add_tri(nose, mr, mb, m_dark);
        add_tri(nose, mb, ml, m_dark);
        add_tri(nose, ml, mt, m_hull);
        add_quad(mt, rt, rr, mr, m_hull);
        add_quad(mr, rr, rb, mb, m_dark);
        add_quad(mb, rb, rl, ml, m_dark);
        add_quad(ml, rl, rt, mt, m_hull);
        add_tri(rt, tail, rr, m_dark);
        add_tri(rr, tail, rb, m_dark);
        add_tri(rb, tail, rl, m_dark);
        add_tri(rl, tail, rt, m_dark);
        // キャノピー
        let cf: int = add_vert(0.78, 0.15, 0);
        let ct: int = add_vert(0.12, 0.5, 0);
        let cr: int = add_vert(0.12, 0.22, 0.2);
        let cl: int = add_vert(0.12, 0.22, 0 - 0.2);
        let cb: int = add_vert(0 - 0.48, 0.3, 0);
        add_tri(cf, ct, cr, m_canopy);
        add_tri(cf, cl, ct, m_canopy);
        add_tri(ct, cb, cr, m_canopy);
        add_tri(ct, cl, cb, m_canopy);
        // 主翼 (左右、後退翼) とアクセント帯
        let s: int = 1;
        while s >= 0 - 1 {
            let f: number = s;
            let wf: int = add_vert(0.3, 0 - 0.04, 0.3 * f);
            let wr: int = add_vert(0 - 0.95, 0 - 0.02, 0.42 * f);
            let wtr: int = add_vert(0 - 1.28, 0.1, 1.48 * f);
            let wtf: int = add_vert(0 - 0.52, 0.07, 1.48 * f);
            if s > 0 {
                add_quad(wf, wr, wtr, wtf, m_accent);
            } else {
                add_quad(wf, wtf, wtr, wr, m_accent);
            }
            let af: int = add_vert(0 - 0.18, 0.035, 0.78 * f);
            let ar: int = add_vert(0 - 1.05, 0.05, 0.82 * f);
            let atr: int = add_vert(0 - 1.22, 0.11, 1.42 * f);
            let atf: int = add_vert(0 - 0.58, 0.09, 1.42 * f);
            if s > 0 {
                add_quad(af, ar, atr, atf, m_hull);
            } else {
                add_quad(af, atf, atr, ar, m_hull);
            }
            // エンジン発光部
            let e0: int = add_vert(0 - 1.02, 0.02, 0.27 * f);
            let e1: int = add_vert(0 - 1.3, 0.16, 0.27 * f);
            let e2: int = add_vert(0 - 1.3, 0 - 0.12, 0.27 * f);
            let e3: int = add_vert(0 - 1.42, 0.02, 0.27 * f);
            add_tri(e0, e1, e3, m_glow);
            add_tri(e0, e3, e2, m_glow);
            s -= 2;
        }
        // 垂直尾翼
        let vf: int = add_vert(0 - 0.5, 0.3, 0);
        let vt: int = add_vert(0 - 1.02, 0.88, 0);
        let vb: int = add_vert(0 - 1.32, 0.28, 0);
        add_tri(vf, vt, vb, m_accent);
        return 0;
    }

    fn build_knot() -> int {
        model_name = "TORUS KNOT";
        model_zoom = 0.95;
        // 虹色グラデーション6色 (金属風にスペキュラ強め)
        add_mat(245, 84, 96, 0.8, 0.18, 0.14);
        add_mat(250, 160, 64, 0.8, 0.18, 0.14);
        add_mat(252, 224, 92, 0.8, 0.18, 0.14);
        add_mat(84, 220, 140, 0.8, 0.18, 0.14);
        add_mat(72, 170, 250, 0.8, 0.18, 0.14);
        add_mat(180, 104, 248, 0.8, 0.18, 0.14);
        let tube: number = 0.26;
        let scale: number = 0.4;
        // 中心曲線 (2,3) トーラス結び目
        let ccx: list number;
        let ccy: list number;
        let ccz: list number;
        let i: int = 0;
        while i < knot_seg {
            let th: number = i * 360 / knot_seg;
            let rr: number = 2 + Cos(3 * th);
            ccx.push(scale * rr * Cos(2 * th));
            ccy.push(scale * rr * Sin(2 * th));
            ccz.push(scale * Sin(3 * th));
            i += 1;
        }
        // 各点で接線に直交する枠を作り、断面リングを張る
        i = 0;
        while i <= knot_seg {
            let ci: int = i % knot_seg;
            let ip: int = (i + 1) % knot_seg;
            let im: int = (i - 1 + knot_seg) % knot_seg;
            let tvx: number = ccx[ip] - ccx[im];
            let tvy: number = ccy[ip] - ccy[im];
            let tvz: number = ccz[ip] - ccz[im];
            let tl: number = Sqrt(tvx * tvx + tvy * tvy + tvz * tvz);
            tvx = tvx / tl;
            tvy = tvy / tl;
            tvz = tvz / tl;
            // n1 = normalize(z軸 x 接線), n2 = 接線 x n1
            let n1x: number = 0 - tvy;
            let n1y: number = tvx;
            let n1l: number = Sqrt(n1x * n1x + n1y * n1y);
            n1x = n1x / n1l;
            n1y = n1y / n1l;
            let n2x: number = tvy * 0 - tvz * n1y;
            let n2y: number = tvz * n1x - tvx * 0;
            let n2z: number = tvx * n1y - tvy * n1x;
            let j: int = 0;
            while j <= knot_sides {
                let a: number = j * 360 / knot_sides;
                let ca: number = Cos(a) * tube;
                let sa: number = Sin(a) * tube;
                add_vert(ccx[ci] + ca * n1x + sa * n2x,
                         ccy[ci] + ca * n1y + sa * n2y,
                         ccz[ci] + sa * n2z);
                j += 1;
            }
            i += 1;
        }
        i = 0;
        while i < knot_seg {
            let j: int = 0;
            while j < knot_sides {
                let a: int = i * (knot_sides + 1) + j;
                let b: int = (i + 1) * (knot_sides + 1) + j;
                let mat: int = Floor(i * 6 / knot_seg);
                // 巻き方向はトーラスと逆 (枠の向きのため)
                add_quad(a, a + 1, b + 1, b, mat);
                j += 1;
            }
            i += 1;
        }
        return 0;
    }

    fn load_model(id: int) -> int {
        model_id = id;
        clear_model();
        if id == 1 {
            build_cube();
        } elif id == 2 {
            build_icosphere();
        } elif id == 3 {
            build_torus();
        } elif id == 4 {
            build_crystal();
        } elif id == 5 {
            build_ship();
        } else {
            build_knot();
        }
        zoom = model_zoom;
        zoom_target = model_zoom;
        vert_n = vx.length();
        face_n = fa.length();
        build_palette();
        return 0;
    }

    // ================= レンダラ =================

    @noyield
    fn draw_line(x1: number, y1: number, x2: number, y2: number) -> int {
        PenUp();
        Move(x1, y1);
        PenDown();
        Move(x2, y2);
        PenUp();
        return 0;
    }

    // Y軸回転 -> X軸回転 -> 透視投影
    @noyield
    fn transform_vertices() -> int {
        cos_yaw = Cos(yaw);
        sin_yaw = Sin(yaw);
        cos_pitch = Cos(pitch);
        sin_pitch = Sin(pitch);
        focal_eff = focal * zoom;
        dbg_min_sx = 999;
        dbg_max_sx = 0 - 999;
        dbg_min_sy = 999;
        dbg_max_sy = 0 - 999;
        let i: int = 0;
        while i < vert_n {
            let x: number = vx[i];
            let y: number = vy[i];
            let z: number = vz[i];
            let x1: number = x * cos_yaw + z * sin_yaw;
            let z1: number = 0 - x * sin_yaw + z * cos_yaw;
            let y2: number = y * cos_pitch - z1 * sin_pitch;
            let z2: number = y * sin_pitch + z1 * cos_pitch;
            tx[i] = x1;
            ty[i] = y2;
            tz[i] = z2;
            let depth: number = cam_dist - z2;
            if depth < 0.6 { depth = 0.6; }
            let sc: number = focal_eff / depth;
            sx[i] = x1 * sc;
            sy[i] = center_y + y2 * sc;
            if sx[i] < dbg_min_sx { dbg_min_sx = sx[i]; }
            if sx[i] > dbg_max_sx { dbg_max_sx = sx[i]; }
            if sy[i] < dbg_min_sy { dbg_min_sy = sy[i]; }
            if sy[i] > dbg_max_sy { dbg_max_sy = sy[i]; }
            i += 1;
        }
        return 0;
    }

    // 背面カリング + フラットシェーディング + 奥行きキー計算
    @noyield
    fn build_visible() -> int {
        // 光源方向とハーフベクトル (視線は +z)
        let la: number = light_angle;
        lx = Cos(la) * 0.72;
        ly = 0.58;
        lz = Sin(la) * 0.72;
        let ll: number = Sqrt(lx * lx + ly * ly + lz * lz);
        lx = lx / ll;
        ly = ly / ll;
        lz = lz / ll;
        hx = lx;
        hy = ly;
        hz = lz + 1;
        let hl: number = Sqrt(hx * hx + hy * hy + hz * hz);
        hx = hx / hl;
        hy = hy / hl;
        hz = hz / hl;
        vis_n = 0;
        let i: int = 0;
        while i < face_n {
            let a: int = fa[i];
            let b: int = fb[i];
            let c: int = fc[i];
            let area: number = (sx[b] - sx[a]) * (sy[c] - sy[a])
                             - (sy[b] - sy[a]) * (sx[c] - sx[a]);
            let ok: int = 1;
            let flip: number = 1;
            if area <= 0 {
                if double_sided == 1 {
                    flip = 0 - 1;
                } else {
                    ok = 0;
                }
            }
            if Abs(area) < 0.6 { ok = 0; }
            if ok == 1 {
                let e1x: number = tx[b] - tx[a];
                let e1y: number = ty[b] - ty[a];
                let e1z: number = tz[b] - tz[a];
                let e2x: number = tx[c] - tx[a];
                let e2y: number = ty[c] - ty[a];
                let e2z: number = tz[c] - tz[a];
                let nx: number = (e1y * e2z - e1z * e2y) * flip;
                let ny: number = (e1z * e2x - e1x * e2z) * flip;
                let nz: number = (e1x * e2y - e1y * e2x) * flip;
                let nl: number = Sqrt(nx * nx + ny * ny + nz * nz);
                if nl < 0.000001 {
                    ok = 0;
                } else {
                    nx = nx / nl;
                    ny = ny / nl;
                    nz = nz / nl;
                    let mat: int = fmat[i];
                    let ndl: number = nx * lx + ny * ly + nz * lz;
                    if ndl < 0 { ndl = 0; }
                    let bright: number = mat_amb[mat] + 0.95 * ndl;
                    let ndh: number = nx * hx + ny * hy + nz * hz;
                    if ndh < 0 { ndh = 0; }
                    let spec: number = ndh * ndh;
                    spec = spec * spec;
                    spec = spec * spec * mat_spec[mat];
                    let rim: number = 1 - Abs(nz);
                    spec += rim * rim * mat_rim[mat];
                    let lvl: int = 0;
                    if spec > 0.16 {
                        lvl = 16 + Floor(clamp01((spec - 0.16) * 2.4) * 7.99);
                    } else {
                        lvl = Floor(clamp01(bright) * 15.99);
                    }
                    let avgz: number = (tz[a] + tz[b] + tz[c]) / 3;
                    let key: int = Floor((avgz + 1.9) * 34);
                    if key < 0 { key = 0; }
                    if key > 127 { key = 127; }
                    vis_face[vis_n] = i;
                    vis_key[vis_n] = key;
                    vis_level[vis_n] = lvl;
                    vis_n += 1;
                }
            }
            i += 1;
        }
        dbg_vis = vis_n;
        return 0;
    }

    // バケットソート (奥から手前へ)。O(面数 + バケット数)。
    @noyield
    fn sort_visible() -> int {
        let k: int = 0;
        while k < 128 {
            bucket_count[k] = 0;
            k += 1;
        }
        let i: int = 0;
        while i < vis_n {
            bucket_count[vis_key[i]] += 1;
            i += 1;
        }
        let running: int = 0;
        k = 0;
        while k < 128 {
            let cnt: int = bucket_count[k];
            bucket_count[k] = running;
            running += cnt;
            k += 1;
        }
        i = 0;
        while i < vis_n {
            let key: int = vis_key[i];
            sorted_idx[bucket_count[key]] = i;
            bucket_count[key] += 1;
            i += 1;
        }
        return 0;
    }

    // 三角形を水平スキャンラインで塗る (fill_step 間隔)
    @noyield
    fn fill_tri(x0: number, y0: number, x1: number, y1: number,
                x2: number, y2: number) -> int {
        // y 昇順に並べ替え
        let tx_: number = 0;
        let ty_: number = 0;
        if y0 > y1 {
            tx_ = x0; ty_ = y0; x0 = x1; y0 = y1; x1 = tx_; y1 = ty_;
        }
        if y1 > y2 {
            tx_ = x1; ty_ = y1; x1 = x2; y1 = y2; x2 = tx_; y2 = ty_;
        }
        if y0 > y1 {
            tx_ = x0; ty_ = y0; x0 = x1; y0 = y1; x1 = tx_; y1 = ty_;
        }
        if y2 - y0 < 0.5 { return 0; }
        let s_long: number = (x2 - x0) / (y2 - y0);
        let s_top: number = 0;
        let s_bot: number = 0;
        if y1 - y0 > 0.001 { s_top = (x1 - x0) / (y1 - y0); }
        if y2 - y1 > 0.001 { s_bot = (x2 - x1) / (y2 - y1); }
        let y: number = Ceil(y0 / fill_step) * fill_step;
        while y <= y2 {
            let xl: number = x0 + s_long * (y - y0);
            let xr: number = 0;
            if y < y1 {
                xr = x0 + s_top * (y - y0);
            } else {
                xr = x1 + s_bot * (y - y1);
            }
            let lo: number = xl;
            let hi: number = xr;
            if lo > hi {
                let tmp: number = lo;
                lo = hi;
                hi = tmp;
            }
            if hi - lo < 1 { hi = lo + 1; }
            PenUp();
            Move(lo, y);
            PenDown();
            Move(hi, y);
            y += fill_step;
        }
        PenUp();
        return 0;
    }

    @noyield
    fn draw_faces() -> int {
        let s: int = 0;
        while s < vis_n {
            let vi: int = sorted_idx[s];
            let f: int = vis_face[vi];
            let a: int = fa[f];
            let b: int = fb[f];
            let c: int = fc[f];
            PenColor(pal[fmat[f] * 24 + vis_level[vi]]);
            PenSize(fill_step + 0.7);
            fill_tri(sx[a], sy[a], sx[b], sy[b], sx[c], sy[c]);
            if wire_on == 1 {
                PenColor("#0d1020");
                PenSize(1.3);
                draw_line(sx[a], sy[a], sx[b], sy[b]);
                draw_line(sx[b], sy[b], sx[c], sy[c]);
                draw_line(sx[c], sy[c], sx[a], sy[a]);
            }
            s += 1;
        }
        return 0;
    }

    @noyield
    fn draw_background() -> int {
        ClearPen();
        // 縦グラデーション (10段バンド)
        PenSize(38);
        let i: int = 0;
        while i < 10 {
            PenColor(bg_cols[i]);
            draw_line(0 - 242, 162 - i * 36, 242, 162 - i * 36);
            i += 1;
        }
        // 星空 (明滅つき)
        PenSize(2);
        i = 0;
        while i < star_x.length() {
            let tw: int = (i + Floor(frame_no / 12)) % 3;
            if star_b[i] == 2 && tw == 0 {
                PenColor("#e8efff");
            } elif star_b[i] >= 1 {
                PenColor("#93a7cc");
            } else {
                PenColor("#4d608c");
            }
            draw_line(star_x[i], star_y[i], star_x[i] + 1.6, star_y[i]);
            i += 1;
        }
        // モデル背後のハロー
        PenColor("#274b8a");
        PenSize(3);
        i = 0;
        while i < 40 {
            let a1: number = i * 9;
            let a2: number = (i + 1) * 9;
            draw_line(172 * Cos(a1), center_y + 152 * Sin(a1),
                      172 * Cos(a2), center_y + 152 * Sin(a2));
            i += 1;
        }
        // 地面グリッド (シンセウェーブ風の疑似パース)
        PenSize(1.6);
        PenColor("#1d3a6e");
        i = 0;
        while i < 6 {
            let gy: number = 0 - 92 - i * i * 3.4 - i * 7;
            let gw: number = 150 + i * 34;
            draw_line(0 - gw, gy, gw, gy);
            i += 1;
        }
        i = 0 - 6;
        while i <= 6 {
            draw_line(i * 13, 0 - 88, i * 52, 0 - 182);
            i += 1;
        }
        // 接地影 (楕円)
        PenColor("#050914");
        PenSize(5);
        let yy: number = 0 - 15;
        while yy <= 15 {
            let half: number = 106 * Sqrt(1 - (yy / 17) * (yy / 17));
            draw_line(0 - half, 0 - 126 + yy, half, 0 - 126 + yy);
            yy += 5;
        }
        return 0;
    }

    @noyield
    fn draw_hud() -> int {
        eng_text(0 - 232, 174, 2, "#cfe0ff",
                 Join("MODEL3D  ", model_name));
        eng_text(138, 174, 2, "#8fb0e8",
                 Join("FACES ", ToString(face_n)));
        if wire_on == 1 {
            eng_text(138, 158, 2, "#ffd23f", "WIRE");
        }
        if light_spin == 1 {
            eng_text(190, 158, 2, "#ffd23f", "LIGHT");
        }
        eng_text(0 - 232, 0 - 156, 2, "#7d94c4",
                 "DRAG ROTATE  W/S ZOOM  1-6 MODEL");
        eng_text(0 - 232, 0 - 170, 2, "#5d74a4",
                 "SPACE WIRE  L LIGHT  A AUTO  Q QUALITY  R RESET");
        return 0;
    }

    @noyield
    fn render_frame() -> int {
        draw_background();
        transform_vertices();
        build_visible();
        sort_visible();
        draw_faces();
        draw_hud();
        return 0;
    }

    // ================= 入力・更新 =================

    fn reset_view() -> int {
        yaw = 28;
        pitch = 0 - 16;
        vel_yaw = 0.7;
        vel_pitch = 0.1;
        zoom = 1;
        zoom_target = 1;
        auto_on = 1;
        return 0;
    }

    fn update() -> int {
        frame_no += 1;
        if eng_key_pressed("1") { load_model(1); }
        if eng_key_pressed("2") { load_model(2); }
        if eng_key_pressed("3") { load_model(3); }
        if eng_key_pressed("4") { load_model(4); }
        if eng_key_pressed("5") { load_model(5); }
        if eng_key_pressed("6") { load_model(6); }
        if eng_key_pressed("space") {
            wire_on = 1 - wire_on;
        }
        if eng_key_pressed("l") {
            light_spin = 1 - light_spin;
        }
        if eng_key_pressed("a") {
            auto_on = 1 - auto_on;
        }
        if eng_key_pressed("r") {
            reset_view();
        }
        if eng_key_pressed("q") {
            if fill_step == 3 {
                fill_step = 2;
            } elif fill_step == 2 {
                fill_step = 4;
            } else {
                fill_step = 3;
            }
        }
        if eng_key_down("w") {
            zoom_target = zoom_target * 1.03;
            if zoom_target > 1.9 { zoom_target = 1.9; }
        }
        if eng_key_down("s") {
            zoom_target = zoom_target / 1.03;
            if zoom_target < 0.55 { zoom_target = 0.55; }
        }
        zoom += (zoom_target - zoom) * 0.25;
        if light_spin == 1 {
            light_angle += 1.4;
        }
        // マウスドラッグ回転 + 慣性
        let mx: number = eng_mouse_x();
        let my: number = eng_mouse_y();
        if eng_mouse_down() {
            if dragging == 0 {
                dragging = 1;
                prev_mx = mx;
                prev_my = my;
            } else {
                let dx: number = mx - prev_mx;
                let dy: number = my - prev_my;
                yaw += dx * 0.45;
                pitch -= dy * 0.45;
                vel_yaw = vel_yaw * 0.45 + dx * 0.45 * 0.55;
                vel_pitch = vel_pitch * 0.45 - dy * 0.45 * 0.55;
                prev_mx = mx;
                prev_my = my;
            }
        } else {
            dragging = 0;
            yaw += vel_yaw;
            pitch += vel_pitch;
            vel_yaw = vel_yaw * 0.955;
            vel_pitch = vel_pitch * 0.955;
            if auto_on == 1 {
                vel_yaw += (0.7 - vel_yaw) * 0.015;
                vel_pitch += (0.1 - vel_pitch) * 0.01;
            }
        }
        if pitch > 82 {
            pitch = 82;
            vel_pitch = 0;
        }
        if pitch < 0 - 82 {
            pitch = 0 - 82;
            vel_pitch = 0;
        }
        return 0;
    }

    fn init_scene() -> int {
        // 背景グラデーション
        bg_cols.push("#04060f");
        bg_cols.push("#070d20");
        bg_cols.push("#0a1430");
        bg_cols.push("#0e1c42");
        bg_cols.push("#132650");
        bg_cols.push("#162c5c");
        bg_cols.push("#12234a");
        bg_cols.push("#0d1836");
        bg_cols.push("#081026");
        bg_cols.push("#05070f");
        // 星
        let i: int = 0;
        while i < 64 {
            star_x.push(eng_rand(0 - 238, 238));
            star_y.push(eng_rand(0 - 60, 178));
            star_b.push(eng_rand_int(0, 2));
            i += 1;
        }
        // 可視面リストとバケットを事前確保 (最大面数ぶん)
        i = 0;
        while i < 720 {
            vis_face.push(0);
            vis_key.push(0);
            vis_level.push(0);
            sorted_idx.push(0);
            i += 1;
        }
        i = 0;
        while i < 128 {
            bucket_count.push(0);
            i += 1;
        }
        eng_watch_key("4");
        eng_watch_key("5");
        eng_watch_key("6");
        eng_watch_key("l");
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        init_scene();
        load_model(4);
        reset_view();
        while true {
            eng_frame_begin();
            update();
            render_frame();
        }
        return 0;
    }
}
