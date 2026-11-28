"""Display native setting examples in the same spelling as the setting picker."""
import shlex
from functools import lru_cache

from . import setting_catalog as sc

VERB = {"set": "set", "get": "get", "unset": "reset"}


@lru_cache(maxsize=2048)
def command(text):
    if not text.startswith("bro "):
        return text
    try:
        argv = shlex.split(text)[1:]
    except ValueError:
        return text
    result = sc.shortest(argv)
    if result:
        return shlex.join(["bro", *result])
    if len(argv) >= 2 and argv[1] in VERB:
        index = sc.load()
        name = sc.area(index, argv[0])
        if name:
            verb = VERB[argv[1]]
            if len(argv) == 2:
                return f"bro {verb} {name}"
            if len(argv) == 3 and argv[1] == "set":
                row = sc.key(index, name, argv[2])
                if row:
                    return f"bro {verb} {name} {row['key']}"
    return text
