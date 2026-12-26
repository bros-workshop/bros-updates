"""Python's argument parser, reading the terminal's colors only when it prints help or a mistake.

argparse checks the help of every argument while a program sets them up, and loads its color tables for that: more
work than most commands do themselves.
"""
import argparse


class _Check(argparse.HelpFormatter):
    def _set_color(self, color):
        pass


class Parser(argparse.ArgumentParser):
    _check = None

    def _get_validation_formatter(self):
        if self._check is None:
            self._check = _Check(self.prog, width=80)  # a given width is not asked of the terminal
        return self._check

    def add_subparsers(self, **kwargs):
        if not self._get_positional_actions():
            kwargs.setdefault("prog", self.prog)  # what argparse would print a usage line to find out
        return super().add_subparsers(**kwargs)
