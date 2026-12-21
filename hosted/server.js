// Sham's booking page for the club app.
// The app runs on a free Android emulator (GitHub Actions, .github/workflows/wake.yml) from 8:15 to 8:45 PM IST,
// not on Mondays. The emulator sends this page the app's CAPTCHA picture and its progress; Sham types the
// letters here and the emulator types them into the app, then books Session 3, else Session 2, else the
// Session 2 waitlist, 18 holes with Janardan and Shammy.
// Env (Render only): SWAMINATHAN_PASSWORD (club password; used here only as the key that proves a caller is
// our emulator, which signs with the same password kept as a GitHub secret). Nothing else is stored.
import http from 'http';
import fs from 'fs';
import crypto from 'crypto';

const PORT = process.env.PORT || 10000;
const KEY = process.env.SWAMINATHAN_PASSWORD || '';
const TOKEN = KEY ? crypto.createHmac('sha256', KEY).update('emu-relay').digest('hex') : '';

// ---------- time (IST) ----------
const istParts = (d = new Date()) => {
  const p = Object.fromEntries(new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit', weekday: 'short',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
  }).formatToParts(d).map(x => [x.type, x.value]));
  return { date: `${p.year}-${p.month}-${p.day}`, wd: p.weekday, mins: +p.hour * 60 + +p.minute, time: `${p.hour}:${p.minute}:${p.second}` };
};
const WINDOW = [20 * 60 + 15, 20 * 60 + 45];   // 8:15-8:45 PM IST
const noonIST = d => new Date(`${d}T12:00:00+05:30`);
const addDays = (d, n) => new Date(noonIST(d).getTime() + n * 864e5).toISOString().slice(0, 10);
const fmtDay = d => noonIST(d).toLocaleDateString('en-GB', { timeZone: 'Asia/Kolkata', weekday: 'short', day: 'numeric', month: 'short' });
const tonight = () => { const t = istParts(); return { ...t, golf: addDays(t.date, 7), monday: t.wd === 'Mon' }; };

// ---------- what the emulator told us ----------
let emu = { at: 0, phase: 'idle', msg: '', session: '', golf: '', capLen: 0, img: null, imgAt: 0, wrong: 0 };
let cmd = null;          // the next thing for the emulator: { t: 'captcha', s, at } or { t: 'newcap', at }; kept until the emulator acks its 'at'
const logs = [];
// Held-open requests: answered the moment something changes, so nothing waits for the next poll.
let ver = 1;                   // goes up on every change the viewer could show
let viewWaiters = [], cmdWaiters = [];
const hold = (list, res, ms, fn) => { const w = { res, fn }; w.t = setTimeout(() => { list.splice(list.indexOf(w) >>> 0, 1); fn(); }, ms);
  list.push(w); res.on('close', () => { clearTimeout(w.t); const i = list.indexOf(w); if (i >= 0) list.splice(i, 1); }); };
const wake = list => { for (const w of list.splice(0)) { clearTimeout(w.t); w.fn(); } };
const bump = () => { ver++; wake(viewWaiters); };
const setCmd = c => { cmd = c; bump(); wake(cmdWaiters); };
const note = m => { const s = `${istParts().time} ${m}`; logs.push(s); if (logs.length > 100) logs.shift(); console.log(s); bump(); };
const live = () => Date.now() - emu.at < 20e3;   // the emulator checked in recently

const okToken = req => {
  const got = String(req.headers['x-emu-token'] || '');
  return TOKEN && got.length === TOKEN.length && crypto.timingSafeEqual(Buffer.from(got), Buffer.from(TOKEN));
};
const send = (res, code, body, type = 'text/plain') => {
  res.writeHead(code, { 'Content-Type': type, 'Cache-Control': 'no-store', 'X-Robots-Tag': 'noindex', 'Referrer-Policy': 'no-referrer' });
  res.end(body);
};
// A short device label from the browser type only (no names or addresses), e.g. "iPhone Safari", "Mac Chrome".
const device = req => {
  const ua = String(req.headers['user-agent'] || '');
  const os = /iPhone/.test(ua) ? 'iPhone' : /iPad/.test(ua) ? 'iPad' : /Android/.test(ua) ? 'Android' : /Macintosh|Mac OS X/.test(ua) ? 'Mac'
    : /Windows/.test(ua) ? 'Windows' : /Linux/.test(ua) ? 'Linux' : 'other device';
  const br = /EdgA?\//.test(ua) ? 'Edge' : /SamsungBrowser/.test(ua) ? 'Samsung' : /CriOS|Chrome\//.test(ua) ? 'Chrome' : /FxiOS|Firefox\//.test(ua) ? 'Firefox'
    : /Safari\//.test(ua) ? 'Safari' : 'browser';
  return `${os} ${br}`;
};
const body = async req => { let b = ''; for await (const c of req) { b += c; if (b.length > 2e6) break; } return b; };

const viewer = fs.readFileSync(new URL('./viewer.html', import.meta.url), 'utf8');
const shell = inner => `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><meta http-equiv="refresh" content="10"><title>Tee booking</title><style>body{margin:0;font:18px system-ui,sans-serif;background:#f4f6f4;color:#1b2a1e}
.w{max-width:460px;margin:0 auto;padding:28px 16px}h2{color:#1f8f3a}.b{background:#fff;border:1px solid #cfd8d0;border-radius:10px;padding:16px;margin-top:14px}
@media (prefers-color-scheme:dark){body{background:#121613;color:#e4ece5}.b{background:#1c221d;border-color:#334036}}</style></head><body><div class="w">${inner}</div></body></html>`;

function homePage(res) {
  const t = tonight();
  if (live() || (t.mins >= WINDOW[0] && t.mins < WINDOW[1] && !t.monday)) return send(res, 200, viewer, 'text/html; charset=utf-8');
  const after = t.mins >= WINDOW[1];
  const msg = t.monday ? 'No booking tonight (Monday).<br>Come back <b>tomorrow at 8:25 PM IST</b>.'
    : after ? (t.wd === 'Sun' ? 'Come back <b>Tuesday at 8:25 PM IST</b>.' : 'Come back <b>tomorrow at 8:25 PM IST</b>.')
    : 'Come back <b>today at 8:25 PM IST</b>.';
  return send(res, 200, shell(`<h2>Tee booking</h2><div class="b" style="font-size:24px;line-height:1.4">${msg}</div>
<p><small>It is ${t.time.slice(0, 5)} IST, ${t.wd}. This page checks again every 10 seconds.</small></p>`), 'text/html; charset=utf-8');
}

http.createServer(async (req, res) => {
  const u = new URL(req.url, 'http://x');
  try {
    if (u.pathname === '/healthz') return send(res, 200, 'ok');
    if (u.pathname === '/') return homePage(res);
    // ---- for the viewer ----
    if (u.pathname === '/state') {
      // ?v=<last version seen>: wait up to 0.7 s for a change (the clock still ticks about every second).
      // ?img=<imgAt the viewer has>: a newer CAPTCHA picture comes inside the answer, saving a second request.
      const answer = () => { const t = tonight(), hasImg = +u.searchParams.get('img') || 0;
        send(res, 200, JSON.stringify({ v: ver, ist: t.time, live: live(), phase: emu.phase, msg: emu.msg, session: emu.session,
          day: fmtDay(emu.golf || t.golf), capLen: emu.capLen, imgAt: emu.imgAt, wrong: emu.wrong, pending: !!cmd, logs: logs.slice(-30),
          img: emu.phase === 'captcha' && emu.img && hasImg !== emu.imgAt ? emu.img.toString('base64') : undefined }), 'application/json'); };
      if (+u.searchParams.get('v') === ver) return hold(viewWaiters, res, 700, answer);
      return answer();
    }
    if (u.pathname === '/captcha.png') return emu.img ? send(res, 200, emu.img, 'image/png') : send(res, 404, 'none');
    if (u.pathname === '/act' && req.method === 'POST') {
      const a = JSON.parse(await body(req) || '{}');
      if (a.t === 'captcha' && typeof a.s === 'string' && a.s.length <= 12 && emu.phase === 'captcha') { setCmd({ t: 'captcha', s: a.s, at: Date.now() }); note(`Letters typed (${a.s.length}) on ${device(req)}.`); }
      else if (a.t === 'newcap' && emu.phase === 'captcha') { setCmd({ t: 'newcap', at: Date.now() }); note(`New CAPTCHA asked on ${device(req)}.`); }
      else if (a.t === 'seen' && emu.phase === 'captcha') note(`CAPTCHA picture showing on ${device(req)}.`);   // timing only
      else if (a.t === 'first' && emu.phase === 'captcha') note(`First letter typed on ${device(req)}.`);
      return send(res, 200, 'ok');
    }
    // ---- for the emulator (signed) ----
    if (u.pathname.startsWith('/emu/')) {
      if (!okToken(req)) return send(res, 403, 'no');
      emu.at = Date.now();
      if (u.pathname === '/emu/push' && req.method === 'POST') {
        const p = JSON.parse(await body(req) || '{}');
        for (const k of ['phase', 'msg', 'session', 'golf', 'capLen']) if (p[k] !== undefined) emu[k] = p[k];
        if (p.img) { const b = Buffer.from(p.img, 'base64'); if (!emu.img || !b.equals(emu.img)) { emu.img = b; emu.imgAt = Date.now(); } }   // same picture re-sent: no change
        bump();
        if (p.wrong) emu.wrong++;
        if (p.phase && p.phase !== 'captcha') cmd = null;
        if (p.log) note(p.log);
        return send(res, 200, 'ok');
      }
      if (u.pathname === '/emu/cmd') {
        // ?ack=<at>: the emulator has that command, drop it. ?wait=<ms>: hold until a command arrives (at most 5 s).
        const ack = +u.searchParams.get('ack') || 0;
        if (cmd && cmd.at === ack) cmd = null;
        const answer = () => send(res, 200, JSON.stringify(cmd || {}), 'application/json');
        const wait = Math.min(+u.searchParams.get('wait') || 0, 5000);
        if (!cmd && wait) return hold(cmdWaiters, res, wait, answer);
        return answer();
      }
    }
  } catch (e) { return send(res, 500, e.message); }
  send(res, 404, 'Not found');
}).listen(PORT, () => note(`listening on ${PORT}${TOKEN ? '' : ' (no SWAMINATHAN_PASSWORD: the emulator cannot connect)'}`));
