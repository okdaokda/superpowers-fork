"""Drive unlock_tests / approve_commit through a pseudo-terminal, as a person would.

Usage: tdd-pty-unlock.py BIN right|wrong [ARGS...]
Reads the word the command asks for and types it (or a wrong one), then
relays the command's output and exit code.
"""

import os
import pty
import re
import sys


def main():
    bin_path, mode, extra = sys.argv[1], sys.argv[2], sys.argv[3:]
    pid, fd = pty.fork()
    if pid == 0:
        os.execv("/bin/bash", ["bash", bin_path, *extra])
    buf = b""
    while not re.search(rb"Type \S+ to \w+: ", buf):
        chunk = os.read(fd, 1024)
        if not chunk:
            break
        buf += chunk
    m = re.search(rb"Type (\S+) to \w+: ", buf)
    word = m.group(1) if m and mode == "right" else b"nope-0000"
    os.write(fd, word + b"\n")
    rest = b""
    while True:
        try:
            chunk = os.read(fd, 1024)
        except OSError:
            break
        if not chunk:
            break
        rest += chunk
    _, status = os.waitpid(pid, 0)
    sys.stdout.write((buf + rest).decode(errors="replace"))
    sys.exit(os.waitstatus_to_exitcode(status))


if __name__ == "__main__":
    main()
