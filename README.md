# devtasks — a local task tracker for developers

devtasks builds your **day-by-day task list automatically** from two things you already produce:

- your **git commits**, in every repo you work on, and
- your **Claude Code chats**, which are stored on your computer.

Claude reads each working day and turns commits and chat work about the same thing into **one task**, with a project, a module, a category, a status, details and references. You can browse the results in a local web app, edit them, and export or import them. It also writes each day's tasks into your **Obsidian** daily note.

The app and its data stay on your machine. To analyse a day, devtasks sends that day's commit subjects and chat text to Claude through the `claude` CLI; nothing else leaves your computer.

## Features

| Area | What you get |
|---|---|
| **Dashboard** | Totals (tasks, done, open, days worked, commits, hours with Claude, work-day streak), an activity heatmap for the last 12 months, tasks per month, a category donut and tasks by project. Filter by all time, this year, this month, the last 30 days or the last 7 days. |
| **Days** | Every working day as a card. Open a day to see its tasks grouped by project, the commits and Claude chats for that day, and notes for the day. You can add or edit tasks, tick them done, or re-sync just that day. |
| **Tasks** | A filterable table (date range, project, category, status, free-text search) where you can change status inline and edit or delete tasks. |
| **Export / import** | Export to Excel (dashboard, daily summary, tasks, commits), CSV, JSON or Markdown, honouring the current filters. Import JSON, CSV or Excel, with duplicates skipped. |
| **Open items** | Everything still *In progress* or *Blocked*, across all days, so unfinished work isn't forgotten. |
| **Reports** | A one-click **daily standup** (done / today / blockers) and **period reports** (this or last week, this or last month, or any range), ready to copy into Slack or email. |
| **Schedule** | At the end of your shift on each work day, devtasks syncs, updates Obsidian and refreshes the Excel file. The time and days are set in the Settings page. |
| **Sync now** | A button in the app, or `devtasks sync --today` in a terminal. |
| **Your edits are safe** | Edited or manual tasks are never overwritten by a re-sync. Deleted generated tasks stay deleted. |
| **Settings page** | Author emails, repos mapped to projects, project names and descriptions, Claude model, vault and Excel paths, data sources. |
| **Dark mode** | Follows the system theme, with a manual toggle. |

![Dashboard with demo data](docs/dashboard.png)

*Screenshot uses made-up demo data.*

## Try it with demo data

No setup, no Claude and no real repos needed. The data goes to a separate folder:

```bash
export DEVTASKS_HOME=/tmp/devtasks-demo
python3 scripts/seed_demo.py
bin/devtasks serve --port 8799        # then open http://127.0.0.1:8799/
```

## Requirements

- macOS or Linux, with Python 3.9 or newer (standard library only).
- `openpyxl`, for Excel export and import: `pip3 install --user openpyxl`.
- The [Claude Code](https://claude.com/claude-code) CLI installed and logged in (`claude`).
- Optionally, an Obsidian vault.

## Setup (about 5 minutes)

```bash
git clone https://github.com/RufaidaJaman/devtasks.git ~/devtasks
cd ~/devtasks

# 1. Tell devtasks where your repos are and which git emails are you
bin/devtasks init --roots ~/code --email me@work.com me@users.noreply.github.com \
                  --vault ~/Obsidian/MyVault          # --vault is optional

# 2. Build your history once (reads all commits since sources.git_since; can take a while)
bin/devtasks sync --full

# 3. Start the web app at login and open it
bin/devtasks service install                          # macOS; on Linux run `bin/devtasks serve`
open http://127.0.0.1:8765/

# 4. Turn on the end-of-shift schedule (time and days are in Settings)
bin/devtasks schedule install
```

Then open **Settings** in the app to:

- rename projects to the names your team uses (several repos can share a project);
- turn off repos you don't want counted;
- set your shift end time and work days.

## Everyday commands

```bash
bin/devtasks sync --today                 # update today's tasks right now
bin/devtasks sync                         # last 2 days (what the schedule runs)
bin/devtasks sync --since 2026-12-01      # re-check from a date
bin/devtasks sync --since 2026-12-05 --force   # re-analyse even if nothing changed
bin/devtasks standup                      # print today's standup
bin/devtasks report --from 2026-12-01 --to 2026-12-07
bin/devtasks export --format xlsx -o ~/Desktop/tasks.xlsx   # also csv, json, md
bin/devtasks import tasks.csv
bin/devtasks schedule status|install|remove
bin/devtasks service status|install|remove
```

Tip: add `alias devtasks=~/devtasks/bin/devtasks` to your shell profile.

## How it works

1. **Git.** `git log --all --no-merges` runs in each enabled repo, filtered by your author emails. A rebased or cherry-picked copy of the same commit is counted once.
2. **Chats.** Claude Code transcripts (`~/.claude/projects/*/*.jsonl`) are split by day in your time zone. Each chat-day is read once by Claude, which lists the tasks in it. A chat-day is read again only if it grew.
3. **Day merge.** For each day whose inputs changed, Claude merges the chat tasks with that day's commits into the final list. Related commits become one task, and a chat task joins the commits that implement it.
4. **Storage.** Everything lives in SQLite at `~/.devtasks/devtasks.db`. Change the folder with `DEVTASKS_HOME`.
5. **Outputs.** Tasks for the last N days are written to `## Tasks` in Obsidian daily notes (`50-daily/YYYY/MM/YYYY-MM-DD.md`), and the Excel file is refreshed.

"Hours with Claude" is the time between chat messages, with gaps over 15 minutes counted as breaks. It is **not** your total working time.

## Privacy

- **Local only:** the web app listens on `127.0.0.1` only, and data stays in `~/.devtasks`.
- **Secrets:** Claude is told never to copy passwords, tokens or secrets into tasks. Still, review exports before you share them, because they can contain internal names, servers and PR details.
- **Your own runs:** devtasks' own Claude runs use `--no-session-persistence`, so they don't create new chat transcripts.

## Files

```
bin/devtasks           launcher            devtasks/sync.py        collect → analyse → store
devtasks/cli.py        commands            devtasks/sources.py     git + chat readers
devtasks/server.py     web app + API       devtasks/analyze.py     Claude prompts
devtasks/exporters.py  xlsx/csv/json/md    devtasks/scheduler.py   launchd / cron
devtasks/vault.py      Obsidian notes      web/                    the single-page app
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

The tests use a temporary folder and never call Claude.

## License

[MIT](LICENSE)
