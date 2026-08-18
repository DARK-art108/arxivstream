"""Explicit process lifecycle and dependency container."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, TypeVar, cast

from arxivstream.config import Settings, get_settings

T = TypeVar("T")


class ResourceNotRegisteredError(LookupError):
    """A requested container resource has not been registered."""


@dataclass(slots=True)
class Container:
    """Small typed registry owning the process's async resources."""

    settings: Settings
    _resources: dict[type[Any], Any] = field(default_factory=dict)
    _stack: AsyncExitStack = field(default_factory=AsyncExitStack)

    def register(self, resource_type: type[T], resource: T) -> T:
        """Register one singleton resource by its public contract."""
        if resource_type in self._resources:
            msg = f"resource already registered: {resource_type.__qualname__}"
            raise ValueError(msg)
        self._resources[resource_type] = resource
        return resource

    def resolve(self, resource_type: type[T]) -> T:
        """Resolve a registered singleton resource."""
        try:
            return cast("T", self._resources[resource_type])
        except KeyError as error:
            msg = f"resource not registered: {resource_type.__qualname__}"
            raise ResourceNotRegisteredError(msg) from error

    def add_shutdown_callback(self, callback: Callable[[], Any]) -> None:
        """Register a synchronous shutdown callback."""
        self._stack.callback(callback)

    def add_async_shutdown_callback(self, callback: Callable[[], Awaitable[Any]]) -> None:
        """Register an asynchronous shutdown callback."""
        self._stack.push_async_callback(callback)

    async def close(self) -> None:
        """Close resources in reverse registration order."""
        await self._stack.aclose()
        self._resources.clear()


@asynccontextmanager
async def application_lifecycle(
    settings: Settings | None = None,
) -> AsyncIterator[Container]:
    """Build and reliably tear down the application container."""
    container = Container(settings=settings or get_settings())
    try:
        yield container
    finally:
        await container.close()
