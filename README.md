# mantra-agent

Sets your [Mantra](https://mantrafootball.org) fantasy-football lineups for you.

About three hours before each round's deadline it logs in as you, finds every classic
Mantra league you own a team in, reads that week's predicted real-world lineups, asks
Claude to pick an XI and a bench, checks the pick against Mantra's rules, submits it,
and confirms on the site that it landed. It runs hourly on GitHub Actions for free and
does nothing (and costs nothing) until a round is due.

Supported competitions out of the box: Premier League, Serie A, Ukrainian Premier League.

## Run it for your own team

You need a Mantra login, an [Anthropic API key](https://platform.claude.com/), and a
GitHub account. Model costs are typically about $0.40 per lineup, occasionally a few
dollars.

1. **Fork the repo**, then delete the previous owner's decision records:
   `git rm state/*.json && git commit -m "Start fresh" && git push`.
2. **Add repository secrets** (*Settings → Secrets and variables → Actions*):
   - `MANTRA_EMAIL`, `MANTRA_PASSWORD`: your Mantra login
   - `ANTHROPIC_API_KEY`: ideally from its own Console workspace with auto-reload off,
     so prepaid credit is a hard spending cap
   - optional `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`: a message whenever a lineup is
     submitted, fails, or comes with warnings
   - optional `HEALTHCHECK_URL`: a [healthchecks.io](https://healthchecks.io) ping URL
     (period 1h, grace 1h) that alerts you if the runs stop
3. **Enable Actions** on your fork (*Actions* tab). Forks start with workflows disabled.
4. **Check it sees your leagues.** *Actions → lineups → Run workflow* with the default
   `--check`. The log lists each league, its round, and whether a lineup is due. Nothing
   is submitted and no model is called.
5. **Give it a reliable clock.** GitHub's own hourly schedule is unreliable: it often
   skips hours, and gaps of 6+ hours can miss a round entirely. Have
   [cron-job.org](https://cron-job.org) (free) trigger the workflow every hour at :17:

   ```
   URL     https://api.github.com/repos/<you>/<your-fork>/dispatches
   Method  POST
   Headers Authorization: Bearer <PAT>
           Accept: application/vnd.github+json
   Body    {"event_type": "lineups"}
   ```

   The PAT is a fine-grained token for this repository only, with **Contents: read and
   write**. Give it an expiry and set a reminder, because an expired token fails silently.
   Test it with `gh api repos/<you>/<your-fork>/dispatches -f event_type=lineups`.

That's it. Leagues are discovered from your account, so joining a new league needs no
change. To skip a team, add its id to `exclude_teams` in `sources.json`.

**A competition that isn't listed** (other than EPL, Serie A or UPL) is reported as
skipped. Add it to `sources.json` under its Mantra `tournament_id`, with a page that
publishes predicted lineups and the domains the model may fetch.

## Run it locally

```sh
pip install -r requirements.txt pytest       # Python 3.12, as in CI

export MANTRA_EMAIL=... MANTRA_PASSWORD=...  # or MANTRA_CREDENTIALS=/path/to/file
export ANTHROPIC_API_KEY=...                 # not needed for --check

python run.py --check            # what is due; no model call, no submit
python run.py --dry-run          # pick a lineup and print it; don't submit
python run.py                    # submit anything inside its window
python run.py --league <key> --force   # one league, ignore the time window
python run.py --replay           # resubmit the stored pick for this round, no model call
python run.py --costs            # model spend so far
```

A credentials file holds `email=…` and `password=…` lines, with mode `0600`. It is looked
up at `MANTRA_CREDENTIALS`, then `~/.config/mantra/credentials`, then `~/.mantra-credentials`.
League keys (`<league-name>-<league_id>`) are printed by `--check`.

## How it works

```
hourly trigger → run.py
  login → discover owned leagues
  per league:
    is a round open, unset, and 40 min – 3¼ h from its deadline?  ── no → stop (free)
    squad from Mantra's API
    one Claude call: read the predicted-lineups page, return module + XI + bench (JSON)
    validate locally → one repair round if invalid
    submit → confirm on the tour page → record in state/<league>.json
```

There is no agent loop. Deciding *when* to act and *how* to submit is fixed procedure in
plain code. The model makes the one call that is a judgment: who will actually start,
whether a 75%-doubt player is worth the risk, and which module fits the squad.

The guardrails live in code, not in the prompt:

- **No model call unless a lineup is due**, so idle runs are free.
- **Structured output plus local validation**: slot eligibility, duplicates, squad
  membership, XI/bench size, and exactly one bench keeper. All of these are checked
  before Mantra sees anything.
- **Confirmation on the site.** Success is read from the tour page, not inferred from a
  redirect.
- **Hand-set lineups are left alone** unless you pass `--overwrite`.
- **Loud failures.** An expired session, an HTTP error, or site markup that no longer
  parses fails the run instead of looking like "nothing to do".
- **Alerts and a dead-man's switch**, so a run that never happened is noticed too.

## Also in this repo

- **MCP server** (`mcp/mantra_mcp.py`): Mantra tools for Claude Code or Claude Desktop
  (find tour, player pool, fixtures, validate, submit, read back), mainly for cup formats.
  A live submit is refused unless that exact lineup was validated first.

  ```sh
  claude mcp add mantra -e MANTRA_CREDENTIALS="$HOME/.config/mantra/credentials" \
    -- python3 "$PWD/mcp/mantra_mcp.py"
  ```

- **Skills** (`skills/`): interactive Claude Code skills that pick lineups with you in the
  loop, per competition (EPL, Serie A, UPL), plus cup formats and pre-season auctions.

## Tests

```sh
python -m pytest tests/
```

All offline: the network, the submitter and the model are mocked. CI runs them on every
push and pull request, without secrets.

## Limitations

- **Mantra has no public write API.** Pages are scraped, so a site redesign can break
  the agent. When that happens it fails loudly rather than silently.
- **Classic Mantra leagues only.** `run.py` skips cup formats; use the skills or the MCP
  server for those.
- **The pick is only as good as the source.** The UPL has no predicted-lineups publisher,
  so starters there are inferred from appearances, and the model flags this in its warnings.
- **One Mantra account per copy.** To manage several accounts, deploy one copy per account.
- **Public logs.** In a public repository the Actions logs are public too. They show
  league and player names and the model's reasoning, never credentials.

## License

MIT. See [LICENSE](LICENSE).
