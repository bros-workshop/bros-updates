# ~/.config/hypr/local — yours

Every `*.lua` file in here is loaded (in name order) after the HyprBro base config and all component
fragments, so whatever you set here wins. HyprBro never writes to this directory after creating it.

- monitors.lua — your screens (generated once from the rig).
- Add more files, e.g. `binds.lua`:  `hl.bind("SUPER + B", hl.dsp.exec_cmd("firefox"))`
- To replace a base key: `hl.unbind("SUPER + Q")` first, then bind it to something else.
- `HyprBro.bailed` / `HyprBro.rig` are there if you want to branch on them.
A file that errors is skipped (the rest still loads) and shows up in `bro doctor`.
