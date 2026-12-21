# live-agent

A lightweight MCP server for Ableton Live. Ask your AI agent about the set you have open, from the full arrangement down to a single sixteenth note.

> **Does the acid line change at bar 25, or is it just the hats?**
>
> Two high notes come back with the hats — G♯3 on step 11 and G3 on step 15. Eight bars later, those notes drop out again. The hats keep going.

**Arrangement View comes first.** Compare MIDI clips note by note, check warp markers, or inspect device parameters inside nested racks.

**The toolset is small by design.** `query_lom` lets your agent explore the Live Object Model directly. One tool can find arrangement locators, check which clips are muted, or inspect the return chains in a rack.

**Try a variation.** Preview MIDI edits, then write the new phrase to its own clip and keep the original intact.

**Automation is in development.** Write a gain ride or a filter sweep onto the timeline, under the clips already there.

## Quickstart

You'll need Ableton Live, Python 3.11 or later, and an MCP client such as Claude Desktop.

### 1. Install Live Agent

The installer uses `~/Documents/Ableton/User Library`. For a custom location, set `ABLETON_USER_LIBRARY` first. For the macOS default, run `export ABLETON_USER_LIBRARY="$HOME/Music/Ableton/User Library"`.

Run these commands from the repository root. The last one prints a quoted Python path for step 3.

```sh
python -m pip install -e .
python scripts/install_remote_script.py
python -c "import json, sys; print(json.dumps(sys.executable))"
```

### 2. Connect Ableton Live

Restart Live. Open **Settings → Link, Tempo & MIDI** and select **AbletonLiveBridge** in an empty **Control Surface** slot.

Open a set and run `python scripts/smoke_test_live_connection.py`. You should see the set name, tempo, and track list.

### 3. Connect your agent

Your MCP client launches Live Agent over stdio. In **Claude Desktop → Settings → Developer → Edit Config**, add the `ableton-live` entry below. Replace `"python"` with the quoted path from step 1.

```json
{
  "mcpServers": {
    "ableton-live": {
      "command": "python",
      "args": ["-m", "ableton_mcp_server.server"]
    }
  }
}
```

Restart Claude Desktop and try this on a set you know well.

> Compare bars 17–24 with bars 25–32. Which tracks come in, and which ones keep playing but change their pattern?
