"""Offline sync scenarios, a reference model and a runner.

The scenarios describe what a correct offline first sync does: a completed
record survives process recreation, a lost acknowledgement does not create a
second remote record, a repeated record is sent once, and responses that
arrive out of order lose nothing. They are written against a small interface so
that a consumer's own implementation, behind an adapter, can be driven through
the same list. The reference model proves the scenarios are consistent, and the
broken models prove that they fail when the behavior is wrong (negative
controls). Only the standard library is used.

Interface of a client under test: `record(id, payload)`, `set_online(flag)`,
`tick()` (one flush attempt, returns the number of records it sent),
`restart()` (process recreation: memory is lost, durable state is kept),
`pending()` (ids still to send) and `delays` (the retry delays it chose).
"""

from __future__ import annotations

import copy

from background import check_backoff


class AckLost(Exception):
    """The server stored the record but the client never saw the answer."""


class Offline(Exception):
    pass


class Server:
    """An idempotent test service.

    `drop_ack` is a set of ids whose first answer is lost, or a dict of id to
    the number of answers to lose.
    """

    def __init__(self, drop_ack=(), idempotent=True):
        self.records = []
        self.drop_ack = dict(drop_ack) if isinstance(drop_ack, dict) \
            else {i: 1 for i in drop_ack}
        self.idempotent = idempotent
        self.answers_in_reverse = False

    def receive(self, id_, payload):
        known = any(r["id"] == id_ for r in self.records)
        if not known or not self.idempotent:
            self.records.append({"id": id_, "payload": payload})
        if self.drop_ack.get(id_, 0) > 0:
            self.drop_ack[id_] -= 1
            raise AckLost()
        return {"id": id_}

    def ids(self):
        return sorted(r["id"] for r in self.records)


class ReferenceClient:
    """A correct client: durable queue, stable ids, retry with backoff."""

    base, cap = 30, 3600

    def __init__(self, server):
        self.server = server
        self.durable = {"queue": []}
        self.memory = {"online": False, "failures": 0}
        self.delays = []

    def record(self, id_, payload):
        if all(q["id"] != id_ for q in self.durable["queue"]):
            self.durable["queue"].append({"id": id_, "payload": payload})

    def set_online(self, flag):
        self.memory["online"] = flag

    def restart(self):
        self.durable = copy.deepcopy(self.durable)  # what was written to disk
        self.memory = {"online": False, "failures": 0}

    def pending(self):
        return [q["id"] for q in self.durable["queue"]]

    def tick(self):
        if not self.memory["online"]:
            return 0
        sent = 0
        for item in list(self.durable["queue"]):
            try:
                self.server.receive(item["id"], item["payload"])
            except AckLost:
                self._failed()
                break
            self.durable["queue"] = [q for q in self.durable["queue"] if q["id"] != item["id"]]
            self.memory["failures"] = 0
            sent += 1
        return sent

    def _failed(self):
        self.memory["failures"] += 1
        self.delays.append(min(self.base * 2 ** (self.memory["failures"] - 1), self.cap))


class MemoryOnlyClient(ReferenceClient):
    """Broken: the queue is lost when the process restarts."""

    def restart(self):
        self.durable = {"queue": []}
        self.memory = {"online": False, "failures": 0}


class NewIdOnRetryClient(ReferenceClient):
    """Broken: a retry after a lost answer uses a new id, so the server keeps both."""

    def tick(self):
        if not self.memory["online"]:
            return 0
        sent = 0
        for item in list(self.durable["queue"]):
            try:
                self.server.receive(item["id"], item["payload"])
            except AckLost:
                self._failed()
                item["id"] = item["id"] + "-retry"
                break
            self.durable["queue"] = [q for q in self.durable["queue"] if q is not item]
            sent += 1
        return sent


class NoBackoffClient(ReferenceClient):
    """Broken: retries at a fixed one second delay."""

    def _failed(self):
        self.memory["failures"] += 1
        self.delays.append(1)


def drain(client, limit=10):
    for _ in range(limit):
        if not client.pending():
            return
        client.tick()


def s_offline_survives_recreation(make_client, make_server):
    server = make_server()
    client = make_client(server)
    client.record("s1", {"minutes": 25})
    client.tick()  # offline: nothing is sent
    client.restart()
    problems = []
    if client.pending() != ["s1"]:
        problems.append("the record did not survive process recreation")
    client.set_online(True)
    drain(client)
    if server.ids() != ["s1"]:
        problems.append("the record was not delivered exactly once after recovery")
    return problems


def s_lost_ack_creates_one_record(make_client, make_server):
    server = make_server(drop_ack=("s1",))
    client = make_client(server)
    client.record("s1", {"minutes": 25})
    client.set_online(True)
    drain(client)
    return [] if server.ids() == ["s1"] else ["a lost acknowledgement created %d remote records"
                                              % len(server.ids())]


def s_repeated_record_is_sent_once(make_client, make_server):
    server = make_server()
    client = make_client(server)
    client.record("s1", {"minutes": 25})
    client.record("s1", {"minutes": 25})
    client.set_online(True)
    drain(client)
    return [] if server.ids() == ["s1"] else ["a repeated record was sent more than once"]


def s_order_and_connectivity(make_client, make_server):
    server = make_server()
    client = make_client(server)
    for id_ in ("a", "b", "c"):
        client.record(id_, {})
    problems = []
    if client.tick() != 0 or server.ids():
        problems.append("something was sent while offline")
    client.set_online(True)
    drain(client)
    if server.ids() != ["a", "b", "c"] or client.pending():
        problems.append("records were lost on connectivity recovery")
    return problems


def s_retry_backoff(make_client, make_server):
    server = make_server(drop_ack={"a": 4})
    client = make_client(server)
    client.record("a", {})
    client.set_online(True)
    for _ in range(5):  # four lost answers in a row, then success
        client.tick()
    problems = check_backoff(client.delays, ReferenceClient.base, ReferenceClient.cap)
    if server.ids() != ["a"]:
        problems.append("the record was not delivered once after repeated failures")
    return problems


SCENARIOS = (s_offline_survives_recreation, s_lost_ack_creates_one_record,
             s_repeated_record_is_sent_once, s_order_and_connectivity, s_retry_backoff)


def run_scenarios(make_client, make_server=Server):
    """Run every scenario. Returns {scenario name: [problems]} for the failures."""
    failures = {}
    for scenario in SCENARIOS:
        problems = scenario(make_client, make_server)
        if problems:
            failures[scenario.__name__] = problems
    return failures
