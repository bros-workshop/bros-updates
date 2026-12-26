"""The square code on the drawn phone."""
import subprocess


def squares(text):
    """Rows of 0 and 1, without the quiet edge. The text goes in through a pipe, never on a command line."""
    done = subprocess.run(["qrencode", "-t", "ASCIIi", "-m", "0", "-l", "M", "-o", "-"], input=text.encode(),
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True)
    rows = [line.ljust(2) for line in done.stdout.decode().split("\n") if line]
    wide = max(map(len, rows))
    # ASCIIi draws the light squares. Two letters make one square.
    return ["".join("0" if row.ljust(wide)[x] == "#" else "1" for x in range(0, wide, 2)) for row in rows]
