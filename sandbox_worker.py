"""JSON transport for the agent worker inside a container."""

import json
import os
import sys

# Isolated Python omits the script directory from sys.path.
if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(__file__))

from agent_loader import AgentSpec
from agent_runner import _worker_main
from state import AgentState

MAX_REPLY = 8192


class WorkerConnection:
    def __init__(self, output):
        self.output = output

    def send(self, message):
        if message[0] in ("load_error", "error"):
            message = (*message[:-1], message[-1][-1024:])
        data = json.dumps(message, ensure_ascii=True).encode("ascii") + b"\n"
        if len(data) > MAX_REPLY:
            raise ValueError("Agent response is too large.")
        self.output.write(data)
        self.output.flush()

    def recv(self):
        line = sys.stdin.buffer.readline()
        if not line:
            raise EOFError
        message = json.loads(line)
        if message[0] != "state":
            return message
        state = message[1]
        state["cells"] = tuple(tuple(row) for row in state["cells"])
        state["my_pos"] = tuple(state["my_pos"])
        state["opp_pos"] = tuple(state["opp_pos"])
        return "state", AgentState(**state)

    def close(self):
        self.output.close()


if __name__ == "__main__":
    # Keep ordinary print() and subprocess stdout out of the protocol.
    with os.fdopen(os.dup(sys.stdout.fileno()), "wb") as protocol, open(os.devnull, "wb") as discard:
        os.dup2(discard.fileno(), sys.stdout.fileno())
        _worker_main(WorkerConnection(protocol), AgentSpec(*sys.argv[1:]), os.path.dirname(__file__))
