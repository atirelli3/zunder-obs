# Obsidian

search notes by title and path, tag:x filters by tag, searchContent in obsidian.toml adds exact content matches

Part of the [zunder](https://github.com/atirelli3/zunder) launcher plugin set used by [archx](https://github.com/atirelli3/archx) — see it listed in [zunder-plugins](https://github.com/atirelli3/zunder-plugins). Vendored into archx by commit + sha256 pin in `tools/vendor/zunder-plugins.txt`.

## Commands

- `obs [text]` — search notes by title and path, tag:x filters by tag, searchContent in obsidian.toml adds exact content matches
- `obs starred [text]` — bookmarked notes
- `obs random` — open a random note
- `obs vault [name]` — open a vault in Obsidian
- `obs workspace [name]` — open an Obsidian workspace (needs Advanced URI and the Workspaces core plugin)
- `obs daily [text]` — open the daily note, or append text to it (needs Advanced URI and Daily notes)
- `obs new <name> [@folder] [#tag] [-- content]` — create a note
- `obs task <text> [-- due]` — append a task to the note set in obsidian.toml (needs Advanced URI)
- `obs capture daily|todo|shopping <text>` — append to an existing note, no Advanced URI needed
- `obs actions [title] [text]` — run, create (actions new), import and export custom append actions
- `obs media [.ext] [filter]` — images, video, audio and PDFs of the vault
- `obs sort [order]` — choose how the note lists are sorted
- `obs settings` — open ~/.config/zunder/obsidian.toml (the Raycast preferences)

## Demo

![Obsidian demo](demo.gif)

## Requirements

Needs the [zunder](https://github.com/atirelli3/zunder) launcher itself. See the plugin's own source for any further runtime dependency.
