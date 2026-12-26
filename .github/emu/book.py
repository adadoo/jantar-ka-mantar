#!/usr/bin/env python3
"""Book Sham's tee time in the club app on the emulator.

8:30 PM IST: opens the day 7 days ahead, picks Session 3 if it has room for 3, else Session 2, else the
Session 2 waitlist, and shows the app's CAPTCHA on Sham's page. Sham types
the letters there; this script types them into the app and finishes the booking.
Never reads or solves the CAPTCHA itself.

Env: club login (GitHub secrets), PAGE (booking page URL, from the PAGE_URL secret),
     MODE=book (default) or test (any time; TEST_DATE=YYYY-MM-DD; stops before the final Book).
"""
import base64, hashlib, hmac, http.client, io, json, os, queue, re, sys, threading, time, urllib.parse
import atexit
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
import uiautomator2 as u2

PKG = os.environ['APP']   # the app's ID, from the APP_ID secret
RID = lambda x: f'{PKG}:id/{x}'
IST = timezone(timedelta(hours=5, minutes=30))
PAGE = os.environ['PAGE'].rstrip('/')
MODE = os.environ.get('MODE', 'book')
TOKEN = hmac.new(os.environ['CLUB_PASSWORD'].encode(), b'emu-relay', hashlib.sha256).hexdigest()
OUT = os.environ.get('OUT', '/tmp/report')
os.makedirs(OUT, exist_ok=True)
logf = open(os.path.join(OUT, 'book.log'), 'a')
d = u2.connect()
d.implicitly_wait(0)
# A slow emulator sometimes shows "... isn't responding": always choose Wait, in the background.
d.watcher('anr').when('//*[contains(@text, "isn\'t responding")]').when('//*[@text="Wait"]').click()
d.watcher.start(0.5)

now = lambda: datetime.now(IST)


def log(m, push_too=True):
    s = f'{now():%H:%M:%S} {m}'
    print(s, flush=True); logf.write(s + '\n'); logf.flush()
    if push_too:
        push(log=m)


_tls = threading.local()   # one kept-open connection per thread: no new handshake (~0.5 s US<->Singapore) per call


def call(path, data=None, timeout=15):
    u = urllib.parse.urlsplit(PAGE)
    body = json.dumps(data).encode() if data is not None else None
    for attempt in (1, 2):    # a kept-open connection the page has closed: reconnect once
        try:
            c = getattr(_tls, 'c', None)
            if c is None:
                c = _tls.c = (http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection)(u.netloc, timeout=timeout)
            c.timeout = timeout
            if c.sock is not None:
                c.sock.settimeout(timeout)
            c.request('POST' if body is not None else 'GET', path, body=body,
                      headers={'x-emu-token': TOKEN, 'content-type': 'application/json'})
            r = c.getresponse(); raw = r.read()
            if r.status != 200:
                raise OSError(f'HTTP {r.status}')
            return json.loads(raw or b'{}') if path.startswith('/emu/cmd') else raw
        except Exception as e:
            try:
                _tls.c.close()
            except Exception:
                pass
            _tls.c = None
            if attempt == 2:
                print(f'  (page not reachable: {e})', flush=True)
    return {} if path.startswith('/emu/cmd') else None


_outq = queue.Queue()


def _sender():
    while True:
        kw = _outq.get()
        call('/emu/push', kw)
        _outq.task_done()


threading.Thread(target=_sender, daemon=True).start()


def push(**kw):
    # Sent in order by a background thread, so the app never waits for the page.
    _outq.put(kw)


def flush(timeout=10):
    end = time.time() + timeout
    while _outq.unfinished_tasks and time.time() < end:
        time.sleep(0.1)


atexit.register(flush)


def dump(label):
    try:
        open(os.path.join(OUT, f'{label}.xml'), 'w').write(d.dump_hierarchy())
        d.screenshot(os.path.join(OUT, f'{label}.png'))
    except Exception as e:
        print('dump failed', e)


def el(rid=None, text=None, wait=0):
    sel = d(resourceId=RID(rid)) if rid else d(textContains=text)
    found = sel.wait(timeout=wait) if wait else sel.exists
    return sel if found else None


def tap(rid=None, text=None, wait=5):
    e = el(rid, text, wait)
    if e is None:
        return False
    e.click()
    return True


# ---------- start and sign in ----------
def start_app():
    d.app_start(PKG)
    time.sleep(3)
    for _ in range(20):
        deny = d(resourceIdMatches=r'com\.android\.permissioncontroller:id/permission_deny.*button')   # "Don't allow" (either version of the pop-up)
        if deny.exists:
            deny.click()
        if d(resourceIdMatches='.*aerr_wait').exists:
            d(resourceIdMatches='.*aerr_wait').click()
        if el('ic_tee_time'):
            log('Club app open and signed in.')
            return True
        if el('sign_in_button'):
            el('sign_in_button').click(); time.sleep(1.5)
        if el('sign_in_mobile_input'):
            log('Signing in to the club app...')
            el('sign_in_mobile_input').set_text(os.environ['CLUB_MOBILE'])
            el('sign_in_input_password').set_text(os.environ['CLUB_PASSWORD'])
            d.press('back')
            tap('sign_in_btn_login'); time.sleep(5)
            if os.environ.get('DIAG') == '1':
                dump(f'diag-after-login-{_diag_n()}')
            continue
        if d(textContains='Update Now').exists:
            log('The club app wants an update: this copy is old.'); push(msg='The club app needs an update. Updating it now...')
            sys.exit(42)   # the workflow downloads the new version and starts again
        time.sleep(1.5)
    dump('start-failed')
    log('Could not open the club app.'); push(phase='error', msg='Could not open the club app. Please book by hand.')
    sys.exit(1)


# ---------- tee sheet ----------
_diag = [0]
def _diag_n():
    _diag[0] += 1; return _diag[0]


def open_day(golf):
    day = str(int(golf[-2:]))   # the app writes 1-9 as 01-09 (found 26 Dec): every match below accepts both
    for i in range(4):                  # the tee sheet can be slow to appear on a busy emulator: try again
        tap('ic_tee_time', wait=10)
        if os.environ.get('DIAG') == '1' and i < 2:   # test only: what the app shows right after the Tee Time tap
            time.sleep(2); dump(f'diag-tee-tap-{_diag_n()}')
        if not el('date_Scroll', wait=10):
            continue
        for way in ('left', 'right', 'right', 'right', 'right'):   # later dates first; earlier ones (tests) by scrolling back
            cards = d(resourceId=RID('date'), textMatches=f'^0?{int(day)}$')
            if cards.exists:
                cards.click(); return True
            try:
                d(resourceId=RID('date_Scroll')).swipe(way); time.sleep(0.5)
            except Exception:
                break
        try:                            # small swipes can miss: drag the strip hard to its start (test dates)
            b = d(resourceId=RID('date_Scroll')).info['bounds']; y = (b['top'] + b['bottom']) // 2
            for _ in range(3):
                d.swipe(b['left'] + 60, y, b['right'] - 30, y, 0.1); time.sleep(0.4)
        except Exception:
            pass
        cards = d(resourceId=RID('date'), textMatches=f'^0?{int(day)}$')
        if cards.exists:
            cards.click(); return True
    return False


def rows():
    """[(session number, 'Available N' / 'Waitlisted' / ..., ui element)] for the open day."""
    out = []
    for cell in d(resourceId=RID('tee_booking_table_view_cell')):
        try:
            name = cell.child(resourceId=RID('tee_booking_table_view_cell_session')).get_text()
            avail = cell.child(resourceId=RID('tee_booking_table_view_cell_available')).get_text()
        except Exception:
            continue
        m = re.search(r'(\d+)', name or '')
        if m:
            out.append((int(m.group(1)), avail or '', cell))
    return out


TAB_XY = None   # centre of the Tee Time tab, read once when the day is first opened


def refresh_day(day):
    """Quick refresh while waiting for 8:30: tap the Tee Time tab by its spot, then the day as soon as it shows."""
    global TAB_XY
    if TAB_XY is None:
        b = d(resourceId=RID('ic_tee_time')).info['bounds']
        TAB_XY = ((b['left'] + b['right']) // 2, (b['top'] + b['bottom']) // 2)
    d.click(*TAB_XY)
    card = d(resourceId=RID('date'), textMatches=f'^0?{int(day)}$')
    if card.wait(timeout=3):
        card.click(); return True
    return False


def fast_rows(compressed=True):
    """One screen read: ([(session number, availability, (x, y) of its row)], 'Not Published' showing?)."""
    out, unpub = [], False
    for cell in ET.fromstring(d.dump_hierarchy(compressed=compressed)).iter('node'):
        if 'Not Published' in (cell.get('text') or ''):
            unpub = True
        if cell.get('resource-id') != RID('tee_booking_table_view_cell'):
            continue
        name = avail = None
        for n in cell.iter('node'):
            rid = n.get('resource-id')
            if rid == RID('tee_booking_table_view_cell_session'):
                name = n.get('text') or ''
            elif rid == RID('tee_booking_table_view_cell_available'):
                avail = n.get('text') or ''
        m = re.search(r'(\d+)', name or '')
        if m:
            out.append((int(m.group(1)), avail or '', _bounds(cell)))
    if not out and not unpub and compressed:
        return fast_rows(compressed=False)
    return out, unpub


def refresh_test(golf, n):
    """Daytime check on a day that is not published: time n old-style and n quick refresh rounds."""
    day = str(int(golf[-2:]))
    if not open_day(golf):
        log(f'Refresh test: could not open {golf}.', push_too=False); return
    t = time.time()
    for _ in range(n):
        open_day(golf); time.sleep(0.4); rows()
    old = (time.time() - t) / n
    t = time.time(); tab = card = load = 0
    refresh_day(day)   # learns the tab spot
    for _ in range(n):
        a = time.time(); d.click(*TAB_XY)
        b = time.time(); c = d(resourceId=RID('date'), textMatches=f'^0?{int(day)}$'); c.wait(timeout=3); c.click()
        e = time.time()
        while not fast_rows()[1] and time.time() - e < 1.5:
            pass
        tab += b - a; card += e - b; load += time.time() - e
    new = (time.time() - t) / n
    log(f'Quick round split: tab tap {tab / n:.2f} s, find and tap the day {card / n:.2f} s, '
        f'until the screen shows the answer {load / n:.2f} s', push_too=False)
    log(f'Refresh test on {golf}: old round {old:.2f} s, quick round {new:.2f} s ({n} rounds each)', push_too=False)


def pick(rs):
    by = {n: (a, c) for n, a, c in rs}
    free = lambda n: int((re.search(r'Available\s*(\d+)', by[n][0]) or [0, 0])[1]) if n in by else 0
    if free(3) >= 3: return 3, by[3][1], 'Session 3 (7:11-7:35)'
    if free(2) >= 3: return 2, by[2][1], 'Session 2 (6:39-7:03)'
    if 2 in by: return 2, by[2][1], 'Session 2 waitlist'
    return None, None, None


# ---------- CAPTCHA ----------
TS = 0.0   # when the sessions showed; the CAPTCHA steps log their time since then


def since_sessions(msg):
    log(f'{msg} (+{time.time() - TS:.1f} s after sessions)', push_too=False)


_cap_box = {}   # where the CAPTCHA picture sits on screen; it doesn't move, so it is read once


def trim(pic, pad=6):
    """Frame the picture tightly: cut away the plain margin around the ink (layout only, nothing is read)."""
    from PIL import Image, ImageChops
    rgb = pic.convert('RGB')
    bg = Image.new('RGB', rgb.size, rgb.getpixel((1, 1)))
    box = ImageChops.difference(rgb, bg).convert('L').point(lambda v: 255 if v > 40 else 0).getbbox()
    if not box:
        return pic
    l, t, r, b = box
    return pic.crop((max(0, l - pad), max(0, t - pad), min(pic.width, r + pad), min(pic.height, b + pad)))


def native(pic):
    """The app draws its CAPTCHA small and blows it up into blocks. Measure the block size from the picture
    (average length of runs of identical rows/columns, short runs only), so it can be undone. Nothing is read."""
    g = pic.convert('L'); w, h = g.size; px = g.load()
    def block(lines):
        runs, n = [], 1
        for a, b in zip(lines, lines[1:]):
            if a == b: n += 1
            else: runs.append(n); n = 1
        runs = [r for r in runs if r <= 4]
        return sum(runs) / len(runs) if runs else 1.0
    fx = block([tuple(px[x, y] for y in range(h)) for x in range(w)])
    fy = block([tuple(px[x, y] for x in range(w)) for y in range(h)])
    return fx, fy


def smooth_big(pic, fx, fy, width=1400):
    """Sharp, smooth enlargement: shrink the blocks back to the app's own pixels, enlarge with Lanczos,
    then a light unsharp mask so the edges stay crisp. Picture quality only; nothing is read."""
    from PIL import Image, ImageFilter
    if fx > 1.3 or fy > 1.3:
        pic = pic.resize((max(1, round(pic.width / fx)), max(1, round(pic.height / fy))), Image.BOX)
    k = width / pic.width
    if k > 1:
        pic = pic.resize((width, max(1, round(pic.height * k))), Image.LANCZOS).filter(ImageFilter.UnsharpMask(4, 160, 3))
    return pic


def squeeze(pic, gap_frac=0.3, thr=40):
    """Close up the wide blank gaps between the letters so they can be drawn bigger.
    Works on blank columns only (layout); nothing is read."""
    from PIL import Image, ImageChops
    rgb = pic.convert('RGB'); bg = Image.new('RGB', rgb.size, rgb.getpixel((1, 1)))
    ink = ImageChops.difference(rgb, bg).convert('L').point(lambda v: 255 if v > thr else 0)
    w, h = ink.size; px = ink.load()
    col = [any(px[x, y] for y in range(h)) for x in range(w)]
    gap = max(4, int(h * gap_frac)); keep, run = [], []
    for x, c in enumerate(col):
        if c:
            keep += run[:gap] if keep else run[-gap:]; run = []; keep.append(x)
        else:
            run.append(x)
    keep += run[:gap]
    out = Image.new(pic.mode, (len(keep), h))
    for i, x in enumerate(keep):
        out.paste(pic.crop((x, 0, x + 1, h)), (i, 0))
    return out


def darken(pic):
    """Dark letters on pure white, full contrast. Picture quality only; nothing is read."""
    from PIL import ImageOps
    g = ImageOps.autocontrast(pic.convert('L'), cutoff=1)
    return g.point(lambda v: 255 if v > 215 else v)


def captcha_png():
    if not _cap_box:   # first time: find the picture's place while the screen is being grabbed
        t = threading.Thread(target=lambda: _cap_box.update(d(resourceId=RID('imageView1')).info['bounds'])); t.start()
        img = d.screenshot(); t.join()
    else:
        img = d.screenshot()          # PIL image
    b = _cap_box
    crop = img.crop((b['left'], b['top'], b['right'], b['bottom']))
    if 'f' not in _cap_box:   # the app's picture is never blocky (measured 1.00 every night): skip the slow check
        _cap_box['f'] = native(crop) if os.environ.get('CAP_MEASURE') == '1' else (1.0, 1.0)
    # bigger letters (gaps closed up) and dark on white, full grey scale so the edges stay smooth (user, 26 Dec)
    crop = smooth_big(darken(squeeze(trim(crop))), *_cap_box['f'])
    buf = io.BytesIO(); crop.save(buf, 'PNG', compress_level=1)
    return base64.b64encode(buf.getvalue()).decode()


def on_captcha():
    return d(resourceId=RID('txt_captch')).exists


def captcha_loop(label, deadline):
    since_sessions('CAPTCHA screen open')
    img = captcha_png()
    since_sessions('CAPTCHA picture taken')
    push(phase='captcha', session=label, img=img, capLen=5, msg='Type the CAPTCHA letters')
    log(f'CAPTCHA up for {label}. Waiting for Sham to type it.')
    if MODE == 'test' and os.environ.get('SHOT') == '1':   # test only: phone-sized screenshot of the page, into the report
        import subprocess
        os.makedirs(OUT, exist_ok=True)
        subprocess.Popen(['node', '.github/scripts/shot.mjs', os.path.join(OUT, 'phone-screen.png')])
    again = time.time() + 5
    done_at = 0   # id of the last command handled; the page keeps a command until we say we have it
    while now() < deadline:
        if time.time() > again:   # say it again every 5 s, so a restarted page gets the CAPTCHA back
            push(phase='captcha', session=label, img=img, capLen=5, msg='Type the CAPTCHA letters'); again = time.time() + 5
        c = call(f'/emu/cmd?wait=3000&ack={done_at}', timeout=8) or {}   # the page answers the moment letters arrive
        if c.get('at') and c['at'] == done_at:
            c = {}
        elif c.get('at'):
            done_at = c['at']
        if c.get('t') == 'newcap':
            tap('btn_reload'); time.sleep(0.8)
            img = captcha_png(); push(img=img); log('New CAPTCHA shown.')
        elif c.get('t') == 'captcha':
            log(f'Typing the {len(c["s"])} letters into the app...')
            t0 = time.time()
            box = d(resourceId=RID('txt_captch'))
            box.set_text(c['s'])
            t1 = time.time()
            d.press('enter')
            t2 = time.time()
            # Accepted = the booking form's "Add members" button appears: tap it the moment it does.
            add = d(resourceId=RID('tee_booking_member_add_button'))
            if add.wait(timeout=3):
                global T0, ADD_TAPPED
                T0 = t3 = time.time()
                xy = ADD_XY
                if not xy:   # spot not remembered yet: read it once, log it for run.env
                    b = add.info['bounds']; xy = ((b['left'] + b['right']) // 2, (b['top'] + b['bottom']) // 2)
                    log(f'Add members spot: ADD_XY={xy[0]},{xy[1]}', push_too=False)
                d.click(*xy); ADD_TAPPED = True
                log('Letters accepted, Add members tapped.')
                log(f'Letter check split: typing into app {t1 - t0:.2f} s, enter key {t2 - t1:.2f} s, '
                    f'club check until Add showed {t3 - t2:.2f} s, Add tap {time.time() - t3:.2f} s', push_too=False)
                return True
            if d(resourceId=RID('txt_captch')).exists:
                log('The app did not accept the letters.')
                img = captcha_png(); push(wrong=1, img=img)
                box.set_text('')
            else:
                T0 = time.time()
                log('Letters accepted.')   # the 'booking' push that follows clears the page's command
                return True
        if not c:
            time.sleep(0.05)
    return False


REMOTE_ON = False


def start_remote():
    """Start the live view; the link is sent to the page log encrypted (only the report key opens it)."""
    global REMOTE_ON
    import remote, subprocess
    url = remote.start(d, log)
    if not url:
        return
    enc = subprocess.run(['openssl', 'pkeyutl', '-encrypt', '-pubin', '-inkey', '.github/emu/report-pub.pem',
                          '-pkeyopt', 'rsa_padding_mode:oaep'], input=url.encode(), capture_output=True).stdout
    log('Live view link (encrypted): ' + base64.b64encode(enc).decode())
    REMOTE_ON = True


def remote_loop(label, deadline):
    """Live-view test: Sham types on the emulator itself; wait for the booking form's Add members button."""
    import remote
    global T0, ADD_TAPPED
    since_sessions('CAPTCHA screen open')
    t_up = time.time()
    dump('emulator-captcha-screen')
    push(phase='captcha', session=label, msg='Type the CAPTCHA on the live emulator link')
    log(f'CAPTCHA up for {label} on the live emulator. Waiting for Sham to type it there.')
    add = d(resourceId=RID('tee_booking_member_add_button'))
    while now() < deadline:
        if add.exists:
            T0 = time.time()
            xy = ADD_XY or None
            if xy:
                d.click(*xy)
            else:
                add.click()
            ADD_TAPPED = True
            f = remote.first
            rel = lambda k: f'{f[k] - t_up:.1f} s' if k in f else '-'
            log(f'Letters accepted on the live emulator, Add members tapped ({T0 - t_up:.1f} s after the CAPTCHA came up).')
            log(f'Live view timing from CAPTCHA up: first tap {rel("tap")}, first letter {rel("key")}, '
                f'Enter {rel("enter")}, accepted {T0 - t_up:.1f} s')
            return True
        time.sleep(0.1)
    return False


# ---------- main ----------
def main():
    t = now()
    golf = os.environ.get('TEST_DATE') if MODE in ('test', 'fulltest') else (t + timedelta(days=7)).strftime('%Y-%m-%d')
    if MODE == 'book' and t.strftime('%a') == 'Mon':
        log('Monday: no booking tonight (course closed on Mondays).'); push(phase='done', msg='No booking on Monday nights.'); return
    push(phase='starting', golf=golf, session='', msg='Starting the club app...')
    if MODE == 'test' and os.environ.get('REMOTE') == '1':   # test only: live emulator view on a private link
        start_remote()
    start_app()
    open_time = t.replace(hour=20, minute=30, second=0, microsecond=0) if MODE == 'book' else now()
    end = t.replace(hour=20, minute=45, second=0, microsecond=0) if MODE == 'book' else now() + timedelta(minutes=12)
    tries = 0
    while not open_day(golf):   # the app can stall on its loading screen (seen 25 Dec): restart it and keep trying until the window ends
        tries += 1
        if tries == 1:
            dump('no-day')
        if now() > end - timedelta(minutes=1) or tries >= 30:
            log(f'Could not find {golf} in the app.'); push(phase='error', msg=f'The app does not show {golf}. Please book by hand.'); return
        log(f'The app is not showing {golf} yet (try {tries}). Restarting the app.')
        push(phase='starting', golf=golf, session='', msg='The club app is slow. Restarting it...')
        try:
            d.app_stop(PKG); time.sleep(2); start_app()
        except SystemExit as e:
            if e.code == 42:   # forced app update: let the workflow fetch it
                raise
            time.sleep(20)
        except Exception as e:
            log(f'Restart problem: {e}', push_too=False); time.sleep(10)
    if MODE == 'test' and os.environ.get('REFRESH_DAY'):
        refresh_test(os.environ['REFRESH_DAY'], int(os.environ.get('REFRESH_N', '8')))
        if not open_day(golf):
            log(f'Could not find {golf} in the app.'); return
    open_time -= timedelta(seconds=15)   # start refreshing early: the club has opened a few seconds before 8:30
    while now() < open_time - timedelta(seconds=1):
        left = (open_time - now()).total_seconds()
        push(phase='waiting', msg=f'Signed in. Waiting for 8:30 PM IST ({int(left // 60)}:{int(left % 60):02d})')
        time.sleep(min(10, max(0.2, left - 1)))
    log('Opening the tee sheet...')
    label = None
    tries, said = 0, time.time() + 5
    day = str(int(golf[-2:]))
    last = time.time()
    while now() < end:
        tries += 1
        try:
            rs, unpub = fast_rows()              # one screen read per round
        except Exception:
            rs, unpub = [], False
        if time.time() > said:   # every 5 s, note what the app shows, so a late night can be explained
            shows = 'Tee Time Not Published' if unpub else 'no sessions yet'
            log(f'Still waiting: {tries} refreshes, the app shows "{shows}"', push_too=False); said = time.time() + 5
        if rs:
            n, xy, label = pick(rs)
            log(f'Sessions (after {tries} refreshes): ' + ', '.join(f'S{n} {a}' for n, a, _ in rs[:5]))
            if n:
                global TS
                TS = time.time()
                d.click(*xy); break          # tap the row straight from the read: no second look-up
        if not unpub and time.time() - last < 1.5:
            continue                          # still loading: read again rather than cut the load short
        try:                                  # not published yet: tap Tee Time and the day again to refresh
            refresh_day(day) or open_day(golf)
        except Exception:
            open_day(golf)
        last = time.time()
    else:
        log('The tee sheet never opened.'); push(phase='error', msg='The tee sheet did not open by 8:45. Please check the app.'); return
    if not el('txt_captch', wait=8):
        dump('after-session'); log('No CAPTCHA screen after choosing the session.')
        if d(textContains='already exist').exists:
            log('The app says: Booking already exist.')
            push(phase='error', msg='You already have a booking that day, so the app will not book another.'); return
        push(phase='error', msg='The app did not show the CAPTCHA. Please book by hand.'); return
    d.watcher.stop()   # from here every bit of CPU goes to the booking (pop-ups are switched off anyway)
    if not (remote_loop(label, end) if REMOTE_ON else captcha_loop(label, end)):
        push(phase='error', msg='No letters typed by 8:45. Not booked.'); return
    push(phase='booking', msg='Letters accepted. Booking...')
    book_form(label)


PARTNERS = ['Janardan', 'Shammy']
T0 = 0.0   # when the letters were accepted; each later step logs its time since then


def step(msg):
    log(f'{msg} (+{time.time() - T0:.1f} s)')


def players():
    return [e.get_text() for e in d(resourceId=RID('tee_player_tvName'))]


def screen_text():
    try:
        return ' | '.join(t for t in re.findall(r'text="([^"]+)"', d.dump_hierarchy()) if t.strip())[:400]
    except Exception:
        return ''


def _bounds(n):
    x1, y1, x2, y2 = map(int, re.findall(r'\d+', n.get('bounds', '')))
    return (x1 + x2) // 2, (y1 + y2) // 2


def member_cells(compressed=True):
    """One screen read: {title: (checked, (x, y) of its tick box)} for the favourites list.
    The compressed read skips layout-only parts and is quicker; the full read is the fallback."""
    out = {}
    for cell in ET.fromstring(d.dump_hierarchy(compressed=compressed)).iter('node'):
        if cell.get('resource-id') != RID('player_table_view_cell'):
            continue
        title = box = None
        for n in cell.iter('node'):
            if n.get('resource-id') == RID('player_table_view_cell_title'):
                title = n.get('text') or ''
            elif n.get('resource-id') == RID('player_table_view_cell_check'):
                box = n
        if title and box is not None:
            out[title] = (box.get('checked') == 'true', _bounds(box))
    if not out and compressed:
        return member_cells(compressed=False)
    return out


def form_state(compressed=True):
    """One screen read: (player names on the form, centre of the SAVE button or None)."""
    names, save = [], None
    for n in ET.fromstring(d.dump_hierarchy(compressed=compressed)).iter('node'):
        rid = n.get('resource-id')
        if rid == RID('tee_player_tvName'):
            names.append(n.get('text') or '')
        elif rid == RID('tee_booking_user_save_button'):
            save = _bounds(n)
    if save is None and compressed:
        return form_state(compressed=False)
    return names, save


ADD_TAPPED = False
# Where Janardan's and Shammy's tick boxes sit in the favourites list ("x,y;x,y", set in run.env).
# With it the ticks are tapped straight away; without it the screen is read first (and the spots are logged).
FAV_XY = [tuple(map(int, p.split(','))) for p in os.environ.get('FAV_XY', '').split(';') if p.strip()]
# Same idea for the "Add members" button on the form and the button that closes the favourites list ("x,y").
_xy = lambda v: tuple(map(int, v.split(','))) if v.strip() else None
ADD_XY = _xy(os.environ.get('ADD_XY', ''))
DONE_XY = _xy(os.environ.get('DONE_XY', ''))


def add_partners():
    if not ADD_TAPPED:
        tap('tee_booking_member_add_button', wait=5)
        step('Booking form open, Add members tapped')
    el('player_table_view_cell_check', wait=8)
    step('Favourites list showing')
    if len(FAV_XY) == len(PARTNERS):
        for xy in FAV_XY:
            d.click(*xy)
    else:
        cells = member_cells()
        spots = []
        for name in PARTNERS:
            hit = [(t, c) for t, c in cells.items() if name.lower() in t.lower()]
            if not hit:
                log(f'{name} is not in the favourites list.'); continue
            title, (checked, xy) = hit[0]
            spots.append(xy)
            if not checked:
                d.click(*xy)
        log('Favourite spots: FAV_XY=' + ';'.join(f'{x},{y}' for x, y in spots), push_too=False)
    step('Ticked ' + ' and '.join(PARTNERS))
    if DONE_XY:
        d.click(*DONE_XY)
    else:   # spot not remembered yet: read it once, log it for run.env
        done = el('score_card_add_member', wait=3)
        if done is not None:
            b = done.info['bounds']; x, y = (b['left'] + b['right']) // 2, (b['top'] + b['bottom']) // 2
            d.click(x, y)
            log(f'Close-list spot: DONE_XY={x},{y}', push_too=False)
    got, save = [], None
    for _ in range(40):                 # one screen read each time, until all three show (about 4 s at most)
        try:
            got, save = form_state()
        except Exception:
            pass
        if len(got) >= 3 and save:
            break
        time.sleep(0.05)
    step('Players now: ' + ', '.join(got))
    return got, save


def book_form(label):
    got, save = add_partners()
    if len(got) < 3:
        push(phase='error', msg='Could not add Janardan and Shammy. Finish in your phone app now.'); return
    if MODE == 'test':
        log('Test run: players added; stopping before SAVE. Nothing booked.')
        push(phase='done', msg='Test finished: 3 players on the form, stopped before SAVE. Nothing was booked.')
        return
    d.click(*save) if save else tap('tee_booking_user_save_button')
    step('SAVE pressed. Waiting for the club...')
    time.sleep(3)
    dump('after-save')
    said = screen_text()
    log('App says: ' + said)
    result = [p.strip() for p in said.split('|') if re.search(r'success|booked|waitlist|already|exist|fail|error|not', p, re.I)]
    push(phase='done', msg=f'{label}: ' + (result[-1] if result else 'finished. Check My Bookings in the app.'))


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        dump('crash')
        log(f'Stopped: {e}')
        push(phase='error', msg='Something went wrong. Please book in the app by hand.')
        raise
