"""An empty room for a program that handles a stranger's bytes. SECURITY.md says what it's for.

No home, no files but the ones named, no network, no other programs, no rights, nothing of ours in its environment. It dies
with whoever opened it.
"""
import ctypes
import os
import resource

# All a server needs once it stands: talk on the lines it has, wait, and get memory. Nothing here opens, connects or starts.
CALLS = ("read write readv writev recvfrom recvmsg sendto sendmsg close accept accept4 getsockname getpeername getsockopt "
         "setsockopt epoll_wait epoll_pwait epoll_pwait2 epoll_ctl poll ppoll fcntl ioctl lseek fstat munmap mremap madvise brk futex "
         "clock_gettime clock_nanosleep gettimeofday getrandom getpid gettid sched_yield rt_sigaction rt_sigprocmask rt_sigreturn "
         "sigaltstack restart_syscall exit exit_group").split()
# What a program needs on top of that to start and to use its own threads. Still no sockets, and none of the kernel's odd corners.
START = ("execve arch_prctl set_tid_address set_robust_list rseq prlimit64 clone clone3 wait4 open openat stat lstat newfstatat statx "
         "access faccessat faccessat2 readlink readlinkat getcwd getdents64 pread64 dup dup2 dup3 pipe pipe2 uname sysinfo getuid geteuid "
         "getgid getegid getppid sched_getaffinity sched_setaffinity getcpu membarrier prctl tgkill mmap mprotect memfd_create").split()
NO, YES = 0x00050001, 0x7fff0000   # NO is "not permitted"
# Some calls can do more than their name says: a send with MSG_FASTOPEN connects first. So these pass only in the one form a server
# uses, whatever else the kernel learns: (argument, the bits that count, their value).
ALL = 0xffffffff
ONLY = {"sendto": ((3, ALL, 0), (4, ALL << 32 | ALL, 0)),    # no flags and no address
        "sendmsg": ((2, ALL, 0),),                           # no flags
        "setsockopt": ((1, ALL, 6), (2, ALL, 1)),            # TCP_NODELAY
        "ioctl": ((1, ALL, 0x5421),)}                        # FIONBIO: wait, or don't


def command(*program, show=(), filter=None):
    """bubblewrap's words for `program`, which sees /usr and the folders in `show`, by the same names and only to read."""
    words = ["bwrap", "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent", "--new-session", "--clearenv",
             "--cap-drop", "ALL", "--setenv", "PATH", "/usr/bin", "--setenv", "LC_ALL", "C.UTF-8", "--ro-bind", "/usr", "/usr",
             "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64", "--proc", "/proc", "--chdir", "/"]
    for path in show:
        words += ["--ro-bind", str(path), str(path)]
    if filter is not None:
        words += ["--seccomp", str(filter)]
    return [*words, "--remount-ro", "/", "--", *map(str, program)]


class Rule(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int), ("a", ctypes.c_uint64), ("b", ctypes.c_uint64)]


def rules(names):
    """A libseccomp filter that allows only these calls. A call in another processor mode, such as 32-bit, ends the program."""
    lib = ctypes.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype, lib.seccomp_init.argtypes = ctypes.c_void_p, [ctypes.c_uint32]
    lib.seccomp_load.argtypes = lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(Rule)]
    made = lib.seccomp_init(NO)
    good = bool(made)
    only = ONLY if "mmap" in names else {**ONLY, "mmap": ((2, 4, 0),), "mprotect": ((2, 4, 0),)}   # Memory, but never memory that runs.
    for name in dict.fromkeys([*names, *only]):
        parts = [Rule(argument, 7, bits, value) for argument, bits, value in only.get(name, ())]   # 7: "these bits have this value"
        good = good and lib.seccomp_rule_add_array(made, YES, lib.seccomp_syscall_resolve_name(name.encode()), len(parts), (Rule * len(parts))(*parts)) == 0
    if not good:
        raise RuntimeError("no filter")
    return lib, made


def sheet():
    """The same for a program that isn't ours, as an open file for bubblewrap's --seccomp."""
    lib, made = rules(CALLS + START)
    file = os.memfd_create("rules")
    if lib.seccomp_export_bpf(made, file) != 0:
        raise RuntimeError("no filter")
    lib.seccomp_release(made)
    os.lseek(file, 0, os.SEEK_SET)
    return file


def lock(memory=768 << 20, files=64):
    """From here on this program can't open a file, call out, start anything, or make code out of what it was sent."""
    for what, most in ((resource.RLIMIT_AS, memory), (resource.RLIMIT_NOFILE, files), (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(what, (most, most))
    lib, made = rules(CALLS)
    if lib.seccomp_load(made) != 0:
        raise RuntimeError("the room didn't lock")
