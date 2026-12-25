"""Run a BrOS program from the bytecode its release was installed with: run.py PROGRAM [ARGUMENT...]

Python compiles the file it is given at every start and only looks for compiled copies of what that file imports.
This starts the file itself from the copy `bro release` puts beside it, or from its source when there is none.
"""
import sys

del sys.argv[0]
__file__ = sys.argv[0]
__doc__ = None
if not sys.flags.safe_path:  # without -I, Python looks beside the program first
    sys.path[0] = __file__.rpartition("/")[0]
# importlib.machinery is this same class behind one more import.
exec(sys.modules["_frozen_importlib_external"].SourceFileLoader("__main__", __file__).get_code("__main__"))
