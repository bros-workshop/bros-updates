# Maintain a BrOS workbench desktop

Keep developing on your private branch or in feature worktrees. The desktop runs a snapshot of a commit you promoted. A separate managed checkout moves with that snapshot so development tools and user services keep their own sources. `bro dev` continues to select the private workbench.

| Command | Result |
| --- | --- |
| `bro daily status` | See the running release, tracked workbench commit and verification result. |
| `bro daily check` | Test the current commit of the tracked branch now. An exact commit ID selects an earlier candidate. |
| `bro daily promote` | Install the tracked commit if it passed. An exact commit ID selects a previously verified candidate. |
| `bro daily undo` | Reinstall the previous workbench desktop and its managed files. |
| `bro dev daily undo --to COMMIT` | If a failed promotion already restored your desktop, plain undo stops and shows this command with the full commit ID. Use it only to return to the one earlier desktop the workbench kept. |
| `bro daily auto off` | Pause scheduled checks. `bro daily auto on` resumes them. |

Checks run between 10:30 and 11 a.m. local time so you can see the result during the day. If the user timer missed that window it runs when available. Core, Lingo and Studio model checks each run in a fresh testguard sandbox with an isolated home and no network access. They use a disposable copy of the selected commit with read-only Git history so tests can also inspect earlier releases. A saved pass is tied to the commit, Git tree, installed Hyprland package and component list. When a checked commit is ready, BrOS offers **Promote** in the desktop notification. The action applies the exact commit shown. If the notification closes, you can still promote from the command line. Failed checks appear in `bro daily status`.

Promotion reuses the staged installer, reruns the installed components' user hooks, and switches the running release after success. This refreshes installed Studio pages and completions along with code. The previous release and installer records support recovery if the candidate fails. Operating system packages, root hooks, boot files and system updates are maintained separately. The signed public updater retains its own configuration and trust.

For a new workbench setup, run `bro dev daily setup --scratch DIR` from a committed private branch. Use a dedicated scratch directory for verification. Then run `bro dev daily check`, `bro dev daily promote` and `bro daily auto on`. If you restore a release that predates `bro daily`, use `bro dev daily` for all workbench commands.
