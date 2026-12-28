# TRS: Token Reducer Software

Your AI coding agent reads whole files to find a few lines that answer its question. TRS gives it only those parts,
each labelled with the file and lines it came from, so the agent reads less, costs less and can still check every source.

This repository is the **TRS connector**: the small open-source program you install on your computer. It keeps your
chosen folders in sync with a TRS server and gives Claude Code, Claude Desktop, Cursor or any other MCP client a set
of tools to ask TRS for context. The TRS engine runs on the server.

<!-- mcp-name: io.github.strumbullarcorp/trs-mcp -->

## What it does for an agent

Measured on a real ASP.NET Core code base, with questions TRS was never tuned on, comparing an agent that searches
and reads files itself with the same agent using TRS:

| Agent model | Questions | Answered correctly: files / TRS | Tokens read with TRS | Cost with TRS |
|---|---|---|---|---|
| Claude Haiku | 47 | 44 / 46 | 28 % fewer | 11 % lower |
| Claude Sonnet | 20 | 19 / 18 (TRS plus its own file tools) | 50 % fewer | 32 % lower |

With TRS plus its own file tools, the Haiku agent read 30 % fewer tokens at 21 % lower cost, and answered 46 of 47.
In the Haiku run, every setup recognised the 4 questions the code base can't answer. One code base is not every code
base: your TRS dashboard shows your own numbers.

## Get access

TRS is a hosted service in beta. Ask for an invitation at [enis8@duck.com](mailto:enis8@duck.com). You get a dashboard where you make a connector
key, see your usage and send feedback.

## Install

Python 3.10 or newer.

```bash
pip install trs-mcp
```

Use a separate environment so nothing else on your computer is affected:

```bash
# Windows (PowerShell)
python -m venv $env:USERPROFILE\.trs\venv
& $env:USERPROFILE\.trs\venv\Scripts\pip install trs-mcp

# macOS or Linux
python3 -m venv ~/.trs/venv
~/.trs/venv/bin/pip install trs-mcp
```

## Quick start

1. **Connect** with the key from your dashboard (it isn't shown as you type):
   ```bash
   trs login --url https://trs-app.ntrip.bid
   ```
2. **Index a project folder.** The first run sends every file; later runs send only what changed and remove what you
   deleted:
   ```bash
   trs index /path/to/your/project
   ```
3. **Add TRS to your agent.** `trs login` prints these lines with the full path to `trs`:
   - Claude Code: `claude mcp add --scope user --transport stdio trs -- "<path to trs>"`
   - Claude Desktop: Settings → Developer → Edit Config, then under `"mcpServers"` add
     `"trs": {"command": "<path to trs>"}`, save, and restart Claude Desktop.
   - Cursor: the same entry in `~/.cursor/mcp.json`.
4. **Ask your agent** about your code as usual.

## Tools your agent gets

| Tool | What it does |
|---|---|
| `get_context` | The parts of your folders that answer a question, each cited with file and lines (4,000 tokens by default) |
| `more_context` | More of the same package when something was left out for space |
| `read_original` | A part word for word from the stored file, to check a quote |
| `remember` | Saves a note (a decision, a convention) that later questions can find |
| `report_miss` | Tells the TRS operator that a package lacked what was needed (a reason only, no text) |
| `index_folder`, `index_status` | Adds or refreshes a folder in the background, and reports progress |

## What leaves your computer

- Only the folders you index, and the questions your agent asks.
- Never: files in `.gitignore` or a `.trsignore` file (same format), build output and dependency folders, binaries,
  files over 1 MB, and files that look like they hold secrets (`.env`, `appsettings*.json`, keys and certificates,
  private keys, cloud and API keys, connection strings with a password). `trs index` lists what it left out.
  This detection works on names and patterns, so keep real secrets out of your repositories anyway.
- Your key stays in `~/.trs/agent.json` on your computer. The connector refuses to send it over plain `http://`,
  except to a TRS running on the same computer.

The server keeps your files until you remove them, and each question for 24 hours. Details: the TRS privacy notice
and [Terms of Use](https://trs-app.ntrip.bid/legal/terms).

## Commands and settings

| Command | |
|---|---|
| `trs login [--url URL]` | Connect this computer with a connector key |
| `trs index PATH [--name NAME] [--exclude PATTERN] [--workers N]` | Index or refresh a folder; excludes are remembered. Sends 4 files at a time (`--workers 1`: one after another) and shows the time left |
| `trs check` | Check the connection, the key and the workspace |
| `trs serve` | Run the MCP server over stdio (what your agent starts; `trs` with no command does the same) |

Instead of the settings file you can set `TRS_URL`, `TRS_API_KEY` and `TRS_WORKSPACE`, or point `TRS_CONFIG` at
another file.

## Licence

The connector is open source under the MIT licence (see `LICENSE`). The TRS service it connects to is governed by its
Terms of Use.
