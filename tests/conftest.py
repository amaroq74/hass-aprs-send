"""Shared fixtures and helpers."""

import asyncio

import pytest


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Let Home Assistant load this integration in every test."""


class FakeServer:
    """A listening TCP server on 127.0.0.1 that records what it reads."""

    def __init__(self):
        self.port = 0
        self.received = b""
        self._server = None
        self._writers = []

    async def start(self, handler):
        async def _on_connect(reader, writer):
            self._writers.append(writer)
            real_feed = reader.feed_data

            def feed_data(data):
                self.received += data
                real_feed(data)

            reader.feed_data = feed_data
            try:
                await handler(reader, writer)
            finally:
                writer.close()

        self._server = await asyncio.start_server(_on_connect, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def close(self):
        self._server.close()
        for writer in self._writers:
            writer.close()
        await self._server.wait_closed()


@pytest.fixture
async def fake_server(socket_enabled):
    """Factory: start a FakeServer running the given async handler."""
    servers = []

    async def factory(handler):
        server = FakeServer()
        await server.start(handler)
        servers.append(server)
        return server

    yield factory
    for server in servers:
        await server.close()
