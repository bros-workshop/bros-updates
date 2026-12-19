"""Worker-local buttons and short-lived proposals. Only Session can decide to apply one."""
import secrets

from readings import clock
import words as w


class Cards:
    def __init__(self, command):
        self.command = command
        self.options = {}
        self.review = self.undo = None

    def clear(self):
        self.review = self.undo = None
        self.options.clear()

    def button(self, label, action, icon="clock"):
        key = secrets.token_hex(12)
        self.options[key] = action
        return dict(id=key, text=label, icon=icon)

    def offer(self, change, **view):
        token = secrets.token_hex(16)
        self.review = token, change, clock() + 45
        return dict(view, review=token, eyebrow=w.REVIEW)

    def approve(self, token):
        review, self.review = self.review, None
        if not review or token != review[0] or clock() >= review[2]:
            return dict(title=w.EXPIRED, body=w.SETTING_EXPIRED)
        return self.commit(review[1])
