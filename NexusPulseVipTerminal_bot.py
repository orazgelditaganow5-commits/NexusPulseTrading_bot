import csv
import json
import os
import threading
import time
from collections import defaultdict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import requests

TOKEN = os.getenv("TG_BOT_TOKEN", "YENI_TOKENINI_BURAYA_YAZ")
WEBAPP_URL = os.getenv("WEBAPP_URL", "http://127.0.0.1:8080")
TV_WEBHOOK_SECRET = os.getenv("TV_WEBHOOK_SECRET", "DEGISTIR_BUNI")
DEFAULT_CHAT_ID = os.getenv("DEFAULT_CHAT_ID", "")
PORT = int(os.getenv("PORT", "8080"))
JOURNAL_FILE = os.getenv("JOURNAL_FILE", "trades_journal.csv")
API = f"https://api.telegram.org/bot{TOKEN}"

PAIRS_WITH_PAYOUT = [
    # OTC Döviz Pariteleri
    ("AED/CNY OTC", 92), ("AUD/CAD OTC", 92), ("AUD/NZD OTC", 92), ("AUD/USD OTC", 92),
    ("CAD/CHF OTC", 92), ("EUR/GBP OTC", 92), ("EUR/NZD OTC", 92), ("GBP/USD OTC", 92),
    ("LBP/USD OTC", 92), ("NGN/USD OTC", 92), ("NZD/JPY OTC", 92), ("OMR/CNY OTC", 92),
    ("TND/USD OTC", 92), ("USD/BRL OTC", 92), ("USD/EGP OTC", 92), ("USD/RUB OTC", 92),
    ("EUR/HUF OTC", 91), ("USD/JPY OTC", 85), ("NZD/USD OTC", 84), ("AUD/JPY OTC", 82),
    ("USD/DZD OTC", 82), ("USD/VND OTC", 81), ("AUD/CHF OTC", 79), ("ZAR/USD OTC", 79),
    ("MAD/USD OTC", 78), ("USD/CLP OTC", 76), ("USD/MXN OTC", 76), ("USD/THB OTC", 75),
    ("USD/PKR OTC", 74), ("GBP/JPY OTC", 73), ("QAR/CNY OTC", 72), ("JOD/CNY OTC", 68),
    ("KES/USD OTC", 68), ("USD/BDT OTC", 68), ("UAH/USD OTC", 67), ("USD/CAD OTC", 65),
    ("CHF/NOK OTC", 64), ("EUR/RUB OTC", 60), ("YER/USD OTC", 50), ("BHD/CNY OTC", 49),
    ("EUR/USD OTC", 47), ("USD/PHP OTC", 44), ("USD/SGD OTC", 43),
    # Kripto Varlıklar
    ("Bitcoin ETF OTC", 92), ("Polkadot OTC", 92), ("Chainlink OTC", 92), ("Solana OTC", 92),
    ("Toncoin OTC", 92), ("Avalanche OTC", 78), ("Dogecoin OTC", 75), ("Litecoin OTC", 64),
    ("BNB OTC", 52), ("Cardano OTC", 47), ("Ethereum OTC", 42), ("Bitcoin OTC", 40),
    ("Ethereum", 40), ("TRON OTC", 35), ("Dash", 25), ("Polygon OTC", 23),
    ("BCH/EUR", 15), ("BCH/GBP", 15), ("BCH/JPY", 15), ("BTC/GBP", 15),
    ("BTC/JPY", 15), ("Bitcoin", 15),
]

PAIRS_JSON = json.dumps([{"pair": p, "payout": r} for p, r in PAIRS_WITH_PAYOUT], ensure_ascii=False)
LAST_CHAT_ID = None
JOURNAL_LOCK = threading.Lock()

def append_journal(row: dict):
    headers = [
        "timestamp", "mode", "pair", "payout", "tf", "signal", "score",
        "strength", "htf", "tv", "investing", "last", "stake", "outcome",
        "daily_trades", "daily_wins", "daily_losses"
    ]
    with JOURNAL_LOCK:
        exists = os.path.exists(JOURNAL_FILE)
        with open(JOURNAL_FILE, "a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            if not exists:
                writer.writeheader()
            writer.writerow({h: row.get(h, "") for h in headers})

def build_summary_text() -> str:
    if not os.path.exists(JOURNAL_FILE):
        return "Henüz kayıtlı işlem yok."
    with JOURNAL_LOCK:
        with open(JOURNAL_FILE, "r", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    closed = [r for r in rows if r.get("outcome") in ("WIN", "LOSS")]
    if not closed:
        return f"Toplam satır: {len(rows)} (henüz WIN/LOSS kaydı yok)."
    wins = sum(1 for r in closed if r["outcome"] == "WIN")
    losses = len(closed) - wins
    wr = (wins / len(closed)) * 100
    payouts = [float(r["payout"]) for r in closed if r.get("payout")]
    avg_pay = sum(payouts) / len(payouts) if payouts else 0.0

    by_pair = defaultdict(lambda: [0, 0])
    by_tf = defaultdict(lambda: [0, 0])
    for r in closed:
        idx = 0 if r["outcome"] == "WIN" else 1
        by_pair[r.get("pair", "?")][idx] += 1
        by_tf[r.get("tf", "?")][idx] += 1

    top_pairs = sorted(
        by_pair.items(),
        key=lambda kv: (kv[1][0] / max(1, kv[1][0] + kv[1][1]), kv[1][0] + kv[1][1]),
        reverse=True,
    )[:3]
    pair_lines = ", ".join(f"{k}: {v[0]}W/{v[1]}L" for k, v in top_pairs)
    tf_lines = ", ".join(f"{k}: {v[0]}W/{v[1]}L" for k, v in sorted(by_tf.items()))

    return (
        f"Özet ({len(closed)} kapanmış işlem)\n"
        f"Win Rate: %{wr:.1f} ({wins}W / {losses}L)\n"
        f"Ort. Payout: +%{avg_pay:.1f}\n"
        f"En iyi pariteler: {pair_lines}\n"
        f"Vade dağılımı: {tf_lines}"
    )

HTML_PAGE = """<!doctype html>
<html lang="tr">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>GPT Trade Pro + Risk</title>
  <style>
    * { box-sizing: border-box; font-family: Arial, sans-serif; }
    body { margin: 0; background: #0d1117; color: #f1f5f9; padding: 12px; display: flex; justify-content: center; }
    .card { width: 100%; max-width: 395px; background: #161d29; border: 1px solid #2a364b; border-radius: 14px; padding: 14px; }
    .head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
    .pill { font-size: 11px; padding: 3px 8px; border-radius: 999px; background: #233044; color: #6ee7b7; }
    .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 5px; margin-bottom: 8px; }
    .stat { background: #0d1117; border: 1px solid #283548; border-radius: 8px; padding: 6px 4px; text-align: center; font-size: 10px; }
    select, input { width: 100%; margin-top: 5px; padding: 8px; border-radius: 8px; border: 1px solid #334155; background: #0d1117; color: #fff; font-size: 12px; }
    .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 6px; }
    .grid3 { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-top: 8px; }
    label { font-size: 11px; color: #94a3b8; display: block; }
    .links { display: grid; grid-template-columns: 1fr 1fr; gap: 6px; margin-top: 8px; }
    .links a { text-align: center; text-decoration: none; font-size: 12px; padding: 7px; border-radius: 8px; background: #222b3a; color: #93c5fd; border: 1px solid #334155; }
    .tfs { display: grid; grid-template-columns: repeat(3, 1fr); gap: 4px; margin: 8px 0; }
    .tf { border: 0; border-radius: 6px; padding: 7px 0; background: #232d3f; color: #cbd5e1; font-size: 11px; font-weight: bold; }
    .tf.active { background: #10b981; color: #052e16; }
    .box { border-radius: 12px; padding: 14px 12px; text-align: center; background: #222b3a; margin: 10px 0; }
    .box.buy { background: #14532d; border: 1px solid #22c55e; }
    .box.sell { background: #7f1d1d; border: 1px solid #ef4444; }
    .sig { font-size: 32px; font-weight: 800; letter-spacing: 1px; }
    .sub { font-size: 12px; color: #e2e8f0; margin-top: 4px; }
    .meter-label { display: flex; justify-content: space-between; font-size: 12px; color: #cbd5e1; }
    .track { height: 8px; background: #0d1117; border-radius: 999px; overflow: hidden; margin-top: 6px; }
    .fill { height: 100%; width: 50%; background: #f59e0b; transition: width 0.2s; }
    button.main { width: 100%; margin-top: 10px; padding: 12px; border: 0; border-radius: 10px; background: #10b981; color: #052e16; font-weight: 800; font-size: 14px; }
    button.mini { padding: 8px; border: 0; border-radius: 8px; font-weight: 700; font-size: 11px; color: #fff; background: #334155; }
    button.win { background: #15803d; }
    button.loss { background: #b91c1c; }
    .foot { text-align: center; font-size: 11px; color: #94a3b8; margin-top: 8px; }
    .warn { text-align: center; font-size: 11px; color: #fca5a5; margin-top: 6px; min-height: 15px; }
  </style>
</head>
<body>
  <div class="card">
    <div class="head">
      <strong>GPT trade Pro</strong>
      <span class="pill" id="modeBadge">DEMO</span>
    </div>
    <div class="stats">
      <div class="stat">İşlem<br><strong id="stTrades">0/50</strong></div>
      <div class="stat">W/L<br><strong id="stWL">0/0</strong></div>
      <div class="stat">Net<br><strong id="stNet">0</strong></div>
      <div class="stat">Stake<br><strong id="stStake">$10</strong></div>
    </div>
    <select id="pair"></select>
    <div class="links">
      <a id="tvLink" href="#" target="_blank" rel="noopener">TradingView Aç</a>
      <a id="invLink" href="#" target="_blank" rel="noopener">Investing Ara</a>
    </div>
    <div class="tfs" id="tfs">
      <button class="tf" data-tf="S3">S3</button>
      <button class="tf" data-tf="S15">S15</button>
      <button class="tf" data-tf="S30">S30</button>
      <button class="tf" data-tf="M1">M1</button>
      <button class="tf active" data-tf="M3">M3</button>
      <button class="tf" data-tf="M5">M5</button>
      <button class="tf" data-tf="M30">M30</button>
      <button class="tf" data-tf="H1">H1</button>
      <button class="tf" data-tf="H4">H4</button>
    </div>

    <label>Kapanış fiyatları (en az 5, tercihen 14–20)</label>
    <input id="prices" value="1.0998, 1.0995, 1.0992, 1.0989, 1.0985, 1.0981, 1.0977, 1.0974" />

    <div class="grid2">
      <div>
        <label>Kasa ($)</label>
        <input id="balance" type="number" min="10" step="10" value="1000" />
      </div>
      <div>
        <label>Sabit Risk (%)</label>
        <select id="riskPct">
          <option value="1" selected>1.0%</option>
          <option value="1.5">1.5%</option>
          <option value="2">2.0%</option>
        </select>
      </div>
    </div>

    <div class="grid2">
      <div>
        <label>UTC Oturum Başlangıç</label>
        <select id="utcStart"></select>
      </div>
      <div>
        <label>UTC Oturum Bitiş</label>
        <select id="utcEnd"></select>
      </div>
    </div>

    <div class="grid2">
      <div>
        <label>HTF Trend (M15/H1)</label>
        <select id="htfTrend">
          <option value="NEUTRAL">Nötr</option>
          <option value="BUY">BUY (Yukarı)</option>
          <option value="SELL">SELL (Aşağı)</option>
        </select>
      </div>
      <div>
        <label>Payout Kilidi</label>
        <select id="minPayout">
          <option value="80" selected>+80% (Kilitli)</option>
          <option value="70">+70%</option>
          <option value="50">+50%</option>
          <option value="0">Kapalı</option>
        </select>
      </div>
    </div>

    <div class="grid2">
      <div>
        <label>TradingView</label>
        <select id="tvBias">
          <option value="NEUTRAL">Nötr / Yok</option>
          <option value="BUY">BUY</option>
          <option value="SELL">SELL</option>
        </select>
      </div>
      <div>
        <label>Investing.com</label>
        <select id="invBias">
          <option value="NEUTRAL">Nötr / Yok</option>
          <option value="BUY">BUY</option>
          <option value="SELL">SELL</option>
        </select>
      </div>
    </div>

    <div class="grid2">
      <div>
        <label>Günlük İşlem Limiti</label>
        <select id="maxTrades">
          <option value="50" selected>50 işlem</option>
          <option value="30">30 işlem</option>
          <option value="20">20 işlem</option>
          <option value="15">15 işlem</option>
        </select>
      </div>
      <div>
        <label>Günlük Net Hedef / Zarar</label>
        <select id="dailyCap">
          <option value="12" selected>+12 W / -8 L</option>
          <option value="6">+6 W / -4 L</option>
          <option value="10">+10 W / -6 L</option>
          <option value="99">Kapalı</option>
        </select>
      </div>
    </div>

    <div id="box" class="box">
      <div id="sig" class="sig">SKIP</div>
      <div id="sub" class="sub">Skor: 0/100</div>
    </div>
    <div class="meter-label"><span>Signal strength</span><span id="stText">low (0)</span></div>
    <div class="track"><div id="fill" class="fill"></div></div>
    <div id="warn" class="warn"></div>

    <button class="main" onclick="runSignal(true)">Refresh &amp; Log</button>

    <div class="grid3">
      <button class="mini win" onclick="recordResult('WIN')">WIN kaydet</button>
      <button class="mini loss" onclick="recordResult('LOSS')">LOSS kaydet</button>
      <button class="mini" onclick="resetDaily()">Günlük sıfırla</button>
    </div>

    <div id="foot" class="foot">Open SKIP for M3 on PocketOption</div>
  </div>
  <script>
    const PAIRS = __PAIRS_JSON__;
    const pairSel = document.getElementById("pair");
    PAIRS.forEach(item => {
      const opt = document.createElement("option");
      opt.value = item.pair;
      opt.dataset.payout = item.payout;
      opt.textContent = `${item.pair} (+${item.payout}%)`;
      pairSel.appendChild(opt);
    });

    const utcStartSel = document.getElementById("utcStart");
    const utcEndSel = document.getElementById("utcEnd");
    for (let h = 0; h < 24; h++) {
      const o1 = document.createElement("option");
      o1.value = h; o1.textContent = String(h).padStart(2, "0") + ":00 UTC";
      if (h === 7) o1.selected = true;
      utcStartSel.appendChild(o1);

      const o2 = document.createElement("option");
      o2.value = h; o2.textContent = String(h).padStart(2, "0") + ":00 UTC";
      if (h === 21) o2.selected = true;
      utcEndSel.appendChild(o2);
    }

    const tg = window.Telegram && window.Telegram.WebApp;
    if (tg) { tg.ready(); tg.expand(); }

    const todayKey = new Date().toISOString().slice(0, 10);
    let state = JSON.parse(localStorage.getItem("gpt_trade_state_" + todayKey) || "{}");
    state = Object.assign({ trades: 0, wins: 0, losses: 0, streakLoss: 0, lockUntil: 0, lastSig: "SKIP", lastScore: 0 }, state);

    let tf = "M3";
    const params = new URLSearchParams(location.search);
    const mode = (params.get("mode") || "DEMO").toUpperCase();
    document.getElementById("modeBadge").textContent = mode;

    function currentStake() {
      const bal = Math.max(0, parseFloat(document.getElementById("balance").value || "0"));
      const pct = parseFloat(document.getElementById("riskPct").value || "1");
      return Math.max(1, +(bal * (pct / 100)).toFixed(2));
    }

    function inUtcSession() {
      const nowH = new Date().getUTCHours();
      const start = parseInt(utcStartSel.value, 10);
      const end = parseInt(utcEndSel.value, 10);
      if (start === end) return true;
      if (start < end) return nowH >= start && nowH < end;
      return nowH >= start || nowH < end;
    }

    function saveState() {
      localStorage.setItem("gpt_trade_state_" + todayKey, JSON.stringify(state));
      const maxTrades = parseInt(document.getElementById("maxTrades").value || "50", 10);
      const net = state.wins - state.losses;
      document.getElementById("stTrades").textContent = `${state.trades}/${maxTrades}`;
      document.getElementById("stWL").textContent = `${state.wins}/${state.losses}`;
      document.getElementById("stNet").textContent = (net > 0 ? "+" : "") + net;
      document.getElementById("stStake").textContent = "$" + currentStake();
    }

    function ema(arr, period) {
      if (!arr.length) return 0;
      const k = 2 / (Math.min(period, arr.length) + 1);
      let val = arr[0];
      for (let i = 1; i < arr.length; i++) val = arr[i] * k + val * (1 - k);
      return val;
    }

    function buildRefLinks(pair) {
      const clean = pair.replace(" OTC", "").replace(" ETF", "").replace("/", "");
      const tvSym = pair.includes("Bitcoin") || pair.includes("BTC") ? "BINANCE:BTCUSDT"
        : pair.includes("Ethereum") || pair.includes("ETH") ? "BINANCE:ETHUSDT"
        : pair.includes("Solana") ? "BINANCE:SOLUSDT"
        : `FX_IDC:${clean}`;
      document.getElementById("tvLink").href = `https://www.tradingview.com/chart/?symbol=${encodeURIComponent(tvSym)}`;
      document.getElementById("invLink").href = `https://www.investing.com/search/?q=${encodeURIComponent(pair.replace(" OTC", ""))}`;
    }

    function sendToBot(payload) {
      if (tg && tg.sendData) {
        tg.sendData(JSON.stringify(payload));
      }
    }

    function recordResult(res) {
      const selected = pairSel.options[pairSel.selectedIndex];
      const pair = selected.value;
      const payout = parseInt(selected.dataset.payout || "0", 10);
      state.trades += 1;
      if (res === "WIN") {
        state.wins += 1;
        state.streakLoss = 0;
      } else {
        state.losses += 1;
        state.streakLoss += 1;
        if (state.streakLoss >= 3) {
          state.lockUntil = Date.now() + 10 * 60 * 1000;
        }
      }
      saveState();
      sendToBot({
        mode, pair, payout, tf,
        signal: state.lastSig, score: state.lastScore,
        stake: currentStake(), outcome: res,
        daily_trades: state.trades, daily_wins: state.wins, daily_losses: state.losses
      });
      runSignal(false);
    }

    function resetDaily() {
      state = { trades: 0, wins: 0, losses: 0, streakLoss: 0, lockUntil: 0, lastSig: "SKIP", lastScore: 0 };
      saveState();
      runSignal(false);
    }

    document.querySelectorAll(".tf").forEach(btn => {
      btn.onclick = () => {
        document.querySelectorAll(".tf").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        tf = btn.dataset.tf;
        runSignal(false);
      };
    });

    ["balance", "riskPct", "utcStart", "utcEnd", "htfTrend", "minPayout", "tvBias", "invBias", "maxTrades", "dailyCap"].forEach(id => {
      document.getElementById(id).onchange = () => { saveState(); runSignal(false); };
    });
    pairSel.onchange = () => { buildRefLinks(pairSel.value); runSignal(false); };

    function runSignal(shouldLog) {
      const selected = pairSel.options[pairSel.selectedIndex];
      const pair = selected.value;
      const isOtc = pair.includes("OTC");
      const payout = parseInt(selected.dataset.payout || "0", 10);
      const minPayout = parseInt(document.getElementById("minPayout").value || "80", 10);
      const maxTrades = parseInt(document.getElementById("maxTrades").value || "50", 10);
      const capMode = parseInt(document.getElementById("dailyCap").value || "12", 10);
      const htfTrend = document.getElementById("htfTrend").value;
      const tvBias = document.getElementById("tvBias").value;
      const invBias = document.getElementById("invBias").value;
      const stake = currentStake();
      const vals = document.getElementById("prices").value
        .split(",").map(v => parseFloat(v.trim().replace(",", "."))).filter(n => !Number.isNaN(n));

      const box = document.getElementById("box");
      const sigEl = document.getElementById("sig");
      const subEl = document.getElementById("sub");
      const stEl = document.getElementById("stText");
      const fill = document.getElementById("fill");
      const foot = document.getElementById("foot");
      const warn = document.getElementById("warn");

      const notes = [];
      const now = Date.now();
      const net = state.wins - state.losses;
      const capLossLimit = -Math.max(2, Math.round(capMode * 0.66));
      const capHit = capMode < 99 && (net >= capMode || net <= capLossLimit);
      const limitHit = state.trades >= maxTrades;
      const sessionOk = inUtcSession();

      if (now < state.lockUntil) {
        const remMin = Math.ceil((state.lockUntil - now) / 60000);
        box.className = "box"; sigEl.textContent = "SKIP";
        subEl.textContent = `Cooldown aktif (${remMin} dk kaldı)`;
        warn.textContent = `Ardışık ${state.streakLoss} kayıp sonrası kilitlendi.`;
        foot.textContent = `Open SKIP ($${stake}) for ${tf} on PocketOption (${mode})`;
        return;
      }
      if (!sessionOk) {
        box.className = "box"; sigEl.textContent = "SKIP";
        subEl.textContent = "UTC oturum penceresi dışında";
        warn.textContent = `Aktif saat: ${utcStartSel.value}:00–${utcEndSel.value}:00 UTC.`;
        foot.textContent = `Open SKIP ($${stake}) for ${tf} on PocketOption (${mode})`;
        return;
      }
      if (limitHit || capHit) {
        box.className = "box"; sigEl.textContent = "SKIP";
        subEl.textContent = limitHit ? `Günlük ${maxTrades} işlem limiti doldu` : "Günlük hedef/zarar tavanı doldu";
        warn.textContent = "Yeni işlem açma; yarın veya günlük sıfırla ile devam et.";
        foot.textContent = `Open SKIP ($${stake}) for ${tf} on PocketOption (${mode})`;
        return;
      }

      if (vals.length < 5) {
        box.className = "box"; sigEl.textContent = "SKIP"; subEl.textContent = "En az 5 fiyat gir"; return;
      }

      const last = vals[vals.length - 1];
      const prev = vals[vals.length - 2];
      const first = vals[0];
      const momPct = (last - first) / Math.max(Math.abs(first), 1e-9);
      const lastMovePct = Math.abs(last - prev) / Math.max(Math.abs(prev), 1e-9);
      const emaFast = ema(vals, 5);
      const emaSlow = ema(vals, 13);

      let dir = "SKIP";
      if (momPct > 0.0004 && last > prev && emaFast >= emaSlow) dir = "BUY";
      else if (momPct < -0.0004 && last < prev && emaFast <= emaSlow) dir = "SELL";

      const isSpike = lastMovePct > 0.015;
      if (isSpike) notes.push("aşırı mum sıçraması");

      const payoutOk = payout >= minPayout;
      if (!payoutOk) notes.push(`payout +${payout}% < +${minPayout}%`);

      const extVotes = [tvBias, invBias].filter(x => x !== "NEUTRAL");
      const extConflict = dir !== "SKIP" && extVotes.some(x => x !== dir);
      const extAgree = dir !== "SKIP" ? extVotes.filter(x => x === dir).length : 0;
      const htfConflict = dir !== "SKIP" && htfTrend !== "NEUTRAL" && htfTrend !== dir;

      if (isOtc && extVotes.length > 0) notes.push("OTC vs spot sapma");
      if (extConflict) notes.push("TV/Investing çelişkisi");
      if (htfConflict) notes.push("HTF trend tersi");

      let score = 0;
      if (dir !== "SKIP") score += 25;
      if (htfTrend === dir && dir !== "SKIP") score += 25;
      else if (htfTrend === "NEUTRAL" && dir !== "SKIP") score += 10;
      if (extAgree === 2) score += 25;
      else if (extAgree === 1) score += 15;
      if (payoutOk) score += 15;
      if (!isSpike) score += 10;

      let finalSig = dir;
      if (!payoutOk || extConflict || htfConflict || isSpike || score < 50) finalSig = "SKIP";

      let strength = "low", color = "#94a3b8";
      if (finalSig !== "SKIP" && score >= 75) { strength = "high"; color = "#22c55e"; }
      else if (finalSig !== "SKIP" && score >= 50) { strength = "medium"; color = "#f59e0b"; }

      state.lastSig = finalSig;
      state.lastScore = score;
      saveState();

      warn.textContent = notes.join(" · ");
      box.className = "box" + (finalSig === "BUY" ? " buy" : finalSig === "SELL" ? " sell" : "");
      sigEl.textContent = finalSig;
      subEl.textContent = `${pair} · ${tf} | Skor: ${score}/100 | $${stake}`;
      stEl.textContent = `${strength} (${score})`;
      fill.style.width = Math.max(10, Math.min(100, score)) + "%";
      fill.style.background = color;
      foot.textContent = `Open ${finalSig} ($${stake}) for ${tf} on PocketOption (${mode})`;

      if (shouldLog) {
        sendToBot({
          mode, pair, payout, tf, signal: finalSig, score, strength,
          htf: htfTrend, tv: tvBias, investing: invBias, last, stake, outcome: "SIGNAL",
          daily_trades: state.trades, daily_wins: state.wins, daily_losses: state.losses
        });
      }
    }

    saveState();
    buildRefLinks(pairSel.value);
    runSignal(false);
  </script>
</body>
</html>
""".replace("__PAIRS_JSON__", PAIRS_JSON)

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = HTML_PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/tv":
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except Exception:
            self.send_response(400)
            self.end_headers()
            return
        if payload.get("secret") != TV_WEBHOOK_SECRET:
            self.send_response(403)
            self.end_headers()
            return
        target_chat = payload.get("chat_id") or DEFAULT_CHAT_ID or LAST_CHAT_ID
        if target_chat:
            msg = (
                f"[TV Webhook] {payload.get('pair', 'PAIR')} | {payload.get('tf', 'M3')}\n"
                f"Sinyal: {payload.get('signal', 'SKIP')} | Fiyat: {payload.get('price', '-')}"
            )
            requests.post(f"{API}/sendMessage", json={"chat_id": target_chat, "text": msg}, timeout=10)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):
        return

def start_web():
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()

def send_webapp_button(chat_id: int, mode: str):
    url = f"{WEBAPP_URL}?mode={mode}"
    payload = {
        "chat_id": chat_id,
        "text": f"GPT trade Pro paneli ({mode}):",
        "reply_markup": {
            "inline_keyboard": [[{"text": "Paneli Aç", "web_app": {"url": url}}]]
        },
    }
    requests.post(f"{API}/sendMessage", json=payload, timeout=10)

def poll_bot():
    global LAST_CHAT_ID
    modes = {}
    offset = None
    while True:
        params = {"timeout": 25}
        if offset:
            params["offset"] = offset
        resp = requests.get(f"{API}/getUpdates", params=params, timeout=35).json()
        for upd in resp.get("result", []):
            offset = upd["update_id"] + 1
            msg = upd.get("message") or {}
            chat_id = msg.get("chat", {}).get("id")
            if not chat_id:
                continue
            LAST_CHAT_ID = chat_id
            mode = modes.get(chat_id, "DEMO")

            if "web_app_data" in msg:
                data = json.loads(msg["web_app_data"]["data"])
                data["timestamp"] = datetime.now(timezone.utc).isoformat()
                append_journal(data)
                requests.post(
                    f"{API}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": (
                            f"[{data['mode']}] {data['pair']} (+{data.get('payout', 0)}%) | {data['tf']}\n"
                            f"Kayıt: {data.get('outcome','SIGNAL')} | Karar: {data['signal']} ({data.get('score',0)}/100)\n"
                            f"Stake: ${data.get('stake', 0)} | Günlük: {data.get('daily_trades',0)} | W/L: {data.get('daily_wins',0)}/{data.get('daily_losses',0)}"
                        ),
                    },
                    timeout=10,
                )
                continue

            text = (msg.get("text") or "").strip()
            if text == "/ozet":
                requests.post(f"{API}/sendMessage", json={"chat_id": chat_id, "text": build_summary_text()}, timeout=10)
            elif text == "/csv" and os.path.exists(JOURNAL_FILE):
                with open(JOURNAL_FILE, "rb") as f:
                    requests.post(
                        f"{API}/sendDocument",
                        data={"chat_id": chat_id},
                        files={"document": (JOURNAL_FILE, f, "text/csv")},
                        timeout=20,
                    )
            elif text.startswith("/mod"):
                parts = text.split()
                if len(parts) == 2 and parts[1].upper() in ("DEMO", "REAL"):
                    modes[chat_id] = parts[1].upper()
                    send_webapp_button(chat_id, modes[chat_id])
                else:
                    requests.post(f"{API}/sendMessage", json={"chat_id": chat_id, "text": "Kullanım: /mod DEMO veya /mod REAL"}, timeout=10)
            elif text in ("/start", "/panel"):
                send_webapp_button(chat_id, mode)
        time.sleep(0.5)

if __name__ == "__main__":
    threading.Thread(target=start_web, daemon=True).start()
    poll_bot()
