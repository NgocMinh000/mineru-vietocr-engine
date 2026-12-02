from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, IncomingMessage, Message

from .settings import Settings


MessageHandler = Callable[[IncomingMessage], Awaitable[None]]


class Broker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.connection: aio_pika.abc.AbstractRobustConnection | None = None
        self.channel: aio_pika.abc.AbstractChannel | None = None

    async def connect(self) -> None:
        self.connection = await aio_pika.connect_robust(self.settings.rabbitmq_url)
        self.channel = await self.connection.channel(publisher_confirms=True)
        await self.channel.set_qos(prefetch_count=self.settings.rabbitmq_prefetch)
        await self._declare_topology()

    async def close(self) -> None:
        if self.connection is not None:
            await self.connection.close()
        self.connection = None
        self.channel = None

    def _channel(self) -> aio_pika.abc.AbstractChannel:
        if self.channel is None:
            raise RuntimeError("broker is not connected")
        return self.channel

    async def _declare_topology(self) -> None:
        channel = self._channel()
        commands = await channel.declare_exchange(
            self.settings.command_exchange, ExchangeType.DIRECT, durable=True
        )
        dead = await channel.declare_exchange(
            self.settings.dead_exchange, ExchangeType.DIRECT, durable=True
        )
        await channel.declare_exchange(
            self.settings.event_exchange, ExchangeType.TOPIC, durable=True
        )
        queue = await channel.declare_queue(
            self.settings.command_queue,
            durable=True,
            arguments={
                "x-queue-type": "quorum",
                "x-dead-letter-exchange": self.settings.dead_exchange,
                "x-dead-letter-routing-key": self.settings.dead_queue,
            },
        )
        await queue.bind(commands, routing_key=self.settings.command_routing_key)
        dead_queue = await channel.declare_queue(
            self.settings.dead_queue,
            durable=True,
            arguments={"x-queue-type": "quorum"},
        )
        await dead_queue.bind(dead, routing_key=self.settings.dead_queue)

    async def publish(
        self, exchange_name: str, routing_key: str, payload: dict[str, Any]
    ) -> None:
        exchange = await self._channel().get_exchange(exchange_name, ensure=True)
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode(
            "utf-8"
        )
        confirmed = await exchange.publish(
            Message(
                body=body,
                content_type="application/json",
                delivery_mode=DeliveryMode.PERSISTENT,
                message_id=str(payload.get("event_id", "")),
                correlation_id=str(payload.get("job_id", "")),
            ),
            routing_key=routing_key,
            mandatory=True,
        )
        if confirmed is False:
            raise RuntimeError("RabbitMQ did not confirm published message")

    async def consume(self, handler: MessageHandler) -> None:
        queue = await self._channel().get_queue(self.settings.command_queue, ensure=True)
        await queue.consume(handler, no_ack=False)

    async def ping(self) -> bool:
        return self.connection is not None and not self.connection.is_closed

    async def command_queue_depth(self) -> int:
        queue = await self._channel().get_queue(self.settings.command_queue, ensure=True)
        declaration = queue.declaration_result
        return int(declaration.message_count or 0)
