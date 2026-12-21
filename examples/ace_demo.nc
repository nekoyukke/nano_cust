// Ace-combat style flight shooting built on engine/engine.nc
// ============================================================
// 本格3D版: 疑似3Dは廃止。すべてワールド座標 (x=東, y=北, z=上, 単位m)
// で配置し、自機の姿勢基底 (前/右/上ベクトル) を回転行列として
// カメラ座標へ変換して透視投影する。
//
// レンダリング:
//   - 高度マップ地形グリッド (山・谷・水面、高度別色分け、距離フォグ)
//   - 遠景山並みリング、直方体ポリゴンの建物・塔、ビルボード雲
//   - 敵機・自機は3Dポリゴンモデル (胴体/主翼/尾翼/垂直尾翼/キャノピー)
//     背面カリング + フラットシェーディング + バケット法ペインタ描画
//   - 近平面クリッピング (Sutherland-Hodgman) 付きポリゴンパイプライン
//
// 飛行力学 (速度ベクトルを持つ運動モデル):
//   - 推力 (スロットル + アフターバーナー) / 抗力 (寄生抗力 v^2 + 誘導抗力)
//   - 揚力は迎角依存。臨界迎角超で揚力低下 + 機首下げ (失速)
//   - ロールで揚力ベクトルが傾いて旋回。ピッチ操作はトリム迎角経由
//   - 重力とのエネルギー交換 (上昇で減速、降下で加速)、G荷重計算
//   - 高度による空気密度低下 (揚力・抗力・推力すべてに効く)
//
// 戦闘:
//   - 敵AIも同じ飛行力学で飛ぶ (追跡・回避ブレイク・フレア)
//   - ミサイルは比例航法 (PN) 誘導、推力/抗力/重力あり、近接信管
//   - フレアでミサイルを欺瞞できる (敵も使う)
//   - 機関砲は弾道計算 (初速 + 自機速度 + 重力落下)、3D距離で命中判定
//
// 操作:
//   W/S または ↑/↓ : ピッチ (既定は直感式: 上キーで上昇。Iキーで反転)
//   A/D または ←/→ : ロール (バンクすると揚力ベクトルが傾いて旋回)
//   Shift / C      : スロットル増 / 減 (Ctrlでも減)。最大でアフターバーナー
//   Space          : ミサイル発射 (ロックオン完了時のみ)
//   F またはクリック: 機関砲
//   G              : フレア放出
//   V              : 視点切替 (追跡視点 / コックピット視点)
//   P              : 一時停止
//   R              : リスタート
// ============================================================
import "../engine/engine.nc";

sprite Main {
    // ---- 調整可能パラメータ ----
    let enemy_total: int = 6;        // 敵機数
    let focal: number = 330;         // 焦点距離 px (視野角)
    let lock_time_need: number = 1.1; // ロックオン所要秒
    let missile_stock: int = 30;     // ミサイル搭載数
    let flare_stock: int = 24;       // フレア搭載数
    let terrain_cell: number = 760;  // 地形グリッド間隔 m
    let terrain_rad: int = 5;        // 地形グリッド半径 (セル)

    // ---- 自機 (位置/速度/姿勢基底) ----
    let px: number = 0; let py: number = 0; let pz: number = 1500;
    let pvx: number = 0; let pvy: number = 190; let pvz: number = 0;
    let pfx: number = 0; let pfy: number = 1; let pfz: number = 0;
    let prx: number = 1; let pry: number = 0; let prz: number = 0;
    let pux: number = 0; let puy: number = 0; let puz: number = 1;
    let throttle: number = 0.62;
    let ab_on: int = 0;
    let hp: number = 100;
    let alpha: number = 0;           // 迎角 deg
    let beta: number = 0;            // 横滑り角 deg
    let gload: number = 1;
    let speed: number = 190;
    let stall: int = 0;
    let blackout: number = 0;        // 0..1 高Gで視界が狭まる
    let invert_pitch: int = 0;
    let view_chase: int = 1;         // 1=追跡視点 0=コックピット
    let paused: int = 0;

    // ---- ゲーム状態 ----
    let state: int = 0;              // 0=戦闘中 1=クリア 2=撃墜
    let state_t: number = 0;
    let score: int = 0;
    let kills: int = 0;
    let missiles_left: int = 30;
    let flares_left: int = 24;
    let frame_no: int = 0;
    let dt: number = 0.033;
    let mission_t: number = 0;
    let msg_text: string = "";
    let msg_t: number = 0;
    let shake: number = 0;

    // ---- ロックオン / 武器 ----
    let lock_target: int = 0 - 1;
    let lock_timer: number = 0;
    let locked: int = 0;
    let lock_beep_t: number = 0;
    let missile_cd: number = 0;
    let gun_cd: number = 0;
    let flare_cd: number = 0;
    let warning: int = 0;
    let warn_beep_t: number = 0;

    // ---- カメラ (毎フレーム更新) ----
    let camx: number = 0; let camy: number = 0; let camz: number = 1500;
    let cfx: number = 0; let cfy: number = 1; let cfz: number = 0;
    let crx: number = 1; let cry: number = 0; let crz: number = 0;
    let cux: number = 0; let cuy: number = 0; let cuz: number = 1;
    // project() の結果
    let pr_x: number = 0; let pr_y: number = 0;
    let pr_f: number = 0; let pr_dist: number = 0; let pr_ok: int = 0;

    // ---- 飛行力学ワークエリア (自機/敵共用) ----
    let w_x: number = 0; let w_y: number = 0; let w_z: number = 0;
    let w_vx: number = 0; let w_vy: number = 0; let w_vz: number = 0;
    let w_fx: number = 0; let w_fy: number = 1; let w_fz: number = 0;
    let w_rx: number = 1; let w_ry: number = 0; let w_rz: number = 0;
    let w_ux: number = 0; let w_uy: number = 0; let w_uz: number = 1;
    let w_stick_p: number = 0;       // +で引き起こし
    let w_stick_r: number = 0;       // +で右ロール
    let w_thr: number = 0.62;
    let w_ab: int = 0;
    let w_alpha: number = 0; let w_beta: number = 0;
    let w_g: number = 1; let w_speed: number = 0; let w_stall: int = 0;

    // ---- 敵機 (位置/速度/姿勢基底/状態) ----
    let ex: list number; let ey: list number; let ez: list number;
    let evx: list number; let evy: list number; let evz: list number;
    let efx: list number; let efy: list number; let efz: list number;
    let erx: list number; let ery: list number; let erz: list number;
    let eux: list number; let euy: list number; let euz: list number;
    let ehp: list number; let ealive: list int;
    let eai_t: list number; let eshoot_t: list number;
    let eflare_t: list number; let esmoke_t: list number;
    let eevade: list number;         // 回避機動の残り秒
    let ebank_dir: list number;

    // ---- ミサイル ----
    let mx: list number; let my: list number; let mz: list number;
    let mvx: list number; let mvy: list number; let mvz: list number;
    let mtarget: list int;           // 敵index、-1 で自機狙い
    let mfriend: list int;           // 1=自機のミサイル
    let mlife: list number; let mage: list number;
    let mdecoy: list int;            // フレアindex、-1でなし

    // ---- フレア ----
    let fx: list number; let fy: list number; let fz: list number;
    let fvx: list number; let fvy: list number; let fvz: list number;
    let flife: list number; let fowner: list int; // -1=自機, それ以外=敵index

    // ---- 機関砲弾 ----
    let bx: list number; let by: list number; let bz: list number;
    let bvx: list number; let bvy: list number; let bvz: list number;
    let blife: list number; let bfriend: list int;

    // ---- パーティクル (煙・炎・火花、ワールド座標) ----
    let qx: list number; let qy: list number; let qz: list number;
    let qvx: list number; let qvy: list number; let qvz: list number;
    let qlife: list number; let qsize: list number;
    let qtype: list int;             // 0=煙 1=炎 2=火花
    let qcolor: list string;

    // ---- 雲 (ビルボード) ----
    let cx: list number; let cy: list number; let cz: list number;
    let csize: list number;
    let cloud_count: int = 14;

    // ---- 戦闘機3Dモデル (ローカル座標: 右, 前, 上) ----
    let jvx: list number; let jvy: list number; let jvz: list number;
    let jfa: list int; let jfb: list int; let jfc: list int;
    let jfmat: list int;
    let jwx: list number; let jwy: list number; let jwz: list number;

    // ---- ポリゴン描画キュー (ペインタ法) ----
    let qx1: list number; let qy1: list number;
    let qx2: list number; let qy2: list number;
    let qx3: list number; let qy3: list number;
    let qdepth: list number; let qcol: list string; let qstep: list number;
    let q_n: int = 0;
    let bucket_count: list int; let sorted_idx: list int;
    // 近平面クリッピング用ワーク
    let cl_x: list number; let cl_y: list number; let cl_z: list number;
    let cl2_x: list number; let cl2_y: list number; let cl2_z: list number;

    let hex_digits: string = "0123456789abcdef";
    let init_done: int = 0;
    let dbg_faces: int = 0;
    let dbg_lines: int = 0;

    // 音の埋め込み宣言 (呼ばれない。リテラルがあると .sb3 に入る)
    fn declare_sounds() -> int {
        PlaySound("sounds/shot.wav");
        PlaySound("sounds/hit.wav");
        PlaySound("sounds/kill.wav");
        PlaySound("sounds/hurt.wav");
        PlaySound("sounds/coin.wav");
        PlaySound("sounds/goal.wav");
        return 0;
    }

    fn clamp(v: number, lo: number, hi: number) -> number {
        if v < lo { return lo; }
        if v > hi { return hi; }
        return v;
    }

    fn num_text(v: number) -> string {
        return ToString(Round(v));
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

    // RGBに明るさと距離フォグ (空色へ寄せる) を適用して色文字列にする
    @noyield
    fn rgb_fog(r: number, g: number, b: number,
               bright: number, depth: number) -> string {
        let fog: number = clamp((depth - 2500) / 9000, 0, 0.82);
        let rr: number = r * bright * (1 - fog) + 168 * fog;
        let gg: number = g * bright * (1 - fog) + 205 * fog;
        let bb: number = b * bright * (1 - fog) + 235 * fog;
        return Join("#", Join(hex2(rr), Join(hex2(gg), hex2(bb))));
    }

    // 地形高度 (解析関数。ワールドのどこでも同じ地形が続く)
    // Sin/Cosは度数法なので係数は「度/m」
    @noyield
    fn terrain_h(x: number, y: number) -> number {
        let h: number = 0 - 90;
        h += 240 * Sin(x * 0.021 + 97) * Cos(y * 0.017 - 34);
        h += 130 * Sin((x + y) * 0.043 + 12);
        let ridge: number = Abs(Sin(x * 0.011 - y * 0.007 + 40));
        h += 660 * (1 - ridge) * (1 - ridge);
        h += 55 * Sin(x * 0.13) * Sin(y * 0.11 + 55);
        h += 22 * Sin(x * 0.31 + y * 0.23);
        return h;
    }

    // 決定論的ハッシュ 0..1 (建物配置用)
    @noyield
    fn hash2(a: number, b: number) -> number {
        let h: number = Sin(a * 127.1 + b * 311.7) * 437.585;
        return h - Floor(h);
    }

    fn add_vert(r: number, f: number, u: number) -> int {
        jvx.push(r); jvy.push(f); jvz.push(u);
        jwx.push(0); jwy.push(0); jwz.push(0);
        return 0;
    }

    fn add_face(a: int, b: int, c: int, mat: int) -> int {
        jfa.push(a); jfb.push(b); jfc.push(c); jfmat.push(mat);
        return 0;
    }

    // 戦闘機モデル: mat 0=胴体 1=翼(両面) 2=キャノピー 3=アクセント(両面)
    fn build_jet_model() -> int {
        add_vert(0, 15, 0);          // 0 機首
        add_vert(0, 8, 1.2);         // 1 キャノピー前基部
        add_vert(0, 4, 2.6);         // 2 キャノピー頂
        add_vert(0, 0 - 3, 1.7);     // 3 背
        add_vert(0, 0 - 11, 1.5);    // 4 尾部上
        add_vert(2.4, 6, 0 - 0.4);   // 5 右頬
        add_vert(0 - 2.4, 6, 0 - 0.4); // 6 左頬
        add_vert(0, 7, 0 - 1.6);     // 7 腹前
        add_vert(2.6, 0 - 4, 0 - 0.8); // 8 右インテーク後
        add_vert(0 - 2.6, 0 - 4, 0 - 0.8); // 9 左インテーク後
        add_vert(0, 0 - 6, 0 - 1.5); // 10 腹後
        add_vert(10.5, 0 - 5.5, 0.1);  // 11 右翼端前
        add_vert(10.5, 0 - 8.5, 0.1);  // 12 右翼端後
        add_vert(2.4, 0 - 9.5, 0.2);   // 13 右翼根後
        add_vert(0 - 10.5, 0 - 5.5, 0.1); // 14 左翼端前
        add_vert(0 - 10.5, 0 - 8.5, 0.1); // 15 左翼端後
        add_vert(0 - 2.4, 0 - 9.5, 0.2);  // 16 左翼根後
        add_vert(5.5, 0 - 13.5, 0.5);  // 17 右水平尾翼端
        add_vert(0 - 5.5, 0 - 13.5, 0.5); // 18 左水平尾翼端
        add_vert(0, 0 - 12.5, 0 - 1.2);   // 19 尾部下
        add_vert(1.8, 0 - 10.5, 4.6);  // 20 右垂直尾翼頂
        add_vert(1.8, 0 - 6, 1.2);     // 21 右垂直尾翼前基部
        add_vert(0 - 1.8, 0 - 10.5, 4.6); // 22 左垂直尾翼頂
        add_vert(0 - 1.8, 0 - 6, 1.2);    // 23 左垂直尾翼前基部
        add_vert(1.1, 0 - 13, 0 - 0.2);   // 24 右ノズル
        add_vert(0 - 1.1, 0 - 13, 0 - 0.2); // 25 左ノズル
        // 機首・キャノピー
        add_face(0, 1, 5, 3); add_face(0, 6, 1, 3);
        add_face(0, 5, 7, 0); add_face(0, 7, 6, 0);
        add_face(1, 2, 5, 2); add_face(1, 6, 2, 2);
        add_face(2, 8, 5, 0); add_face(2, 6, 9, 0);
        add_face(2, 3, 8, 0); add_face(2, 9, 3, 0);
        // 胴体下部・側面
        add_face(5, 7, 10, 0); add_face(5, 10, 8, 0);
        add_face(6, 10, 7, 0); add_face(6, 9, 10, 0);
        add_face(3, 8, 13, 0); add_face(3, 13, 4, 0);
        add_face(3, 16, 9, 0); add_face(3, 4, 16, 0);
        add_face(8, 10, 19, 0); add_face(8, 19, 13, 0);
        add_face(9, 19, 10, 0); add_face(9, 16, 19, 0);
        add_face(4, 13, 19, 0); add_face(4, 19, 16, 0);
        // 主翼 (両面)
        add_face(8, 11, 12, 1); add_face(8, 12, 13, 1);
        add_face(9, 15, 14, 1); add_face(9, 16, 15, 1);
        // 水平尾翼 (両面)
        add_face(13, 17, 19, 1); add_face(16, 19, 18, 1);
        // 垂直尾翼 (両面・アクセント色)
        add_face(21, 20, 13, 3); add_face(23, 16, 22, 3);
        return 0;
    }

    fn init_once() -> int {
        if init_done == 1 { return 0; }
        init_done = 1;
        eng_watch_key("i");
        eng_watch_key("g");
        eng_watch_key("p");
        eng_watch_key("control");
        build_jet_model();
        // ポリゴンキュー容量確保 (最大1000面)
        let i: int = 0;
        while i < 1000 {
            qx1.push(0); qy1.push(0); qx2.push(0); qy2.push(0);
            qx3.push(0); qy3.push(0); qdepth.push(0);
            qcol.push(""); qstep.push(4); sorted_idx.push(0);
            i += 1;
        }
        i = 0;
        while i < 96 {
            bucket_count.push(0);
            i += 1;
        }
        i = 0;
        while i < 8 {
            cl_x.push(0); cl_y.push(0); cl_z.push(0);
            cl2_x.push(0); cl2_y.push(0); cl2_z.push(0);
            i += 1;
        }
        return 0;
    }

    // 姿勢基底をヨー/ピッチ/ロール (度) から作る。ヨーは方位 (0=北, 時計回り)
    // 結果はワークエリア w_f/w_r/w_u に入る
    fn basis_from_ypr(yaw: number, pitch: number, roll: number) -> int {
        let cy: number = Cos(yaw); let sy: number = Sin(yaw);
        let cp: number = Cos(pitch); let sp: number = Sin(pitch);
        // 前ベクトル: 北基準、方位yaw、上昇角pitch
        w_fx = sy * cp; w_fy = cy * cp; w_fz = sp;
        // ロールなし右ベクトル (水平)
        let rx0: number = cy; let ry0: number = 0 - sy; let rz0: number = 0;
        // ロールなし上ベクトル = R x F
        let ux0: number = ry0 * w_fz - rz0 * w_fy;
        let uy0: number = rz0 * w_fx - rx0 * w_fz;
        let uz0: number = rx0 * w_fy - ry0 * w_fx;
        let cr: number = Cos(roll); let sr: number = Sin(roll);
        // 右ロールで右ベクトルが下がる
        w_rx = rx0 * cr - ux0 * sr;
        w_ry = ry0 * cr - uy0 * sr;
        w_rz = rz0 * cr - uz0 * sr;
        w_ux = ux0 * cr + rx0 * sr;
        w_uy = uy0 * cr + ry0 * sr;
        w_uz = uz0 * cr + rz0 * sr;
        return 0;
    }

    fn spawn_enemy(i: int) -> int {
        // 自機前方に散らして配置。向きは自機へ向かう/横切る
        let side: number = (i % 3 - 1) * 1400 + Random(0 - 500, 500);
        let ahead: number = 2600 + i * 900 + Random(0, 700);
        ex[i] = px + pfx * ahead + prx * side;
        ey[i] = py + pfy * ahead + pry * side;
        ez[i] = pz + Random(0 - 250, 350);
        if ez[i] < 700 { ez[i] = 700; }
        let yaw: number = 180 + (i % 3 - 1) * 35 + Random(0 - 15, 15);
        basis_from_ypr(yaw, Random(0 - 4, 4), 0);
        efx[i] = w_fx; efy[i] = w_fy; efz[i] = w_fz;
        erx[i] = w_rx; ery[i] = w_ry; erz[i] = w_rz;
        eux[i] = w_ux; euy[i] = w_uy; euz[i] = w_uz;
        let sp: number = 175;
        evx[i] = w_fx * sp; evy[i] = w_fy * sp; evz[i] = w_fz * sp;
        ehp[i] = 60;
        ealive[i] = 1;
        eai_t[i] = Random(0, 2);
        eshoot_t[i] = Random(7, 13);
        eflare_t[i] = 0;
        esmoke_t[i] = 0;
        eevade[i] = 0;
        ebank_dir[i] = 1;
        if i % 2 == 0 { ebank_dir[i] = 0 - 1; }
        return 0;
    }

    fn reset_mission() -> int {
        px = 0; py = 0; pz = 1500;
        pvx = 0; pvy = 190; pvz = 0;
        pfx = 0; pfy = 1; pfz = 0;
        prx = 1; pry = 0; prz = 0;
        pux = 0; puy = 0; puz = 1;
        throttle = 0.62; ab_on = 0;
        hp = 100; alpha = 0; beta = 0; gload = 1; speed = 190;
        stall = 0; blackout = 0; paused = 0;
        state = 0; state_t = 0; score = 0; kills = 0;
        missiles_left = missile_stock;
        flares_left = flare_stock;
        mission_t = 0; msg_text = ""; msg_t = 0; shake = 0;
        lock_target = 0 - 1; lock_timer = 0; locked = 0;
        missile_cd = 0; gun_cd = 0; flare_cd = 0; warning = 0;
        // 敵リスト確保
        ex.clear(); ey.clear(); ez.clear();
        evx.clear(); evy.clear(); evz.clear();
        efx.clear(); efy.clear(); efz.clear();
        erx.clear(); ery.clear(); erz.clear();
        eux.clear(); euy.clear(); euz.clear();
        ehp.clear(); ealive.clear(); eai_t.clear(); eshoot_t.clear();
        eflare_t.clear(); esmoke_t.clear(); eevade.clear();
        ebank_dir.clear();
        let i: int = 0;
        while i < enemy_total {
            ex.push(0); ey.push(0); ez.push(0);
            evx.push(0); evy.push(0); evz.push(0);
            efx.push(0); efy.push(1); efz.push(0);
            erx.push(1); ery.push(0); erz.push(0);
            eux.push(0); euy.push(0); euz.push(1);
            ehp.push(60); ealive.push(1); eai_t.push(0);
            eshoot_t.push(3); eflare_t.push(0); esmoke_t.push(0);
            eevade.push(0); ebank_dir.push(1);
            spawn_enemy(i);
            i += 1;
        }
        mx.clear(); my.clear(); mz.clear();
        mvx.clear(); mvy.clear(); mvz.clear();
        mtarget.clear(); mfriend.clear(); mlife.clear();
        mage.clear(); mdecoy.clear();
        fx.clear(); fy.clear(); fz.clear();
        fvx.clear(); fvy.clear(); fvz.clear();
        flife.clear(); fowner.clear();
        bx.clear(); by.clear(); bz.clear();
        bvx.clear(); bvy.clear(); bvz.clear();
        blife.clear(); bfriend.clear();
        qx.clear(); qy.clear(); qz.clear();
        qvx.clear(); qvy.clear(); qvz.clear();
        qlife.clear(); qsize.clear(); qtype.clear(); qcolor.clear();
        // 雲
        cx.clear(); cy.clear(); cz.clear(); csize.clear();
        i = 0;
        while i < cloud_count {
            cx.push(Random(0 - 7000, 7000));
            cy.push(Random(0 - 7000, 7000));
            cz.push(Random(1100, 2600));
            csize.push(Random(220, 520));
            i += 1;
        }
        return 0;
    }

    fn show_msg(text: string) -> int {
        msg_text = text;
        msg_t = 2.6;
        return 0;
    }

    fn spawn_particle(x: number, y: number, z: number,
                      vx: number, vy: number, vz: number,
                      life: number, size: number, type: int,
                      color: string) -> int {
        if qx.length() > 260 { return 0; }
        qx.push(x); qy.push(y); qz.push(z);
        qvx.push(vx); qvy.push(vy); qvz.push(vz);
        qlife.push(life); qsize.push(size);
        qtype.push(type); qcolor.push(color);
        return 0;
    }

    fn spawn_burst(x: number, y: number, z: number, n: int,
                   spd: number, life: number) -> int {
        let i: int = 0;
        while i < n {
            let a: number = Random(0, 360);
            let e: number = Random(0 - 70, 70);
            let s: number = spd * Random(0.3, 1.1);
            let col: string = "#ffb03a";
            if i % 3 == 1 { col = "#ff6a2a"; }
            if i % 3 == 2 { col = "#5a5a5a"; }
            spawn_particle(x, y, z,
                Cos(e) * Cos(a) * s, Cos(e) * Sin(a) * s, Sin(e) * s,
                life * Random(0.6, 1.3), Random(14, 30), 1, col);
            i += 1;
        }
        return 0;
    }

    // ================= 飛行力学 =================
    // ワークエリアの機体を h 秒進める。入力は w_stick_p/r, w_thr, w_ab。
    // 力: 推力(機首方向) + 揚力(迎角依存、機体上方向に垂直な速度成分)
    //     + 抗力(速度反対、寄生+誘導) + 重力 + 横滑り減衰
    fn phys_step(h: number) -> int {
        let sp: number = Sqrt(w_vx * w_vx + w_vy * w_vy + w_vz * w_vz);
        if sp < 1 { sp = 1; }
        w_speed = sp;
        // 速度の機体座標成分から迎角・横滑り角
        let vf: number = w_vx * w_fx + w_vy * w_fy + w_vz * w_fz;
        let vr: number = w_vx * w_rx + w_vy * w_ry + w_vz * w_rz;
        let vu: number = w_vx * w_ux + w_vy * w_uy + w_vz * w_uz;
        let vfc: number = vf;
        if vfc < 20 { vfc = 20; }
        w_alpha = Atan((0 - vu) / vfc);
        w_beta = Atan(vr / vfc);
        // 空気密度 (高度で低下)
        let rho: number = clamp(Exp((0 - w_z) / 8500), 0.22, 1.05);
        // 揚力係数: 線形域 -> 臨界迎角16度で最大 -> 失速で低下
        let cl: number = 0;
        w_stall = 0;
        if w_alpha <= 16 {
            cl = 0.09 * w_alpha + 0.04;
        } else {
            w_stall = 1;
            cl = 1.48 - (w_alpha - 16) * 0.055;
            if cl < 0.45 { cl = 0.45; }
        }
        if w_alpha < 0 - 12 {
            w_stall = 1;
            cl = 0 - 1.04 + (0 - 12 - w_alpha) * 0.05;
            if cl > 0 - 0.4 { cl = 0 - 0.4; }
        }
        let qlift: number = 0.00085 * rho * sp * sp;
        let lift_acc: number = qlift * cl;
        w_g = lift_acc / 9.81;
        // 揚力方向: 機体上ベクトルの速度垂直成分
        let vhx: number = w_vx / sp;
        let vhy: number = w_vy / sp;
        let vhz: number = w_vz / sp;
        let udv: number = w_ux * vhx + w_uy * vhy + w_uz * vhz;
        let lx: number = w_ux - vhx * udv;
        let ly: number = w_uy - vhy * udv;
        let lz: number = w_uz - vhz * udv;
        let ll: number = Sqrt(lx * lx + ly * ly + lz * lz);
        if ll < 0.001 {
            lx = w_ux; ly = w_uy; lz = w_uz; ll = 1;
        }
        lx = lx / ll; ly = ly / ll; lz = lz / ll;
        // 抗力: 寄生 (v^2) + 誘導 (CL^2) + 失速時の追加
        let drag_acc: number = rho * 0.00020 * sp * sp
            + qlift * 0.11 * cl * cl;
        if w_stall == 1 { drag_acc += rho * 0.00016 * sp * sp; }
        // 推力: スロットル + アフターバーナー、密度で低下
        let thrust_acc: number = w_thr * 13 * (0.35 + 0.65 * rho);
        if w_ab == 1 { thrust_acc += 9.5 * (0.35 + 0.65 * rho); }
        // 加速度合成
        let ax: number = w_fx * thrust_acc + lx * lift_acc
            - vhx * drag_acc - w_rx * vr * 0.22;
        let ay: number = w_fy * thrust_acc + ly * lift_acc
            - vhy * drag_acc - w_ry * vr * 0.22;
        let az: number = w_fz * thrust_acc + lz * lift_acc
            - vhz * drag_acc - w_rz * vr * 0.22 - 9.81;
        w_vx += ax * h; w_vy += ay * h; w_vz += az * h;
        w_x += w_vx * h; w_y += w_vy * h; w_z += w_vz * h;

        // ---- 姿勢更新 ----
        let authority: number = clamp(sp / 140, 0.32, 1);
        if w_stall == 1 { authority = authority * 0.55; }
        // ロール (前軸まわり): 右ロールで右ベクトルが下がる
        let roll_rate: number = w_stick_r * 118 * authority;
        let ra: number = roll_rate * h;
        let cr: number = Cos(ra); let sr: number = Sin(ra);
        let nrx: number = w_rx * cr - w_ux * sr;
        let nry: number = w_ry * cr - w_uy * sr;
        let nrz: number = w_rz * cr - w_uz * sr;
        w_ux = w_ux * cr + w_rx * sr;
        w_uy = w_uy * cr + w_ry * sr;
        w_uz = w_uz * cr + w_rz * sr;
        w_rx = nrx; w_ry = nry; w_rz = nrz;
        // ピッチ: スティックはトリム迎角を動かし、機首が追従する。
        // 引き起こすと迎角が増えて揚力が増え、飛行経路が曲がる。
        // バンク中に引くと回転軸 (右ベクトル) が傾いているため針路も変わる。
        let alpha_1g: number = 14;
        if qlift > 0.5 {
            alpha_1g = clamp((9.81 / qlift - 0.04) / 0.09, 0 - 2, 14);
        }
        let trim: number = alpha_1g + w_stick_p * 11;
        if w_stick_p < 0 { trim = alpha_1g + w_stick_p * 13; }
        if trim > 19 { trim = 19; }
        if trim < 0 - 14 { trim = 0 - 14; }
        let pitch_rate: number = clamp((trim - w_alpha) * 1.6,
                                       0 - 38, 38) * authority;
        if w_alpha > 16 {
            // 失速: 機首下げモーメント
            pitch_rate -= (w_alpha - 16) * 2.4;
        }
        let pa: number = pitch_rate * h;
        let cp: number = Cos(pa); let spp: number = Sin(pa);
        let nfx: number = w_fx * cp + w_ux * spp;
        let nfy: number = w_fy * cp + w_uy * spp;
        let nfz: number = w_fz * cp + w_uz * spp;
        w_ux = w_ux * cp - w_fx * spp;
        w_uy = w_uy * cp - w_fy * spp;
        w_uz = w_uz * cp - w_fz * spp;
        w_fx = nfx; w_fy = nfy; w_fz = nfz;
        // ヨー安定 (風見鶏): 横滑りを消す方向へ機首が向く
        let yaw_rate: number = clamp(w_beta * 1.4, 0 - 26, 26);
        let ya: number = yaw_rate * h;
        let cy2: number = Cos(ya); let sy2: number = Sin(ya);
        nfx = w_fx * cy2 + w_rx * sy2;
        nfy = w_fy * cy2 + w_ry * sy2;
        nfz = w_fz * cy2 + w_rz * sy2;
        w_rx = w_rx * cy2 - w_fx * sy2;
        w_ry = w_ry * cy2 - w_fy * sy2;
        w_rz = w_rz * cy2 - w_fz * sy2;
        w_fx = nfx; w_fy = nfy; w_fz = nfz;
        // 再直交化: F正規化, R = F x U, U = R x F
        let fl: number = Sqrt(w_fx * w_fx + w_fy * w_fy + w_fz * w_fz);
        w_fx = w_fx / fl; w_fy = w_fy / fl; w_fz = w_fz / fl;
        nrx = w_fy * w_uz - w_fz * w_uy;
        nry = w_fz * w_ux - w_fx * w_uz;
        nrz = w_fx * w_uy - w_fy * w_ux;
        let rl: number = Sqrt(nrx * nrx + nry * nry + nrz * nrz);
        if rl > 0.001 {
            w_rx = nrx / rl; w_ry = nry / rl; w_rz = nrz / rl;
        }
        w_ux = w_ry * w_fz - w_rz * w_fy;
        w_uy = w_rz * w_fx - w_rx * w_fz;
        w_uz = w_rx * w_fy - w_ry * w_fx;
        return 0;
    }

    fn load_player() -> int {
        w_x = px; w_y = py; w_z = pz;
        w_vx = pvx; w_vy = pvy; w_vz = pvz;
        w_fx = pfx; w_fy = pfy; w_fz = pfz;
        w_rx = prx; w_ry = pry; w_rz = prz;
        w_ux = pux; w_uy = puy; w_uz = puz;
        return 0;
    }

    fn store_player() -> int {
        px = w_x; py = w_y; pz = w_z;
        pvx = w_vx; pvy = w_vy; pvz = w_vz;
        pfx = w_fx; pfy = w_fy; pfz = w_fz;
        prx = w_rx; pry = w_ry; prz = w_rz;
        pux = w_ux; puy = w_uy; puz = w_uz;
        alpha = w_alpha; beta = w_beta; gload = w_g;
        speed = w_speed; stall = w_stall;
        return 0;
    }

    fn load_enemy(i: int) -> int {
        w_x = ex[i]; w_y = ey[i]; w_z = ez[i];
        w_vx = evx[i]; w_vy = evy[i]; w_vz = evz[i];
        w_fx = efx[i]; w_fy = efy[i]; w_fz = efz[i];
        w_rx = erx[i]; w_ry = ery[i]; w_rz = erz[i];
        w_ux = eux[i]; w_uy = euy[i]; w_uz = euz[i];
        return 0;
    }

    fn store_enemy(i: int) -> int {
        ex[i] = w_x; ey[i] = w_y; ez[i] = w_z;
        evx[i] = w_vx; evy[i] = w_vy; evz[i] = w_vz;
        efx[i] = w_fx; efy[i] = w_fy; efz[i] = w_fz;
        erx[i] = w_rx; ery[i] = w_ry; erz[i] = w_rz;
        eux[i] = w_ux; euy[i] = w_uy; euz[i] = w_uz;
        return 0;
    }

    // 方位 (0=北, 時計回り) を前ベクトルから
    fn heading_of(fx: number, fy: number) -> number {
        let h: number = 0;
        if fy == 0 {
            if fx >= 0 { h = 90; } else { h = 270; }
        } else {
            h = Atan(fx / fy);
            if fy < 0 { h += 180; }
        }
        while h < 0 { h += 360; }
        while h >= 360 { h -= 360; }
        return h;
    }

    // ================= 武器・損傷 =================

    fn damage_enemy(i: int, dmg: number) -> int {
        if ealive[i] == 0 { return 0; }
        ehp[i] -= dmg;
        spawn_burst(ex[i], ey[i], ez[i], 6, 26, 0.7);
        if ehp[i] <= 0 {
            ealive[i] = 0;
            kills += 1;
            score += 1000;
            spawn_burst(ex[i], ey[i], ez[i], 42, 55, 1.8);
            eng_sfx("kill");
            show_msg("SPLASH! BANDIT DOWN");
            if lock_target == i {
                lock_target = 0 - 1; lock_timer = 0; locked = 0;
            }
            if kills >= enemy_total && state == 0 {
                state = 1; state_t = 0;
                score += 2000;
                eng_sfx("goal");
            }
        } else {
            eng_sfx("hit");
            // 被弾したら回避機動
            eevade[i] = 2.2;
        }
        return 0;
    }

    fn damage_player(dmg: number) -> int {
        if state != 0 { return 0; }
        hp -= dmg;
        shake = 5;
        eng_shake(4);
        eng_sfx("hurt");
        spawn_burst(px, py, pz, 8, 30, 0.8);
        if hp <= 0 {
            hp = 0;
            state = 2; state_t = 0;
            spawn_burst(px, py, pz, 60, 70, 2.2);
            show_msg("YOU ARE SHOT DOWN");
        } else {
            show_msg("HIT! HULL DAMAGED");
        }
        return 0;
    }

    fn fire_missile(friend: int, target: int,
                    sx: number, sy: number, sz: number,
                    sfx: number, sfy: number, sfz: number,
                    svx: number, svy: number, svz: number) -> int {
        mx.push(sx + sfx * 18); my.push(sy + sfy * 18);
        mz.push(sz + sfz * 18 - 2);
        mvx.push(svx + sfx * 55); mvy.push(svy + sfy * 55);
        mvz.push(svz + sfz * 55);
        mtarget.push(target); mfriend.push(friend);
        mlife.push(20); mage.push(0); mdecoy.push(0 - 1);
        eng_sfx("shot");
        return 0;
    }

    fn deploy_flare(owner: int,
                    sx: number, sy: number, sz: number,
                    sfx: number, sfy: number, sfz: number,
                    srx: number, sry: number, srz: number,
                    svx: number, svy: number, svz: number) -> int {
        fx.push(sx - sfx * 14); fy.push(sy - sfy * 14);
        fz.push(sz - sfz * 14);
        let side: number = Random(0 - 26, 26);
        fvx.push(svx - sfx * 34 + srx * side);
        fvy.push(svy - sfy * 34 + sry * side);
        fvz.push(svz - sfz * 34 + srz * side - 8);
        flife.push(4.2); fowner.push(owner);
        let fi: int = fx.length() - 1;
        // この機体を狙うミサイルを確率で欺瞞する
        let i: int = 0;
        while i < mx.length() {
            if mtarget[i] == owner && mdecoy[i] < 0 {
                if Random(0, 1) < 0.62 { mdecoy[i] = fi; }
            }
            i += 1;
        }
        return 0;
    }

    fn remove_missile(i: int) -> int {
        mx.remove(i); my.remove(i); mz.remove(i);
        mvx.remove(i); mvy.remove(i); mvz.remove(i);
        mtarget.remove(i); mfriend.remove(i);
        mlife.remove(i); mage.remove(i); mdecoy.remove(i);
        return 0;
    }

    fn remove_flare(i: int) -> int {
        fx.remove(i); fy.remove(i); fz.remove(i);
        fvx.remove(i); fvy.remove(i); fvz.remove(i);
        flife.remove(i); fowner.remove(i);
        let j: int = 0;
        while j < mx.length() {
            if mdecoy[j] == i { mdecoy[j] = 0 - 1; }
            if mdecoy[j] > i { mdecoy[j] -= 1; }
            j += 1;
        }
        return 0;
    }

    fn remove_bullet(i: int) -> int {
        bx.remove(i); by.remove(i); bz.remove(i);
        bvx.remove(i); bvy.remove(i); bvz.remove(i);
        blife.remove(i); bfriend.remove(i);
        return 0;
    }

    fn remove_particle(i: int) -> int {
        qx.remove(i); qy.remove(i); qz.remove(i);
        qvx.remove(i); qvy.remove(i); qvz.remove(i);
        qlife.remove(i); qsize.remove(i);
        qtype.remove(i); qcolor.remove(i);
        return 0;
    }

    // ミサイル更新: 比例航法 (PN) a = N * Vc * (LOS単位ベクトルの時間変化)
    fn update_missiles() -> int {
        warning = 0;
        let i: int = mx.length() - 1;
        while i >= 0 {
            mage[i] += dt;
            mlife[i] -= dt;
            // 目標位置・速度 (フレア欺瞞中はフレアを追う)
            let tx: number = px; let ty: number = py; let tz: number = pz;
            let tvx: number = pvx; let tvy: number = pvy;
            let tvz: number = pvz;
            if mtarget[i] >= 0 {
                let t: int = mtarget[i];
                tx = ex[t]; ty = ey[t]; tz = ez[t];
                tvx = evx[t]; tvy = evy[t]; tvz = evz[t];
            }
            if mdecoy[i] >= 0 && mdecoy[i] < fx.length() {
                let d: int = mdecoy[i];
                tx = fx[d]; ty = fy[d]; tz = fz[d];
                tvx = fvx[d]; tvy = fvy[d]; tvz = fvz[d];
            }
            let rx: number = tx - mx[i];
            let ry: number = ty - my[i];
            let rz: number = tz - mz[i];
            let range: number = Sqrt(rx * rx + ry * ry + rz * rz);
            if range < 1 { range = 1; }
            let ux: number = rx / range;
            let uy: number = ry / range;
            let uz: number = rz / range;
            let rvx: number = tvx - mvx[i];
            let rvy: number = tvy - mvy[i];
            let rvz: number = tvz - mvz[i];
            let range_rate: number = rvx * ux + rvy * uy + rvz * uz;
            let vc: number = 0 - range_rate;
            // LOS回転率成分
            let ldx: number = (rvx - ux * range_rate) / range;
            let ldy: number = (rvy - uy * range_rate) / range;
            let ldz: number = (rvz - uz * range_rate) / range;
            let ax: number = 0; let ay: number = 0; let az: number = 0;
            if mage[i] > 0.18 && vc > 0 {
                let nav: number = 4.0;
                ax = nav * vc * ldx;
                ay = nav * vc * ldy;
                az = nav * vc * ldz;
                let amag: number = Sqrt(ax * ax + ay * ay + az * az);
                if amag > 430 {
                    ax = ax * 430 / amag;
                    ay = ay * 430 / amag;
                    az = az * 430 / amag;
                }
            }
            let msp: number = Sqrt(mvx[i] * mvx[i] + mvy[i] * mvy[i]
                                   + mvz[i] * mvz[i]);
            if msp < 1 { msp = 1; }
            // ロケット推力 (3.2秒) と抗力と重力
            if mage[i] < 3.6 {
                ax += mvx[i] / msp * 122;
                ay += mvy[i] / msp * 122;
                az += mvz[i] / msp * 122;
            }
            let mdrag: number = 0.00008 * msp;
            ax -= mvx[i] * mdrag;
            ay -= mvy[i] * mdrag;
            az -= mvz[i] * mdrag + 9.81;
            mvx[i] += ax * dt; mvy[i] += ay * dt; mvz[i] += az * dt;
            mx[i] += mvx[i] * dt; my[i] += mvy[i] * dt;
            mz[i] += mvz[i] * dt;
            // 煙跡
            if frame_no % 2 == 0 {
                spawn_particle(mx[i], my[i], mz[i],
                    Random(0 - 3, 3), Random(0 - 3, 3), Random(0 - 2, 2),
                    1.4, 9, 0, "#e8e8e8");
            }
            if mfriend[i] == 0 && mtarget[i] < 0 && range < 5200
               && vc > 0 && mdecoy[i] < 0 {
                warning = 1;
            }
            // 近接信管
            let dead: int = 0;
            if range < 38 && mage[i] > 0.3 {
                spawn_burst(mx[i], my[i], mz[i], 26, 48, 1.2);
                if mdecoy[i] < 0 {
                    let dmg: number = 125 * (1 - range / 75);
                    if mfriend[i] == 1 && mtarget[i] >= 0 {
                        damage_enemy(mtarget[i], dmg);
                    }
                    if mfriend[i] == 0 {
                        damage_player(dmg * 0.55);
                    }
                }
                dead = 1;
            }
            if mlife[i] <= 0 { dead = 1; }
            if mz[i] < terrain_h(mx[i], my[i]) + 2 {
                spawn_burst(mx[i], my[i], mz[i], 16, 36, 1);
                dead = 1;
            }
            if dead == 1 { remove_missile(i); }
            i -= 1;
        }
        return 0;
    }

    fn update_flares() -> int {
        let i: int = fx.length() - 1;
        while i >= 0 {
            flife[i] -= dt;
            // 抗力で急減速し落下する
            fvx[i] = fvx[i] * (1 - 0.9 * dt);
            fvy[i] = fvy[i] * (1 - 0.9 * dt);
            fvz[i] = fvz[i] * (1 - 0.9 * dt) - 9.81 * dt;
            fx[i] += fvx[i] * dt; fy[i] += fvy[i] * dt;
            fz[i] += fvz[i] * dt;
            spawn_particle(fx[i], fy[i], fz[i], 0, 0, 0,
                           0.35, 12, 1, "#fff2b0");
            if flife[i] <= 0 { remove_flare(i); }
            i -= 1;
        }
        return 0;
    }

    // 機関砲弾: 弾道 (重力落下) + 3D距離命中判定
    fn update_bullets() -> int {
        let i: int = bx.length() - 1;
        while i >= 0 {
            blife[i] -= dt;
            bvz[i] -= 9.81 * dt;
            bx[i] += bvx[i] * dt; by[i] += bvy[i] * dt;
            bz[i] += bvz[i] * dt;
            let dead: int = 0;
            if bfriend[i] == 1 {
                let j: int = 0;
                while j < enemy_total {
                    if ealive[j] == 1 {
                        let dx: number = bx[i] - ex[j];
                        let dy: number = by[i] - ey[j];
                        let dz: number = bz[i] - ez[j];
                        if dx * dx + dy * dy + dz * dz < 484 {
                            damage_enemy(j, 7);
                            score += 25;
                            dead = 1;
                        }
                    }
                    j += 1;
                }
            } else {
                let dx: number = bx[i] - px;
                let dy: number = by[i] - py;
                let dz: number = bz[i] - pz;
                if dx * dx + dy * dy + dz * dz < 484 {
                    damage_player(3.2);
                    dead = 1;
                }
            }
            if blife[i] <= 0 { dead = 1; }
            if bz[i] < terrain_h(bx[i], by[i]) { dead = 1; }
            if dead == 1 { remove_bullet(i); }
            i -= 1;
        }
        return 0;
    }

    fn update_particles() -> int {
        let i: int = qx.length() - 1;
        while i >= 0 {
            qlife[i] -= dt;
            if qtype[i] == 1 {
                qvz[i] -= 6 * dt;
            }
            if qtype[i] == 0 {
                qvx[i] = qvx[i] * (1 - 0.6 * dt);
                qvy[i] = qvy[i] * (1 - 0.6 * dt);
                qvz[i] = qvz[i] * (1 - 0.6 * dt) + 2.5 * dt;
            }
            qx[i] += qvx[i] * dt; qy[i] += qvy[i] * dt;
            qz[i] += qvz[i] * dt;
            if qlife[i] <= 0 { remove_particle(i); }
            i -= 1;
        }
        return 0;
    }

    // ================= 自機更新 =================

    fn update_player() -> int {
        if eng_key_pressed("i") {
            invert_pitch = 1 - invert_pitch;
            if invert_pitch == 1 {
                show_msg("PITCH INVERTED");
            } else {
                show_msg("PITCH NORMAL");
            }
        }
        if eng_key_pressed("v") {
            view_chase = 1 - view_chase;
        }
        let stick_p: number = 0;
        let stick_r: number = 0;
        if eng_key_down("w") || eng_key_down("up arrow") { stick_p += 1; }
        if eng_key_down("s") || eng_key_down("down arrow") {
            stick_p -= 1;
        }
        if invert_pitch == 1 { stick_p = 0 - stick_p; }
        if eng_key_down("d") || eng_key_down("right arrow") {
            stick_r += 1;
        }
        if eng_key_down("a") || eng_key_down("left arrow") {
            stick_r -= 1;
        }
        if eng_key_down("shift") { throttle += 0.55 * dt; }
        if eng_key_down("c") || eng_key_down("control") {
            throttle -= 0.55 * dt;
        }
        throttle = clamp(throttle, 0, 1.15);
        ab_on = 0;
        if throttle > 1.0 { ab_on = 1; }
        load_player();
        w_stick_p = stick_p;
        w_stick_r = stick_r;
        w_thr = clamp(throttle, 0, 1);
        w_ab = ab_on;
        phys_step(dt / 3);
        phys_step(dt / 3);
        phys_step(dt / 3);
        store_player();
        // 高Gブラックアウト / 構造限界
        if gload > 6.5 {
            blackout += (gload - 6.5) * dt * 0.22;
        } else {
            blackout -= dt * 0.55;
        }
        blackout = clamp(blackout, 0, 1);
        if gload > 9.5 && state == 0 {
            hp -= (gload - 9.5) * dt * 5;
            show_msg("OVER-G! AIRFRAME STRESS");
            if hp <= 0 { damage_player(1); }
        }
        if stall == 1 { shake = 2.2; }
        // 地面衝突
        let gh: number = terrain_h(px, py);
        if pz < gh + 9 {
            pz = gh + 9;
            if state == 0 {
                spawn_burst(px, py, pz, 70, 80, 2.4);
                hp = 0;
                state = 2; state_t = 0;
                show_msg("CRASHED INTO TERRAIN");
                eng_sfx("kill");
            }
        }
        // アフターバーナー炎・翼端ベイパー
        if ab_on == 1 && frame_no % 2 == 0 {
            spawn_particle(px - pfx * 16, py - pfy * 16, pz - pfz * 16,
                pvx - pfx * 90, pvy - pfy * 90, pvz - pfz * 90,
                0.28, 15, 1, "#7ac2ff");
        }
        if Abs(gload) > 4.5 && frame_no % 2 == 0 {
            spawn_particle(px + prx * 10 - pfx * 7,
                           py + pry * 10 - pfy * 7,
                           pz + prz * 10 - pfz * 7,
                           pvx * 0.92, pvy * 0.92, pvz * 0.92,
                           0.7, 7, 0, "#ffffff");
            spawn_particle(px - prx * 10 - pfx * 7,
                           py - pry * 10 - pfy * 7,
                           pz - prz * 10 - pfz * 7,
                           pvx * 0.92, pvy * 0.92, pvz * 0.92,
                           0.7, 7, 0, "#ffffff");
        }
        return 0;
    }

    // ================= 敵AI =================
    // 同じ飛行力学で飛ぶ。目標点への誘導をスティック入力に変換する。
    fn update_enemies() -> int {
        let i: int = 0;
        while i < enemy_total {
            if ealive[i] == 1 {
                let dxp: number = px - ex[i];
                let dyp: number = py - ey[i];
                let dzp: number = pz - ez[i];
                let dist: number = Sqrt(dxp * dxp + dyp * dyp
                                        + dzp * dzp);
                eai_t[i] -= dt;
                if eevade[i] > 0 { eevade[i] -= dt; }
                // 自機ミサイル接近で回避 + フレア
                let threat: int = 0;
                let j: int = 0;
                while j < mx.length() {
                    if mfriend[j] == 1 && mtarget[j] == i
                       && mdecoy[j] < 0 {
                        let mdx: number = ex[i] - mx[j];
                        let mdy: number = ey[i] - my[j];
                        let mdz: number = ez[i] - mz[j];
                        if mdx * mdx + mdy * mdy + mdz * mdz
                           < 1600 * 1600 {
                            threat = 1;
                        }
                    }
                    j += 1;
                }
                eflare_t[i] -= dt;
                if threat == 1 && eevade[i] <= 0 {
                    eevade[i] = 2.4;
                    ebank_dir[i] = 0 - ebank_dir[i];
                }
                if threat == 1 && eflare_t[i] <= 0 {
                    eflare_t[i] = 1.6;
                    deploy_flare(i, ex[i], ey[i], ez[i],
                                 efx[i], efy[i], efz[i],
                                 erx[i], ery[i], erz[i],
                                 evx[i], evy[i], evz[i]);
                    deploy_flare(i, ex[i], ey[i], ez[i],
                                 efx[i], efy[i], efz[i],
                                 erx[i], ery[i], erz[i],
                                 evx[i], evy[i], evz[i]);
                }
                // 目標点決定
                let gx: number = px + pvx * dist / 420;
                let gy: number = py + pvy * dist / 420;
                let gz: number = pz + pvz * dist / 420;
                if dist < 420 {
                    // 近すぎたら離脱して再接近
                    gx = ex[i] + efx[i] * 2400;
                    gy = ey[i] + efy[i] * 2400;
                    gz = ez[i] + 260;
                }
                if eevade[i] > 0 {
                    // ブレイク: 揚力ベクトルを横へ倒して急旋回 + 上昇
                    gx = ex[i] + erx[i] * ebank_dir[i] * 2600;
                    gy = ey[i] + ery[i] * ebank_dir[i] * 2600;
                    gz = ez[i] + 420;
                }
                let gh: number = terrain_h(ex[i], ey[i]);
                if ez[i] < gh + 330 {
                    gz = gh + 780;
                    gx = ex[i] + efx[i] * 1600;
                    gy = ey[i] + efy[i] * 1600;
                }
                if gz < 650 { gz = 650; }
                // 目標方向の機体座標成分
                let tx: number = gx - ex[i];
                let ty: number = gy - ey[i];
                let tz: number = gz - ez[i];
                let tl: number = Sqrt(tx * tx + ty * ty + tz * tz);
                if tl < 1 { tl = 1; }
                tx = tx / tl; ty = ty / tl; tz = tz / tl;
                let df: number = tx * efx[i] + ty * efy[i] + tz * efz[i];
                let dr: number = tx * erx[i] + ty * ery[i] + tz * erz[i];
                let du: number = tx * eux[i] + ty * euy[i] + tz * euz[i];
                // 現在バンク角と目標バンク角
                let bank_now: number = Asin(clamp(0 - erz[i], 0 - 1, 1));
                let bank_want: number = clamp(
                    Atan(dr / (Abs(du) + 0.38)), 0 - 78, 78);
                if df < 0 {
                    // 後方なら最大バンクで旋回
                    if dr >= 0 { bank_want = 72; } else { bank_want = 0 - 72; }
                }
                let stick_r: number = clamp(
                    (bank_want - bank_now) / 42, 0 - 1, 1);
                let stick_p: number = clamp(du * 1.9, 0 - 1, 1);
                if eevade[i] > 0 { stick_p = 1; }
                let esp: number = Sqrt(evx[i] * evx[i] + evy[i] * evy[i]
                                       + evz[i] * evz[i]);
                let thr: number = clamp(0.62 + (186 - esp) / 130,
                                        0.38, 1);
                let ab: int = 0;
                if esp < 152 || eevade[i] > 0 { ab = 1; thr = 1; }
                load_enemy(i);
                w_stick_p = stick_p;
                w_stick_r = stick_r;
                w_thr = thr;
                w_ab = ab;
                phys_step(dt / 3);
                phys_step(dt / 3);
                phys_step(dt / 3);
                store_enemy(i);
                // 損傷煙
                esmoke_t[i] -= dt;
                if ehp[i] < 34 && esmoke_t[i] <= 0 {
                    esmoke_t[i] = 0.09;
                    spawn_particle(ex[i], ey[i], ez[i],
                        evx[i] * 0.85, evy[i] * 0.85, evz[i] * 0.85 + 4,
                        1.6, 13, 0, "#3a3a3a");
                }
                // 地面衝突
                if ez[i] < terrain_h(ex[i], ey[i]) + 9 {
                    ealive[i] = 0;
                    kills += 1;
                    score += 500;
                    spawn_burst(ex[i], ey[i], ez[i], 44, 60, 1.8);
                    show_msg("BANDIT CRASHED");
                    if kills >= enemy_total && state == 0 {
                        state = 1; state_t = 0; score += 2000;
                        eng_sfx("goal");
                    }
                }
                // 攻撃: 自機が前方にいればミサイル / 機関砲
                eshoot_t[i] -= dt;
                if state == 0 && eshoot_t[i] <= 0 && dist > 500
                   && dist < 4600 {
                    let cosang: number = (dxp * efx[i] + dyp * efy[i]
                                          + dzp * efz[i]) / dist;
                    if cosang > 0.94 {
                        fire_missile(0, 0 - 1, ex[i], ey[i], ez[i],
                                     efx[i], efy[i], efz[i],
                                     evx[i], evy[i], evz[i]);
                        eshoot_t[i] = Random(5, 10);
                    } else {
                        eshoot_t[i] = 0.7;
                    }
                }
                if state == 0 && dist < 950 && frame_no % 4 == 0 {
                    let cosang2: number = (dxp * efx[i] + dyp * efy[i]
                                           + dzp * efz[i]) / dist;
                    if cosang2 > 0.995 {
                        bx.push(ex[i] + efx[i] * 17);
                        by.push(ey[i] + efy[i] * 17);
                        bz.push(ez[i] + efz[i] * 17);
                        bvx.push(evx[i] + efx[i] * 920
                                 + Random(0 - 7, 7));
                        bvy.push(evy[i] + efy[i] * 920
                                 + Random(0 - 7, 7));
                        bvz.push(evz[i] + efz[i] * 920
                                 + Random(0 - 7, 7));
                        blife.push(1.25); bfriend.push(0);
                    }
                }
            }
            i += 1;
        }
        return 0;
    }

    // ================= ロックオンと自機武器 =================

    fn update_lock_and_weapons() -> int {
        missile_cd -= dt;
        gun_cd -= dt;
        flare_cd -= dt;
        // ロック候補: 前方コーン内・射程内・角度最小
        let best: int = 0 - 1;
        let best_score: number = 999999;
        let i: int = 0;
        while i < enemy_total {
            if ealive[i] == 1 {
                let dx: number = ex[i] - px;
                let dy: number = ey[i] - py;
                let dz: number = ez[i] - pz;
                let dist: number = Sqrt(dx * dx + dy * dy + dz * dz);
                if dist < 9500 && dist > 60 {
                    let cosang: number = (dx * pfx + dy * pfy
                                          + dz * pfz) / dist;
                    if cosang > 0.88 {
                        let sc: number = (1 - cosang) * 9000 + dist * 0.12;
                        if sc < best_score {
                            best_score = sc;
                            best = i;
                        }
                    }
                }
            }
            i += 1;
        }
        if best != lock_target {
            lock_target = best;
            lock_timer = 0;
            locked = 0;
        }
        if lock_target >= 0 {
            lock_timer += dt;
            if lock_timer >= lock_time_need {
                if locked == 0 { eng_sfx("coin"); }
                locked = 1;
            }
            lock_beep_t -= dt;
            if locked == 0 && lock_beep_t <= 0 {
                lock_beep_t = 0.32;
                eng_sfx("coin");
            }
        } else {
            locked = 0;
            lock_timer = 0;
        }
        // ミサイル発射
        if eng_key_pressed("space") && locked == 1
           && missiles_left > 0 && missile_cd <= 0 && state == 0 {
            fire_missile(1, lock_target, px, py, pz,
                         pfx, pfy, pfz, pvx, pvy, pvz);
            missiles_left -= 1;
            missile_cd = 0.85;
            show_msg("FOX TWO!");
        }
        // 機関砲
        if (eng_key_down("f") || eng_mouse_down()) && gun_cd <= 0
           && state == 0 {
            gun_cd = 0.075;
            bx.push(px + pfx * 17 + prx * 3);
            by.push(py + pfy * 17 + pry * 3);
            bz.push(pz + pfz * 17 + prz * 3);
            bvx.push(pvx + pfx * 950 + Random(0 - 5, 5));
            bvy.push(pvy + pfy * 950 + Random(0 - 5, 5));
            bvz.push(pvz + pfz * 950 + Random(0 - 5, 5));
            blife.push(1.3); bfriend.push(1);
            if frame_no % 3 == 0 { eng_sfx("shot"); }
        }
        // フレア
        if eng_key_pressed("g") && flares_left > 0 && flare_cd <= 0
           && state == 0 {
            flare_cd = 0.45;
            flares_left -= 1;
            deploy_flare(0 - 1, px, py, pz, pfx, pfy, pfz,
                         prx, pry, prz, pvx, pvy, pvz);
            deploy_flare(0 - 1, px, py, pz, pfx, pfy, pfz,
                         prx, pry, prz, pvx, pvy, pvz);
            show_msg("FLARES!");
        }
        // 警告音
        warn_beep_t -= dt;
        if warning == 1 && warn_beep_t <= 0 {
            warn_beep_t = 0.42;
            eng_sfx("hurt");
        }
        return 0;
    }

    // ================= カメラと投影 =================

    let th: list number;             // 地形高度グリッドのキャッシュ

    @noyield
    fn update_camera() -> int {
        cfx = pfx; cfy = pfy; cfz = pfz;
        crx = prx; cry = pry; crz = prz;
        cux = pux; cuy = puy; cuz = puz;
        if view_chase == 1 {
            camx = px - pfx * 68 + pux * 17;
            camy = py - pfy * 68 + puy * 17;
            camz = pz - pfz * 68 + puz * 17;
        } else {
            camx = px + pfx * 6 + pux * 2.4;
            camy = py + pfy * 6 + puy * 2.4;
            camz = pz + pfz * 6 + puz * 2.4;
        }
        if shake > 0.05 {
            let sx: number = Random(0 - 1, 1) * shake;
            let sy: number = Random(0 - 1, 1) * shake;
            camx += prx * sx + pux * sy;
            camy += pry * sx + puy * sy;
            camz += prz * sx + puz * sy;
        }
        return 0;
    }

    // ワールド点 -> 画面座標。結果は pr_x/pr_y/pr_f/pr_dist/pr_ok
    @noyield
    fn project(wx: number, wy: number, wz: number) -> int {
        let dx: number = wx - camx;
        let dy: number = wy - camy;
        let dz: number = wz - camz;
        let cxv: number = dx * crx + dy * cry + dz * crz;
        let cyv: number = dx * cux + dy * cuy + dz * cuz;
        let czv: number = dx * cfx + dy * cfy + dz * cfz;
        pr_f = czv;
        pr_dist = Sqrt(dx * dx + dy * dy + dz * dz);
        if czv < 4 {
            pr_ok = 0;
            pr_x = 0; pr_y = 0;
        } else {
            pr_ok = 1;
            pr_x = clamp(focal * cxv / czv, 0 - 900, 900);
            pr_y = clamp(focal * cyv / czv, 0 - 900, 900);
        }
        return 0;
    }

    // ================= ポリゴンパイプライン =================

    // カメラ座標の三角形を近平面 (z>=7) でクリップしてキューへ
    @noyield
    fn queue_tri_cam(ax: number, ay: number, az: number,
                     bx: number, by: number, bz: number,
                     cxv: number, cyv: number, czv: number,
                     col: string, step: number) -> int {
        cl_x[0] = ax; cl_y[0] = ay; cl_z[0] = az;
        cl_x[1] = bx; cl_y[1] = by; cl_z[1] = bz;
        cl_x[2] = cxv; cl_y[2] = cyv; cl_z[2] = czv;
        let n_in: int = 3;
        let n_out: int = 0;
        let i: int = 0;
        while i < n_in {
            let j: int = i + 1;
            if j >= n_in { j = 0; }
            let cur_in: int = 0;
            let nxt_in: int = 0;
            if cl_z[i] >= 7 { cur_in = 1; }
            if cl_z[j] >= 7 { nxt_in = 1; }
            if cur_in == 1 {
                cl2_x[n_out] = cl_x[i];
                cl2_y[n_out] = cl_y[i];
                cl2_z[n_out] = cl_z[i];
                n_out += 1;
            }
            if cur_in != nxt_in {
                let t: number = (7 - cl_z[i]) / (cl_z[j] - cl_z[i]);
                cl2_x[n_out] = cl_x[i] + (cl_x[j] - cl_x[i]) * t;
                cl2_y[n_out] = cl_y[i] + (cl_y[j] - cl_y[i]) * t;
                cl2_z[n_out] = 7;
                n_out += 1;
            }
            i += 1;
        }
        if n_out < 3 { return 0; }
        // 扇形分割して投影・キュー投入
        let k: int = 1;
        while k + 1 < n_out {
            let x1: number = focal * cl2_x[0] / cl2_z[0];
            let y1: number = focal * cl2_y[0] / cl2_z[0];
            let x2: number = focal * cl2_x[k] / cl2_z[k];
            let y2: number = focal * cl2_y[k] / cl2_z[k];
            let x3: number = focal * cl2_x[k + 1] / cl2_z[k + 1];
            let y3: number = focal * cl2_y[k + 1] / cl2_z[k + 1];
            let on_screen: int = 1;
            if x1 < 0 - 290 && x2 < 0 - 290 && x3 < 0 - 290 {
                on_screen = 0;
            }
            if x1 > 290 && x2 > 290 && x3 > 290 { on_screen = 0; }
            if y1 < 0 - 220 && y2 < 0 - 220 && y3 < 0 - 220 {
                on_screen = 0;
            }
            if y1 > 220 && y2 > 220 && y3 > 220 { on_screen = 0; }
            let area: number = Abs((x2 - x1) * (y3 - y1)
                                   - (y2 - y1) * (x3 - x1));
            if on_screen == 1 && area > 1.4 && q_n < 1000 {
                qx1[q_n] = x1; qy1[q_n] = y1;
                qx2[q_n] = x2; qy2[q_n] = y2;
                qx3[q_n] = x3; qy3[q_n] = y3;
                qdepth[q_n] = (cl2_z[0] + cl2_z[k] + cl2_z[k + 1]) / 3;
                qcol[q_n] = col;
                qstep[q_n] = step;
                q_n += 1;
            }
            k += 1;
        }
        return 0;
    }

    @noyield
    fn queue_tri_world(ax: number, ay: number, az: number,
                       bx: number, by: number, bz: number,
                       cxv: number, cyv: number, czv: number,
                       col: string, step: number) -> int {
        let dax: number = ax - camx;
        let day: number = ay - camy;
        let daz: number = az - camz;
        let dbx: number = bx - camx;
        let dby: number = by - camy;
        let dbz: number = bz - camz;
        let dcx: number = cxv - camx;
        let dcy: number = cyv - camy;
        let dcz: number = czv - camz;
        queue_tri_cam(
            dax * crx + day * cry + daz * crz,
            dax * cux + day * cuy + daz * cuz,
            dax * cfx + day * cfy + daz * cfz,
            dbx * crx + dby * cry + dbz * crz,
            dbx * cux + dby * cuy + dbz * cuz,
            dbx * cfx + dby * cfy + dbz * cfz,
            dcx * crx + dcy * cry + dcz * crz,
            dcx * cux + dcy * cuy + dcz * cuz,
            dcx * cfx + dcy * cfy + dcz * cfz,
            col, step);
        return 0;
    }

    @noyield
    fn queue_quad_world(ax: number, ay: number, az: number,
                        bx: number, by: number, bz: number,
                        cxv: number, cyv: number, czv: number,
                        dx: number, dy: number, dz: number,
                        col: string, step: number) -> int {
        queue_tri_world(ax, ay, az, bx, by, bz, cxv, cyv, czv, col, step);
        queue_tri_world(ax, ay, az, cxv, cyv, czv, dx, dy, dz, col, step);
        return 0;
    }

    // 画面座標三角形を水平スキャンラインで塗る
    @noyield
    fn fill_tri_screen(x0: number, y0: number, x1: number, y1: number,
                       x2: number, y2: number,
                       col: string, step: number) -> int {
        x0 = clamp(x0, 0 - 265, 265); y0 = clamp(y0, 0 - 195, 195);
        x1 = clamp(x1, 0 - 265, 265); y1 = clamp(y1, 0 - 195, 195);
        x2 = clamp(x2, 0 - 265, 265); y2 = clamp(y2, 0 - 195, 195);
        let tx_: number = 0; let ty_: number = 0;
        if y0 > y1 {
            tx_ = x0; ty_ = y0; x0 = x1; y0 = y1; x1 = tx_; y1 = ty_;
        }
        if y1 > y2 {
            tx_ = x1; ty_ = y1; x1 = x2; y1 = y2; x2 = tx_; y2 = ty_;
        }
        if y0 > y1 {
            tx_ = x0; ty_ = y0; x0 = x1; y0 = y1; x1 = tx_; y1 = ty_;
        }
        if y2 - y0 < 0.6 { return 0; }
        PenColor(col);
        PenSize(step + 0.9);
        let s_long: number = (x2 - x0) / (y2 - y0);
        let s_top: number = 0;
        let s_bot: number = 0;
        if y1 - y0 > 0.001 { s_top = (x1 - x0) / (y1 - y0); }
        if y2 - y1 > 0.001 { s_bot = (x2 - x1) / (y2 - y1); }
        let y: number = Ceil(y0 / step) * step;
        while y <= y2 {
            let xl: number = x0 + s_long * (y - y0);
            let xr: number = 0;
            if y < y1 {
                xr = x0 + s_top * (y - y0);
            } else {
                xr = x1 + s_bot * (y - y1);
            }
            let lo: number = xl; let hi: number = xr;
            if lo > hi { let tmp: number = lo; lo = hi; hi = tmp; }
            if hi - lo < 1 { hi = lo + 1; }
            PenUp();
            Move(lo, y);
            PenDown();
            Move(hi, y);
            dbg_lines += 1;
            y += step;
        }
        PenUp();
        return 0;
    }

    // キューを奥から手前へ描く (対数深度バケット法)
    @noyield
    fn flush_queue() -> int {
        dbg_faces = q_n;
        let i: int = 0;
        while i < 96 {
            bucket_count[i] = 0;
            i += 1;
        }
        i = 0;
        while i < q_n {
            let key: int = Floor(Ln(qdepth[i] / 7) / 7.378 * 95);
            if key < 0 { key = 0; }
            if key > 95 { key = 95; }
            bucket_count[key] += 1;
            i += 1;
        }
        let running: int = 0;
        i = 0;
        while i < 96 {
            let cnt: int = bucket_count[i];
            bucket_count[i] = running;
            running += cnt;
            i += 1;
        }
        i = 0;
        while i < q_n {
            let key2: int = Floor(Ln(qdepth[i] / 7) / 7.378 * 95);
            if key2 < 0 { key2 = 0; }
            if key2 > 95 { key2 = 95; }
            sorted_idx[bucket_count[key2]] = i;
            bucket_count[key2] += 1;
            i += 1;
        }
        // 昇順に並んだので逆順 (遠い順) に描く
        i = q_n - 1;
        while i >= 0 {
            let f: int = sorted_idx[i];
            fill_tri_screen(qx1[f], qy1[f], qx2[f], qy2[f],
                            qx3[f], qy3[f], qcol[f], qstep[f]);
            i -= 1;
        }
        q_n = 0;
        return 0;
    }

    // ================= シーン構築 (キュー投入) =================

    @noyield
    fn queue_terrain() -> int {
        let rad: int = terrain_rad;
        let nv: int = rad * 2 + 1;
        while th.length() < nv * nv {
            th.push(0);
        }
        let gx0: number = Floor(px / terrain_cell);
        let gy0: number = Floor(py / terrain_cell);
        // 頂点高度を先に計算
        let iy: int = 0 - rad;
        while iy <= rad {
            let ix: int = 0 - rad;
            while ix <= rad {
                let wx: number = (gx0 + ix) * terrain_cell;
                let wy: number = (gy0 + iy) * terrain_cell;
                th[(iy + rad) * nv + (ix + rad)] = terrain_h(wx, wy);
                ix += 1;
            }
            iy += 1;
        }
        iy = 0 - rad;
        while iy < rad {
            let ix2: int = 0 - rad;
            while ix2 < rad {
                let x0: number = (gx0 + ix2) * terrain_cell;
                let y0: number = (gy0 + iy) * terrain_cell;
                let x1: number = x0 + terrain_cell;
                let y1: number = y0 + terrain_cell;
                let ccx: number = x0 + terrain_cell / 2;
                let ccy: number = y0 + terrain_cell / 2;
                // 後方のセルはカリング
                let fwd: number = (ccx - camx) * cfx
                    + (ccy - camy) * cfy;
                let ddx: number = ccx - camx;
                let ddy: number = ccy - camy;
                let dist: number = Sqrt(ddx * ddx + ddy * ddy);
                if fwd > 0 - terrain_cell * 1.6 {
                    let h00: number = th[(iy + rad) * nv + (ix2 + rad)];
                    let h10: number = th[(iy + rad) * nv + (ix2 + rad + 1)];
                    let h01: number = th[(iy + rad + 1) * nv + (ix2 + rad)];
                    let h11: number = th[(iy + rad + 1) * nv
                                          + (ix2 + rad + 1)];
                    let havg: number = (h00 + h10 + h01 + h11) / 4;
                    // 法線近似でシェーディング
                    let nx: number = (h00 + h01 - h10 - h11)
                        / (2 * terrain_cell);
                    let ny: number = (h00 + h10 - h01 - h11)
                        / (2 * terrain_cell);
                    let nl: number = Sqrt(nx * nx + ny * ny + 1);
                    let ndl: number = (nx * (0 - 0.35) + ny * 0.25
                                       + 0.90) / nl;
                    if ndl < 0 { ndl = 0; }
                    let bright: number = 0.42 + 0.68 * ndl;
                    // 高度別カラー
                    let rr: number = 86; let gg: number = 138;
                    let bb: number = 66;
                    if havg < 6 {
                        rr = 44; gg = 104; bb = 164; bright = 0.95;
                    } elif havg < 30 {
                        rr = 196; gg = 178; bb = 122;
                    } elif havg < 230 {
                        rr = 86; gg = 138; bb = 66;
                    } elif havg < 430 {
                        rr = 52; gg = 104; bb = 58;
                    } elif havg < 620 {
                        rr = 118; gg = 108; bb = 98;
                    } else {
                        rr = 238; gg = 242; bb = 246;
                    }
                    // 斜面が急なら岩肌
                    let slope: number = Abs(h10 - h00) + Abs(h01 - h00);
                    if slope > 215 && havg >= 30 {
                        rr = 130; gg = 120; bb = 106;
                    }
                    bright = bright * (0.92 + hash2(gx0 + ix2, gy0 + iy) * 0.16);
                    let col: string = rgb_fog(rr, gg, bb, bright, dist);
                    let step: number = 21;
                    if dist < 950 { step = 8.5; }
                    elif dist < 2100 { step = 15; }
                    elif dist < 3900 { step = 18; }
                    let z00: number = h00; let z10: number = h10;
                    let z01: number = h01; let z11: number = h11;
                    if z00 < 0 { z00 = 0; }
                    if z10 < 0 { z10 = 0; }
                    if z01 < 0 { z01 = 0; }
                    if z11 < 0 { z11 = 0; }
                    queue_quad_world(x0, y0, z00, x1, y0, z10,
                                     x1, y1, z11, x0, y1, z01,
                                     col, step);
                }
                ix2 += 1;
            }
            iy += 1;
        }
        // 遠景山並みリング (ワールド座標で高度をサンプル)
        let seg: int = 44;
        let s: int = 0;
        while s < seg {
            let a0: number = s * 360 / seg;
            let a1: number = (s + 1) * 360 / seg;
            let dirx: number = Sin((a0 + a1) / 2);
            let diry: number = Cos((a0 + a1) / 2);
            if dirx * cfx + diry * cfy > 0 - 0.30 {
                let r_far: number = 11500;
                let wx0: number = camx + Sin(a0) * r_far;
                let wy0: number = camy + Cos(a0) * r_far;
                let wx1: number = camx + Sin(a1) * r_far;
                let wy1: number = camy + Cos(a1) * r_far;
                let hz0: number = 170 + Abs(terrain_h(wx0, wy0)) * 2.7;
                let hz1: number = 170 + Abs(terrain_h(wx1, wy1)) * 2.7;
                let col2: string = rgb_fog(96, 128, 112, 0.85, 5200);
                queue_quad_world(wx0, wy0, 0 - 60, wx1, wy1, 0 - 60,
                                 wx1, wy1, hz1, wx0, wy0, hz0,
                                 col2, 20);
            }
            s += 1;
        }
        return 0;
    }

    // 直方体 (建物・塔)。面ごとに法線シェーディング + 背面カリング
    @noyield
    fn queue_box(bx0: number, by0: number, base: number,
                 w: number, d: number, hgt: number,
                 tint: number) -> int {
        let x0: number = bx0 - w / 2; let x1: number = bx0 + w / 2;
        let y0: number = by0 - d / 2; let y1: number = by0 + d / 2;
        let z0: number = base; let z1: number = base + hgt;
        let rr: number = 150 + tint * 60;
        let gg: number = 142 + tint * 34;
        let bb: number = 128 - tint * 22;
        let dist: number = Sqrt((bx0 - camx) * (bx0 - camx)
                                + (by0 - camy) * (by0 - camy));
        let step: number = 12;
        if dist < 1100 { step = 7; }
        elif dist < 2600 { step = 9; }
        // 上面
        if camz > z1 {
            queue_quad_world(x0, y0, z1, x1, y0, z1,
                             x1, y1, z1, x0, y1, z1,
                             rgb_fog(rr, gg, bb, 1.0, dist), step);
        }
        // 北面 (+y, 法線と光源の内積 0.25)
        if camy > y1 {
            queue_quad_world(x0, y1, z0, x1, y1, z0,
                             x1, y1, z1, x0, y1, z1,
                             rgb_fog(rr, gg, bb, 0.62, dist), step);
        }
        // 南面 (-y)
        if camy < y0 {
            queue_quad_world(x1, y0, z0, x0, y0, z0,
                             x0, y0, z1, x1, y0, z1,
                             rgb_fog(rr, gg, bb, 0.44, dist), step);
        }
        // 東面 (+x)
        if camx > x1 {
            queue_quad_world(x1, y0, z0, x1, y1, z0,
                             x1, y1, z1, x1, y0, z1,
                             rgb_fog(rr, gg, bb, 0.36, dist), step);
        }
        // 西面 (-x)
        if camx < x0 {
            queue_quad_world(x0, y1, z0, x0, y0, z0,
                             x0, y0, z1, x0, y1, z1,
                             rgb_fog(rr, gg, bb, 0.72, dist), step);
        }
        return 0;
    }

    @noyield
    fn queue_buildings() -> int {
        let cell: number = 850;
        let gx0: number = Floor(px / cell);
        let gy0: number = Floor(py / cell);
        let iy: int = 0 - 3;
        while iy <= 3 {
            let ix: int = 0 - 3;
            while ix <= 3 {
                let hsh: number = hash2(gx0 + ix, gy0 + iy);
                if hsh < 0.36 {
                    let bx0: number = (gx0 + ix + 0.5) * cell
                        + (hash2(gx0 + ix + 40, gy0 + iy) - 0.5) * 420;
                    let by0: number = (gy0 + iy + 0.5) * cell
                        + (hash2(gx0 + ix, gy0 + iy + 40) - 0.5) * 420;
                    let fwd: number = (bx0 - camx) * cfx
                        + (by0 - camy) * cfy;
                    let gh: number = terrain_h(bx0, by0);
                    if fwd > 0 - 500 && gh < 320 && gh > 2 {
                        let h2: number = hash2(gx0 + ix + 80,
                                               gy0 + iy + 80);
                        if h2 > 0.86 {
                            // 塔
                            queue_box(bx0, by0, gh, 26, 26,
                                      190 + h2 * 160, hsh);
                        } else {
                            queue_box(bx0, by0, gh,
                                      55 + h2 * 95,
                                      55 + hash2(bx0, by0) * 95,
                                      34 + h2 * 150, hsh);
                        }
                    }
                }
                ix += 1;
            }
            iy += 1;
        }
        return 0;
    }

    // 戦闘機3Dモデルをキューへ。scheme 0=敵(灰/赤) 1=自機(青/金)
    @noyield
    fn queue_jet(cx0: number, cy0: number, cz0: number,
                 fx: number, fy: number, fz: number,
                 rx: number, ry: number, rz: number,
                 ux: number, uy: number, uz: number,
                 scheme: int) -> int {
        let ddx: number = cx0 - camx;
        let ddy: number = cy0 - camy;
        let ddz: number = cz0 - camz;
        let dist: number = Sqrt(ddx * ddx + ddy * ddy + ddz * ddz);
        if dist > 7000 { return 0; }
        if ddx * cfx + ddy * cfy + ddz * cfz < 0 - 60 { return 0; }
        // 頂点をワールドへ変換 (右,前,上) -> 中心 + R*r + F*f + U*u
        let i: int = 0;
        while i < jvx.length() {
            jwx[i] = cx0 + (rx * jvx[i] + fx * jvy[i] + ux * jvz[i]) * 1.45;
            jwy[i] = cy0 + (ry * jvx[i] + fy * jvy[i] + uy * jvz[i]) * 1.45;
            jwz[i] = cz0 + (rz * jvx[i] + fz * jvy[i] + uz * jvz[i]) * 1.45;
            i += 1;
        }
        let step: number = 6;
        if dist < 520 { step = 3; }
        elif dist < 1100 { step = 4.2; }
        i = 0;
        while i < jfa.length() {
            let a: int = jfa[i]; let b: int = jfb[i]; let c: int = jfc[i];
            let e1x: number = jwx[b] - jwx[a];
            let e1y: number = jwy[b] - jwy[a];
            let e1z: number = jwz[b] - jwz[a];
            let e2x: number = jwx[c] - jwx[a];
            let e2y: number = jwy[c] - jwy[a];
            let e2z: number = jwz[c] - jwz[a];
            let nx: number = e1y * e2z - e1z * e2y;
            let ny: number = e1z * e2x - e1x * e2z;
            let nz: number = e1x * e2y - e1y * e2x;
            let nl: number = Sqrt(nx * nx + ny * ny + nz * nz);
            if nl > 0.001 {
                nx = nx / nl; ny = ny / nl; nz = nz / nl;
                let gx: number = (jwx[a] + jwx[b] + jwx[c]) / 3;
                let gy: number = (jwy[a] + jwy[b] + jwy[c]) / 3;
                let gz: number = (jwz[a] + jwz[b] + jwz[c]) / 3;
                let mat: int = jfmat[i];
                let visible: int = 1;
                if mat == 1 || mat == 3 {
                    // 翼・尾翼は両面。法線は視線側へ向ける
                    if nx * (camx - gx) + ny * (camy - gy)
                       + nz * (camz - gz) < 0 {
                        nx = 0 - nx; ny = 0 - ny; nz = 0 - nz;
                    }
                } else {
                    // 外向き法線に揃えて背面カリング
                    if nx * (gx - cx0) + ny * (gy - cy0)
                       + nz * (gz - cz0) < 0 {
                        nx = 0 - nx; ny = 0 - ny; nz = 0 - nz;
                    }
                    if nx * (camx - gx) + ny * (camy - gy)
                       + nz * (camz - gz) <= 0 {
                        visible = 0;
                    }
                }
                if visible == 1 {
                    let ndl: number = nx * (0 - 0.35) + ny * 0.25
                        + nz * 0.90;
                    if ndl < 0 { ndl = 0; }
                    let bright: number = 0.52 + 0.68 * ndl;
                    let rr: number = 178; let gg: number = 185;
                    let bb: number = 160;
                    if scheme == 0 {
                        if mat == 1 { rr = 128; gg = 138; bb = 150; }
                        if mat == 2 { rr = 36; gg = 84; bb = 132; }
                        if mat == 3 { rr = 186; gg = 52; bb = 46; }
                    } else {
                        rr = 92; gg = 128; bb = 178;
                        if mat == 1 { rr = 64; gg = 94; bb = 140; }
                        if mat == 2 { rr = 30; gg = 70; bb = 120; }
                        if mat == 3 { rr = 240; gg = 180; bb = 60; }
                    }
                    queue_tri_world(jwx[a], jwy[a], jwz[a],
                                    jwx[b], jwy[b], jwz[b],
                                    jwx[c], jwy[c], jwz[c],
                                    rgb_fog(rr, gg, bb, bright, dist),
                                    step);
                }
            }
            i += 1;
        }
        return 0;
    }

    // ================= 空・エフェクト描画 =================

    @noyield
    fn draw_sky() -> int {
        eng_clear("#a8cdea");
        // 世界の上方向を画面へ投影し、地平線に沿ったグラデーションを描く
        let sux: number = crz;
        let suy: number = cuz;
        let sl: number = Sqrt(sux * sux + suy * suy);
        if sl < 0.05 {
            sux = 0; suy = 1; sl = 1;
        }
        sux = sux / sl; suy = suy / sl;
        let ppx: number = 0 - suy;
        let ppy: number = sux;
        let pitch_deg: number = Asin(clamp(cfz, 0 - 1, 1));
        let hoff: number = clamp(0 - focal * Tan(pitch_deg),
                                  0 - 300, 300);
        let hcx: number = sux * hoff;
        let hcy: number = suy * hoff;
        // 地平線より下 (地形で覆われる部分の地色)
        eng_line(hcx - ppx * 420 - sux * 210,
                 hcy - ppy * 420 - suy * 210,
                 hcx + ppx * 420 - sux * 210,
                 hcy + ppy * 420 - suy * 210, "#7d9c84", 430);
        // 空グラデーション 4段 (地平線方向の太線)
        let cols: list string;
        cols.push("#d9eef9"); cols.push("#bcdcf2");
        cols.push("#93c2e6"); cols.push("#6ea3d4");
        let edges: list number;
        edges.push(0); edges.push(55); edges.push(125);
        edges.push(215); edges.push(460);
        let i: int = 0;
        while i < 4 {
            let tmid: number = (edges[i] + edges[i + 1]) / 2;
            let thick: number = edges[i + 1] - edges[i] + 3;
            eng_line(hcx - ppx * 430 + sux * tmid,
                     hcy - ppy * 430 + suy * tmid,
                     hcx + ppx * 430 + sux * tmid,
                     hcy + ppy * 430 + suy * tmid, cols[i], thick);
            i += 1;
        }
        // 太陽 (固定方向のビルボード)
        project(camx - 4500, camy + 3500, camz + 8200);
        if pr_ok == 1 && Abs(pr_x) < 300 && Abs(pr_y) < 230 {
            eng_circle(pr_x, pr_y, 24, "#fff3b0");
            eng_circle(pr_x, pr_y, 15, "#fffbe0");
        }
        return 0;
    }

    @noyield
    fn draw_seg_world(ax: number, ay: number, az: number,
                      bx: number, by: number, bz: number,
                      col: string, size: number) -> int {
        project(ax, ay, az);
        let x1: number = pr_x; let y1: number = pr_y;
        let ok1: int = pr_ok;
        project(bx, by, bz);
        if ok1 == 1 && pr_ok == 1 {
            eng_line(x1, y1, pr_x, pr_y, col, size);
            dbg_lines += 1;
        } elif ok1 == 1 {
            eng_line(x1, y1, x1 + 1, y1, col, size);
            dbg_lines += 1;
        }
        return 0;
    }

    @noyield
    fn draw_clouds() -> int {
        let i: int = 0;
        while i < cloud_count {
            project(cx[i], cy[i], cz[i]);
            if pr_ok == 1 && pr_dist < 9800 {
                let w: number = focal * csize[i] / pr_dist;
                if w > 6 && w < 150 && pr_dist > 750 && cz[i] > pz - 250 {
                    if w > 220 { w = 220; }
                    let thick: number = w * 0.10;
                    if thick < 2 { thick = 2; }
                    if thick > 7 { thick = 7; }
                    eng_line(pr_x - w / 2, pr_y, pr_x + w / 2, pr_y,
                             "#f4f9fd", thick);
                    eng_line(pr_x - w * 0.34, pr_y + thick * 0.85,
                             pr_x + w * 0.30, pr_y + thick * 0.85,
                             "#ffffff", thick * 0.8);
                    eng_line(pr_x - w * 0.28, pr_y - thick * 0.8,
                             pr_x + w * 0.36, pr_y - thick * 0.8,
                             "#e6f0f8", thick * 0.75);
                    dbg_lines += 3;
                }
            }
            i += 1;
        }
        return 0;
    }

    @noyield
    fn draw_effects() -> int {
        // ミサイル本体 (炎の尾)
        let i: int = 0;
        while i < mx.length() {
            let col: string = "#ffffff";
            if mfriend[i] == 0 { col = "#ffb03a"; }
            draw_seg_world(mx[i], my[i], mz[i],
                           mx[i] - mvx[i] * 0.05,
                           my[i] - mvy[i] * 0.05,
                           mz[i] - mvz[i] * 0.05, col, 3);
            draw_seg_world(mx[i] - mvx[i] * 0.05,
                           my[i] - mvy[i] * 0.05,
                           mz[i] - mvz[i] * 0.05,
                           mx[i] - mvx[i] * 0.11,
                           my[i] - mvy[i] * 0.11,
                           mz[i] - mvz[i] * 0.11, "#ff7a2a", 2.2);
            i += 1;
        }
        // 曳光弾
        i = 0;
        while i < bx.length() {
            let col2: string = "#ffe66a";
            if bfriend[i] == 0 { col2 = "#ff5a4a"; }
            draw_seg_world(bx[i], by[i], bz[i],
                           bx[i] - bvx[i] * 0.014,
                           by[i] - bvy[i] * 0.014,
                           bz[i] - bvz[i] * 0.014, col2, 2.4);
            i += 1;
        }
        // フレア
        i = 0;
        while i < fx.length() {
            draw_seg_world(fx[i], fy[i], fz[i],
                           fx[i] - fvx[i] * 0.06,
                           fy[i] - fvy[i] * 0.06,
                           fz[i] - fvz[i] * 0.06 + 3, "#fff2b0", 4);
            i += 1;
        }
        // パーティクル
        i = 0;
        while i < qx.length() {
            project(qx[i], qy[i], qz[i]);
            if pr_ok == 1 {
                let sz: number = clamp(focal * qsize[i] / pr_dist,
                                        1.2, 15);
                draw_seg_world(qx[i], qy[i], qz[i],
                               qx[i] - qvx[i] * 0.05,
                               qy[i] - qvy[i] * 0.05,
                               qz[i] - qvz[i] * 0.05, qcolor[i], sz);
            }
            i += 1;
        }
        // 自機アフターバーナー炎 (追跡視点)
        if view_chase == 1 && ab_on == 1 && state == 0 {
            let flick: number = 26 + Random(0, 16);
            draw_seg_world(px - pfx * 13, py - pfy * 13,
                           pz - pfz * 13,
                           px - pfx * (13 + flick),
                           py - pfy * (13 + flick),
                           pz - pfz * (13 + flick), "#7ac2ff", 6);
            draw_seg_world(px - pfx * 13, py - pfy * 13,
                           pz - pfz * 13,
                           px - pfx * (13 + flick * 0.55),
                           py - pfy * (13 + flick * 0.55),
                           pz - pfz * (13 + flick * 0.55),
                           "#e8f6ff", 3.4);
        }
        return 0;
    }

    fn update_scenery() -> int {
        // 雲を自機周辺へ再配置
        let i: int = 0;
        while i < cloud_count {
            let dx: number = cx[i] - px;
            let dy: number = cy[i] - py;
            if dx * dx + dy * dy > 9800 * 9800 {
                cx[i] = px + Random(0 - 8000, 8000);
                cy[i] = py + Random(0 - 8000, 8000);
                cz[i] = Random(1100, 2600);
            }
            i += 1;
        }
        return 0;
    }

    // ================= HUD =================

    @noyield
    fn hud_text(x: number, y: number, s: number, color: string,
                text: string) -> int {
        eng_text(x, y, s, color, text);
        return 0;
    }

    @noyield
    fn draw_hud() -> int {
        let green: string = "#39ff7a";
        let amber: string = "#ffb03a";
        let red: string = "#ff4030";
        // 画面上の上方向 (ロール反映)
        let sux: number = crz;
        let suy: number = cuz;
        let sl: number = Sqrt(sux * sux + suy * suy);
        if sl < 0.05 { sux = 0; suy = 1; sl = 1; }
        sux = sux / sl; suy = suy / sl;
        let ppx: number = 0 - suy;
        let ppy: number = sux;
        let pitch_deg: number = Asin(clamp(pfz, 0 - 1, 1));
        // ピッチラダー (実際の姿勢から)
        let rung: int = 0 - 30;
        while rung <= 30 {
            if rung != 0 {
                let off: number = (rung - pitch_deg) * focal * 0.01745;
                if Abs(off) < 150 {
                    let ccx: number = sux * off;
                    let ccy: number = suy * off;
                    let tick: number = 7;
                    if rung < 0 { tick = 0 - 7; }
                    eng_line(ccx + ppx * 16, ccy + ppy * 16,
                             ccx + ppx * 52, ccy + ppy * 52, green, 1.6);
                    eng_line(ccx - ppx * 16, ccy - ppy * 16,
                             ccx - ppx * 52, ccy - ppy * 52, green, 1.6);
                    eng_line(ccx + ppx * 52, ccy + ppy * 52,
                             ccx + ppx * 52 + sux * tick,
                             ccy + ppy * 52 + suy * tick, green, 1.6);
                    eng_line(ccx - ppx * 52, ccy - ppy * 52,
                             ccx - ppx * 52 + sux * tick,
                             ccy - ppy * 52 + suy * tick, green, 1.6);
                    hud_text(ccx + ppx * 58 - 6, ccy + ppy * 58 + 5,
                             1.7, green, num_text(Abs(rung)));
                }
            }
            rung += 10;
        }
        // 水平線 (太め)
        let hoff: number = (0 - pitch_deg) * focal * 0.01745;
        if Abs(hoff) < 165 {
            eng_line(sux * hoff + ppx * 24, suy * hoff + ppy * 24,
                     sux * hoff + ppx * 86, suy * hoff + ppy * 86,
                     green, 2.4);
            eng_line(sux * hoff - ppx * 24, suy * hoff - ppy * 24,
                     sux * hoff - ppx * 86, suy * hoff - ppy * 86,
                     green, 2.4);
        }
        // 固定照準 (機首方向)
        eng_line(0 - 16, 0, 0 - 5, 0, green, 2);
        eng_line(5, 0, 16, 0, green, 2);
        eng_line(0, 12, 0, 4, green, 2);
        eng_line(0, 0 - 4, 0, 0 - 12, green, 2);
        // 速度ベクトルマーカー (実際に進む方向)
        let vcx: number = pvx * crx + pvy * cry + pvz * crz;
        let vcy: number = pvx * cux + pvy * cuy + pvz * cuz;
        let vcz: number = pvx * cfx + pvy * cfy + pvz * cfz;
        if vcz > 20 {
            let vmx: number = clamp(focal * vcx / vcz, 0 - 225, 225);
            let vmy: number = clamp(focal * vcy / vcz, 0 - 165, 165);
            eng_line(vmx - 11, vmy, vmx - 4, vmy, "#b6ffd0", 2);
            eng_line(vmx + 4, vmy, vmx + 11, vmy, "#b6ffd0", 2);
            eng_line(vmx, vmy + 4, vmx, vmy + 9, "#b6ffd0", 2);
            eng_line(vmx - 4, vmy - 4, vmx, vmy - 9, "#b6ffd0", 2);
            eng_line(vmx + 4, vmy - 4, vmx, vmy - 9, "#b6ffd0", 2);
        }
        // 方位テープ
        let hdg: number = heading_of(pfx, pfy);
        let t: int = 0 - 4;
        while t <= 4 {
            let tick_h: number = Floor(hdg / 10) * 10 + t * 10;
            let diff: number = tick_h - hdg;
            while diff < 0 - 180 { diff += 360; }
            while diff >= 180 { diff -= 360; }
            let tx: number = diff * 4.2;
            if Abs(tx) < 120 {
                eng_line(tx, 158, tx, 166, green, 1.8);
                let lab_h: number = tick_h;
                while lab_h < 0 { lab_h += 360; }
                while lab_h >= 360 { lab_h -= 360; }
                if Floor(lab_h) % 30 == 0 {
                    let lab: string = num_text(lab_h / 10);
                    if lab_h == 0 { lab = "N"; }
                    if lab_h == 90 { lab = "E"; }
                    if lab_h == 180 { lab = "S"; }
                    if lab_h == 270 { lab = "W"; }
                    hud_text(tx - 5, 174, 1.9, green, lab);
                }
            }
            t += 1;
        }
        eng_line(0, 150, 0 - 6, 140, green, 2);
        eng_line(0, 150, 6, 140, green, 2);
        hud_text(0 - 14, 132, 2, green, num_text(hdg));
        // 左: 速度 / マッハ / 迎角 / G
        hud_text(0 - 232, 96, 2.1, green,
                 Join("SPD ", num_text(speed * 1.944)));
        hud_text(0 - 232, 76, 1.9, green,
                 Join("M ", ToString(Round(speed / 340 * 100) / 100)));
        let aoa_col: string = green;
        if alpha > 13 { aoa_col = amber; }
        if stall == 1 { aoa_col = red; }
        hud_text(0 - 232, 56, 1.9, aoa_col,
                 Join("AOA ", num_text(alpha)));
        let g_col: string = green;
        if gload > 6.5 { g_col = amber; }
        if gload > 9 { g_col = red; }
        hud_text(0 - 232, 36, 1.9, g_col,
                 Join("G ", ToString(Round(gload * 10) / 10)));
        // 右: 高度 / 対地高度 / スロットル / 機体
        hud_text(150, 96, 2.1, green,
                 Join("ALT ", num_text(pz * 3.281)));
        let rag: number = (pz - terrain_h(px, py)) * 3.281;
        let rag_col: string = green;
        if rag < 900 { rag_col = amber; }
        if rag < 420 { rag_col = red; }
        hud_text(150, 76, 1.9, rag_col,
                 Join("RALT ", num_text(rag)));
        hud_text(150, 56, 1.9, green,
                 Join("THR ", num_text(throttle * 100)));
        if ab_on == 1 {
            hud_text(150, 38, 1.9, amber, "AB ON");
        }
        // スロットルバー
        eng_rect_outline(196, 18, 84, 9, green, 1.6);
        eng_rect(154 + clamp(throttle, 0, 1.15) / 1.15 * 42, 18,
                 clamp(throttle, 0, 1.15) / 1.15 * 84, 6, green);
        // HPバー
        hud_text(150, 2, 1.9, green, "HULL");
        eng_rect_outline(196, 0 - 16, 84, 9, green, 1.6);
        let hp_col: string = green;
        if hp < 45 { hp_col = amber; }
        if hp < 22 { hp_col = red; }
        eng_rect(154 + clamp(hp, 0, 100) / 100 * 42, 0 - 16,
                 clamp(hp, 0, 100) / 100 * 84, 6, hp_col);
        // 左下: スコア等
        hud_text(0 - 232, 0 - 96, 2, green,
                 Join("SCORE ", num_text(score)));
        hud_text(0 - 232, 0 - 116, 1.9, green,
                 Join("BANDITS ", num_text(enemy_total - kills)));
        hud_text(0 - 232, 0 - 136, 1.9, green,
                 Join("MSL ", Join(num_text(missiles_left),
                      Join(" FLR ", num_text(flares_left)))));
        hud_text(0 - 232, 0 - 156, 1.7, "#7fd8a0",
                 "WASD SHIFT SPACE F G V");
        // 敵マーカー
        let i: int = 0;
        while i < enemy_total {
            if ealive[i] == 1 {
                project(ex[i], ey[i], ez[i]);
                if pr_ok == 1 && Abs(pr_x) < 245 && Abs(pr_y) < 185 {
                    let sz: number = clamp(focal * 24 / pr_dist,
                                            21, 86);
                    let col: string = amber;
                    if i == lock_target {
                        if locked == 1 { col = red; }
                        // ロックフレーム (四隅)
                        let c1: number = sz * 0.34;
                        eng_line(pr_x - sz / 2, pr_y + sz / 2,
                                 pr_x - sz / 2 + c1, pr_y + sz / 2,
                                 col, 2.4);
                        eng_line(pr_x - sz / 2, pr_y + sz / 2,
                                 pr_x - sz / 2, pr_y + sz / 2 - c1,
                                 col, 2.4);
                        eng_line(pr_x + sz / 2, pr_y + sz / 2,
                                 pr_x + sz / 2 - c1, pr_y + sz / 2,
                                 col, 2.4);
                        eng_line(pr_x + sz / 2, pr_y + sz / 2,
                                 pr_x + sz / 2, pr_y + sz / 2 - c1,
                                 col, 2.4);
                        eng_line(pr_x - sz / 2, pr_y - sz / 2,
                                 pr_x - sz / 2 + c1, pr_y - sz / 2,
                                 col, 2.4);
                        eng_line(pr_x - sz / 2, pr_y - sz / 2,
                                 pr_x - sz / 2, pr_y - sz / 2 + c1,
                                 col, 2.4);
                        eng_line(pr_x + sz / 2, pr_y - sz / 2,
                                 pr_x + sz / 2 - c1, pr_y - sz / 2,
                                 col, 2.4);
                        eng_line(pr_x + sz / 2, pr_y - sz / 2,
                                 pr_x + sz / 2, pr_y - sz / 2 + c1,
                                 col, 2.4);
                        hud_text(pr_x + sz / 2 + 4, pr_y + 8, 1.8, col,
                                 Join(num_text(pr_dist), "M"));
                        if locked == 1 {
                            hud_text(pr_x - 22, pr_y - sz / 2 - 8,
                                     1.9, red, "LOCK");
                        } else {
                            hud_text(pr_x - 34, pr_y - sz / 2 - 8,
                                     1.9, amber, "LOCKING");
                        }
                    } else {
                        // 菱形マーカー
                        let d: number = sz * 0.42;
                        if d < 7 { d = 7; }
                        eng_line(pr_x, pr_y + d, pr_x + d, pr_y,
                                 col, 1.8);
                        eng_line(pr_x + d, pr_y, pr_x, pr_y - d,
                                 col, 1.8);
                        eng_line(pr_x, pr_y - d, pr_x - d, pr_y,
                                 col, 1.8);
                        eng_line(pr_x - d, pr_y, pr_x, pr_y + d,
                                 col, 1.8);
                    }
                } elif i == lock_target {
                    // 画面外インジケーター
                    let ix2: number = clamp(pr_x, 0 - 218, 218);
                    let iy2: number = clamp(pr_y, 0 - 150, 150);
                    if pr_ok == 0 {
                        ix2 = 0; iy2 = 0 - 150;
                    }
                    hud_text(ix2 - 14, iy2, 2, amber, "<TGT>");
                }
            }
            i += 1;
        }
        // レーダー (右下、方位基準)
        let rcx: number = 188;
        let rcy: number = 0 - 118;
        let rr2: number = 44;
        let seg: int = 0;
        while seg < 24 {
            let a0: number = seg * 15;
            let a1: number = (seg + 1) * 15;
            eng_line(rcx + Sin(a0) * rr2, rcy + Cos(a0) * rr2,
                     rcx + Sin(a1) * rr2, rcy + Cos(a1) * rr2,
                     "#1d7a44", 1.6);
            seg += 1;
        }
        eng_line(rcx, rcy - rr2, rcx, rcy + rr2, "#14532e", 1.2);
        eng_line(rcx - rr2, rcy, rcx + rr2, rcy, "#14532e", 1.2);
        let fhx: number = Sin(hdg); let fhy: number = Cos(hdg);
        let rhx: number = Cos(hdg); let rhy: number = 0 - Sin(hdg);
        i = 0;
        while i < enemy_total {
            if ealive[i] == 1 {
                let dx: number = ex[i] - px;
                let dy: number = ey[i] - py;
                let rx2: number = (dx * rhx + dy * rhy) * rr2 / 8500;
                let ry2: number = (dx * fhx + dy * fhy) * rr2 / 8500;
                let rl2: number = Sqrt(rx2 * rx2 + ry2 * ry2);
                if rl2 > rr2 - 3 {
                    rx2 = rx2 * (rr2 - 3) / rl2;
                    ry2 = ry2 * (rr2 - 3) / rl2;
                }
                eng_line(rcx + rx2 - 2.5, rcy + ry2,
                         rcx + rx2 + 2.5, rcy + ry2, red, 3.4);
            }
            i += 1;
        }
        i = 0;
        while i < mx.length() {
            if mfriend[i] == 0 {
                let dx2: number = mx[i] - px;
                let dy2: number = my[i] - py;
                let rx3: number = clamp((dx2 * rhx + dy2 * rhy)
                                        * rr2 / 8500, 0 - rr2, rr2);
                let ry3: number = clamp((dx2 * fhx + dy2 * fhy)
                                        * rr2 / 8500, 0 - rr2, rr2);
                eng_line(rcx + rx3 - 2, rcy + ry3,
                         rcx + rx3 + 2, rcy + ry3, amber, 3);
            }
            i += 1;
        }
        eng_line(rcx, rcy + 6, rcx - 4, rcy - 5, green, 2);
        eng_line(rcx, rcy + 6, rcx + 4, rcy - 5, green, 2);
        hud_text(rcx - 22, rcy + rr2 + 14, 1.7, green, "RADAR");
        // 警告・メッセージ
        if warning == 1 && state == 0 {
            if frame_no % 24 < 16 {
                hud_text(0 - 92, 104, 2.6, red, "WARNING MISSILE");
            }
        }
        if stall == 1 && state == 0 {
            hud_text(0 - 44, 82, 2.4, red, "STALL");
        }
        if rag < 420 && pvz < 0 - 12 && state == 0 {
            hud_text(0 - 58, 62, 2.2, red, "PULL UP");
        }
        if msg_t > 0 {
            hud_text(0 - TextLength(msg_text) * 4.4, 0 - 58,
                     2.2, "#ffffff", msg_text);
        }
        // ブラックアウト (視界狭窄)
        if blackout > 0.04 {
            let bh: number = blackout * 118;
            eng_rect(0, 180 - bh / 2, 500, bh, "#000000");
            eng_rect(0, 0 - 180 + bh / 2, 500, bh, "#000000");
            eng_rect(0 - 240 + bh / 2, 0, bh, 380, "#000000");
            eng_rect(240 - bh / 2, 0, bh, 380, "#000000");
        }
        if paused == 1 {
            hud_text(0 - 52, 20, 3, "#ffffff", "PAUSED");
        }
        if state == 1 {
            hud_text(0 - 118, 34, 3.2, green, "MISSION COMPLETE");
            hud_text(0 - 86, 2, 2.2, "#ffffff",
                     Join("SCORE ", num_text(score)));
            hud_text(0 - 70, 0 - 26, 2, "#ffffff", "R TO RESTART");
        }
        if state == 2 {
            hud_text(0 - 92, 34, 3.2, red, "SHOT DOWN");
            hud_text(0 - 86, 2, 2.2, "#ffffff",
                     Join("SCORE ", num_text(score)));
            hud_text(0 - 70, 0 - 26, 2, "#ffffff", "R TO RESTART");
        }
        return 0;
    }

    @noyield
    fn draw_all() -> int {
        dbg_lines = 0;
        update_camera();
        draw_sky();
        q_n = 0;
        queue_terrain();
        queue_buildings();
        let i: int = 0;
        while i < enemy_total {
            if ealive[i] == 1 {
                queue_jet(ex[i], ey[i], ez[i],
                          efx[i], efy[i], efz[i],
                          erx[i], ery[i], erz[i],
                          eux[i], euy[i], euz[i], 0);
            }
            i += 1;
        }
        if view_chase == 1 && state != 2 {
            queue_jet(px, py, pz, pfx, pfy, pfz,
                      prx, pry, prz, pux, puy, puz, 1);
        }
        flush_queue();
        draw_clouds();
        draw_effects();
        draw_hud();
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        init_once();
        reset_mission();
        show_msg("BANDITS AHEAD. GOOD HUNTING");
        while true {
            eng_frame_begin();
            frame_no += 1;
            dt = clamp(eng_dt(), 0.008, 0.07);
            if msg_t > 0 { msg_t -= dt; }
            if shake > 0 { shake = shake * 0.86; }
            if eng_key_pressed("r") {
                reset_mission();
                show_msg("BANDITS AHEAD. GOOD HUNTING");
            }
            if eng_key_pressed("p") {
                paused = 1 - paused;
            }
            if paused == 0 {
                if state == 0 {
                    mission_t += dt;
                    update_player();
                    update_enemies();
                    update_lock_and_weapons();
                } elif state == 1 {
                    state_t += dt;
                    update_player();
                    update_enemies();
                } else {
                    // 撃墜: 落下
                    state_t += dt;
                    pvz -= 9.81 * dt;
                    pvx = pvx * (1 - 0.4 * dt);
                    pvy = pvy * (1 - 0.4 * dt);
                    px += pvx * dt; py += pvy * dt; pz += pvz * dt;
                    let gh: number = terrain_h(px, py);
                    if pz < gh + 6 {
                        pz = gh + 6;
                        pvx = 0; pvy = 0; pvz = 0;
                    }
                    update_enemies();
                }
                // 低fpsでも近接信管を飛び越えないよう2分割
                dt = dt / 2;
                update_missiles();
                update_flares();
                update_bullets();
                update_particles();
                update_missiles();
                update_flares();
                update_bullets();
                update_particles();
                dt = dt * 2;
                update_scenery();
            }
            draw_all();
        }
        return 0;
    }
}
