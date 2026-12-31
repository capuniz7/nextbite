// Nextbite 릴스 렌더: reel.json → HTML 장면 → 프레임(로컬 Chrome, puppeteer-core) → ffmpeg(직접 만든 소리) → out/reel.mp4
// 2026-12-18 운영 기준: 10~15초, 위쪽 고정 제목 2줄(강조 한 덩어리), 0~2초 안에 결과, 0.5~2초마다 전환,
// 0초부터 소리, 마지막 화면 CTA 1개, 1080×1920, 위 250px·아래 340px에는 글자 없음.
//
// 사용법: node render/reel_render.mjs content/2026-12-19-reel/reel.json [--fps 30]
// 결과: out/reel.mp4, out/cover.png(첫 장면, 쓰레드 이미지용), out/reel_meta.json(길이·전환 시각·첫 0.5초 음량)
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { spawnSync } from "node:child_process";
import { fileURLToPath, pathToFileURL } from "node:url";
import puppeteer from "puppeteer-core";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const BRAND = JSON.parse(fs.readFileSync(path.join(ROOT, "brand.json"), "utf8"));
const C = BRAND.colors;
const W = 1080, H = 1920, SAFE_TOP = 250, SAFE_BOTTOM = 340;

const args = process.argv.slice(2);
const reelPath = path.resolve(args[0] || "");
if (!args[0] || !fs.existsSync(reelPath)) { console.error("사용법: node render/reel_render.mjs content/DATE-reel/reel.json"); process.exit(1); }
const fps = Number(args[args.indexOf("--fps") + 1]) || 30;
const reel = JSON.parse(fs.readFileSync(reelPath, "utf8"));
const outDir = path.join(path.dirname(reelPath), "out");
fs.mkdirSync(outDir, { recursive: true });

function findChrome() {
  const c = [process.env.CHROME_PATH, "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome", "/usr/bin/chromium"];
  for (const p of c) if (p && fs.existsSync(p)) return p;
  console.error("[중단] Chrome을 찾지 못했습니다(CHROME_PATH로 지정)"); process.exit(1);
}
function fontFile() {
  for (const cand of BRAND.fonts.candidates) {
    const p = path.isAbsolute(cand) ? cand : path.join(ROOT, cand);
    if (fs.existsSync(p) && !p.endsWith(".ttc")) return p;
  }
  return null;
}
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
// **강조** → 라임, [바꿀 곳] → 라임 밑줄, 줄바꿈 → <br>
const rich = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, '<b class="hl">$1</b>')
  .replace(/\[([^\]\n]+)\]/g, '<span class="slot">[$1]</span>').replace(/\n/g, "<br>");

function sceneHTML(s, i) {
  const t = s.type;
  let inner = "";
  if (t === "result") {
    inner = `<div class="kicker">${esc(s.kicker || "")}</div><div class="big">${rich(s.big)}</div>
      <div class="txt">${rich(s.text || "")}</div>${s.sub ? `<div class="sub">${rich(s.sub)}</div>` : ""}`;
  } else if (t === "compare") {
    inner = `<div class="cmp"><div class="card before"><div class="lab">${esc(s.before.label)}</div><div class="ctext">${rich(s.before.text)}</div></div>
      <div class="arrow">↓</div><div class="card after"><div class="lab">${esc(s.after.label)}</div><div class="ctext">${rich(s.after.text)}</div></div></div>`;
  } else if (t === "screen") {
    // 익숙한 화면(채팅·사진첩·문서 등 일반 모양) 위에 결과를 보여 준다 — 특정 앱 로고·고유 디자인은 그리지 않는다
    const rows = (s.rows || []).map((r) => `<div class="row ${r.me ? "me" : ""}">${rich(r.text)}</div>`).join("");
    inner = `<div class="phone"><div class="pbar"><span class="dot"></span>${esc(s.app || "")}</div>${rows}
      ${s.result ? `<div class="res">${rich(s.result)}</div>` : ""}</div>`;
  } else if (t === "receipt") {
    // 종이 영수증 → 표: 0초부터 둘 다 보이고, 스캔 줄이 내려가며 해당 줄이 켜진다(2026-12-22, 첫 릴스 평균 시청 1.9초 → 첫 화면에 움직임)
    const it = s.items || [];
    inner = `<div class="rc ${s.only ? "only-" + s.only : ""}"><div class="paper"><div class="ph">${esc(s.shop || "영수증 (예시)")}</div>${it.map((r) => `<div class="pl"><span>${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join("")}
      <div class="pl tot"><span>${esc(s.total[0])}</span><span>${esc(s.total[1])}</span></div><div class="scan"></div></div>
      <div class="sheet"><div class="sh"><span class="dot"></span>${esc(s.file || "영수증.xlsx")}</div>${it.map((r) => `<div class="sl"><span>${esc(r[0])}</span><span>${esc(r[1])}</span></div>`).join("")}
      <div class="sl tot"><span>${esc(s.total[0])}</span><span>${esc(s.total[1])}</span></div></div></div>${s.text ? `<div class="txt rct">${rich(s.text)}</div>` : ""}`;
  } else if (t === "relay") {
    // 창 두 개 사이를 메시지 카드가 건너간다. 0프레임부터 두 창이 보이고 카드가 도착하면 받는 창이 켜진다(2026-12-23, 첫 장면에 움직임)
    const win = (w, k) => `<div class="win ${k}"><div class="wh"><span class="dot"></span>${rich(w.name)}</div><div class="wm">${rich(w.msg)}</div></div>`;
    inner = `<div class="relay ${s.back ? "back" : ""}">${win(s.from, "wa")}<div class="lane"><div class="fly">✉ ${rich(s.card)}</div></div>${win(s.to, "wb")}</div>
      ${s.text ? `<div class="txt rct">${rich(s.text)}</div>` : ""}`;
  } else if (t === "app") {
    // 말 한 줄 → 옆에 뜬 앱 화면을 눌러 보면 바뀐다(2026-12-29, 첫 화면에 「누르면 바뀌는」 움직임). 일반 모양의 직접 만든 예시 앱
    inner = `<div class="appw ${s.text ? "short" : ""}" data-from="${s.from ?? 0}" data-max="${s.max ?? 8}" data-taps="${(s.taps || []).join(",")}">
      ${s.ask ? `<div class="ask">${rich(s.ask)}</div>` : ""}<div class="app ${s.big ? "bigbtn" : ""}"><div class="an">${esc(s.name)}</div>
      <div class="av"><span class="v">${esc(s.from ?? 0)}</span><span class="au">${esc(s.unit || "")}</span></div>
      <div class="meter"><i></i></div><div class="btn">${esc(s.button)}<span class="touch"></span></div></div></div>
      ${s.text ? `<div class="txt at">${rich(s.text)}</div>` : ""}`;
  } else if (t === "cutout") {
    // 사진 한 장의 배경이 지워지는 장면(2026-12-31). 0프레임부터 지움 선이 움직인다. 직접 그린 그림
    const fur = Array.from({ length: 46 }, (_, k) => { const a = -3.25 + k * 0.074, r = 118 + (k % 4) * 13, x = 300, y = 300;
      return `<line x1="${(x + 105 * Math.cos(a)).toFixed(0)}" y1="${(y + 105 * Math.sin(a)).toFixed(0)}" x2="${(x + (r + 22) * Math.cos(a + 0.05)).toFixed(0)}" y2="${(y + (r + 22) * Math.sin(a + 0.05)).toFixed(0)}"/>`; }).join("");
    const spokes = Array.from({ length: 18 }, (_, k) => { const a = k * Math.PI / 9; return `<line x1="660" y1="430" x2="${(660 + 172 * Math.cos(a)).toFixed(0)}" y2="${(430 + 172 * Math.sin(a)).toFixed(0)}"/>`; }).join("");
    const subject = `<svg viewBox="0 0 912 660"><g stroke="#20242c" stroke-width="7" fill="none"><circle cx="660" cy="430" r="180" stroke-width="22"/>${spokes}<circle cx="660" cy="430" r="20" fill="#20242c"/></g>
      <g stroke="#b8742f" stroke-width="6" stroke-linecap="round">${fur}</g>
      <path d="M170 660 C180 480 230 420 300 420 C380 420 430 500 440 660 Z" fill="#c98a45"/><circle cx="300" cy="300" r="128" fill="#d99a52"/>
      <path d="M190 225 C120 240 130 350 180 380 C215 340 225 280 235 235 Z" fill="#8a5522"/><path d="M410 225 C480 240 470 350 420 380 C385 340 375 280 365 235 Z" fill="#8a5522"/>
      <circle cx="255" cy="285" r="15" fill="#16181c"/><circle cx="345" cy="285" r="15" fill="#16181c"/><ellipse cx="300" cy="345" rx="52" ry="42" fill="#f1d3a8"/><ellipse cx="300" cy="325" rx="22" ry="16" fill="#16181c"/></svg>`;
    inner = `<div data-start="${s.start ?? 0.12}" class="cut ${s.mode || "wipe"} ${s.text ? "short" : ""}"><div class="pic"><div class="layer checker"></div><div class="layer newbg"></div><div class="layer scenery"><i class="sun"></i><i class="hill h1"></i><i class="hill h2"></i></div>
      <div class="layer subj">${subject}</div><i class="wline"></i></div>${s.button ? `<div class="ubtn">${esc(s.button)}</div>` : ""}</div>
      ${s.text ? `<div class="txt ct">${rich(s.text)}</div>` : ""}`;
  } else if (t === "video") {
    // 무대를 꽉 채우는 영상 화면(비 오는 창밖) + 소리 트랙. 0프레임부터 비와 파형이 움직인다(2026-12-24, 설명 상자 대신 결과 화면)
    const drops = Array.from({ length: 90 }, (_, k) => `<i class="drop" data-x="${(k * 137) % 912}" data-y="${(k * 271) % 560}" data-v="${900 + (k % 7) * 130}"></i>`).join("");
    const towers = [[0, 170, 250], [180, 140, 340], [330, 200, 210], [545, 150, 300], [705, 210, 240]].map(([x, w, h]) => `<i class="tower" style="left:${x}px;width:${w}px;height:${h}px"></i>`).join("");
    const tracks = (s.tracks || []).map((n, k) => `<div class="trk ${k ? "t2" : "t1"}"><span class="tn">${esc(n)}</span><span class="wave">${Array.from({ length: 34 }, () => "<b></b>").join("")}</span></div>`).join("");
    inner = `<div class="vid" data-thunder="${s.thunder_at ?? -1}" data-low="${s.low ? 1 : 0}"><div class="view">${towers}${drops}
      <svg class="bolt" viewBox="0 0 120 300"><polygon points="70,0 20,160 58,160 34,300 110,118 68,118 100,0"/></svg><div class="flash"></div>
      <span class="ex">예시 화면·소리</span><span class="chip">🔊 ${esc(s.chip || "소리 켜짐")}</span></div>${tracks}</div>
      ${s.text ? `<div class="txt vt">${rich(s.text)}</div>` : ""}`;
  } else if (t === "step") {
    inner = `<div class="stephead"><span class="num">${esc(s.n)}</span><span class="steptxt">${rich(s.text)}</span></div>
      ${s.box ? `<div class="box">${rich(s.box)}</div>` : ""}`;
  } else if (t === "prompt") {
    inner = `<div class="plab">${esc(s.label || "복사해서 쓰기")}</div><div class="box pbox">${rich(s.prompt)}</div>
      ${s.how ? `<div class="sub">${rich(s.how)}</div>` : ""}`;
  } else if (t === "note") {
    inner = `<div class="note">⚠ ${rich(s.text)}</div>${s.sub ? `<div class="sub">${rich(s.sub)}</div>` : ""}`;
  } else if (t === "cta") {
    const kw = BRAND.cta.keyword;
    // 캡션 마지막 줄과 같은 말이 되도록 문구는 brand.json에서만 가져온다(2026-12-18 운영기준)
    inner = s.cta === "follow"
      ? `<div class="ctabig">@nextbite.kr</div><div class="txt">${rich(BRAND.cta.reel_follow_card)}</div>`
      : `<div class="ctabig">댓글에 <b class="hl">'${esc(kw)}'</b></div><div class="txt">${rich(BRAND.cta.card_line.replace(/^댓글에 '[^']*'\s*/, ""))}</div>`;
  } else {
    throw new Error(`장면 종류 모름: ${t}`);
  }
  return `<section class="scene" id="s${i}">${inner}</section>`;
}

const font = fontFile();
const html = `<!doctype html><html><head><meta charset="utf-8"><style>
${font ? `@font-face{font-family:NB;src:url('${pathToFileURL(font).href}');font-weight:100 900;}` : ""}
*{margin:0;padding:0;box-sizing:border-box}
html,body{width:${W}px;height:${H}px;background:${C.bg};overflow:hidden;font-family:NB,'Noto Sans KR','Malgun Gothic',sans-serif;color:${C.text};word-break:keep-all}
.title{position:absolute;left:84px;right:84px;top:${SAFE_TOP + 20}px;font-size:78px;font-weight:900;line-height:1.22;letter-spacing:-1px}
.hl{color:${C.accent};font-weight:900}
.slot{color:${C.accent};text-decoration:underline;text-underline-offset:8px}
.rule{position:absolute;left:84px;right:84px;top:${SAFE_TOP + 228}px;height:4px;background:${C.line}}
.bar{position:absolute;left:84px;top:${SAFE_TOP + 228}px;height:4px;background:${C.accent};width:0}
.stage{position:absolute;left:84px;right:84px;top:${SAFE_TOP + 300}px;bottom:${SAFE_BOTTOM + 150}px;display:flex;align-items:center}
.scene{display:none;width:100%}
.kicker{font-size:40px;color:${C.muted};font-weight:700;margin-bottom:16px}
.big{font-size:230px;font-weight:900;color:${C.accent};line-height:1;letter-spacing:-6px}
.txt{font-size:62px;font-weight:800;line-height:1.3;margin-top:30px}
.sub{font-size:44px;font-weight:600;color:${C.muted};line-height:1.35;margin-top:26px}
.cmp{display:flex;flex-direction:column;gap:18px}
.card{background:${C.bg2};border:3px solid ${C.line};border-radius:28px;padding:34px 40px}
.card.after{border-color:${C.accent}}
.lab{font-size:38px;color:${C.muted};font-weight:700;margin-bottom:10px}
.after .lab{color:${C.accent}}
.ctext{font-size:58px;font-weight:800;line-height:1.28}
.arrow{font-size:64px;color:${C.accent};text-align:center;line-height:1}
.stephead{display:flex;align-items:flex-start;gap:30px}
.num{flex:none;width:120px;height:120px;border-radius:60px;background:${C.accent};color:${C.bg};font-size:72px;font-weight:900;display:flex;align-items:center;justify-content:center}
.steptxt{font-size:66px;font-weight:800;line-height:1.25;padding-top:12px}
.box{margin-top:40px;background:${C.bg2};border:3px solid ${C.line};border-radius:28px;padding:36px 40px;font-size:50px;font-weight:600;line-height:1.4}
.plab{font-size:42px;font-weight:800;color:${C.accent}}
.pbox{margin-top:22px}
.note{font-size:62px;font-weight:800;line-height:1.3}
.ctabig{font-size:96px;font-weight:900;line-height:1.15}
.phone{background:${C.bg2};border:3px solid ${C.line};border-radius:36px;padding:28px 34px 36px}
.pbar{font-size:36px;color:${C.muted};font-weight:700;display:flex;align-items:center;gap:14px;padding-bottom:18px;border-bottom:2px solid ${C.line};margin-bottom:22px}
.dot{width:18px;height:18px;border-radius:9px;background:${C.accent};display:inline-block}
.row{font-size:46px;font-weight:600;line-height:1.35;background:${C.bg};border-radius:24px;padding:18px 26px;margin:14px 0;max-width:88%}
.row.me{margin-left:auto;background:#1d2530}
.res{margin-top:22px;font-size:58px;font-weight:900;color:${C.accent};line-height:1.25}
.rc{display:flex;gap:26px;align-items:stretch}
.paper{position:relative;overflow:hidden;flex:0 0 420px;background:#fbfaf5;color:#16181c;padding:34px 28px 44px;transform:rotate(-2.5deg);box-shadow:0 18px 50px rgba(0,0,0,.6)}
.ph{font-size:36px;font-weight:900;text-align:center;padding-bottom:20px;border-bottom:4px dashed #999;margin-bottom:12px}
.pl,.sl{display:flex;justify-content:space-between;font-size:46px;font-weight:700;height:104px;align-items:center;white-space:nowrap}
.pl.tot{border-top:4px dashed #999;font-weight:900}
.scan{position:absolute;left:0;right:0;top:0;height:10px;background:${C.accent};box-shadow:0 0 40px 18px ${C.accent}}
.sheet{flex:1;background:${C.bg2};border:4px solid ${C.accent};border-radius:22px;overflow:hidden}
.sh{height:92px;padding:0 24px;font-size:36px;font-weight:800;display:flex;align-items:center;gap:14px;background:#1d2530}
.sl{padding:0 24px;border-top:2px solid ${C.line}}
.sl.on{background:${C.accent};color:${C.bg}}
.sl.tot{font-weight:900;color:${C.accent}}
.sl.tot.on{color:${C.bg}}
.rct{margin-top:44px}
.relay{display:flex;flex-direction:column}
.win{background:${C.bg2};border:4px solid ${C.line};border-radius:28px;padding:22px 34px 28px}
.wh{font-size:36px;font-weight:800;color:${C.muted};display:flex;align-items:center;gap:14px;margin-bottom:12px}
.wm{font-size:48px;font-weight:800;line-height:1.3;min-height:64px}
.lane{position:relative;height:300px}
.fly{position:absolute;left:50%;top:0;transform:translateX(-50%);white-space:nowrap;background:${C.accent};color:${C.bg};font-size:40px;font-weight:900;border-radius:20px;padding:16px 28px;z-index:2}
.win.on{border-color:${C.accent};background:#1f2a14}
.win.on .wh{color:${C.accent}}
.wait .wm{opacity:.28}
.only-paper .sheet,.only-sheet .paper{display:none}
.only-paper .paper{flex:0 0 640px;margin:0 auto}
.vid{background:${C.bg2};border:4px solid ${C.accent};border-radius:32px;overflow:hidden;padding-bottom:14px}
.view{position:relative;height:520px;overflow:hidden;background:linear-gradient(#141f3a,#2b3d63)}
.tower{position:absolute;bottom:0;background:#0b0f18;background-image:radial-gradient(#ffd86b 7px,transparent 8px);background-size:52px 62px}
.drop{position:absolute;width:4px;height:54px;background:rgba(200,225,255,.75);border-radius:2px;transform:rotate(8deg)}
.bolt{position:absolute;left:560px;top:10px;width:130px;height:320px;fill:#fff6a8;opacity:0}
.flash{position:absolute;inset:0;background:#fff;opacity:0}
.ex{position:absolute;left:22px;top:20px;font-size:30px;font-weight:700;background:rgba(0,0,0,.55);padding:6px 18px;border-radius:14px}
.chip{position:absolute;right:22px;top:20px;font-size:38px;font-weight:900;background:${C.accent};color:${C.bg};padding:10px 24px;border-radius:18px}
.trk{display:flex;align-items:center;gap:20px;height:96px;padding:0 26px;margin-top:12px}
.tn{flex:none;width:150px;font-size:40px;font-weight:900}
.wave{flex:1;display:flex;align-items:center;gap:8px;height:96px}
.wave b{flex:1;height:10px;background:${C.accent};border-radius:6px}
.t2 .wave b{background:#7fd1ff}
.vt{margin-top:32px}
.ask{margin-left:auto;width:max-content;max-width:100%;background:#1d2530;border-radius:28px;padding:20px 30px;font-size:44px;font-weight:700;margin-bottom:22px}
.app{background:#f6f7f2;color:#16181c;border:6px solid ${C.accent};border-radius:48px;padding:30px 44px 40px;text-align:center}
.an{font-size:44px;font-weight:900}
.av{font-size:210px;font-weight:900;line-height:1.05;letter-spacing:-6px}
.au{font-size:64px;letter-spacing:0;margin-left:10px}
.meter{height:30px;border-radius:15px;background:#dde0d6;overflow:hidden;margin:6px 0 30px}
.meter i{display:block;height:100%;width:0;background:#2f9bff}
.btn{position:relative;margin:0 auto;width:420px;height:104px;border-radius:52px;background:#16181c;color:#fff;font-size:46px;font-weight:900;display:flex;align-items:center;justify-content:center}
.bigbtn .btn{width:100%;height:150px;border-radius:40px;background:${C.accent};color:${C.bg};font-size:64px}
.touch{position:absolute;right:34px;top:50%;width:110px;height:110px;margin-top:-30px;border-radius:55px;background:rgba(47,155,255,.55);border:6px solid #2f9bff}
.short .av{font-size:150px}
.short .ask{font-size:40px}
.at{margin-top:30px;font-size:56px}
.pic{position:relative;height:660px;border:6px solid ${C.accent};border-radius:36px;overflow:hidden}
.layer{position:absolute;inset:0}
.checker{background:conic-gradient(#d9dce1 25%,#fff 0 50%,#d9dce1 0 75%,#fff 0) 0 0/64px 64px}
.newbg{background:#fff;display:none}
.scenery{background:linear-gradient(#6fb6ee,#cfeafc 58%,#6aa548 58%)}
.sun{position:absolute;left:70px;top:60px;width:120px;height:120px;border-radius:60px;background:#ffd84d}
.hill{position:absolute;border-radius:50%}
.h1{left:-120px;top:300px;width:620px;height:240px;background:#4f8a3a}
.h2{right:-160px;top:320px;width:660px;height:220px;background:#3f7a33}
.subj svg{width:100%;height:100%;display:block}
.wline{position:absolute;top:0;bottom:0;width:12px;background:${C.accent};box-shadow:0 0 44px 18px ${C.accent}}
.cut.white .newbg{display:block}
.cut.white .scenery,.cut.done .scenery,.cut.done .wline,.cut.white .wline{display:none}
.cut.zoom .scenery,.cut.zoom .wline{display:none}
.cut.zoom .subj,.cut.zoom .checker{transform-origin:72% 66%}
.cut.short .pic{height:520px}
.ubtn{margin:26px auto 0;width:520px;height:110px;border-radius:55px;background:${C.accent};color:${C.bg};font-size:52px;font-weight:900;display:flex;align-items:center;justify-content:center}
.ct{margin-top:30px;font-size:56px}
.src{position:absolute;left:84px;right:84px;bottom:${SAFE_BOTTOM + 40}px;font-size:32px;color:${C.muted};font-weight:600}
</style></head><body>
<div class="title">${rich(reel.fixed_title)}</div><div class="rule"></div><div class="bar" id="bar"></div>
<div class="stage">${reel.scenes.map(sceneHTML).join("")}</div>
<div class="src">${reel.source && reel.date < "2026-12-29" ? "출처: " + esc(reel.source) : ""}</div>
<script>
const D=${JSON.stringify(reel.scenes.map((s) => s.dur))}, T=D.reduce((a,b)=>a+b,0);
window.setT=(t)=>{let acc=0,idx=D.length-1;for(let i=0;i<D.length;i++){if(t<acc+D[i]){idx=i;break}acc+=D[i]}
 const u=Math.max(0,t-acc), p=Math.min(1,u/0.18), e=idx===0?1:1-Math.pow(1-p,3); // 첫 장면은 0프레임부터 다 보인다(릴스 썸네일·0초 결과)
 document.querySelectorAll('.scene').forEach((el,i)=>{el.style.display=i===idx?'block':'none'});
 const el=document.getElementById('s'+idx);
 el.style.opacity=e; el.style.transform='translateY('+((1-e)*46)+'px) scale('+(0.95+0.05*e+0.025*Math.min(1,u/D[idx]))+')';
 el.style.transformOrigin='left center';
 const sc=el.querySelector('.scan'); if(sc){const q=Math.min(1,(u/D[idx])*1.15), pp=sc.parentElement; sc.style.top=(q*(pp.clientHeight-10))+'px';
  const L=el.querySelectorAll('.sl'); const k=Math.min(L.length-1,Math.floor(q*L.length)); L.forEach((x,j)=>x.classList.toggle('on',j===k));}
 const fl=el.querySelector('.fly'); if(fl){const q=Math.min(1,(u/D[idx])/0.6), back=el.querySelector('.relay').classList.contains('back');
  const lane=fl.parentElement, span=lane.clientHeight-fl.offsetHeight; fl.style.top=((back?1-q:q)*span)+'px';
  const dst=el.querySelector(back?'.wa':'.wb'); dst.classList.toggle('wait',q<1); dst.classList.toggle('on',q>=1);}
 const a=el.querySelector('.appw'); if(a){const taps=a.dataset.taps.split(',').filter(Boolean).map(Number), done=taps.filter((x)=>u>=x).length, n=+a.dataset.from+done;
  a.querySelector('.v').textContent=n; a.querySelector('.meter i').style.width=(100*n/+a.dataset.max)+'%';
  const d=taps.length?Math.min(...taps.map((x)=>Math.abs(u-x))):1, k=Math.max(0,1-d/0.22);
  a.querySelector('.touch').style.transform='scale('+(1.15-0.45*k)+')'; a.querySelector('.btn').style.transform='scale('+(1-0.07*k)+')';}
 const cu=el.querySelector('.cut'); if(cu){const q=Math.min(1,+cu.dataset.start+(u/D[idx])*1.25);
  if(cu.classList.contains('wipe')){el.querySelector('.scenery').style.clipPath='inset(0 0 0 '+(q*100)+'%)'; const l=el.querySelector('.wline'); l.style.left='calc('+(q*100)+'% - 6px)'; l.style.opacity=q<1?1:0;}
  if(cu.classList.contains('zoom')){const z=1+0.7*Math.min(1,u/(D[idx]*0.7)); el.querySelector('.subj').style.transform='scale('+z+')';}
  const b=el.querySelector('.ubtn'); if(b){b.style.transform='scale('+(1-0.09*Math.max(0,1-Math.abs(u-0.55)/0.25))+')';}}
 const v=el.querySelector('.vid'); if(v){const at=+v.dataset.thunder, hit=at>=0?u-at:-1;
  el.querySelectorAll('.drop').forEach((d)=>{d.style.left=+d.dataset.x+'px';d.style.top=(((+d.dataset.y+t*d.dataset.v)%600)-60)+'px';});
  const f=hit>=0?Math.max(0,1-hit/0.3):0; el.querySelector('.flash').style.opacity=f*0.55; el.querySelector('.bolt').style.opacity=hit>=0&&hit<0.45?1:0;
  const amp=+v.dataset.low?Math.max(0.25,1-u/0.6):1;
  el.querySelectorAll('.t1 .wave b').forEach((b,k)=>b.style.height=(8+66*amp*Math.abs(Math.sin(k*1.7+t*9)*Math.sin(k*0.6+t*4)))+'px');
  el.querySelectorAll('.t2 .wave b').forEach((b,k)=>b.style.height=(8+(hit>=0?80*Math.exp(-hit*1.6)*Math.abs(Math.sin(k*2.3+t*13)):0))+'px');}
 document.getElementById('bar').style.width=(912*Math.min(1,t/T))+'px';};
</script></body></html>`;

const total = reel.scenes.reduce((a, s) => a + s.dur, 0);
const cuts = []; { let acc = 0; for (const s of reel.scenes.slice(0, -1)) { acc += s.dur; cuts.push(+acc.toFixed(3)); } }

const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "nbreel-"));
const htmlFile = path.join(tmp, "reel.html");
fs.writeFileSync(htmlFile, html, "utf8");

const browser = await puppeteer.launch({ executablePath: findChrome(), headless: true,
  args: ["--allow-file-access-from-files", "--disable-gpu", "--hide-scrollbars"] });
const page = await browser.newPage();
await page.setViewport({ width: W, height: H, deviceScaleFactor: 1 });
await page.goto(pathToFileURL(htmlFile).href, { waitUntil: "load" });
await page.evaluate(() => document.fonts.ready);

// 넘침 검사: 장면 내용이 무대 밖(아래 안전 영역 포함)으로 나가면 멈춘다
const over = await page.evaluate((n) => {
  const bad = []; const stage = document.querySelector(".stage").getBoundingClientRect();
  const title = document.querySelector(".title").getBoundingClientRect();
  const lines = Math.round(title.height / parseFloat(getComputedStyle(document.querySelector(".title")).lineHeight));
  if (lines > 2) bad.push(`고정 제목이 ${lines}줄(2줄까지)`);
  for (let i = 0; i < n; i++) { window.setT(-1); document.querySelectorAll(".scene").forEach((e, j) => { e.style.display = j === i ? "block" : "none"; e.style.transform = "none"; });
    const r = document.getElementById("s" + i).getBoundingClientRect();
    if (r.bottom > stage.bottom + 1 || r.top < stage.top - 1 || r.right > stage.right + 1) bad.push(`${i + 1}번째 장면이 무대 밖으로 넘침`); }
  return bad;
}, reel.scenes.length);
if (over.length) { await browser.close(); console.error("[넘침] " + over.join(" / ")); process.exit(2); }

const frames = Math.round(total * fps);
const fdir = path.join(tmp, "frames"); fs.mkdirSync(fdir);
for (let f = 0; f < frames; f++) {
  await page.evaluate((t) => window.setT(t), f / fps);
  await page.screenshot({ path: path.join(fdir, String(f).padStart(4, "0") + ".jpg"), type: "jpeg", quality: 92 });
}
await page.evaluate((t) => window.setT(t), Math.min(0.9, reel.scenes[0].dur - 0.05));
await page.screenshot({ path: path.join(outDir, "cover.png") });
await browser.close();

// 소리: 직접 만든 음원(0초 킥, 0.5초 박자, 엇박 하이햇, 잔잔한 화음, 전환마다 짧은 틱), 마지막 0.3초 줄임
const tick = cuts.map((c) => `0.35*sin(2*PI*1700*(t-${c}))*exp(-(t-${c})*45)*gte(t,${c})`).join("+") || "0";
// reel.sound === "rain": 화면 예시에 맞춰 직접 합성한 빗소리 + 번개 시각의 천둥(2026-12-24). 없으면 기존 소리
const rain = [];
if (reel.sound === "rain") {
  let acc = 0, lowAt = null;
  for (const s of reel.scenes) { if (s.low && lowAt === null) lowAt = +acc.toFixed(3); acc += s.dur; }
  // 「빗소리 작게」 장면(low)부터 화면 파형과 같이 빗소리를 줄인다
  rain.push(`0.22*(random(3)*2-1)${lowAt === null ? "" : `*(1-0.75*gte(t,${lowAt}))`}`);
  acc = 0;
  for (const s of reel.scenes) { if (s.thunder_at >= 0) { const c = +(acc + s.thunder_at).toFixed(3);
    rain.push(`(0.45*sin(2*PI*52*t)+0.30*(random(4)*2-1))*exp(-(t-${c})*3.5)*gte(t,${c})`); } acc += s.dur; }
}
const expr = [
  ...rain,
  `${reel.sound === "rain" ? 0.28 : 0.85}*sin(2*PI*(48+110*exp(-mod(t,0.5)*26))*mod(t,0.5))*exp(-mod(t,0.5)*9)`,
  "0.10*(random(0)*2-1)*exp(-mod(t+0.25,0.5)*70)",
  "0.05*(sin(2*PI*220*t)+sin(2*PI*277.18*t)+sin(2*PI*329.63*t))",
  tick,
].join("+");
const wav = path.join(tmp, "a.wav");
const run = (cmd, a) => { const r = spawnSync(cmd, a, { encoding: "utf8" }); if (r.status !== 0) { console.error(r.stderr?.slice(-1500)); process.exit(1); } return r; };
run("ffmpeg", ["-y", "-loglevel", "error", "-f", "lavfi", "-i", `aevalsrc='${expr}':s=48000:d=${total}`,
  "-af", `afade=t=out:st=${Math.max(0, total - 0.3)}:d=0.3,volume=0.9`, "-ac", "2", wav]);
const mp4 = path.join(outDir, "reel.mp4");
run("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(fps), "-i", path.join(fdir, "%04d.jpg"), "-i", wav,
  "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-preset", "medium", "-crf", "20", "-r", String(fps),
  "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-shortest", "-movflags", "+faststart", mp4]);
// 첫 0.5초 음량 확인
const vd = spawnSync("ffmpeg", ["-hide_banner", "-t", "0.5", "-i", mp4, "-af", "volumedetect", "-f", "null", "-"], { encoding: "utf8" });
const mean = Number((vd.stderr.match(/mean_volume: (-?[\d.]+) dB/) || [])[1]);
const peak = Number((vd.stderr.match(/max_volume: (-?[\d.]+) dB/) || [])[1]);
fs.rmSync(tmp, { recursive: true, force: true });
const meta = { duration: +total.toFixed(2), fps, frames, scenes: reel.scenes.length, cuts,
  first_half_sec_mean_db: mean, first_half_sec_peak_db: peak, made_at: new Date().toISOString() };
fs.writeFileSync(path.join(outDir, "reel_meta.json"), JSON.stringify(meta, null, 1) + "\n");
console.log(`만듦 ${path.relative(ROOT, mp4)} · ${meta.duration}초 · 장면 ${meta.scenes}개 · 첫 0.5초 음량 평균 ${mean}dB/최대 ${peak}dB`);
