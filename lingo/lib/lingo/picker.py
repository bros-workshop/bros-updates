"""Numbered choices for settings and repairs. Only a fresh digit selects one."""
import os
import sys
import termios
import tty


def pick(title, labels, footer="", *, stream=None, interactive=True):
    stream = stream or sys.stdout
    live = interactive and labels and sys.stdin.isatty() and sys.stdout.isatty() and stream.isatty()
    page = 0
    while True:
        if title:
            print(title, file=stream)
        start = page * 9
        stop = min(start + 9, len(labels)) if live else len(labels)
        for i in range(start, stop):
            print(f"  {i-start+1}. {labels[i]}", file=stream)
        prompt = []
        if live:
            prompt.append("Hit a number to send it")
            if len(labels) > 9:
                prompt.append("0 for more")
            prompt.append("Enter to bail")
        if footer:
            prompt.append(footer)
        if not live:
            if prompt:
                print(" · ".join(prompt), file=stream)
            return None
        fd = sys.stdin.fileno()
        mode = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd, termios.TCSAFLUSH)
            print(" · ".join(prompt), file=stream, flush=True)
            digit = os.read(fd, 1)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, mode)
        if digit == b"0" and len(labels) > 9:
            page = (page + 1) % ((len(labels) + 8) // 9)
        elif digit in [str(i).encode() for i in range(1, stop-start+1)]:
            return start + int(digit) - 1
        else:
            return None
