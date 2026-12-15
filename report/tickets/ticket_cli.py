import argparse


def parser():
    command = argparse.ArgumentParser(prog="bro ticket")
    actions = command.add_subparsers(dest="action")
    for name, help_text in (
        ("list", "show my tickets"), ("connect", "connect ticket delivery"),
        ("update", "report an update problem"), ("service", "report a service problem"),
    ):
        actions.add_parser(name, help=help_text)
    command.set_defaults(action="compose")
    return command
