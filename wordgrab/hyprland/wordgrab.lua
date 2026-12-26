-- Word Grab's keys. The defaults also stand in hypr/config/shortcut-editions.json: change both.
local grab = hl.dsp.exec_cmd("noctalia msg screen-text")
hl.bind("SUPER + SHIFT + T", grab, { action = "capture.words", since = 2, description = "Copy words off the screen" })
hl.bind("CTRL + Print", grab, { action = "capture.words", slot = "print", since = 2, description = "Copy words off the screen" })
