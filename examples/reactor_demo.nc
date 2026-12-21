// 原子炉シミュレーター (PWR) built on engine/engine.nc
// ============================================================
// 実パラメータ (調査に基づく採用値)
// - 一点炉動特性 6群遅発中性子 (U-235熱中性子核分裂, Keepin):
//   beta_i = 0.000215,0.001424,0.001274,0.002568,0.000748,0.000273
//   lambda_i = 0.0124,0.0305,0.111,0.301,1.14,3.01 /s, beta=0.0065
//   即発中性子生成時間 Lambda = 20us (PWR典型値)
// - ドップラー係数 -3 pcm/C (典型 -2..-5), 減速材温度係数 -20 pcm/C
//   (サイクル中盤想定。実機は 0..-80 pcm/C でほう素濃度に依存)
// - ほう素価値 -9 pcm/ppm (典型 -8..-10)
// - Xe-135: I-135半減期6.6h -> Xe-135半減期9.17h, 吸収断面積2.65e6 barn
//   定格平衡キセノン価値 -3200pcm, 停止後ピークは約9時間後
// - Sm-149: Pm-149半減期53h -> Sm-149安定, 断面積4.1e4 barn, 平衡-800pcm
// - 崩壊熱: 停止直後6.5%, 1時間後約1.2%, 1日後約0.35%
//   (Way-Wigner近似を4指数関数で再現)
// - プラント: 3000MWt / 1000MWe, 一次圧力15.5MPa,
//   炉心入口約291C 出口約325C (定格), 加圧器+蒸気発生器
// - 制御棒バンク価値2500pcm (S字微分価値), 停止バンク6000pcm
// 出典の要点: Keepin 6群データ / NRC訓練資料 (キセノンピーク約8-11h) /
//   Way-Wigner崩壊熱式 / AP1000等PWR公開値 (15.5MPa, 3000MWt級)
// ============================================================
// 操作:
//   W/S 制御棒引き抜き/挿入   A/D ほう素希釈/添加
//   Q/E タービン負荷 -/+       P 冷却材ポンプ ON/OFF
//   X スクラム (画面ボタンも可) F トリップリセット
//   T 時間加速切替 (1/10/100/1000/10000倍)  R 初期状態へ
// 起動手順: 1)Wで棒を引き抜き臨界へ (周期を見ながら少しずつ)
//   2)出力が上がったらQ/Eで負荷を合わせる
//   3)Aでほう素を希釈しつつ出力を上げ、定格100%で安定させる
import "../engine/engine.nc";

sprite Main {
    // ---- 状態 ----
    let n: number = 0.0000015;       // 核分裂出力 (定格=1)
    let y1: number = 0.0000015;
    let y2: number = 0.0000015;
    let y3: number = 0.0000015;
    let y4: number = 0.0000015;
    let y5: number = 0.0000015;
    let y6: number = 0.0000015;
    let tf: number = 291;            // 燃料平均温度 C
    let tavg: number = 291;          // 一次冷却材平均温度 C
    let press: number = 15.5;        // MPa
    let rod: number = 0;             // 制御棒引き抜き % (0=全挿入)
    let shutdown: number = 0;        // 停止バンク挿入割合 0..1
    let boron: number = 800;         // ppm
    let boron_t: number = 800;
    let load: number = 0;            // タービン負荷 (定格比)
    let pumps: int = 1;
    let scrammed: int = 0;
    let iodine: number = 0;          // 定格平衡=1
    let xenon: number = 0;
    let promethium: number = 0;
    let samarium: number = 0;
    let dec1: number = 0;
    let dec2: number = 0;
    let dec3: number = 0;
    let dec4: number = 0;
    let inventory: number = 1;       // 冷却材保有量
    let sim_t: number = 0;           // s
    let accel_i: int = 0;
    let period_s: number = 0;
    let prev_n: number = 0.0000015;
    let alarm: string = "";
    let damage: int = 0;
    let hist_p: list number;
    let hist_t: list number;
    let frame_no: int = 0;

    fn accel() -> number {
        if accel_i == 0 { return 1; }
        if accel_i == 1 { return 10; }
        if accel_i == 2 { return 100; }
        if accel_i == 3 { return 1000; }
        return 10000;
    }

    fn pheat() -> number {
        return 0.935 * n + dec1 + dec2 + dec3 + dec4;
    }

    fn rho_rod() -> number {
        let f: number = rod / 100;
        let s: number = f * f * (3 - 2 * f);
        return 0 - 2500 * (1 - s);
    }
    fn rho_boron() -> number { return 0 - 9 * boron; }
    fn rho_dop() -> number { return 0 - 3 * (tf - 291); }
    fn rho_mod() -> number { return 0 - 20 * (tavg - 291); }
    fn rho_xe() -> number { return 0 - 3200 * xenon; }
    fn rho_sm() -> number { return 0 - 800 * samarium; }
    fn rho_total() -> number {
        return 9000 + rho_rod() - 6000 * shutdown + rho_boron()
             + rho_dop() + rho_mod() + rho_xe() + rho_sm();
    }

    fn reset_sim() -> int {
        n = 0.0000015;
        y1 = n; y2 = n; y3 = n; y4 = n; y5 = n; y6 = n;
        tf = 291; tavg = 291; press = 15.5;
        rod = 0; shutdown = 0; boron = 800; boron_t = 800;
        load = 0; pumps = 1; scrammed = 0;
        iodine = 0; xenon = 0; promethium = 0; samarium = 0;
        dec1 = 0; dec2 = 0; dec3 = 0; dec4 = 0;
        inventory = 1; sim_t = 0; period_s = 0; prev_n = n;
        alarm = ""; damage = 0;
        hist_p.clear(); hist_t.clear();
        return 0;
    }

    fn do_scram(reason: string) -> int {
        if scrammed == 0 {
            scrammed = 1;
            alarm = reason;
            eng_sfx("hurt");
        }
        return 0;
    }

    // 物理を dt 秒進める (半解析積分: 即発成分は指数関数で厳密に)
    fn physics(dt: number) -> int {
        let nsub: int = Ceil(dt / 0.2);
        if nsub < 1 { nsub = 1; }
        if nsub > 400 { nsub = 400; }
        let h: number = dt / nsub;
        let beta: number = 0.006502;
        let lam_gen: number = 0.00002;
        for sub in 0..nsub {
            sim_t += h;
            let rho: number = rho_total() * 0.00001;
            let a: number = (rho - beta) / lam_gen;
            let b: number = (0.000215 * y1 + 0.001424 * y2 + 0.001274 * y3
                + 0.002568 * y4 + 0.000748 * y5 + 0.000273 * y6) / lam_gen + 0.001;
            // 即発成分: dn/dt = a*n + b を指数関数で解く
            let m: int = 1;
            if a * h > 0.5 { m = Ceil(a * h / 0.5); }
            if m > 200 { m = 200; }
            let hh: number = h / m;
            for k in 0..m {
                let ea: number = Exp(a * hh);
                if a > 0.000001 || a < 0 - 0.000001 {
                    n = n * ea + b / a * (ea - 1);
                } else {
                    n = n + b * hh;
                }
                if n < 0.000000000001 { n = 0.000000000001; }
                if n > 10 { n = 10; }
            }
            // 遅発前駆体 (正規化: 平衡で yi = n)
            y1 = y1 * Exp(0 - 0.0124 * h) + n * (1 - Exp(0 - 0.0124 * h));
            y2 = y2 * Exp(0 - 0.0305 * h) + n * (1 - Exp(0 - 0.0305 * h));
            y3 = y3 * Exp(0 - 0.111 * h) + n * (1 - Exp(0 - 0.111 * h));
            y4 = y4 * Exp(0 - 0.301 * h) + n * (1 - Exp(0 - 0.301 * h));
            y5 = y5 * Exp(0 - 1.14 * h) + n * (1 - Exp(0 - 1.14 * h));
            y6 = y6 * Exp(0 - 3.01 * h) + n * (1 - Exp(0 - 3.01 * h));
            // 崩壊熱 4群 (平衡で合計6.5%)
            dec1 = dec1 + (0.03 * n - dec1) * (1 - Exp(0 - h / 10));
            dec2 = dec2 + (0.02 * n - dec2) * (1 - Exp(0 - h / 300));
            dec3 = dec3 + (0.01 * n - dec3) * (1 - Exp(0 - h / 10000));
            dec4 = dec4 + (0.005 * n - dec4) * (1 - Exp(0 - h / 200000));
            let ph: number = pheat();
            let flow: number = 0.08;
            if pumps == 1 { flow = 1; }
            // 燃料温度
            let flow_eff: number = flow;
            if flow_eff < 0.25 { flow_eff = 0.25; }
            let tf_target: number = tavg + 350 * ph / flow_eff;
            if inventory < 0.6 {
                tf_target = tf_target + 1600 * (0.6 - inventory);
            }
            tf = tf + (tf_target - tf) * (1 - Exp(0 - h / 8));
            // 一次冷却材 (エネルギー収支)
            let sg_factor: number = (tavg - 270) / 38;
            if sg_factor < 0 { sg_factor = 0; }
            if sg_factor > 1.3 { sg_factor = 1.3; }
            let qout: number = load * sg_factor;
            if pumps == 0 { qout = qout * 0.15; }
            let qres: number = 0;
            if pumps == 1 {
                qres = 0.02 * (tavg - 291) / 30;
                if qres < 0 { qres = 0; }
            }
            tavg = tavg + (ph - qout - qres) * 3000 / 25000 * h;
            // 加圧器圧力
            let p_target: number = 15.5 + 0.09 * (tavg - 308);
            press = press + (p_target - press) * (1 - Exp(0 - h / 60));
            if press > 17.2 {
                press = 17.2;
                inventory = inventory - h * 0.0005;
            }
            if tavg > 345 {
                inventory = inventory - h * 0.001 * (tavg - 345) / 10;
            }
            if inventory < 0 { inventory = 0; }
            if inventory > 1 { inventory = 1; }
            // ほう素混合遅れ
            boron = boron + (boron_t - boron) * (1 - Exp(0 - h / 120));
            // ヨウ素 -> キセノン連鎖
            let l_i: number = 0.0000292;
            let l_xe: number = 0.000021;
            iodine = iodine + l_i * (n - iodine) * h;
            xenon = xenon + (0.0001005 * (0.95 * iodine + 0.05 * n)
                - (l_xe + 0.0000795 * n) * xenon) * h;
            if xenon < 0 { xenon = 0; }
            // プロメチウム -> サマリウム
            promethium = promethium + 0.00000363 * (n - promethium) * h;
            samarium = samarium + 0.00000123 * (promethium - n * samarium) * h;
            if samarium < 0 { samarium = 0; }
            // スクラム時の棒落下
            if scrammed == 1 {
                rod = rod - 50 * h;
                if rod < 0 { rod = 0; }
                shutdown = shutdown + h / 2;
                if shutdown > 1 { shutdown = 1; }
                load = 0;
            }
        }
        return 0;
    }

    fn check_trips() -> int {
        if n > 1.18 { do_scram("TRIP OVERPOWER"); }
        if tavg > 330 { do_scram("TRIP HIGH TAVG"); }
        if press > 16.8 { do_scram("TRIP HIGH PRESS"); }
        if press < 12.0 && n > 0.1 { do_scram("TRIP LOW PRESS"); }
        if tf > 1200 && damage == 0 {
            damage = 1;
            alarm = "CORE DAMAGE RISK";
        }
        if tf > 2000 { damage = 2; }
        return 0;
    }

    fn fmt0(v: number) -> string {
        return ToString(Round(v));
    }
    fn fmt1(v: number) -> string {
        let r: number = Round(v * 10) / 10;
        return ToString(r);
    }
    fn fmt_sign(v: number) -> string {
        if v >= 0 { return Join("+", fmt0(v)); }
        return fmt0(v);
    }

    @noyield
    fn bar(x: number, y: number, w: number, frac: number, color: string) -> int {
        eng_rect(x + w / 2, y, w, 7, "#1c2733");
        let f: number = frac;
        if f < 0 { f = 0; }
        if f > 1 { f = 1; }
        if f > 0.01 {
            eng_rect(x + w * f / 2, y, w * f, 7, color);
        }
        return 0;
    }

    @noyield
    fn draw_core() -> int {
        // 圧力容器
        eng_rect_outline(0 - 170, 55, 110, 170, "#5a7a99", 3);
        eng_text(0 - 222, 154, 2, "#8fa3c4", "REACTOR VESSEL");
        // 炉心: 出力で色が変わる
        let heat: number = pheat();
        let core_color: string = "#274b73";
        if heat > 0.02 { core_color = "#2e6da4"; }
        if heat > 0.3 { core_color = "#d98a2b"; }
        if heat > 0.7 { core_color = "#e05a1e"; }
        if tf > 900 { core_color = "#ff2a1e"; }
        // eng_rectはカプセル形になるので、炉心は横線の積み重ねで矩形に塗る
        let cy: number = 0 - 28;
        while cy <= 58 {
            eng_line(0 - 214, cy, 0 - 126, cy, core_color, 4.5);
            cy += 4;
        }
        // 燃料集合体グリッド
        for gx in 0..6 {
            eng_line(0 - 216 + gx * 15, 0 - 30, 0 - 216 + gx * 15, 60, "#101820", 1.5);
        }
        // 制御棒 (上から挿入)
        let rod_depth: number = 90 * (1 - rod / 100);
        for gx in 0..5 {
            let rx: number = 0 - 200 + gx * 15;
            eng_line(rx, 132, rx, 60 - rod_depth, "#c8d6e5", 3);
        }
        if shutdown > 0.01 {
            eng_text(0 - 222, 126, 2, "#ff5040", "SHUTDOWN RODS");
        }
        // 冷却材レベル
        let lvl: number = 0 - 30 + 165 * inventory;
        eng_line(0 - 223, lvl, 0 - 117, lvl, "#3fa7d6", 2);
        // ループ配管 -> 蒸気発生器 -> タービン
        eng_line(0 - 115, 92, 0 - 96, 92, "#5a7a99", 4);
        eng_rect_outline(0 - 78, 55, 36, 110, "#5a7a99", 3);
        eng_text(0 - 86, 122, 2, "#8fa3c4", "SG");
        eng_line(0 - 60, 92, 0 - 56, 92, "#5a7a99", 4);
        eng_rect_outline(0 - 28, 92, 56, 36, "#5a7a99", 3);
        eng_text(0 - 53, 120, 1.8, "#8fa3c4", "TURBINE");
        // ポンプ表示
        if pumps == 1 {
            eng_text(0 - 222, 0 - 40, 2, "#37d67a", "RCP ON");
        } else {
            eng_text(0 - 222, 0 - 40, 2, "#ff5040", "RCP OFF");
        }
        return 0;
    }

    // 計器1行: ラベル / バー / 数値。文字は size 2 (高さ10px) で統一。
    @noyield
    fn gauge_row(y: number, label: string, value: string,
                 frac: number, color: string, show_bar: int) -> int {
        eng_text(8, y, 2, "#8fa3c4", label);
        if show_bar == 1 {
            bar(86, y - 5, 64, frac, color);
        }
        eng_text(158, y, 2, "#ffffff", value);
        return 0;
    }

    @noyield
    fn draw_gauges() -> int {
        let elec: number = load * 1000;
        if elec > pheat() * 1050 { elec = pheat() * 1050; }
        let tout: number = tavg + 17 * pheat();
        if pumps == 0 { tout = tavg + 60 * pheat(); }
        let period_txt: string = fmt1(period_s);
        if period_s > 9000 || period_s < 0 - 9000 { period_txt = "INF"; }
        gauge_row(152, "POWER %", fmt1(n * 100), n / 1.2, "#ffb02e", 1);
        gauge_row(137, "ELEC MWE", fmt0(elec), elec / 1100, "#37d67a", 1);
        gauge_row(122, "PERIOD S", period_txt, 0, "#ffffff", 0);
        gauge_row(107, "RHO PCM", fmt_sign(rho_total()), 0, "#ffffff", 0);
        gauge_row(92, "TFUEL C", fmt0(tf), tf / 1200, "#e05a1e", 1);
        gauge_row(77, "TAVG C", fmt1(tavg), (tavg - 250) / 100, "#3fa7d6", 1);
        gauge_row(62, "TOUT C", fmt1(tout), 0, "#ffffff", 0);
        gauge_row(47, "PRESS MPA", fmt1(press), press / 18, "#b48ce0", 1);
        gauge_row(32, "ROD %", fmt1(rod), rod / 100, "#c8d6e5", 1);
        gauge_row(17, "BORON PPM", fmt0(boron), 0, "#ffffff", 0);
        gauge_row(2, "XENON", fmt1(xenon), xenon / 2, "#e04a8a", 1);
        gauge_row(0 - 13, "DECAY %",
                  fmt1((dec1 + dec2 + dec3 + dec4) * 100), 0, "#ffffff", 0);
        gauge_row(0 - 28, "LOAD %", fmt0(load * 100), load / 1.1, "#37d67a", 1);
        // 反応度収支 (左下)
        eng_text(0 - 232, 0 - 58, 2, "#8fa3c4", "REACTIVITY PCM");
        eng_text(0 - 232, 0 - 74, 2, "#c8d6e5",
            Join("ROD ", Join(fmt_sign(rho_rod()),
            Join("  BORON ", fmt_sign(rho_boron())))));
        eng_text(0 - 232, 0 - 90, 2, "#c8d6e5",
            Join("DOPPLER ", Join(fmt_sign(rho_dop()),
            Join("  MOD ", fmt_sign(rho_mod())))));
        eng_text(0 - 232, 0 - 106, 2, "#c8d6e5",
            Join("XENON ", Join(fmt_sign(rho_xe()),
            Join("  SAMARIUM ", fmt_sign(rho_sm())))));
        return 0;
    }

    @noyield
    fn draw_graph() -> int {
        let gx: number = 8;
        let gy: number = 0 - 108;
        eng_text(gx, 0 - 44, 2, "#8fa3c4", "POWER/TAVG HIST");
        eng_rect_outline(gx + 112, gy + 26, 224, 52, "#33506e", 2);
        let cnt: int = hist_p.length();
        if cnt > 1 {
            for i in 1..cnt {
                let x1: number = gx + 2 + (i - 1) * 220 / 140;
                let x2: number = gx + 2 + i * 220 / 140;
                let p1: number = hist_p[i - 1];
                let p2: number = hist_p[i];
                if p1 > 1.2 { p1 = 1.2; }
                if p2 > 1.2 { p2 = 1.2; }
                eng_line(x1, gy + 2 + p1 / 1.2 * 48,
                         x2, gy + 2 + p2 / 1.2 * 48, "#ffb02e", 2);
                let t1: number = (hist_t[i - 1] - 250) / 100;
                let t2: number = (hist_t[i] - 250) / 100;
                if t1 < 0 { t1 = 0; }
                if t1 > 1 { t1 = 1; }
                if t2 < 0 { t2 = 0; }
                if t2 > 1 { t2 = 1; }
                eng_line(x1, gy + 2 + t1 * 48, x2, gy + 2 + t2 * 48, "#3fa7d6", 1.5);
            }
        }
        return 0;
    }

    @noyield
    fn draw_all() -> int {
        eng_clear("#0b1220");
        eng_text(0 - 232, 174, 2.5, "#d8ecff", "REACTOR SIM PWR");
        let hrs: number = sim_t / 3600;
        eng_text(118, 172, 2, "#8fa3c4",
            Join("T+", Join(fmt1(hrs), Join("H  X", fmt0(accel())))));
        draw_core();
        draw_gauges();
        draw_graph();
        // ガイド / 警報
        if damage == 2 {
            eng_text(0 - 120, 40, 3, "#ff2a1e", "CORE MELTDOWN");
        } else {
            if alarm != "" && scrammed == 1 {
                if frame_no % 30 < 20 {
                    eng_text(0 - 110, 40, 2.5, "#ff5040", alarm);
                }
            }
        }
        let guide: string = "";
        if scrammed == 1 {
            if xenon > 1.3 {
                guide = "XENON PEAK: RESTART HARD. WAIT (T) OR DILUTE";
            } else {
                guide = "SCRAMMED. F=RESET TRIP, THEN WITHDRAW RODS";
            }
        } else {
            if n < 0.0001 {
                guide = "STARTUP: HOLD W TO WITHDRAW RODS SLOWLY";
            } else {
                if n < 0.05 {
                    guide = "CRITICAL. WATCH PERIOD. RAISE POWER SLOWLY";
                } else {
                    if n < 0.9 {
                        guide = "RAISE LOAD Q/E, DILUTE BORON A, WITHDRAW W";
                    } else {
                        guide = "AT POWER. BALANCE LOAD AND BORON";
                    }
                }
            }
        }
        eng_text(0 - 232, 0 - 124, 2, "#ffd27a", guide);
        eng_text(0 - 232, 0 - 142, 1.7, "#8fa3c4",
            "W/S ROD  A/D BORON  Q/E LOAD  P PUMP  X SCRAM  T TIME");
        // スクラムボタン
        eng_rect(196, 0 - 152, 72, 26, "#8a1a12");
        eng_rect_outline(196, 0 - 152, 72, 26, "#ff5040", 2);
        eng_text(171, 0 - 143, 2.5, "#ffffff", "SCRAM");
        return 0;
    }

    fn declare_sounds() -> int {
        PlaySound("sounds/hurt.wav");
        return 0;
    }

    @unwarp
    fn main() -> int {
        eng_init();
        eng_watch_key("p");
        eng_watch_key("t");
        eng_watch_key("4");
        eng_watch_key("5");
        reset_sim();
        while true {
            eng_frame_begin();
            frame_no += 1;
            let dt: number = eng_dt();
            if dt > 0.1 { dt = 0.1; }
            if dt < 0.001 { dt = 0.001; }
            let dt_sim: number = dt * accel();
            // 操作 (シミュレーション時間基準の速度)
            if scrammed == 0 {
                if eng_key_down("w") { rod = rod + 5 * dt_sim; }
                if eng_key_down("s") { rod = rod - 5 * dt_sim; }
                if rod > 100 { rod = 100; }
                if rod < 0 { rod = 0; }
                if eng_key_down("a") { boron_t = boron_t - 0.5 * dt_sim; }
                if eng_key_down("d") { boron_t = boron_t + 0.5 * dt_sim; }
                if boron_t < 250 { boron_t = 250; }
                if boron_t > 1500 { boron_t = 1500; }
                if eng_key_down("e") { load = load + 0.05 * dt_sim; }
                if eng_key_down("q") { load = load - 0.05 * dt_sim; }
                if load > 1.1 { load = 1.1; }
                if load < 0 { load = 0; }
            }
            if eng_key_pressed("p") {
                if pumps == 1 { pumps = 0; } else { pumps = 1; }
            }
            if eng_key_pressed("x") { do_scram("MANUAL SCRAM"); }
            if eng_mouse_clicked() {
                if eng_mouse_x() > 160 && eng_mouse_x() < 232
                   && eng_mouse_y() < 0 - 139 && eng_mouse_y() > 0 - 165 {
                    do_scram("MANUAL SCRAM");
                }
            }
            if eng_key_pressed("f") {
                if scrammed == 1 && n < 0.01 {
                    scrammed = 0;
                    shutdown = 0;
                    alarm = "";
                }
            }
            if eng_key_pressed("t") {
                accel_i = accel_i + 1;
                if accel_i > 4 { accel_i = 0; }
            }
            if eng_key_pressed("1") { accel_i = 0; }
            if eng_key_pressed("2") { accel_i = 1; }
            if eng_key_pressed("3") { accel_i = 2; }
            if eng_key_pressed("4") { accel_i = 3; }
            if eng_key_pressed("5") { accel_i = 4; }
            if eng_key_pressed("r") { reset_sim(); }
            physics(dt_sim);
            check_trips();
            // 周期推定
            if dt_sim > 0 && n > 0 && prev_n > 0 {
                let rate: number = (Ln(n) - Ln(prev_n)) / dt_sim;
                if rate > 0.00001 || rate < 0 - 0.00001 {
                    let inst: number = 1 / rate;
                    if period_s == 0 {
                        period_s = inst;
                    } else {
                        period_s = period_s * 0.8 + inst * 0.2;
                    }
                } else {
                    period_s = 99999;
                }
            }
            prev_n = n;
            hist_p.push(n);
            hist_t.push(tavg);
            if hist_p.length() > 140 {
                hist_p.remove(0);
                hist_t.remove(0);
            }
            draw_all();
        }
        return 0;
    }
}
