"""Local worker messages shared by Hardware and its deterministic assistant.

Only device cards, named choices and public results leave the worker. A card
handle is for navigation. A choice can request a review, never a write.
"""

from dataclasses import dataclass, field
from enum import Enum
import secrets

from .buttons import Action, Control
from .inventory import Device
from .printing import Queue, State


class Operation(Enum):
    LISTEN = "hardware.button.identify"
    ASSIGN = "hardware.button.assign"
    UNDO = "hardware.button.undo"
    REMEMBER = "hardware.dock.remember"
    ENABLE = "hardware.dock.enable"
    DISABLE = "hardware.dock.disable"
    DELETE = "hardware.dock.delete"
    HOLD = "hardware.job.hold"
    RELEASE = "hardware.job.release"
    CANCEL_JOB = "hardware.job.cancel"
    PAUSE = "hardware.queue.pause"
    RESUME = "hardware.queue.resume"
    TEST = "hardware.queue.test"
    FIND = "hardware.printer.find"
    CHECK = "hardware.printer.check"
    CHECK_ADDRESS = "hardware.printer.check_address"
    ADD = "hardware.printer.add"


class Status(Enum):
    READY = "ready"
    CHOOSE = "choose"
    DEVICES = "choose_device"
    OPTIONS = "options"
    REVIEW = "review"
    LISTENING = "listening"
    SELECTED = "selected"
    VERIFIED = "verified"
    UNCHANGED = "unchanged"
    EXPIRED = "expired"
    STALE = "changed"
    UNAVAILABLE = "unavailable"
    CANCELED = "canceled"
    DENIED = "denied"
    SIGN_IN_CANCELED = "sign_in_canceled"
    UNVERIFIED = "unverified"
    CLOSED = "closed"
    UNSUPPORTED = "unsupported"


class Recovery(Enum):
    REFRESH = "read_current_state"
    CHOOSE = "choose_an_available_action"
    ACCESS = "check_print_permission"
    QUEUE = "inspect_queue_before_retrying"
    CHECK = "check_selected_printer_again"
    SHORTCUT = "check_assignment_before_retrying"
    DOCK = "check_saved_setup_before_retrying"
    REOPEN = "open_a_new_session"


class Proof(Enum):
    """Extent of verification, never a claim about physical results."""

    STORED = "binding_read_back"
    RULE = "saved_rule_read_back"
    SCHEDULER = "scheduler_state"
    DISCOVERED = "advertisement_only"
    PROBED = "printer_attributes"
    ADDED = "private_queue_accepting_jobs"


@dataclass(frozen=True)
class ButtonState:
    control: Control
    default: str
    current: str


@dataclass(frozen=True)
class Setup:
    display: str | None
    workspaces: tuple[int, ...]
    speakers: str | None
    enabled: bool


@dataclass(frozen=True)
class DockState:
    current: Setup
    saved: Setup | None


@dataclass(frozen=True)
class Card:
    device: Device
    details: tuple[ButtonState, ...] | DockState | Queue | None = None
    needs_identification: bool = False


def nonce() -> str:
    return secrets.token_hex(16)


@dataclass(frozen=True)
class Choice:
    op: Operation
    device: str
    subject: str
    control: Control | None = None
    assignment: Action | None = None
    job: int | None = None
    screen: bool = False
    speakers: bool = False
    encrypted: bool | None = None
    key: str = field(default_factory=nonce, repr=False)


@dataclass(frozen=True)
class BindingChange:
    before: ButtonState
    after: str
    location: str
    # Saving changes only the future handling of this named control.
    changes_current_volume: bool = False
    changes_microphone: bool = False


@dataclass(frozen=True)
class Capture:
    controls: tuple[Control, ...]
    seconds: int


@dataclass(frozen=True)
class DockChange:
    before: Setup | None
    after: Setup | None
    changes_current_session: bool = False
    changes_microphone: bool = False


@dataclass(frozen=True)
class PrintChange:
    prior_job_state: State | None
    prior_queue_state: str
    shared: bool | None
    all_jobs: bool
    may_start_printing: bool
    irreversible: bool


@dataclass(frozen=True)
class PrinterChange:
    """Discovery, a single probe or creating one queue, each approved separately."""

    encrypted: bool | None = None
    fixed_address: bool = False
    new_queue: str | None = None
    shared: bool = False
    changes_default: bool = False
    sends_document: bool = False


@dataclass(frozen=True)
class CheckedPrinter:
    label: str
    state: str
    encrypted: bool
    fixed_address: bool
    existing_queues: tuple[str, ...]
    can_add: bool


Effect = BindingChange | Capture | DockChange | PrintChange | PrinterChange


@dataclass(frozen=True)
class Review:
    choice: Choice
    effect: Effect
    check: Proof | None
    expires: float
    key: str = field(default_factory=nonce, repr=False)


@dataclass(frozen=True)
class Reply:
    """Monotonic times are local to this worker. Do not persist these messages."""

    status: Status
    as_of: float
    cards: tuple[Card, ...] = ()
    choices: tuple[Choice, ...] = ()
    review: Review | None = None
    attempted: Choice | None = None
    proof: Proof | None = None
    recovery: Recovery | None = None
    checked: CheckedPrinter | None = None
    job: int | None = None
    expires: float | None = None
    # An unavailable source must not be mistaken for an empty inventory.
    incomplete: tuple[str, ...] = ()
    suggestions: tuple[str, ...] = ()


# Clients can choose only minted options and approve only an already shown
# review. There is no constructor for a device ID, command, file or address.
@dataclass(frozen=True)
class Read:
    pass


@dataclass(frozen=True)
class Pick:
    key: str


@dataclass(frozen=True)
class Approve:
    key: str


@dataclass(frozen=True)
class Cancel:
    pass


@dataclass(frozen=True)
class Close:
    pass


@dataclass(frozen=True)
class Reject:
    """Unrecognized or interrupted input. Also withdraw a pending review."""


Request = Read | Pick | Approve | Cancel | Close | Reject
