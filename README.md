# mantra-agent

An unattended agent that sets [Mantra](https://mantrafootball.org) fantasy-football lineups
about three hours before each round's deadline, with nobody at a laptop.

The problem: a lineup has to be built from that week's predicted real-world starters and
submitted inside a short window. Miss the window and the round scores with a stale lineup.

There is deliberately no agent loop. Deciding *when* to act and *how* to submit is fixed
procedure, so plain code does it. The model gets one question per lineup — who plays —
and answers once, with structured output that is checked locally before anything is posted.

## How a run flows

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

What the model actually decides is the part that does not reduce to rules: whether to
start a player carrying a 75% doubt, whether a back line is worth chasing the defence
bonus for, which side of a ballottaggio to take.

## Safeguards

Each one is in code, not in a prompt:

| Safeguard | Where | What it prevents |
|---|---|---|
| Gate before the model | `oracle.due()` | Paying for a model call when nothing is due. A run that finds nothing makes a few HTTP requests per league and stops. |
| Structured output | `pick.LINEUP_SCHEMA` | Free-text answers. The module is an enum of the 12 real modules; the response must be a JSON object with `module`, `xi`, `bench`, `reasoning`, `warnings`. |
| Local validation | `validate.validate()` | Wrong-slot players, duplicates, wrong XI/bench size, players not in the squad, a bench with zero or two keepers — caught before Mantra sees the POST. |
| One repair round | `pick.MAX_ATTEMPTS = 2` | Submitting junk. Validation errors go back to the model once; a second failure raises instead of submitting. |
| Post-submit check | `oracle.lineup_is_set()` | Trusting a redirect. Success is read off the tour page's fixture row, not inferred from where the POST landed. |
| No overwrite by default | `run.py --overwrite` | `--force` replacing a lineup that was set by hand. |
| Loud scraping failures | `oracle.Broken` | An expired session, an HTTP error, an empty profile or a countdown that no longer parses reading as "nothing to do" and leaving the run green. |
| Alerts + dead-man's switch | `mantra/notify.py` | Nobody noticing a failed submit, a model warning, or a schedule that stopped firing altogether. |

### Which leagues

Discovered from the account, not configured. The profile renders an edit link per
owned team — the same ownership test the server applies on submit — so every active
classic-Mantra league with one of our teams is picked up, and joining a new one needs
no change here. A hand-written list fails silently in exactly the wrong direction: the
league is missing, nothing errors, and the lineup is simply never set.

`sources.json` therefore configures *competitions*, keyed by Mantra `tournament_id`:

| tournament_id | Competition | Source for real-world availability |
|---|---|---|
| 2 | English Premier League | Fantasy Football Scout |
| 1 | Serie A | fantacalcio.it probabili formazioni |
| 15 | Ukrainian Premier League | upl.ua suspensions + appearances |

A league in a competition with no entry here is reported as skipped rather than
dropped quietly. `exclude_teams` opts a team out.

### How it decides when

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

## MCP server

`mcp/mantra_mcp.py` is a stdlib-only MCP server (stdio JSON-RPC, Python 3.9+) that
exposes the same Mantra access to an interactive client. Its read tools are built
around the cup formats (`/slots` player pools, per-team quotas), which `run.py` does
not handle.

| Tool | Does |
|---|---|
| `find_tour` | Resolve a team's league and the tour for a round; read the lineup form (slots, per-team rule, locked or not) |
| `get_pool` | Player pool for a tour, deduplicated, with the per-team limit |
| `get_fixtures` | Fixture pairings for a tour |
| `validate_lineup` | Position fit, duplicates, pool membership, per-team counts |
| `submit_lineup` | Dry run by default; live submit via `mantra/submit_lineup.py` |
| `get_lineup` | Read the saved lineup back and count warnings |

A live `submit_lineup` (`dry_run=false`) is refused unless that exact lineup — same tour,
module, XI and bench order — passed `validate_lineup` earlier in the same session. The
precondition lives in the server, not in the tool description.

Register it with Claude Code from the repo root:

```sh
claude mcp add mantra --scope project \
  -e MANTRA_CREDENTIALS="$HOME/.config/mantra/credentials" \
  -- python3 "$PWD/mcp/mantra_mcp.py"
```

which writes a `.mcp.json` like:

```json
{
  "mcpServers": {
    "mantra": {
      "command": "python3",
      "args": ["/path/to/mantra-agent/mcp/mantra_mcp.py"],
      "env": { "MANTRA_CREDENTIALS": "/home/you/.config/mantra/credentials" }
    }
  }
}
```

## Skills

Claude Code skills for the interactive, human-in-the-loop side. They share
`mantra/submit_lineup.py` for auth and submission; run them from the repo root.

| Skill | Purpose |
|---|---|
| `mantra-team-pick` | Premier League: XI + 9-man bench from Fantasy Football Scout predicted lineups and fixtures |
| `mantra-team-pick-it` | Serie A: the same, from Italian probabili formazioni |
| `mantra-team-pick-ua` | Ukrainian Premier League: starters inferred from recent appearances, as there is no predicted-lineups source |
| `mantra-fanta-cup` | Club cup formats (Champions League etc.): 11 + 5 bench, pool limited to the tour's clubs |
| `mantra-national-cup` | National-team tournaments: pool from `/slots`, per-team quotas |
| `mantra-auction` | Pre-season auction bid sheet from past clearing prices, transfers and predicted starters |

`skills/_mantra-shared/max_profit.py` computes the best possible XI for a past round
from the public API, as a ceiling to compare a lineup against.

## Quick start

```sh
pip install -r requirements.txt pytest

export MANTRA_EMAIL=... MANTRA_PASSWORD=...   # or MANTRA_CREDENTIALS=/path/to/file
export ANTHROPIC_API_KEY=...                  # only needed past --check

python run.py --check                  # gate only — no model call, no submit
python run.py --dry-run                # build the lineup, print it, don't submit
python run.py                          # submit anything inside its window
python run.py --league leicester-690 --force   # one league, ignore the window
python run.py --replay                 # reuse the stored pick for this tour, no model call
python run.py --costs                  # spend so far, from state/*.json
```

A credentials file is `KEY=VALUE` lines (`email=…`, `password=…`), mode `0600`.
Lookup order: `MANTRA_CREDENTIALS`, then `~/.config/mantra/credentials`, then
`~/.mantra-credentials`. Never commit it; `.gitignore` covers the usual names.

League keys are `<league-name>-<league_id>`, as printed by `--check` and used for
the files in `state/`.

## Tests

```sh
python -m pytest tests/
```

All offline. `tests/test_gate.py` covers the deadline window, countdown parsing,
fixture-row reading, league discovery and lineup validation. `tests/test_mcp.py`
covers the MCP server with the network and the submitter mocked out: `tools/list`
returns six tools, a live submit without validation is refused, and only the exact
validated lineup gets through. `.github/workflows/ci.yml` runs them on every push and
pull request, with no secrets.

## Cost

Every acted-on round writes its decision, including an estimated `cost_usd`, to
`state/`. The three records committed so far (`python run.py --costs`):

| Record | Round | Estimated cost | Submitted |
|---|---|---|---|
| `bologna-748` (Serie A) | 2 | $2.67 | yes |
| `ipswich-785` (Premier League) | 2 | $0.35 | no — the submit was not confirmed |
| `leicester-690` (Premier League) | 5 | $0.37 | yes |

Total $3.39, mean $1.13, median $0.37. The two Premier League picks cost about $0.36
each; the Serie A pick cost seven times that. **Why is not known.** The records keep
only the total, not token counts or how many attempts (first answer plus repair round)
were made, and the Serie A record was committed together with the first version of the
code, so the history does not show what produced it. Three records are too few to
quote a typical cost.

The figure is an estimate: `pick.cost_of()` multiplies token counts by hard-coded
rates, and server-side tool iterations are folded into input tokens. The Anthropic
Console is the authority on the bill.

## Deployment

GitHub Actions, driven by an external cron service. Three required repository secrets:

- `MANTRA_EMAIL`, `MANTRA_PASSWORD` — the Mantra login the lineups are submitted under
- `ANTHROPIC_API_KEY` — a key from its own Console workspace, with auto-reload off so
  prepaid credit is a real ceiling rather than an estimate

Three more are optional; unset means silent:

- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` — one message per run that submitted, failed
  or warned about something
- `HEALTHCHECK_URL` — a [healthchecks.io](https://healthchecks.io) ping URL, hit at the end
  of every run (at `/fail` when it failed). Set the check's period to 1 hour and its grace
  to 1 hour, and it alerts when runs stop arriving: the one failure a run cannot report

Dry runs write to `state/dry-run/`, which is not committed, so they never replace the
record of a lineup that was actually submitted.

Each acted-on round writes a decision record to `state/`, which the workflow commits.
That doubles as the keepalive: GitHub disables scheduled workflows in a public
repository after 60 days with no activity.

`lineups.yml` has no `pull_request` trigger, so code from a fork never runs with these
secrets. In a public repository, Actions logs are public too: runs print league and
player names, the model's reasoning and warnings, but not credentials.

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

Hosting is free: standard GitHub-hosted runners cost nothing for public repositories.

## Limitations

- **Scrapes HTML.** Mantra has no public write API. The deadline, fixture rows and
  lineup forms are read with regular expressions, so a markup change on the site can
  break the gate or the submitter.
- **Classic Mantra only in `run.py`.** Cup formats are skipped and left to the skills
  and the MCP server.
- **Predicted lineups are only as good as the source.** The Ukrainian Premier League has
  no predicted-lineups publisher; there, starters are inferred from appearances and the
  model is told to say so in its warnings.
- **Cost tracking is coarse.** See [Cost](#cost): the records cannot explain an outlier.
- **One account.** Credentials, leagues and state are for a single Mantra login.

## License

MIT — see [LICENSE](LICENSE).
