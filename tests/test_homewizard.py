import unittest
from urllib.error import URLError

from devices import Device
from homewizard import Connections, HostResolver, Reader

METER = Device("p1meter-TEST", "token-m")
BATTERY = Device("battery-TEST", "token-b")


class FakeStore:
    def __init__(self, *devices):
        self._devices = list(devices)

    def devices(self):
        return self._devices


class ScriptedFetch:
    """Returns the next scripted result per host; an exception instance is raised."""

    def __init__(self, script):
        self.script = {host: list(results) for host, results in script.items()}

    def __call__(self, host, token):
        result = self.script[host].pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeResponse:
    def __init__(self, status, body):
        self.status, self._body = status, body

    def read(self):
        return self._body


class FakeConnection:
    """Answers with the given (status, body) pairs; an exception instance is raised."""

    def __init__(self, answers):
        self.answers = list(answers)

    def request(self, method, path, headers):
        if isinstance(self.answers[0], Exception):
            raise self.answers.pop(0)

    def getresponse(self):
        return FakeResponse(*self.answers.pop(0))

    def close(self):
        pass


class Connector:
    """Hands out the scripted connections in order and counts them."""

    def __init__(self, *connections):
        self.connections = list(connections)
        self.count = 0

    def __call__(self, host):
        self.count += 1
        return self.connections.pop(0)


def resolver():
    return HostResolver(resolve=lambda name: name)


class ReaderTest(unittest.TestCase):
    def test_keeps_the_last_good_reading_of_an_unreachable_device(self):
        # Given a battery that answers once and then times out
        fetch = ScriptedFetch({"battery-TEST.local": [{"power_w": 100}, URLError("timed out")]})
        reader = Reader(FakeStore(BATTERY), fetch=fetch, resolve=resolver())
        reader.read()

        # When it is read again
        snapshot = reader.read()

        # Then the old reading is kept and the battery is marked offline
        self.assertEqual(snapshot.values["battery-TEST"], {"power_w": 100})
        self.assertEqual(snapshot.offline, {"battery-TEST"})

    def test_a_device_that_answers_again_is_no_longer_offline(self):
        # Given a meter that failed once
        fetch = ScriptedFetch({"p1meter-TEST.local": [OSError("down"), {"power_w": 5}]})
        reader = Reader(FakeStore(METER), fetch=fetch, resolve=resolver())
        reader.read()

        # When it answers on the next read
        snapshot = reader.read()

        # Then it is online with the new reading
        self.assertEqual(snapshot.offline, set())
        self.assertEqual(snapshot.values["p1meter-TEST"], {"power_w": 5})

    def test_one_failing_device_does_not_block_the_others(self):
        # Given a meter that fails and a battery that answers
        fetch = ScriptedFetch({"p1meter-TEST.local": [ValueError("bad json")],
                               "battery-TEST.local": [{"power_w": 7}]})
        reader = Reader(FakeStore(METER, BATTERY), fetch=fetch, resolve=resolver())

        # When both are read
        snapshot = reader.read()

        # Then the battery reading is still there
        self.assertEqual(snapshot.values["battery-TEST"], {"power_w": 7})


class HostResolverTest(unittest.TestCase):
    def test_reuses_a_cached_address(self):
        # Given a resolver that has resolved a name
        lookups = []
        resolve = HostResolver(resolve=lambda name: lookups.append(name) or "10.0.0.1", clock=lambda: 0)
        resolve("battery-TEST")

        # When the same name is resolved again
        address = resolve("battery-TEST")

        # Then the network is asked only once
        self.assertEqual((address, lookups), ("10.0.0.1", ["battery-TEST.local"]))

    def test_a_forgotten_name_is_resolved_again(self):
        # Given a cached name that was forgotten after a failure
        lookups = []
        resolve = HostResolver(resolve=lambda name: lookups.append(name) or "10.0.0.1", clock=lambda: 0)
        resolve("battery-TEST")
        resolve.forget("battery-TEST")

        # When it is resolved again
        resolve("battery-TEST")

        # Then the network is asked again
        self.assertEqual(len(lookups), 2)



class ReaderExtrasTest(unittest.TestCase):
    def test_remembers_when_a_device_went_offline(self):
        # Given a meter that fails at t=100 and again at t=110
        fetch = ScriptedFetch({"p1meter-TEST.local": [OSError("down"), OSError("down")]})
        clock = iter([100, 110])
        reader = Reader(FakeStore(METER), fetch=fetch, resolve=resolver(), clock=lambda: next(clock))
        reader.read()

        # When it is read again
        snapshot = reader.read()

        # Then it counts as offline since the first failure
        self.assertEqual(snapshot.offline_since, {"p1meter-TEST": 100})

    def test_reads_the_battery_mode_once_a_minute(self):
        # Given a meter read every 10 s for a minute and a half
        calls = []
        now = [0]
        reader = Reader(FakeStore(METER), fetch=lambda host, token: {"power_w": 1}, resolve=resolver(),
                        fetch_group=lambda host, token: calls.append(now[0]) or {}, clock=lambda: now[0])

        # When it is read
        for now[0] in range(0, 91, 10):
            reader.read()

        # Then the battery mode was fetched at 0 and 60 s only
        self.assertEqual(calls, [0, 60])


class ConnectionsTest(unittest.TestCase):
    def test_keeps_the_connection_open_between_requests(self):
        # Given a host that answers twice
        connect = Connector(FakeConnection([(200, b'{"a": 1}'), (200, b'{"a": 2}')]))
        connections = Connections(connect)

        # When it is asked twice
        connections.get_json("host", {}, "/api/measurement")
        second = connections.get_json("host", {}, "/api/measurement")

        # Then one connection served both
        self.assertEqual((second, connect.count), ({"a": 2}, 1))

    def test_reconnects_once_when_the_device_closed_an_idle_connection(self):
        # Given a kept-open connection that the device has closed meanwhile
        connect = Connector(FakeConnection([(200, b"{}"), ConnectionResetError()]),
                            FakeConnection([(200, b'{"a": 3}')]))
        connections = Connections(connect)
        connections.get_json("host", {}, "/api/measurement")

        # When it is asked again
        answer = connections.get_json("host", {}, "/api/measurement")

        # Then a fresh connection answers
        self.assertEqual((answer, connect.count), ({"a": 3}, 2))

    def test_an_error_status_is_a_network_error(self):
        # Given a device that refuses the token
        connections = Connections(Connector(FakeConnection([(401, b"")])))

        # When it is asked
        # Then the failure looks like any other network error
        with self.assertRaises(OSError):
            connections.get_json("host", {}, "/api/measurement")


if __name__ == "__main__":
    unittest.main()
