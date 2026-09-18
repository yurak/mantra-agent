# mantra-agent

Sets Mantra fantasy lineups ~3 hours before each round's deadline, without anyone
having to be at a laptop.

## Which leagues

Discovered from the account, not configured. The profile renders an edit link per
owned team — the same ownership test the server applies on submit — so every active
classic-Mantra league we hold a team in is picked up, and joining a new one needs no
change here. A hand-written list fails silently in exactly the wrong direction: the
league is missing, nothing errors, and the lineup is simply never set.

`sources.json` therefore configures *competitions*, keyed by Mantra `tournament_id`:

| tournament_id | Competition | Source for real-world availability |
|---|---|---|
| 2 | English Premier League | Fantasy Football Scout |
| 1 | Serie A | fantacalcio.it probabili formazioni |
| 15 | Ukrainian Premier League | upl.ua suspensions + appearances |

A league in a competition with no entry here is reported as skipped rather than
dropped quietly. `exclude_teams` opts a team out.

## How a run flows

There is no agent loop. The steps never vary, so the code decides the order and
the model is asked exactly one question.

```
cron :17 hourly
└── run.py
    ├── oracle.login()                 Devise login
    ├── discover.my_leagues()          profile → owned teams → league + tournament
    └── per league:
        ├── league_meta()              /api/leagues/{id}.json
        ├── first_actionable()         candidate tours [link, link+1]
        │   └── tour_state()           /tours/{id} → countdown + our fixture flag
        │       └── (only if open and unset) /lineups/new
        │
        ├── due()? ── no ──▶ return    ← where almost every run stops, at no cost
        │
        ├── data.roster()              /api/players.json
        ├── pick()                     ◀── the one model call
        │   ├── web_fetch (server-side, at most 2)
        │   ├── structured output → module, xi, bench, reasoning, warnings
        │   └── validate() → on failure, one repair round, then give up
        │
        ├── submit_lineup.py           POST when new, PATCH when replacing
        ├── lineup_is_set()            confirm it landed, rather than trust the redirect
        └── record()                   state/<league>.json
```

The gate sits *before* the model, which is why an hourly schedule is free: a run
that finds nothing due makes two HTTP requests per league and stops. An agent
loop would have to ask the model whether there is anything to do, and pay for
the answer every hour.

What the model actually decides is the part that does not reduce to rules:
whether to start a player carrying a 75% doubt, whether a back line is worth
chasing the defence bonus for, which side of a ballottaggio to take.

## How it decides when

Mantra renders a countdown on `/tours/{id}` while a round accepts lineups. The block's
presence *is* the open signal, and the countdown is absolute — unlike the printed
timestamp next to it, which is in the viewer's timezone with no offset. That is the whole
oracle, and it needs nothing but an ordinary user login. No admin access is involved
anywhere in this repo.

A run does nothing at all unless a round is open, has a published deadline between
40 minutes and 3¼ hours away, and has no lineup yet — the same condition the site itself
uses to decide whether to nag you on Telegram. It's a window rather than an instant, so
a poller that actually fires hourly gets two or three attempts and a delayed run heals
itself. That is why the clock has to be external: see below.

## How it decides who

One model call per lineup, not an agent loop: the squad table comes from Mantra's public
API, the predicted lineups come from one page the model fetches itself, and the answer
comes back as a validated JSON object. Everything the model proposes is checked locally
against the module's slot composition before it can be submitted — wrong-slot players,
duplicates and a keeperless bench are all caught here rather than by Mantra rejecting the
POST. A failed check earns one repair round, then gives up rather than submitting junk.

## Running it

```sh
python run.py --check                  # gate only — no model call, no submit
python run.py --dry-run                # build the lineup, print it, don't submit
python run.py                          # submit anything inside its window
python run.py --league epl --force     # ignore the window (catch-up / testing)
python -m pytest tests/                # gate + validation logic, offline
```

Credentials come from `MANTRA_EMAIL` + `MANTRA_PASSWORD`, or a `credentials` file
pointed at by `MANTRA_CREDENTIALS`. Never commit either.

## Deployment

GitHub Actions, driven by an external cron service. Three repository secrets:

- `MANTRA_EMAIL`, `MANTRA_PASSWORD` — the Mantra login the lineups are submitted under
- `ANTHROPIC_API_KEY` — a key from its own Console workspace, with auto-reload off so
  prepaid credit is a real ceiling rather than an estimate

Each acted-on round writes a decision record to `state/`, which the workflow commits.
That doubles as the keepalive that stops GitHub disabling the schedule after 60 days of
repo inactivity.

### Why the clock is external

The workflow carries a `cron: '17 * * * *'`, but GitHub does not honour it. It delays
scheduled runs under load and drops the ones whose delay overruns the next hour, and
there is no retry. Measured over the 16 days from 2 to 18 September 2026, this cron
asked for 24 runs a day and got 6:

| | |
|---|---|
| average gap | 3.9h |
| longest gap | 6.7h |
| shortest gap | 1.7h |

The submission window is 2h35m wide. A 6.7h gap steps clean over it, so a round gets no
attempt at all and nothing anywhere reports a failure — every run is green, because a run
that never happened cannot be red. The schedule stays as a backstop, and an external cron
service provides the real clock by POSTing a `repository_dispatch` every hour.

Anything that can make an hourly HTTP request will do; [cron-job.org](https://cron-job.org)
is the free zero-infrastructure option:

```
URL     https://api.github.com/repos/yurak/mantra-agent/dispatches
Method  POST
Headers Authorization: Bearer <PAT>
        Accept: application/vnd.github+json
        X-GitHub-Api-Version: 2022-11-28
Body    {"event_type": "lineups"}
Every   hour, at :17
```

The PAT is a fine-grained token scoped to this repository alone with **Contents:
read and write** — that one permission is what `repository_dispatch` needs, and it is
strictly less than the `workflow_dispatch` route would cost. Set an expiry and a calendar
reminder: an expired token fails silently, exactly like the schedule it replaced.

A successful POST returns `204 No Content` and no body. To confirm the whole path
end-to-end, fire one by hand and watch the run appear:

```sh
gh api repos/yurak/mantra-agent/dispatches -f event_type=lineups
gh run list --limit 3
```

`repository_dispatch` deliberately takes no inputs. The **Run workflow** button in the
Actions UI still defaults to `--check`, so a curious click stays harmless, but an
external caller cannot land on that default and quietly no-op forever.

Budget: hosting is free (private-repo Actions minutes), and at roughly $0.50 per lineup
across ~17 lineups a month the model spend lands near $10.
