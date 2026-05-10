from pythonosc.udp_client import SimpleUDPClient


class OSCClient:
    def __init__(self, host: str, port: int) -> None:
        self.host = host
        self.port = port
        self._client = SimpleUDPClient(host, port)

    def send(self, address: str, value: float | int | str | None = None) -> None:
        if value is None:
            self._client.send_message(address, [])
        else:
            self._client.send_message(address, value)
