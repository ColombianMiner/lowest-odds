# Lowest odds

Finds player props that PrizePicks and Pick6 offer where the major sportsbooks
(DraftKings, FanDuel, Fanatics, BetMGM, Caesars, theScore Bet, BetRivers, Hard Rock)
average -500 or better.

## When it updates
Every half hour until 1 am Eastern, starting at 6 pm on weekdays and 3 pm on weekends.
A Claude scheduled task starts the first run; each run then starts the next one.

To save Odds API credits, a run only buys prices that have gone stale:
- games starting within 90 minutes: every run
- games later tonight: every 90 minutes
- tomorrow's games: once when they first show up, then every hour from 10:30 pm on
- college football: once a day

Only goblin lines for the main stats are priced (points, rebounds, assists and their combos; passing,
rushing and receiving yards, attempts, completions and receptions). The list is `MAIN_STATS`.

It never spends more than 950 credits a day (`DAILY_CREDITS` in `lowest_odds.py`). Runs after midnight count toward the night before.
Each line on the page shows when its price was last checked.

## Run it from your phone
1. GitHub app > this repo > Actions > **Lowest odds** > **Run workflow**.
2. Change the sports if you want (default is NBA, NFL and college football), then tap **Run workflow**.
3. About 2 minutes later, open your reports page (bookmark it):
   `https://colombianminer.github.io/lowest-odds/`

## Run it on the Mac
```
python3 lowest_odds.py
```
First run asks for your Odds API key and saves it. `python3 lowest_odds.py newkey` swaps it.

## One-time setup
- Settings > Secrets and variables > Actions > New repository secret:
  name `ODDS_API_KEY`, value = your Odds API key.
- Settings > Pages > Source: **GitHub Actions**.
