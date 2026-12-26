"""BrOS's print engine: find a printer, ask what it accepts, send the pages, follow the job.

hardware/print/ENGINE.md is the one-page map. Standard library only. The root hook
installs a copy for the CUPS backend, which runs once per job as the cups account.
"""
