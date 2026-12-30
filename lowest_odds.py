#!/usr/bin/env python3
"""
LOWEST ODDS FINDER  (PrizePicks + Pick6)
-----------------------------------------
Finds player props whose AVERAGE price across the major sportsbooks
(DraftKings, FanDuel, Fanatics, BetMGM, Caesars, theScore Bet, BetRivers, Hard Rock)
is -500 or lower, and that PrizePicks or Pick6 also offer.

One run -> two reports that open in your browser:
    lowest_odds_PrizePicks.html
    lowest_odds_Pick6.html

HOW TO RUN
    1. Put this file on your Desktop.
    2. Open Terminal and type:   cd ~/Desktop
    3. Then type:                python3 lowest_odds.py
    4. First time only: paste your Odds API key. It gets saved.
    New key later?  python3 lowest_odds.py newkey

No installs needed. Only uses what comes with Python.
"""

import json, os, sys, time, html, unicodedata, re, webbrowser, ssl, subprocess, tempfile
import urllib.request, urllib.parse, urllib.error
from datetime import datetime, timezone, timedelta

# ================== SETTINGS (safe to change) ==================
THRESHOLD = -500            # default cutoff: only show lines whose AVERAGE price is this low or lower
APP_THRESHOLD = {           # per-app cutoffs
    "prizepicks": -500,
    "pick6": -500,
}
# Major US sportsbooks used for the average. PrizePicks + Pick6 + these 8 = 10 bookmakers,
# which the Odds API bills the same as one region. Adding an 11th doubles the credit cost.
SPORTSBOOKS = ["draftkings", "fanduel", "fanatics", "betmgm",
               "williamhill_us", "espnbet", "betrivers", "hardrockbet"]
REQUIRE_BOTH_BOOKS = False  # True = EVERY book above must carry the line
DAYS_AHEAD = 1              # games from now through the end of tomorrow (Eastern). 0 = today only
MIN_LEAD_HOURS = 0          # skip games starting sooner than this many hours after the run (0 = any game not started yet)
DEFAULT_SPORTS = ["ALL"]    # what runs when you just press Enter ("ALL" = every sport below in season)
GAMES_N = 5                 # the list = the PER_GAME lowest-odds picks from GAMES_N different games
PER_GAME = 4
TOP_N = GAMES_N * PER_GAME                  # PrizePicks list size (lowest odds first; None = every line at the cutoff or better)
IMG_N = TOP_N                # rows in the shareable image
LIST_SPORTS = {"NBA"}       # the Pick6 list and Telegram only use these sports (today + tomorrow)
PP_SPORTS = {"NBA", "NFL"}  # the PrizePicks list uses EVERY game from these sports (PER_GAME picks each, no game limit)
TG_MIN_PICKS = 10           # Telegram: never post fewer than this; move to the next NBA day instead
TG_PER_GAME = 2             # Telegram: the best PER-GAME pair from each NBA game of the night
TG_MAX_GAMES = 10           # ...from at most this many games
# ---------- credit saver ----------
# The Odds API charges 1 credit per prop type per game, so each run only buys what has gone stale
# and keeps the rest from earlier runs (saved in STATE_FILE).
DAILY_CREDITS = 950         # never spend more than this in one day (runs after midnight count toward the night before)
GOBLIN_ONLY = True          # skip standard lines: in the Dec 2026 review none was anywhere near -500 (best was -200)
SOON_HOURS = 1.5            # a game is "soon" when it starts within this many hours
SOON_MIN = 25               # soon: re-checked every run (minutes)
LATER_MIN = 85              # later tonight: re-checked every hour and a half
LATE_MIN = 55               # from LATE_FROM on: tomorrow's games are re-checked every hour
OTHER_SPORTS_MIN = 12 * 60  # tomorrow's games before LATE_FROM, and college football: once a day
TG_MAX_AGE_MIN = 180        # Telegram: leave out anything checked longer ago than this
MAIN_STATS = {              # basketball and football: the only stats bought (Cam doesn't want the less common ones)
    "player_points", "player_rebounds", "player_assists", "player_points_rebounds_assists",
    "player_points_rebounds", "player_points_assists", "player_rebounds_assists",
    "player_pass_yds", "player_rush_yds", "player_reception_yds", "player_receptions",
    "player_pass_attempts", "player_rush_attempts", "player_pass_completions",
}
# When the link updates by itself (Eastern): every half hour from this hour through LAST_RUN
START_HOUR = {"weekday": 18, "weekend": 15}
LAST_RUN = (1, 0)           # 1 am, so the night runs past midnight
LATE_FROM = (22, 30)        # most of tonight's games have started by now, so tomorrow's get re-checked
NIGHT_ENDS = 5              # before this hour it still counts as the night before
SPORTS = {                  # Odds API sport key -> short label
    "baseball_mlb": "MLB",
    "basketball_nba": "NBA",
    "americanfootball_nfl": "NFL",
    "icehockey_nhl": "NHL",
    "basketball_wnba": "WNBA",
    "americanfootball_ncaaf": "NCAAF",
    "basketball_ncaab": "NCAAB",
    "soccer_epl": "EPL",
    "soccer_spain_la_liga": "La Liga",
    "soccer_italy_serie_a": "Serie A",
    "soccer_germany_bundesliga": "Bundesliga",
    "soccer_france_ligue_one": "Ligue 1",
    "soccer_usa_mls": "MLS",
}
# ===============================================================

DFS_BOOKS = {"prizepicks": "PrizePicks", "pick6": "Pick6"}
DFS_TXT = "/".join(DFS_BOOKS.values())
BOOK_LABEL = {"draftkings": "DK", "fanduel": "FD", "fanatics": "Fanatics", "betmgm": "MGM",
              "williamhill_us": "Caesars", "espnbet": "theScore", "betrivers": "Rivers",
              "hardrockbet": "Hard Rock"}
BOOK_NAME = {"draftkings": "DraftKings", "fanduel": "FanDuel", "fanatics": "Fanatics",
             "betmgm": "BetMGM", "williamhill_us": "Caesars", "espnbet": "theScore Bet",
             "betrivers": "BetRivers", "hardrockbet": "Hard Rock Bet"}
BOOKS_TXT = "the sportsbooks"
API = "https://api.the-odds-api.com/v4"
HERE = os.path.dirname(os.path.abspath(__file__))
KEY_FILE = os.path.join(HERE, ".odds_api_key")
# When this runs on GitHub (the phone "Run" button), answers come from settings instead of typing.
CI = os.environ.get("GITHUB_ACTIONS") == "true"
OUT = os.environ.get("LOWEST_ODDS_OUT") or HERE
os.makedirs(OUT, exist_ok=True)
RUN = {"counts": {}, "message": "", "stamp": ""}
STATE_FILE = os.environ.get("STATE_FILE", "")     # GitHub runs keep earlier prices here; empty = start fresh
AUTO = os.environ.get("AUTO") == "1"              # started by the schedule, not by a person


class OutOfCredits(Exception):
    pass


def ask(prompt, env_name, default=""):
    if CI:
        return os.environ.get(env_name, default).strip()
    return input(prompt).strip()
credits_left = "?"
DBG = {"listed": {}}


class Tee:
    """Shows output on screen AND saves it to lowest_odds_debug.txt."""
    def __init__(self, path):
        self.f = open(path, "w", encoding="utf-8")
        self.out = sys.stdout
    def write(self, x):
        self.out.write(x)
        self.f.write(x)
        self.f.flush()
    def flush(self):
        self.out.flush()


# ---------- secure connection (fixes the Mac "CERTIFICATE_VERIFY_FAILED" error) ----------
def make_ssl():
    # 1) certifi, if it happens to be installed
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass
    # 2) on a Mac, borrow the certificates macOS already trusts
    if sys.platform == "darwin":
        try:
            pem = subprocess.run(
                ["security", "find-certificate", "-a", "-p",
                 "/System/Library/Keychains/SystemRootCertificates.keychain"],
                capture_output=True, text=True, timeout=20).stdout
            if "BEGIN CERTIFICATE" in pem:
                f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False)
                f.write(pem)
                f.close()
                return ssl.create_default_context(cafile=f.name)
        except Exception:
            pass
    # 3) Python's normal setup
    return ssl.create_default_context()


SSL_CTX = make_ssl()


# ---------- helpers ----------
def get_key():
    if "newkey" in [a.lower() for a in sys.argv[1:]] and os.path.exists(KEY_FILE):
        os.remove(KEY_FILE)
        print("Old key deleted.")
    k = os.environ.get("ODDS_API_KEY", "").strip()
    if k:
        return k
    if os.path.exists(KEY_FILE):
        k = open(KEY_FILE).read().strip()
        if k:
            return k
    if CI:
        sys.exit("The ODDS_API_KEY secret is missing. Add it in the repo: Settings > Secrets and variables > Actions.")
    k = input("Paste your Odds API key and press Enter: ").strip()
    if not k:
        sys.exit("No key entered. Stopping.")
    try:
        with open(KEY_FILE, "w") as f:
            f.write(k)
        print("  Key saved. You won't be asked again.\n")
    except OSError:
        pass
    return k


def get(path, key, **params):
    global credits_left
    params["apiKey"] = key
    url = f"{API}{path}?{urllib.parse.urlencode(params)}"
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30, context=SSL_CTX) as r:
                credits_left = r.headers.get("x-requests-remaining", credits_left)
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="ignore")
            if "OUT_OF_USAGE_CREDITS" in body or "quota has been reached" in body:
                raise OutOfCredits()
            if e.code == 401:
                if os.path.exists(KEY_FILE):
                    os.remove(KEY_FILE)
                sys.exit("API key was rejected. Run again and paste the right key.")
            if e.code == 429:
                time.sleep(2 + attempt * 2)
                continue
            if e.code == 422:          # market/event not available - just skip
                return None
            print(f"  ! API error {e.code}: {body[:150]}")
            return None
        except Exception as e:
            print(f"  ! Network problem ({e}). Retrying...")
            time.sleep(2)
    return None


def norm_name(n):
    n = unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode()
    n = n.lower().replace(".", "").replace("'", "").replace("-", " ")
    n = re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", n)
    return re.sub(r"\s+", " ", n).strip()


SIDE_MAP = {"over": "Over", "higher": "Over", "more": "Over", "above": "Over", "yes": "Over",
            "under": "Under", "lower": "Under", "less": "Under", "below": "Under", "no": "Under"}


def norm_side(x):
    return SIDE_MAP.get((x or "").strip().lower(), (x or "").strip().title())


def base_market(m):
    return m[:-len("_alternate")] if m.endswith("_alternate") else m


def is_player_market(m):
    return m.startswith(("player_", "batter_", "pitcher_"))


NICE = {
    "batter_hits_runs_rbis": "Hits+Runs+RBIs",
    "batter_rbis": "RBIs",
    "batter_total_bases": "Total Bases",
    "batter_runs_scored": "Runs",
    "batter_home_runs": "Home Runs",
    "batter_strikeouts": "Batter Ks",
    "pitcher_strikeouts": "Pitcher Ks",
    "pitcher_outs": "Pitcher Outs",
    "pitcher_hits_allowed": "Hits Allowed",
    "pitcher_earned_runs": "Earned Runs",
    "player_points_rebounds_assists": "Pts+Reb+Ast",
    "player_points_rebounds": "Pts+Reb",
    "player_points_assists": "Pts+Ast",
    "player_rebounds_assists": "Reb+Ast",
    "player_threes": "3-Pointers",
    "player_shots_on_goal": "Shots on Goal",
}


def nice_market(m):
    if m in NICE:
        return NICE[m]
    for p in ("player_", "batter_", "pitcher_"):
        if m.startswith(p):
            m = m[len(p):]
    return m.replace("_", " ").title()


def to_american(prob):
    return -100 * prob / (1 - prob) if prob >= 0.5 else 100 * (1 - prob) / prob


def avg_price(prices):
    """Average the books by their implied chance, then turn it back into odds."""
    probs = [implied(p) for p in prices]
    return to_american(sum(probs) / len(probs))


def cut(bk):
    return APP_THRESHOLD.get(bk, THRESHOLD)


def implied(price):
    p = float(price)
    return (-p / (-p + 100)) if p < 0 else (100 / (p + 100))


def fmt_odds(p):
    if p is None:
        return "—"
    p = int(round(p))
    return f"+{p}" if p > 0 else str(p)


def fmt_line(x):
    return str(int(x)) if float(x).is_integer() else str(x)


# ---------- main work ----------
def now_et():
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("America/New_York"))
    except Exception:
        return datetime.now()


# Pick6 lives at an unlisted address so nothing on the PrizePicks pages leads to it.
HIDDEN = "5aabb60069"
PAGE_FILE = {"PrizePicks": "lowest_odds_PrizePicks.html", "Pick6": f"pick6-{HIDDEN}.html"}


def page_file(app):
    return PAGE_FILE.get(app, f"lowest_odds_{app}.html")


def write_index():
    """Home page for the phone: links to each report plus the run log."""
    stamp = RUN["stamp"] or now_et().strftime("%a %b %d at %I:%M %p").replace(" 0", " ")
    # PrizePicks only: Pick6 is never linked from here
    links = "".join(
        f'<a class="rep" href="{page_file(app)}?v={int(time.time())}"><b>{html.escape(app)} full report</b>'
        f'<span>{n} line{"s" if n != 1 else ""} at {cut(k)} or better</span></a>'
        for k, app in DFS_BOOKS.items() if app == "PrizePicks" for n in [RUN["counts"].get(app)] if n is not None)
    if RUN.get("top"):
        links = (f'<a class="rep top" href="top20.html?v={int(time.time())}"><b>PrizePicks list ({RUN["top"]})</b>'
                 f'<span>Every line {fmt_odds(APP_THRESHOLD.get("prizepicks", THRESHOLD))} or better, lowest odds first</span></a>') + links
    msg = f'<p class="msg">{html.escape(RUN["message"])}</p>' if RUN["message"] else ""
    page = INDEX_TEMPLATE.replace("__STAMP__", html.escape(stamp)).replace("__LINKS__", links).replace("__MSG__", msg)
    with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)


INDEX_TEMPLATE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PrizePicks lowest odds</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>
:root{--paper:#F2F4F1;--surface:#FFFFFF;--ink:#13221B;--muted:#5E6E66;--rule:#D9E0DB;--turf:#1D6B48;--amber:#8F5D00;--amber-soft:#F4EAD3}
@media (prefers-color-scheme: dark){:root{--paper:#101814;--surface:#16211C;--ink:#E4ECE7;--muted:#93A49B;--rule:#26352E;--turf:#4FBF8A;--amber:#E2B45A;--amber-soft:#3A2F17}}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.45 Barlow,system-ui,sans-serif}
main{max-width:560px;margin:0 auto;padding:32px 18px}
h1{font:700 46px/1 "Barlow Condensed",sans-serif;margin:0 0 6px}
.when{color:var(--muted);margin:0 0 24px}
.rep{display:block;background:var(--surface);border:1px solid var(--rule);border-left:6px solid var(--turf);border-radius:12px;
  padding:18px 18px;margin-bottom:12px;color:var(--ink);text-decoration:none}
.rep b{display:block;font:700 30px/1.05 "Barlow Condensed",sans-serif}
.rep span{color:var(--muted)}
.rep.top{border-left-color:var(--amber)}
.msg{background:var(--amber-soft);color:var(--amber);border-radius:10px;padding:12px 14px;font-weight:600}
.small{margin-top:22px;font-size:14px;color:var(--muted)}
.small a{color:var(--muted)}
a:focus-visible{outline:2px solid var(--turf);outline-offset:2px}
</style></head><body><main>
<h1>PrizePicks lowest odds</h1><p class="when">Last run __STAMP__ (Eastern)</p>
__MSG____LINKS__
<p class="small">Updates by itself every half hour until 1 am Eastern, starting at 6 pm on weekdays and 3 pm on weekends.
</p>
</main></body></html>"""


def gather(st, key, now, cutoff):
    """Finds the games (free) and refreshes their prices. Returns the sports being scanned."""
    active = get("/sports", key)                # free call
    if active is None:
        sys.exit("\nCouldn't connect to the Odds API. Check your internet and try again.\n"
                 "If you see CERTIFICATE_VERIFY_FAILED again, run this once in Terminal:\n"
                 "    open \"/Applications/Python 3*/Install Certificates.command\"")
    active_keys = {s["key"] for s in active if s.get("active")}
    sports = [s for s in SPORTS if s in active_keys]
    print("In season: " + ", ".join(SPORTS[s] for s in sports))
    default = ",".join(DEFAULT_SPORTS)
    pick = ask(f"Which sports? (Enter = {default}, 'all' = everything, or type like nba,nfl): ", "SPORTS").lower()
    if not pick and default.lower() == "all":
        pick = "all"
    if pick != "all":
        wanted = {w.strip() for w in (pick or default.lower()).split(",")}
        sports = [s for s in sports if SPORTS[s].lower() in wanted]

    games = []
    for s in sports:
        evs = get(f"/sports/{s}/events", key)
        if evs is None:
            continue
        ids = {e["id"] for e in evs}
        st["games"] = {i: g for i, g in st["games"].items() if g["key"] != s or i in ids}   # drop called-off games
        for e in evs:
            t = datetime.fromisoformat(e["commence_time"].replace("Z", "+00:00"))
            if now + timedelta(hours=MIN_LEAD_HOURS) <= t <= cutoff:
                games.append((s, e, t))
    print(f"\nFound {len(games)} upcoming games. Credits left on your plan: {credits_left}")
    if os.environ.get("REQUIRE_NBA") and not any(SPORTS[g[0]] in PP_SPORTS for g in games):
        print("No NBA or NFL games left to play, so no odds were bought.")
        return sports
    # MAX_CREDITS of 0 / off / blank = only the DAILY_CREDITS limit applies
    _mc = os.environ.get("MAX_CREDITS", "").strip().lower()
    cap = int(_mc) if (CI and _mc not in ("", "0", "off", "none")) else None
    if games and not CI and input(f"Pull odds for {len(games)} games (up to about 8 credits each)? (Enter = yes, n = no): ").strip().lower().startswith("n"):
        sys.exit("Stopped. No odds pulled.")
    refresh_prices(st, games, key, cap)
    return sports


def main():
    sys.stdout = Tee(os.path.join(OUT, f"run-log-{HIDDEN}.txt"))
    print(f"\n=== LOWEST ODDS FINDER ({DFS_TXT}) ===\n")
    key = get_key()

    st = load_state()
    now = datetime.now(timezone.utc)
    night = night_start(now_et())
    cutoff = (night.replace(hour=0, minute=0, second=0, microsecond=0)
              + timedelta(days=DAYS_AHEAD + 1)).astimezone(timezone.utc)
    if DAYS_AHEAD == 1 and night.date() < now_et().date():
        RUN["window"] = "today"       # past midnight, "tomorrow" has become today
    else:
        RUN["window"] = "today and tomorrow" if DAYS_AHEAD == 1 else ("today" if DAYS_AHEAD == 0 else f"the next {DAYS_AHEAD + 1} days")
    try:
        sports = gather(st, key, now, cutoff)
    except OutOfCredits:
        sports = list(SPORTS)
        RUN["message"] = "Out of Odds API credits, so nothing new was pulled. Each line shows when it was last checked."
        print("  " + RUN["message"])

    # 3) every saved price for games that haven't started
    sb = {}                                   # (name, mkt, side, line) -> {book: price}
    dfs = {b: {} for b in DFS_BOOKS}           # book -> key -> row
    st["games"] = {i: g for i, g in st["games"].items() if g["start"] > now.timestamp()}
    save_state(st)
    for g in st["games"].values():
        start = datetime.fromtimestamp(g["start"], timezone.utc)
        if g["key"] not in sports or not now + timedelta(hours=MIN_LEAD_HOURS) <= start <= cutoff:
            continue
        for mkey, saved in g["mk"].items():
            mk = base_market(mkey)
            alt = mkey.endswith("_alternate")
            for bk, outcomes in saved["b"].items():
                DBG["listed"].setdefault(bk, set()).add(mkey)
                for player, side, point, price in outcomes:
                    side = norm_side(side)
                    k = (norm_name(player), mk, side, float(point))
                    price = float(price)
                    if bk in SPORTSBOOKS:
                        cur = sb.setdefault(k, {})
                        cur[bk] = min(price, cur.get(bk, 9999))
                    elif bk in DFS_BOOKS:
                        dfs[bk][k] = {
                            "player": player, "market": nice_market(mk), "side": side,
                            "line": float(point), "dfs_price": price, "alt": alt,
                            "sport": SPORTS[g["key"]], "game": g["game"], "start": start, "at": saved["at"],
                        }

    # 4) match: DFS line that DK/FD price at THRESHOLD or lower
    ladder = {}                               # (name, mkt, side) -> sorted book lines
    for (n_, mk_, sd_, pt_) in sb:
        ladder.setdefault((n_, mk_, sd_), []).append(pt_)
    for v in ladder.values():
        v.sort()

    def book_prices(k):
        """Exact book line if there is one; otherwise the nearest HARDER book line
        (Over: next line up, Under: next line down), so the price shown is a floor."""
        if k in sb:
            return sb[k], None
        pts = ladder.get(k[:3], [])
        if k[2] == "Over":
            harder = [p for p in pts if p > k[3]]
            use = min(harder) if harder else None
        elif k[2] == "Under":
            harder = [p for p in pts if p < k[3]]
            use = max(harder) if harder else None
        else:
            use = None
        if use is None:
            return None, None
        return sb[k[:3] + (use,)], use

    results = {}
    for bk, rows in dfs.items():
        out = []
        for k, r in rows.items():
            q, used = book_prices(k)
            if not q:
                continue
            if REQUIRE_BOTH_BOOKS and not all(b in q for b in SPORTSBOOKS):
                continue
            avg = avg_price(q.values())
            if avg > cut(bk):
                continue
            row = dict(r)
            row["books"] = q
            row["est_from"] = used
            row["deep"] = avg
            row["prob"] = implied(row["deep"])
            other = [o for o in DFS_BOOKS if o != bk]
            row["also"] = [DFS_BOOKS[o] for o in other if k in dfs[o]]
            out.append(row)
        out.sort(key=lambda x: x["deep"])
        results[bk] = out

    # 4b) quick check so an empty list can be explained
    sb_names = {k[0] for k in sb}
    print("\n=== CHECK ===")
    for bk_ in SPORTSBOOKS + list(DFS_BOOKS):
        ms_ = sorted(DBG["listed"].get(bk_, set()))
        print(f"{bk_} listed {len(ms_)} prop markets: {', '.join(ms_[:12])}{' ...' if len(ms_) > 12 else ''}")
    print(f"Sportsbook player lines pulled: {len(sb)}")
    for b_ in SPORTSBOOKS:
        n_ = sum(1 for q_ in sb.values() if b_ in q_)
        print(f"  {BOOK_NAME.get(b_, b_):<14} {n_:>6} lines" + ("   <- nothing came back for this book" if n_ == 0 else ""))
    for bk, rows in dfs.items():
        name = DFS_BOOKS[bk]
        alts = sum(1 for r in rows.values() if r["alt"])
        same = [(avg_price(sb[k].values()), r) for k, r in rows.items() if k in sb]
        near = sum(1 for k in rows if k not in sb and book_prices(k)[0])
        unknown = sorted({r["player"] for k, r in rows.items() if k[0] not in sb_names})
        print(f"\n{name}: {len(rows)} lines pulled ({alts} goblin/alt lines)")
        print(f"  same line also on {BOOKS_TXT}: {len(same)}")
        print(f"  no exact match, priced off nearest harder line: {near}")
        print(f"  average {cut(bk)} or lower: {len(results[bk])}")
        if unknown:
            print(f"  players not found on {BOOKS_TXT} at all ({len(unknown)}): {', '.join(unknown[:8])}"
                  + (" ..." if len(unknown) > 8 else ""))
        if same and not results[bk]:
            same.sort(key=lambda x: x[0])
            print(f"  closest ones (average {BOOKS_TXT} price on a matching line):")
            for p, r in same[:5]:
                print(f"    {fmt_odds(p):>6}  {r['player']} {r['side']} {fmt_line(r['line'])} {r['market']}")

    # 4c) save EVERY app line (matched or not) so odd results can be checked later
    import csv
    sb_lines = {}
    for (n_, mk_, sd_, pt_) in sb:
        sb_lines.setdefault((n_, mk_, sd_), set()).add(pt_)
    with open(os.path.join(OUT, f"all-lines-{HIDDEN}.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["app", "player", "stat", "side", "line", "alt_line", "app_price"]
                   + [BOOK_LABEL.get(b, b) for b in SPORTSBOOKS]
                   + ["average", "priced_off_line", "book_lines_for_this_player_stat"])
        for bk, rows in dfs.items():
            for k, r in sorted(rows.items(), key=lambda kv: (kv[1]["player"], kv[1]["market"], kv[1]["line"])):
                q, used = book_prices(k)
                q = q or {}
                avail = sorted(sb_lines.get(k[:3], set()))
                w.writerow([DFS_BOOKS[bk], r["player"], r["market"], r["side"], fmt_line(r["line"]),
                            "yes" if r["alt"] else "", fmt_odds(r["dfs_price"])]
                           + [fmt_odds(q.get(b)) if b in q else "" for b in SPORTSBOOKS]
                           + [fmt_odds(avg_price(q.values())) if q else "", fmt_line(used) if used is not None else "",
                              " ".join(fmt_line(x) for x in avail)])

    # 5) write reports
    stamp = now_et().strftime("%a %b %d at %I:%M %p").replace(" 0", " ")
    RUN["stamp"] = stamp
    paths = []
    for bk, rows in results.items():
        RUN["counts"][DFS_BOOKS[bk]] = len(rows)
        p = os.path.join(OUT, page_file(DFS_BOOKS[bk]))
        with open(p, "w", encoding="utf-8") as f:
            f.write(build_html(DFS_BOOKS[bk], rows, stamp, cut(bk)))
        paths.append(p)

        print(f"\n--- {DFS_BOOKS[bk]}: {len(rows)} lines averaging {cut(bk)} or lower ---")
        for r in rows[:10]:
            print(f"  {fmt_odds(r['deep']):>6}  {r['player']:<24} {r['side']:<5} "
                  f"{fmt_line(r['line']):<5} {r['market']:<16} {r['sport']}")

    for bk in DFS_BOOKS:
        write_list(bk, results.get(bk, []), stamp)
    # Telegram is off (Cam, Dec 29 2026): scheduled runs never post, and a run started by hand only does if asked to
    if os.environ.get("TELEGRAM") == "1" and not AUTO:
        # people act on these messages, so leave out anything not checked in the last few hours
        write_telegram([r for r in results.get("prizepicks", []) if now.timestamp() - r["at"] <= TG_MAX_AGE_MIN * 60])

    print(f"\nCredits left: {credits_left}")
    if CI:
        write_index()
        return
    print("Opening reports in your browser...")
    for p in paths:
        webbrowser.open("file://" + p)


# ---------- TOP 20 (ready to send) ----------
# ---------- schedule ----------
def night_start(now):
    """A time on the day tonight began: 12:30 am Wednesday is still Tuesday night."""
    return now - timedelta(hours=NIGHT_ENDS)


def on_night(now, hour, minute):
    """That clock time tonight; hours before NIGHT_ENDS fall after midnight."""
    t = night_start(now).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return t + timedelta(days=1) if hour < NIGHT_ENDS else t


def run_window(now):
    first = START_HOUR["weekend" if night_start(now).weekday() >= 5 else "weekday"]
    return on_night(now, first, 0), on_night(now, *LAST_RUN)


def in_window(now):
    first, last = run_window(now)
    return first <= now <= last + timedelta(minutes=20)


def next_wait(now):
    """Seconds until tonight's next half-hour run, or None if there isn't one coming up."""
    first, last = run_window(now)
    half = now.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=30 if now.minute < 30 else 60)
    slot = max(half, first)
    if slot > last or slot - now > timedelta(minutes=31):
        return None
    return int((slot - now).total_seconds()) + 1


# ---------- saved prices ----------
def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            st = json.load(f)
        if st.get("v") == 1:
            return st
    except (OSError, ValueError):
        pass
    return {"v": 1, "spend": {}, "games": {}}


def save_state(st):
    if not STATE_FILE:
        return
    with open(STATE_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(st, f, separators=(",", ":"))
    os.replace(STATE_FILE + ".tmp", STATE_FILE)


def wanted_markets(have, sport_key):
    """Prop markets worth paying for: offered by an app AND a sportsbook."""
    main_only = sport_key.startswith(("basketball_", "americanfootball_"))
    apps = {m for b in DFS_BOOKS for m in have.get(b, ())}
    books = {m for b in SPORTSBOOKS for m in have.get(b, ())}
    out = set()
    for base in {base_market(m) for m in apps} & {base_market(m) for m in books}:
        alt = base + "_alternate"
        if main_only and base not in MAIN_STATS:
            continue
        if not GOBLIN_ONLY:
            out |= {m for m in (base, alt) if m in apps | books}
        elif alt in apps:
            out.add(alt)
            if alt not in books:      # the sportsbooks only have it as a standard line, so that's needed to compare
                out.add(base)
    return sorted(out)


def max_age(sport, start, now, late):
    """How old (minutes) a game's saved prices may get before they are bought again."""
    if sport not in PP_SPORTS:
        return OTHER_SPORTS_MIN
    if start - now <= timedelta(hours=SOON_HOURS):
        return SOON_MIN
    if et_date(start) > et_date(night_start(now)):
        return LATE_MIN if late else OTHER_SPORTS_MIN
    return LATER_MIN


def stale_markets(g, limit, now):
    age = lambda m: (now.timestamp() - g["mk"][m]["at"]) / 60 if m in g["mk"] else float("inf")
    return [m for m in g["list"] if age(m) >= limit]


def refresh_prices(st, games, key, cap=None):
    """Buys the prices that have gone stale, soonest games first, and stores them in st."""
    now = datetime.now(timezone.utc)
    et = now_et()
    today = str(night_start(et).date())
    st["spend"] = {today: st["spend"].get(today, 0)}
    late = et >= on_night(et, *LATE_FROM) - timedelta(minutes=15)
    all_books = ",".join(SPORTSBOOKS + list(DFS_BOOKS))
    limit = float("inf")
    if CI:
        limit = DAILY_CREDITS - st["spend"][today]
        if cap is not None:
            limit = min(limit, cap)
    used, skipped, bought, nearly_out = 0, 0, 0, False

    def room(cost):
        nonlocal nearly_out
        try:
            left = int(float(credits_left))
        except (TypeError, ValueError):
            left = float("inf")
        nearly_out = nearly_out or cost > left
        return used + cost <= limit and cost <= left

    def spend(cost):
        nonlocal used
        used += cost
        st["spend"][today] += cost

    # soonest first, and the sports on the list before the others
    games = sorted(games, key=lambda g: (SPORTS[g[0]] not in PP_SPORTS, g[2]))
    for s, e, t in games:
        sport = SPORTS[s]
        g = st["games"].setdefault(e["id"], {"list": [], "listed": 0, "mk": {}})
        g.update(key=s, game=f"{e['away_team']} @ {e['home_team']}", start=t.timestamp())
        limit_age = max_age(sport, t, now, late)
        due = stale_markets(g, limit_age, now)
        list_age = (now.timestamp() - g["listed"]) / 60
        # look at what's on offer (1 credit) when prices are due, or when nothing was posted last time
        if (due or not g["list"]) and list_age >= (min(limit_age, LATER_MIN) if not g["list"] else LATER_MIN):
            if not room(1):
                skipped += 1
                continue
            info = get(f"/sports/{s}/events/{e['id']}/markets", key, bookmakers=all_books)
            spend(1)
            if info is not None:
                g["list"] = wanted_markets({b["key"]: {m["key"] for m in b.get("markets", []) if is_player_market(m["key"])}
                                            for b in info.get("bookmakers", [])}, s)
                g["listed"] = now.timestamp()
                g["mk"] = {m: v for m, v in g["mk"].items() if m in g["list"]}
            due = stale_markets(g, limit_age, now)
        if not due:
            continue
        if not room(len(due)):
            skipped += 1
            continue
        data = get(f"/sports/{s}/events/{e['id']}/odds", key, bookmakers=all_books, markets=",".join(due), oddsFormat="american")
        if data is None:
            continue
        got = {m: {"at": now.timestamp(), "b": {}} for m in due}     # a prop the app took down is cleared, not kept
        paid = set()
        for b in data.get("bookmakers", []):
            for m in b.get("markets", []):
                paid.add(m["key"])
                if m["key"] in got:
                    got[m["key"]]["b"][b["key"]] = [
                        [o["description"], o["name"], o["point"], o["price"]] for o in m.get("outcomes", [])
                        if o.get("description") and o.get("point") is not None and o.get("price") is not None]
        spend(len(paid))
        g["mk"].update(got)
        bought += 1
        print(f"  {sport}  {g['game']}: {len(due)} prop types")
        save_state(st)
    print(f"\nPriced {bought} of {len(games)} games, {used} credits this run, {st['spend'][today]} today.")
    if skipped:
        why = "Almost out of Odds API credits" if nearly_out else "Credit limit reached"
        RUN["message"] = (f"{why}, so {skipped} game{'s were' if skipped != 1 else ' was'} not refreshed this time. "
                          "Each line shows when it was last checked.")
        print("  " + RUN["message"])


US_TEAM_SPORTS = {"NBA", "WNBA", "NFL", "NHL", "MLB"}


def short_game(game, sport):
    if sport not in US_TEAM_SPORTS:
        return game
    return " @ ".join(t.split(" ")[-1] for t in game.split(" @ "))


def et_time(t):
    try:
        from zoneinfo import ZoneInfo
        t = t.astimezone(ZoneInfo("America/New_York"))
    except Exception:
        pass
    h = t.strftime("%I:%M").lstrip("0")
    return f'{t.strftime("%a")} {h}{"a" if t.hour < 12 else "p"}'


def et_date(t):
    try:
        from zoneinfo import ZoneInfo
        return t.astimezone(ZoneInfo("America/New_York")).date()
    except Exception:
        return t.date()


def pick_top(rows, n, games_n=GAMES_N, per_game=PER_GAME, night=None, sports=None):
    """Lowest average odds first, one line per player + stat + side (their safest line).
    Only games from `sports` (default LIST_SPORTS); night = only games on that Eastern date."""
    sports = sports or LIST_SPORTS
    best = {}
    now = datetime.now(timezone.utc)
    soonest = now + timedelta(hours=MIN_LEAD_HOURS)
    ok = lambda x: (x["start"] >= soonest and x["sport"] in sports
                    and (night is None or et_date(x["start"]) == night))
    for r in sorted((x for x in rows if ok(x)), key=lambda x: x["deep"]):
        k = (norm_name(r["player"]), r["market"], r["side"])
        if k not in best:
            best[k] = r
    out = list(best.values())
    if not games_n:
        return out if n is None else out[:n]
    # group by game; pick the GAMES_N games whose PER_GAME safest picks are strongest, list them by start time
    by_game = {}
    for r in out:
        by_game.setdefault(r["game"], []).append(r)
    full = [g for g in by_game.values() if len(g) >= per_game]
    short = [g for g in by_game.values() if len(g) < per_game]
    score = lambda g: sum(x["prob"] for x in g[:per_game]) / min(len(g), per_game)
    chosen = sorted(full, key=lambda g: -score(g))[:games_n]
    if len(chosen) < games_n:
        chosen += sorted(short, key=lambda g: -score(g))[:games_n - len(chosen)]
    chosen.sort(key=lambda g: g[0]["start"])
    return [x for g in chosen for x in g[:per_game]]


def to_items(top):
    return [{
        "n": i, "player": r["player"], "side": "MORE" if r["side"] in ("Over", "Yes") else "LESS",
        "line": fmt_line(r["line"]), "stat": r["market"], "goblin": bool(r["alt"]),
        "sport": r["sport"], "game": short_game(r["game"], r["sport"]), "when": et_time(r["start"]),
        "odds": fmt_odds(r["deep"]), "pct": f'{round(r["prob"] * 100)}%',
        "checked": et_time(datetime.fromtimestamp(r["at"], timezone.utc)),
    } for i, r in enumerate(top, 1)]


# list files per app: PrizePicks keeps top20.*, Pick6 lives at an unlisted address
LIST_BASE = {"prizepicks": "top20", "pick6": f"pick6-list-{HIDDEN}"}
LIST_BACK = {"prizepicks": ("lowest_odds_PrizePicks.html", "Full PrizePicks report"),
             "pick6": (f"pick6-{HIDDEN}.html", "Full Pick6 report")}


def write_list(bk, rows, stamp):
    """Today + tomorrow, the PER_GAME lowest-odds picks per game.
    PrizePicks: every PP_SPORTS game. Other apps: the best GAMES_N games from LIST_SPORTS."""
    app = DFS_BOOKS[bk]
    base = LIST_BASE.get(bk, f"list-{bk}")
    all_games = bk == "prizepicks"
    sports = PP_SPORTS if all_games else LIST_SPORTS
    items = to_items(pick_top(rows, TOP_N, games_n=len(rows) if all_games else GAMES_N, sports=sports))
    RUN.setdefault("lists", {})[app] = len(items)
    if bk == "prizepicks":
        RUN["top"] = len(items)
    day = now_et().strftime("%a %b %d").replace(" 0", " ")
    ngames = len({it["game"] for it in items})
    sp = "/".join(sorted(sports))
    title = (f"{app} {sp}: {PER_GAME} picks from {ngames} game{'s' if ngames != 1 else ''}" if items else f"{app} {sp}: no picks right now")
    if all_games and items:
        title = f"{app} {sp}: {ngames} game{'s' if ngames != 1 else ''}"   # short, so it fits the image
    foot = f"Odds = average of {len(SPORTSBOOKS)} major sportsbooks. G = goblin line."
    rows_txt = [f'{it["n"]}. {it["player"]} {it["side"]} {it["line"]} {it["stat"]}'
                f'{" (G)" if it["goblin"] else ""} | {it["game"]} {it["when"]} | {it["odds"]} ({it["pct"]})' for it in items]
    head = f"{title}\n{day}, {sp} games not started yet, through tomorrow night"
    text = "\n".join([head, ""] + rows_txt + ["", foot])
    with open(os.path.join(OUT, f"{base}.txt"), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    has_img = bool(items) and draw_top_png(items if all_games else items[:IMG_N], title, day, foot, os.path.join(OUT, f"{base}.png"))
    if bk == "prizepicks":
        with open(os.path.join(OUT, "top.json"), "w", encoding="utf-8") as f:
            json.dump({"day": day, "items": items}, f)
    back, back_txt = LIST_BACK.get(bk, ("index.html", "Home"))
    empty = ('<tr><td></td><td>No lines at the cutoff for these games yet. '
             f'{html.escape(app)} may not have posted them.</td><td></td><td></td></tr>')
    page = (TOP_TEMPLATE.replace("__TITLE__", html.escape(title))
            .replace("__APP__", html.escape(app))
            .replace("__BACK__", back).replace("__BACKTXT__", html.escape(back_txt))
            .replace("__DAY__", html.escape(f"{day} · updated {stamp} Eastern"))
            .replace("__SAVE__", f'<a class="btn alt" href="{base}.png?v={int(time.time())}" download="{base.split("-")[0]}.png">Save as image</a>' if has_img else "")
            .replace("__TEXT__", json.dumps(text).replace("</", "<\\/"))
            .replace("__ROWS__", "".join(
                f'<tr><td>{it["n"]}</td><td><b>{html.escape(it["player"])}</b><small>{html.escape(it["game"])} · {html.escape(it["when"])} · checked {html.escape(it["checked"])}</small></td>'
                f'<td class="p"><span class="s {it["side"].lower()}">{it["side"]} {html.escape(it["line"])}</span>{" <i>G</i>" if it["goblin"] else ""}<small>{html.escape(it["stat"])}</small></td>'
                f'<td class="o">{html.escape(it["odds"])}<small>{it["pct"]}</small></td></tr>' for it in items) or empty))
    with open(os.path.join(OUT, f"{base}.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"  {app} list: {len(items)} picks from {ngames} games -> {base}.html")


def write_telegram(rows):
    """Telegram: PrizePicks NBA only, the best TG_PER_GAME picks from each game of the next NBA night."""
    soonest = datetime.now(timezone.utc) + timedelta(hours=MIN_LEAD_HOURS)
    nights = sorted({et_date(r["start"]) for r in rows if r["sport"] in LIST_SPORTS and r["start"] >= soonest})
    if not nights:
        print("  Telegram: no NBA picks for tonight or tomorrow, nothing posted.")
        return
    # need at least TG_MIN_PICKS picks; if tonight has fewer, use the next NBA day instead
    night, items = None, []
    for n_ in nights:
        its = to_items(pick_top(rows, None, TG_MAX_GAMES, TG_PER_GAME, night=n_))
        print(f"  Telegram: {n_} has {len(its)} pick(s)")
        if len(its) >= TG_MIN_PICKS:
            night, items = n_, its
            break
    # one-off override: a .tgforce file holding today's Eastern date sends whatever NBA picks exist (tonight + tomorrow)
    force = False
    try:
        with open(os.path.join(HERE, ".tgforce")) as f:
            force = f.read().strip() == str(et_date(datetime.now(timezone.utc)))
    except OSError:
        pass
    if not items and force:
        for n_ in nights[:2]:
            items += to_items(pick_top(rows, None, TG_MAX_GAMES, TG_PER_GAME, night=n_))
        for i, it in enumerate(items, 1):
            it["n"] = i
        if items:
            ng = len({it['game'] for it in items})
            day = " + ".join(n_.strftime("%a %b %d").replace(" 0", " ") for n_ in nights[:2]) + " NBA"
            title = f"NBA tonight + tomorrow: {len(items)} picks from {ng} game{'s' if ng != 1 else ''}"
            print("  Telegram: sending anyway (one-off override)")
    if not items:
        print(f"  Telegram: no NBA day has {TG_MIN_PICKS}+ picks yet, nothing posted.")
        return
    if not force or night is not None:
        day = f'{night.strftime("%a %b %d").replace(" 0", " ")} NBA'
        ng = len({it['game'] for it in items})
        when = "tonight" if night == et_date(datetime.now(timezone.utc)) else night.strftime("%A")
        title = f"NBA {when}: top {TG_PER_GAME} from {ng} game{'s' if ng != 1 else ''}"
    img = os.path.join(OUT, "tg.png")
    ok = draw_top_png(items, title, day, f"Odds = average of {len(SPORTSBOOKS)} major sportsbooks. G = goblin line.", img)
    with open(os.path.join(OUT, "tg.json"), "w", encoding="utf-8") as f:
        json.dump({"day": day, "title": title, "items": items}, f)
    RUN["tg"] = len(items)
    print(f"  Telegram list: {len(items)} picks, {day}")
    if CI:
        send_telegram(items, day, img if ok else None, title)


PAGE_URL = "https://colombianminer.github.io/lowest-odds/top20.html"


def fetch_retry(req, tries=4):
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=30, context=SSL_CTX) as r:
                return r.read().decode()
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429:
                return e.read().decode()
            if i == tries - 1:
                raise
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if i == tries - 1:
                raise
        time.sleep(3 * (i + 1))


def tg_call(token, method, data=None):
    url = f"https://api.telegram.org/bot{token}/{method}"
    body = urllib.parse.urlencode(data).encode() if data else None
    return json.loads(fetch_retry(urllib.request.Request(url, data=body)))


SPORT_ICON = {"NBA": "🏀", "WNBA": "🏀", "NCAAB": "🏀", "NFL": "🏈", "NCAAF": "🏈", "NHL": "🏒", "MLB": "⚾"}
STAT_SHORT = {"Points": "Pts", "Rebounds": "Reb", "Assists": "Ast", "Threes": "3PM", "Blocks": "Blk", "Steals": "Stl",
              "Turnovers": "TO", "Passing Yards": "Pass Yds", "Rushing Yards": "Rush Yds", "Receiving Yards": "Rec Yds",
              "Receptions": "Rec", "Shots on Goal": "SOG", "Shots on Target": "Shots on Tgt"}


def tg_messages(items, day, title=None):
    """Clean Telegram posts: a header, then two short lines per pick, split to fit Telegram's size limit."""
    esc = html.escape
    cut = fmt_odds(APP_THRESHOLD.get("prizepicks", THRESHOLD))
    ng = len({it["game"] for it in items})
    head = (f"<b>{esc(title or f'PrizePicks: {PER_GAME} picks from {ng} games')}</b>\n"
            f"{esc(day)} · every pick {esc(cut)} or better\n"
            f"<i>Lowest odds first. Games not started yet.</i>")
    blocks = []
    for it in items:
        icon = SPORT_ICON.get(it["sport"], "⚽")
        stat = STAT_SHORT.get(it["stat"], it["stat"])
        side = "More" if it["side"] == "MORE" else "Less"
        blocks.append(f'<b>{it["n"]}. {esc(it["player"])}</b>  {side} {esc(it["line"])} {esc(stat)}'
                      f'{"  🟢 goblin" if it["goblin"] else ""}\n'
                      f'      <code>{esc(it["odds"])}</code> · {esc(it["pct"])} · {icon} {esc(it["game"])} {esc(it["when"])}')
    foot = (f'<i>Odds = average of {len(SPORTSBOOKS)} major sportsbooks.</i>\n'
            f'<a href="{PAGE_URL}?v={int(time.time())}">Open the full list</a>')
    msgs, cur = [], head
    for b in blocks:
        if len(cur) + len(b) + 2 > 3800:
            msgs.append(cur)
            cur = b
        else:
            cur += "\n\n" + b
    if len(cur) + len(foot) + 2 > 3800:
        msgs.append(cur)
        cur = foot
    else:
        cur += "\n\n" + foot
    msgs.append(cur)
    return msgs


def tg_photo(token, chat, path, caption):
    """sendPhoto needs a file upload (multipart form)."""
    bnd = "----lo" + str(int(time.time() * 1000))
    parts = []
    for k, v in (("chat_id", chat), ("caption", caption), ("parse_mode", "HTML")):
        parts.append(f'--{bnd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    with open(path, "rb") as f:
        img = f.read()
    parts.append(f'--{bnd}\r\nContent-Disposition: form-data; name="photo"; filename="picks.png"\r\nContent-Type: image/png\r\n\r\n'.encode() + img + b"\r\n")
    parts.append(f"--{bnd}--\r\n".encode())
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=b"".join(parts),
                                 headers={"Content-Type": f"multipart/form-data; boundary={bnd}"})
    return json.loads(fetch_retry(req))


def send_telegram(items, day, img=None, title=None):
    """Post the list to Cam's Telegram channel. Needs the TELEGRAM_BOT_TOKEN secret; the channel id comes from
    TELEGRAM_CHAT_ID, or is found from the bot's recent updates (post anything in the channel first)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not items:
        return
    try:
        if not chat:
            me = tg_call(token, "getMe").get("result", {})
            hook = tg_call(token, "getWebhookInfo").get("result", {}).get("url")
            ups = tg_call(token, "getUpdates", {"allowed_updates": '["message","channel_post","edited_channel_post","my_chat_member"]'}).get("result", [])
            for u in reversed(ups):
                for k in ("channel_post", "edited_channel_post", "my_chat_member", "message"):
                    c = (u.get(k) or {}).get("chat") or {}
                    if c.get("type") == "channel":
                        chat = str(c["id"])
                        print(f"  Telegram: found channel \"{c.get('title', '')}\" (id {chat}).")
                        break
                if chat:
                    break
            if not chat:
                kinds = sorted({k for u in ups for k in u if k != "update_id"})
                print(f"  Telegram: bot @{me.get('username', '?')} sees {len(ups)} recent update(s) {kinds}"
                      f"{'; it has a webhook set, so updates go elsewhere' if hook else ''}.")
                print("  Telegram: no channel found. Make sure the bot is an admin of the channel, post a new message there, then run again.")
                return
        msgs = tg_messages(items, day, title)
        if img and os.path.exists(img):
            # the image is the post; the text list is only a backup if the image can't be sent
            ng = len({it["game"] for it in items})
            label = html.escape(title or f"PrizePicks: {PER_GAME} picks from {ng} games")
            cap = (f"<b>{label}</b> · {html.escape(day)}\n"
                   f'<a href="{PAGE_URL}?v={int(time.time())}">Full list</a>')
            r = tg_photo(token, chat, img, cap)
            if r.get("ok"):
                print("  Telegram: posted the image.")
                return
            print(f"  Telegram: image failed ({r.get('description', 'unknown error')}), sending the text list instead.")
        for m in msgs:
            r = tg_call(token, "sendMessage", {"chat_id": chat, "text": m, "parse_mode": "HTML", "disable_web_page_preview": "true"})
            if not r.get("ok"):
                print(f"  Telegram: send failed ({r.get('description', 'unknown error')}).")
                return
            time.sleep(1)
        print(f"  Telegram: posted the list in {len(msgs)} message(s).")
    except Exception as e:
        print(f"  Telegram: could not post ({type(e).__name__}: {str(e).replace(token, '***')[:200]}).")


def draw_top_png(items, title, day, foot, path):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("  (Pillow not installed, so no Top 20 image this time)")
        return False
    fd = os.path.join(HERE, "fonts")
    def font(name, size):
        try:
            return ImageFont.truetype(os.path.join(fd, name), size)
        except OSError:
            return ImageFont.load_default(size)
    F_T, F_B = font("BarlowCondensed-Bold.ttf", 64), font("BarlowCondensed-Bold.ttf", 34)
    F_S, F_R = font("Barlow-SemiBold.ttf", 28), font("Barlow-Regular.ttf", 22)
    PAPER, SURF, INK, MUTED, RULE = "#F2F4F1", "#FFFFFF", "#13221B", "#5E6E66", "#D9E0DB"
    TURF, AMBER, AMBER_SOFT = "#1D6B48", "#8F5D00", "#F4EAD3"
    W, PAD, ROW, HEAD = 1080, 44, 78, 176
    GH = 54  # game header height
    groups = [i for i, it in enumerate(items) if i == 0 or it["game"] != items[i - 1]["game"]] if GAMES_N else []
    H = HEAD + ROW * len(items) + GH * len(groups) + 96
    im = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, W, 10], fill=TURF)
    d.text((PAD, 40), title, font=F_T, fill=INK)
    d.text((PAD, 112), day, font=F_R, fill=MUTED)
    d.text((W - PAD, 128), "ODDS   HIT %", font=F_R, fill=MUTED, anchor="rs")
    y = HEAD
    d.rounded_rectangle([PAD - 16, y - 6, W - PAD + 16, y + ROW * len(items) + GH * len(groups) + 6], radius=18, fill=SURF, outline=RULE)
    def fit(txt, f, width):
        while d.textlength(txt, font=f) > width and len(txt) > 4:
            txt = txt[:-2].rstrip() + "…" if not txt.endswith("…") else txt[:-2].rstrip() + "…"
        return txt
    top = y - ROW
    for i, it in enumerate(items):
        top += ROW
        if i in groups:
            if i:
                d.line([PAD - 16, top, W - PAD + 16, top], fill=RULE, width=2)
            d.rectangle([PAD - 15, top + 1, W - PAD + 15, top + GH - 1], fill=PAPER)
            d.text((PAD + 6, top + GH / 2), fit(f'{it["game"]}', F_S, 700), font=F_S, fill=INK, anchor="lm")
            d.text((W - PAD, top + GH / 2), it["when"], font=F_R, fill=MUTED, anchor="rm")
            top += GH
        elif i:
            d.line([PAD, top, W - PAD, top], fill=RULE, width=1)
        d.text((PAD + 22, top + ROW / 2), str(it["n"]), font=F_B, fill=MUTED, anchor="mm")
        x = PAD + 58
        if groups:
            d.text((x, top + ROW / 2), fit(it["player"], F_S, 380), font=F_S, fill=INK, anchor="lm")
        else:
            d.text((x, top + 12), fit(it["player"], F_S, 380), font=F_S, fill=INK)
            d.text((x, top + 46), fit(f'{it["game"]} · {it["when"]}', F_R, 380), font=F_R, fill=MUTED)
        px = 512
        pick = f'{it["side"]} {it["line"]}'
        d.text((px, top + 12), pick, font=F_S, fill=TURF if it["side"] == "MORE" else AMBER)
        stat = fit(it["stat"], F_R, 250)
        d.text((px, top + 46), stat, font=F_R, fill=INK)
        if it["goblin"]:
            gx = px + d.textlength(pick, font=F_S) + 10
            d.rounded_rectangle([gx, top + 17, gx + 26, top + 43], radius=6, fill=AMBER_SOFT)
            d.text((gx + 13, top + 30), "G", font=F_R, fill=AMBER, anchor="mm")
        d.text((W - PAD - 92, top + ROW / 2), it["odds"], font=F_B, fill=INK, anchor="rm")
        d.text((W - PAD, top + ROW / 2), it["pct"], font=F_S, fill=TURF, anchor="rm")
    d.text((PAD, H - 52), foot, font=F_R, fill=MUTED)
    im.save(path, optimize=True)
    return True


TOP_TEMPLATE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>__APP__ list</title>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;600&family=Barlow+Condensed:wght@700&display=swap" rel="stylesheet">
<style>
:root{--paper:#F2F4F1;--surface:#FFFFFF;--ink:#13221B;--muted:#5E6E66;--rule:#D9E0DB;--turf:#1D6B48;--amber:#8F5D00;--amber-soft:#F4EAD3}
@media (prefers-color-scheme: dark){:root{--paper:#101814;--surface:#16211C;--ink:#E4ECE7;--muted:#93A49B;--rule:#26352E;--turf:#4FBF8A;--amber:#E2B45A;--amber-soft:#3A2F17}}
body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.4 Barlow,system-ui,sans-serif}
main{max-width:640px;margin:0 auto;padding:24px 16px 40px}
a.back{color:var(--muted);text-decoration:none;font-size:15px}
h1{font:700 40px/1 "Barlow Condensed",sans-serif;margin:10px 0 4px}
.day{color:var(--muted);margin:0 0 16px}
.acts{display:flex;gap:10px;flex-wrap:wrap;margin:0 0 16px}
.btn{font:600 16px Barlow,sans-serif;background:var(--turf);color:#fff;border:0;border-radius:10px;padding:12px 18px;
  text-decoration:none;cursor:pointer;min-height:46px;display:inline-flex;align-items:center}
.btn.alt{background:var(--surface);color:var(--ink);border:1px solid var(--rule)}
img{width:100%;height:auto;border-radius:12px;border:1px solid var(--rule);display:block;margin-bottom:20px}
table{width:100%;border-collapse:separate;border-spacing:0;background:var(--surface);border:1px solid var(--rule);border-radius:12px;overflow:hidden;font-size:17px}
td{padding:12px 8px;border-top:1px solid var(--rule);vertical-align:middle}
tr:first-child td{border-top:0}
td:first-child{color:var(--muted);width:22px;text-align:right;font-weight:600}
td b{display:block;line-height:1.2}
td small{display:block;color:var(--muted);font-size:14px;margin-top:2px}
td.p{line-height:1.25}
td.p .s{font-weight:600}
td.p .s.more{color:var(--turf)} td.p .s.less{color:var(--amber)}
td.o{font-size:19px}
.note{color:var(--muted);font-size:14px;margin:10px 2px 16px}
td i{font-style:normal;font-size:12px;font-weight:600;color:var(--amber);background:var(--amber-soft);border-radius:4px;padding:1px 5px}
td.o{text-align:right;font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}
.toast{color:var(--turf);font-weight:600;min-height:22px}
.btn:focus-visible,a:focus-visible{outline:2px solid var(--turf);outline-offset:2px}
</style></head><body><main>
<a class="back" href="__BACK__">‹ __BACKTXT__</a>
<h1>__TITLE__</h1><p class="day">__DAY__</p>
<table>__ROWS__</table>
<p class="note">Odds = average of the major sportsbooks. G = goblin line.</p>
<div class="acts"><button class="btn" id="copy" type="button">Copy as text</button>__SAVE__</div>
<p class="toast" id="toast" aria-live="polite"></p>
</main><script>
const TEXT = __TEXT__;
document.getElementById('copy').onclick = async () => {
  const t = document.getElementById('toast');
  try { await navigator.clipboard.writeText(TEXT); t.textContent = 'Copied. Paste it anywhere.'; }
  catch (e) {
    const a = document.createElement('textarea'); a.value = TEXT; document.body.appendChild(a); a.select();
    try { document.execCommand('copy'); t.textContent = 'Copied. Paste it anywhere.'; } catch (e2) { t.textContent = 'Could not copy on this phone.'; }
    a.remove();
  }
};
</script></body></html>"""


# ---------- HTML ----------
def build_html(app, rows, stamp, threshold):
    """Writes one self-contained report page. Rows go in as JSON and the page draws itself."""
    other_app = [v for v in DFS_BOOKS.values() if v != app]
    data = []
    for r in rows:
        data.append({
            "player": r["player"],
            "market": r["market"],
            "side": "MORE" if r["side"] in ("Over", "Yes") else "LESS",
            "line": fmt_line(r["line"]),
            "alt": bool(r["alt"]),
            "est": fmt_line(r["est_from"]) if r.get("est_from") is not None else None,
            "also": r.get("also") or [],
            "sport": r["sport"],
            "game": r["game"],
            "t": int(r["start"].timestamp()),
            "at": int(r["at"]),
            "books": {BOOK_LABEL.get(b, b): round(p) for b, p in r["books"].items()},
            "avg": round(r["deep"]),
            "prob": round(r["prob"], 4),
        })
    payload = json.dumps({
        "app": app,
        "other": other_app,
        "threshold": threshold,
        "stamp": stamp,
        "window": RUN.get("window", "today and tomorrow"),
        "books": [BOOK_LABEL.get(b, b) for b in SPORTSBOOKS],
        "bookNames": {BOOK_LABEL.get(b, b): BOOK_NAME.get(b, b) for b in SPORTSBOOKS},
        "rows": data,
    }, ensure_ascii=True).replace("</", "<\\/")
    return (PAGE_TEMPLATE
            .replace("__TITLE__", html.escape(f"{app} locks"))
            .replace("__DATA__", payload))


PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow:wght@400;500;600;700&family=Barlow+Condensed:wght@500;600;700&display=swap" rel="stylesheet">
<style>
:root{
  --paper:#F2F4F1; --surface:#FFFFFF; --ink:#13221B; --muted:#5E6E66; --rule:#D9E0DB;
  --turf:#1D6B48; --turf-ink:#FFFFFF; --plum:#7A3D66; --amber:#8F5D00; --amber-soft:#F4EAD3;
  --sky:#1F5E86; --sky-soft:#DDEAF3; --focus:#1F5E86; --row-hover:#F6F8F6; --shade-base:#FFFFFF;
}
@media (prefers-color-scheme: dark){
  :root{
    --paper:#101814; --surface:#16211C; --ink:#E4ECE7; --muted:#93A49B; --rule:#26352E;
    --turf:#4FBF8A; --turf-ink:#0D1A13; --plum:#D9A2CB; --amber:#E2B45A; --amber-soft:#3A2F17;
    --sky:#7DB8DD; --sky-soft:#1B2D3A; --focus:#7DB8DD; --row-hover:#1A2722; --shade-base:#16211C;
  }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);
  font:15px/1.45 Barlow,system-ui,-apple-system,Segoe UI,sans-serif;font-variant-numeric:tabular-nums}
.wrap{max-width:1320px;margin:0 auto;padding:28px 20px 120px}
header{display:flex;flex-wrap:wrap;align-items:flex-end;justify-content:space-between;gap:12px 32px;margin-bottom:20px}
h1{font:700 52px/0.95 "Barlow Condensed",Barlow,sans-serif;margin:0;letter-spacing:-0.5px}
h1 span{display:block;font-weight:500;font-size:22px;color:var(--muted);letter-spacing:0;margin-top:6px}
.summary{max-width:46ch;color:var(--muted);margin:0}
.summary b{color:var(--ink);font-weight:600}

.controls{position:sticky;top:0;z-index:5;background:var(--paper);padding:12px 0;
  display:flex;flex-wrap:wrap;gap:10px 14px;align-items:center;border-bottom:1px solid var(--rule)}
.controls input[type=search],.controls select{font:inherit;color:var(--ink);background:var(--surface);
  border:1px solid var(--rule);border-radius:8px;padding:8px 10px;min-height:38px}
.controls input[type=search]{width:220px}
.controls select{max-width:100%}
.dd{position:relative}
.dd summary{list-style:none;cursor:pointer;font:inherit;color:var(--ink);background:var(--surface);border:1px solid var(--rule);
  border-radius:8px;padding:8px 30px 8px 10px;min-height:38px;display:flex;align-items:center;white-space:nowrap;position:relative}
.dd summary::-webkit-details-marker{display:none}
.dd summary::after{content:"";position:absolute;right:11px;top:50%;width:7px;height:7px;border-right:2px solid var(--muted);
  border-bottom:2px solid var(--muted);transform:translateY(-70%) rotate(45deg)}
.dd summary.on{border-color:var(--ink);font-weight:600}
#gamesdd .panel{min-width:360px}
.dd .panel{position:absolute;top:calc(100% + 6px);left:0;z-index:20;background:var(--surface);border:1px solid var(--rule);
  border-radius:10px;padding:8px;min-width:270px;max-width:calc(100vw - 32px);max-height:60vh;overflow:auto;box-shadow:0 10px 28px rgba(0,0,0,.18)}
.controls .panel label{color:var(--ink);font-size:15px;padding:7px 6px;border-radius:6px;cursor:pointer}
.controls .panel label:hover{background:var(--row-hover)}
.panel label input{width:18px;height:18px;accent-color:var(--turf);flex:none}
.panel label .n{margin-left:auto;color:var(--muted);font-size:13px;padding-left:12px}
.panel .ph{font-size:12px;font-weight:600;color:var(--muted);text-transform:uppercase;letter-spacing:.04em;margin:8px 6px 2px}
.panel .acts{display:flex;gap:8px;padding:2px 2px 6px;border-bottom:1px solid var(--rule);margin-bottom:4px}
.panel .acts button{font:600 13px Barlow,sans-serif;color:var(--ink);background:transparent;border:1px solid var(--rule);
  border-radius:999px;padding:5px 12px;cursor:pointer;min-height:32px}
.controls label{display:flex;align-items:center;gap:6px;color:var(--muted);font-size:14px}
.controls .group{display:flex;gap:6px;flex-wrap:wrap}
.chip{font:600 14px Barlow,sans-serif;color:var(--ink);background:var(--surface);border:1px solid var(--rule);
  border-radius:999px;padding:6px 14px;cursor:pointer;min-height:34px}
.chip[aria-pressed=true]{background:var(--ink);color:var(--paper);border-color:var(--ink)}
.count{margin-left:auto;color:var(--muted);font-size:14px}

.tablewrap{overflow-x:auto;margin-top:14px;background:var(--surface);border:1px solid var(--rule);border-radius:12px}
table{border-collapse:collapse;width:100%;min-width:1080px}
th{font:600 13px Barlow,sans-serif;color:var(--muted);text-align:left;padding:10px 10px;border-bottom:1px solid var(--rule);
  white-space:nowrap;background:var(--surface);position:sticky;top:0}
th.book,td.book{text-align:center;width:64px}
td{padding:10px;border-top:1px solid var(--rule);vertical-align:middle}
tbody tr.line:hover{background:var(--row-hover)}
tr.gamehead td{background:var(--paper);font:600 15px Barlow,sans-serif;padding:14px 10px 8px;border-top:2px solid var(--rule)}
tr.gamehead .when{font:700 18px "Barlow Condensed",sans-serif;margin-right:10px}
tr.gamehead .n{color:var(--muted);font-weight:500;margin-left:8px}

td.pick{width:36px;text-align:center}
td.pick input{width:18px;height:18px;accent-color:var(--turf);cursor:pointer}
td.chance{width:136px;min-width:136px;padding:0}
.heat{display:flex;flex-direction:column;justify-content:center;height:100%;min-height:60px;padding:8px 12px;color:var(--ink)}
.heat .pct{font:700 26px/1 "Barlow Condensed",sans-serif}
.heat .avg{font-size:12px;margin-top:4px;opacity:.9;line-height:1.25}
.heat .avg span{display:block}
.heat.hot{color:var(--turf-ink)}
.player{min-width:180px}
.player b{font-weight:600;font-size:16px}
.player .game{display:block;color:var(--muted);font-size:13px}
table.grouped .player .game{display:none}
.what{white-space:nowrap}
.side{font:700 13px Barlow,sans-serif;padding:2px 8px;border-radius:6px;margin-right:6px;display:inline-block}
.side.MORE{background:color-mix(in oklab,var(--turf) 16%,var(--surface));color:var(--turf)}
.side.LESS{background:color-mix(in oklab,var(--plum) 16%,var(--surface));color:var(--plum)}
.what .ln{font:700 19px "Barlow Condensed",sans-serif;margin-right:4px}
.tags{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px}
.tag{font-size:12px;font-weight:600;border-radius:5px;padding:1px 7px}
.tag.alt{background:var(--amber-soft);color:var(--amber)}
.tag.est{background:var(--sky-soft);color:var(--sky)}
.tag.also{border:1px solid var(--rule);color:var(--muted)}
td.book{font:600 15px "Barlow Condensed",sans-serif;padding:6px 4px}
td.book .cell{border-radius:6px;padding:6px 2px}
td.book .none{color:var(--rule)}
td.start{white-space:nowrap;color:var(--muted);font-size:14px}

.empty{padding:48px 20px;text-align:center;color:var(--muted)}
.empty b{display:block;color:var(--ink);font-size:18px;margin-bottom:6px}
.notes{color:var(--muted);font-size:13px;max-width:78ch;margin-top:16px}
.notes p{margin:6px 0}

.tray{position:fixed;left:0;right:0;bottom:0;z-index:10;background:var(--ink);color:var(--paper);
  transform:translateY(110%);transition:transform .2s ease}
.tray.open{transform:none}
.tray .in{max-width:1320px;margin:0 auto;padding:14px 20px;display:flex;flex-wrap:wrap;gap:8px 28px;align-items:center}
.tray .legs{flex:1 1 420px;font-size:14px}
.tray .legs div{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.tray .big{font:700 30px/1 "Barlow Condensed",sans-serif}
.tray .lbl{font-size:12px;opacity:.75}
.tray .warn{color:#F2C46A;font-size:13px;font-weight:600}
.tray button{font:600 14px Barlow,sans-serif;background:transparent;color:var(--paper);border:1px solid currentColor;
  border-radius:8px;padding:7px 12px;cursor:pointer}

:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
@media (prefers-reduced-motion: reduce){.tray{transition:none}}
@media (max-width:640px){
  h1{font-size:40px}
  .controls input[type=search]{width:100%}
  .count{margin-left:0}
}
</style></head>
<body>
<div class="wrap">
  <header>
    <h1 id="title"></h1>
    <p class="summary" id="summary"></p>
  </header>

  <div class="controls" role="region" aria-label="Filters">
    <input type="search" id="q" placeholder="Search player" aria-label="Search player">
    <div class="group" id="sports"></div>
    <details class="dd" id="gamesdd"><summary></summary><div class="panel" role="group" aria-label="Games"></div></details>
    <details class="dd" id="typesdd"><summary></summary><div class="panel" role="group" aria-label="Line type"></div></details>
    <select id="minbooks" aria-label="Books carrying the line"></select>
    <label><input type="checkbox" id="exact"> Exact matches only</label>
    <select id="sort" aria-label="Sort">
      <option value="odds">Strongest first</option>
      <option value="time">By game time</option>
      <option value="books">Most books agree</option>
      <option value="player">Player A–Z</option>
    </select>
    <span class="count" id="count" aria-live="polite"></span>
  </div>

  <div class="tablewrap">
    <table>
      <thead><tr id="headrow"></tr></thead>
      <tbody id="tb"></tbody>
    </table>
    <div class="empty" id="empty" hidden></div>
  </div>

  <div class="notes" id="notes"></div>
</div>

<div class="tray" id="tray" aria-live="polite">
  <div class="in">
    <div class="legs" id="legs"></div>
    <div><div class="big" id="both"></div><div class="lbl">chance they all hit</div></div>
    <div><div class="big" id="fair"></div><div class="lbl">break-even payout</div></div>
    <div class="warn" id="warn"></div>
    <button type="button" id="clear">Clear picks</button>
  </div>
</div>

<script id="data" type="application/json">__DATA__</script>
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const rows = D.rows.map((r, i) => Object.assign({id: i, nbooks: Object.keys(r.books).length}, r));
const picked = new Set();
let sport = 'ALL';

const fmtOdds = p => p > 0 ? '+' + p : '−' + Math.abs(p);
const pct = p => (p * 100).toFixed(1) + '%';
const implied = o => o < 0 ? -o / (-o + 100) : 100 / (o + 100);
const when = t => new Date(t * 1000).toLocaleString([], {weekday: 'short', hour: 'numeric', minute: '2-digit'});
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

// heat: 70% chance = no tint, 95% = full turf
function heat(p) {
  const k = Math.max(0, Math.min(1, (p - 0.70) / 0.25));
  return {mix: Math.round(8 + k * 82), hot: k > 0.55};
}

// header + summary
document.getElementById('title').innerHTML = esc(D.app) + ' locks<span>Lines the sportsbooks price at ' +
  fmtOdds(D.threshold) + ' or better</span>';
const thrPct = pct(implied(D.threshold));
document.getElementById('summary').innerHTML = '<b>' + rows.length + ' lines</b> where the average of ' +
  D.books.length + ' sportsbooks is ' + fmtOdds(D.threshold) + ' or better (about ' + thrPct +
  ' to hit). Games ' + esc(D.window) + ', updated ' + esc(D.stamp) + '.';

// controls
const sports = [...new Set(rows.map(r => r.sport))].sort();
const sportsEl = document.getElementById('sports');
if (sports.length > 1) {
  ['ALL', ...sports].forEach(s => {
    const b = document.createElement('button');
    b.className = 'chip'; b.type = 'button'; b.textContent = s === 'ALL' ? 'All sports' : s;
    b.setAttribute('aria-pressed', s === sport);
    b.onclick = () => { sport = s; sportsEl.querySelectorAll('.chip').forEach(x => x.setAttribute('aria-pressed', x === b)); draw(); };
    sportsEl.appendChild(b);
  });
}
// multi-pick dropdowns: games, and line type (standard/goblin + stat)
const selGames = new Set(), selStats = new Set(), selKinds = new Set();
const countBy = f => rows.reduce((m, r) => (m[f(r)] = (m[f(r)] || 0) + 1, m), {});
const games = [...new Map(rows.map(r => [r.game, r.t])).entries()].sort((a, b) => a[1] - b[1]);
const gameN = countBy(r => r.game), statN = countBy(r => r.market), kindN = countBy(r => r.alt ? 'alt' : 'std');
const stats = Object.keys(statN).sort((a, b) => statN[b] - statN[a] || a.localeCompare(b));
const short = g => g.split(' @ ').map(t => t.split(' ').pop()).join(' @ ');
function opt(set, val, label, n) {
  return '<label><input type="checkbox" data-v="' + esc(val) + '"' + (set.has(val) ? ' checked' : '') + '>' +
    esc(label) + '<span class="n">' + n + '</span></label>';
}
function wire(dd, sets, label) {
  const panel = dd.querySelector('.panel'), sum = dd.querySelector('summary');
  const update = () => { const t = label(); sum.textContent = t[0]; sum.classList.toggle('on', t[1]); };
  panel.addEventListener('change', e => {
    const set = sets[e.target.closest('[data-set]').dataset.set], v = e.target.dataset.v;
    e.target.checked ? set.add(v) : set.delete(v); update(); draw();
  });
  panel.querySelector('[data-act=all]').onclick = () => {
    Object.values(sets).forEach(s => s.clear()); panel.querySelectorAll('input').forEach(i => i.checked = false); update(); draw();
  };
  panel.querySelector('[data-act=done]').onclick = () => dd.open = false;
  update();
}
const acts = '<div class="acts"><button type="button" data-act="all">Show all</button><button type="button" data-act="done">Done</button></div>';
const gamesDD = document.getElementById('gamesdd'), typesDD = document.getElementById('typesdd');
gamesDD.querySelector('.panel').innerHTML = acts + '<div data-set="g">' +
  games.map(([g, t]) => opt(selGames, g, when(t) + ' · ' + g, gameN[g])).join('') + '</div>';
wire(gamesDD, {g: selGames}, () => !selGames.size ? ['All games', false] :
  selGames.size === 1 ? [short([...selGames][0]), true] : [selGames.size + ' games', true]);
typesDD.querySelector('.panel').innerHTML = acts +
  (kindN.alt && kindN.std ? '<div class="ph">Line</div><div data-set="k">' +
    opt(selKinds, 'std', 'Standard', kindN.std) + opt(selKinds, 'alt', 'Goblin / lower payout', kindN.alt) + '</div>' : '') +
  '<div class="ph">Stat</div><div data-set="s">' + stats.map(m => opt(selStats, m, m, statN[m])).join('') + '</div>';
wire(typesDD, {s: selStats, k: selKinds}, () => {
  const parts = [];
  if (selKinds.size === 1) parts.push(selKinds.has('std') ? 'Standard' : 'Goblin');
  if (selStats.size) parts.push(selStats.size <= 2 ? [...selStats].join(', ') : selStats.size + ' stats');
  return parts.length ? [parts.join(' · '), true] : ['All line types', false];
});
document.addEventListener('click', e => [gamesDD, typesDD].forEach(d => { if (d.open && !d.contains(e.target)) d.open = false; }));
[gamesDD, typesDD].forEach(d => d.addEventListener('toggle', () => { if (d.open) [gamesDD, typesDD].forEach(o => { if (o !== d) o.open = false; }); }));
const minSel = document.getElementById('minbooks');
for (let n = 1; n <= D.books.length; n++) {
  const o = document.createElement('option'); o.value = n;
  o.textContent = n === 1 ? 'Any number of books' : 'At least ' + n + ' books';
  minSel.appendChild(o);
}
document.getElementById('headrow').innerHTML =
  '<th scope="col"><span class="sr" aria-label="Add to pair"></span></th><th scope="col">Chance</th><th scope="col">Player</th><th scope="col">Pick</th>' +
  D.books.map(b => '<th scope="col" class="book" title="' + esc(D.bookNames[b] || b) + '">' + esc(b) + '</th>').join('') +
  '<th scope="col">Starts</th>';

document.getElementById('notes').innerHTML =
  '<p><b>Chance</b> is the average of the sportsbooks that carry that exact line, turned into a percent. Darker green means a stronger line. Each book’s own price is shaded the same way.</p>' +
  '<p><b>Goblin / lower payout</b> lines are ' + esc(D.app) + '’s easier alternate lines. They pay less than a normal pick, so check the payout in the app.</p>' +
  '<p><b>Books price X</b> means no book had this exact number, so the price shown is for the next harder number. The real odds on this line are at least that good.</p>' +
  '<p><b>Break-even payout</b> in the pick tray: if the app pays more than this for the picks you ticked, the entry is worth it on paper. Same-game picks can move together, so the real chance may differ.</p>';

function visible() {
  const q = document.getElementById('q').value.trim().toLowerCase();
  const mb = +minSel.value || 1, exact = document.getElementById('exact').checked;
  let v = rows.filter(r =>
    (sport === 'ALL' || r.sport === sport) && (!selGames.size || selGames.has(r.game)) && r.nbooks >= mb &&
    (!selStats.size || selStats.has(r.market)) && (!selKinds.size || selKinds.has(r.alt ? 'alt' : 'std')) &&
    (!exact || !r.est) && (!q || r.player.toLowerCase().includes(q)));
  const k = document.getElementById('sort').value;
  const by = {
    odds: (a, b) => b.prob - a.prob,
    time: (a, b) => a.t - b.t || a.game.localeCompare(b.game) || b.prob - a.prob,
    books: (a, b) => b.nbooks - a.nbooks || b.prob - a.prob,
    player: (a, b) => a.player.localeCompare(b.player) || b.prob - a.prob,
  }[k];
  return {v: v.sort(by), grouped: k === 'time'};
}

function rowHtml(r) {
  const h = heat(r.prob);
  const tags = [];
  if (r.alt) tags.push('<span class="tag alt">Goblin / lower payout</span>');
  if (r.est) tags.push('<span class="tag est">Books price ' + esc(r.est) + '</span>');
  r.also.forEach(a => tags.push('<span class="tag also">Also on ' + esc(a) + '</span>'));
  const cells = D.books.map(b => {
    const p = r.books[b];
    if (p === undefined) return '<td class="book"><span class="none" aria-label="not offered">–</span></td>';
    const bh = heat(implied(p));
    return '<td class="book"><div class="cell" style="background:color-mix(in oklab,var(--turf) ' +
      Math.round(bh.mix * 0.8) + '%,var(--shade-base))">' + fmtOdds(p) + '</div></td>';
  }).join('');
  return '<tr class="line" data-id="' + r.id + '">' +
    '<td class="pick"><input type="checkbox" aria-label="Add ' + esc(r.player) + ' to pair"' + (picked.has(r.id) ? ' checked' : '') + '></td>' +
    '<td class="chance"><div class="heat' + (h.hot ? ' hot' : '') + '" style="background:color-mix(in oklab,var(--turf) ' + h.mix + '%,var(--shade-base))">' +
      '<span class="pct">' + pct(r.prob) + '</span><span class="avg"><span>' + fmtOdds(r.avg) + ' average</span><span>' + r.nbooks + ' of ' + D.books.length + ' books</span></span></div></td>' +
    '<td class="player"><b>' + esc(r.player) + '</b><span class="game">' + esc(r.game) + '</span></td>' +
    '<td><div class="what"><span class="side ' + r.side + '">' + r.side + '</span><span class="ln">' + esc(r.line) + '</span>' + esc(r.market) + '</div>' +
      (tags.length ? '<div class="tags">' + tags.join('') + '</div>' : '') + '</td>' +
    cells + '<td class="start">' + when(r.t) + '<br><small>checked ' + when(r.at) + '</small></td></tr>';
}

function draw() {
  const {v, grouped} = visible();
  const tb = document.getElementById('tb'), empty = document.getElementById('empty');
  let out = '', last = null;
  const per = {};
  v.forEach(r => per[r.game] = (per[r.game] || 0) + 1);
  v.forEach(r => {
    if (grouped && r.game !== last) {
      out += '<tr class="gamehead"><td colspan="' + (5 + D.books.length) + '"><span class="when">' + when(r.t) +
        '</span>' + esc(r.game) + '<span class="n">' + per[r.game] + (per[r.game] === 1 ? ' line' : ' lines') + '</span></td></tr>';
      last = r.game;
    }
    out += rowHtml(r);
  });
  tb.innerHTML = out;
  tb.closest('table').classList.toggle('grouped', grouped);
  document.getElementById('count').textContent = 'Showing ' + v.length + ' of ' + rows.length;
  if (!rows.length) {
    empty.innerHTML = '<b>No lines at ' + fmtOdds(D.threshold) + ' or better right now.</b>Books usually tighten closer to game time, so run it again then.';
    empty.hidden = false;
  } else if (!v.length) {
    empty.innerHTML = '<b>Nothing matches these filters.</b>Pick more games or line types, clear the search, or lower the number of books.';
    empty.hidden = false;
  } else empty.hidden = true;
}

function drawTray() {
  const tray = document.getElementById('tray');
  const legs = [...picked].map(id => rows[id]);
  tray.classList.toggle('open', legs.length > 0);
  if (!legs.length) return;
  const both = legs.reduce((a, r) => a * r.prob, 1);
  document.getElementById('legs').innerHTML = legs.map(r =>
    '<div>' + esc(r.player) + ' — ' + r.side + ' ' + esc(r.line) + ' ' + esc(r.market) + ' (' + pct(r.prob) + ')</div>').join('');
  document.getElementById('both').textContent = pct(both);
  document.getElementById('fair').textContent = (1 / both).toFixed(2) + 'x';
  const gs = legs.map(r => r.game);
  document.getElementById('warn').textContent = new Set(gs).size < gs.length ? 'Two picks are in the same game' : '';
}

document.getElementById('tb').addEventListener('change', e => {
  if (e.target.type !== 'checkbox') return;
  const id = +e.target.closest('tr').dataset.id;
  e.target.checked ? picked.add(id) : picked.delete(id);
  drawTray();
});
document.getElementById('clear').onclick = () => { picked.clear(); draw(); drawTray(); };
['q', 'minbooks', 'exact', 'sort'].forEach(id => {
  const el = document.getElementById(id);
  el.addEventListener(el.type === 'search' ? 'input' : 'change', draw);
});
try { const s = localStorage.getItem('lo_sort'); if (s) document.getElementById('sort').value = s; } catch (e) {}
document.getElementById('sort').addEventListener('change', e => { try { localStorage.setItem('lo_sort', e.target.value); } catch (x) {} });
draw();
</script>
</body></html>
"""


def parse_top_txt(txt):
    """Older runs only published the plain-text list; turn it back into items."""
    lines = txt.splitlines()
    day = lines[1].split(",")[0] if len(lines) > 1 else ""
    pat = re.compile(r"^(\d+)\. (.+?) (MORE|LESS) (\S+) (.+?)( \(G\))? \| (.+) (\S+ \S+) \| (\S+) \((\d+%)\)$")
    items = []
    for l in lines:
        m = pat.match(l.strip())
        if m:
            n, player, side, line, stat, g, game, when, odds, pct = m.groups()
            sport = "NHL" if any(w in game for w in ("Rangers", "Bruins", "Oilers", "Leafs")) else ("NBA" if " @ " in game and len(game) < 30 else "NCAAB")
            items.append({"n": int(n), "player": player, "side": side, "line": line, "stat": stat, "goblin": bool(g),
                          "sport": sport, "game": game, "when": when, "odds": odds, "pct": pct})
    return {"day": day, "items": items}


def telegram_only():
    """Re-post the latest published list without pulling odds (no credits used)."""
    print("  Telegram: getting the latest published list...")
    try:
        data = json.loads(fetch_retry(f"{PAGE_URL.replace('top20.html', 'tg.json')}?v={int(time.time())}"))
    except ValueError:
        data = json.loads(fetch_retry(f"{PAGE_URL.replace('top20.html', 'top.json')}?v={int(time.time())}"))
    items = data["items"]
    title = data.get("title") or f"PrizePicks: {len(items)} picks"
    img = os.path.join(tempfile.gettempdir(), "picks.png")
    ok = draw_top_png(items, title, data["day"],
                      f"Odds = average of {len(SPORTSBOOKS)} major sportsbooks. G = goblin line.", img)
    send_telegram(items, data["day"], img if ok else None, title)


if __name__ == "__main__":
    if "--telegram-only" in sys.argv:
        telegram_only()
        sys.exit(0)
    if "--in-window" in sys.argv:          # is it time for an automatic run?
        print("true" if in_window(now_et()) else "false")
        sys.exit(0)
    if "--next-wait" in sys.argv:          # seconds until the next automatic run; blank = done for tonight
        print(next_wait(now_et()) or "")
        sys.exit(0)
    # On GitHub an error stops the run here, which leaves the last good pages up
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
