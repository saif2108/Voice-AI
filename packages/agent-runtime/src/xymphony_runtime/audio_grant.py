"""Short local audio grants. Business operations NEVER use this cache."""

from collections.abc import Awaitable, Callable
from time import monotonic


class AudioOwnershipGrant:
    def __init__(
        self,
        verify: Callable[[], Awaitable[float | None]],
        *,
        clock: Callable[[], float] = monotonic,
        lifetime: float = 0.1,
    ) -> None:
        if not 0 < lifetime <= 0.1:
            raise ValueError("Audio grants must expire within 100ms")
        self.verify = verify
        self.clock = clock
        self.lifetime = lifetime
        self.expires = 0.0

    async def __call__(self) -> None:
        started = self.clock()
        if started < self.expires:
            return
        self.expires = 0.0
        lease_remaining = await self.verify()
        # Slow SQL must not extend a grant beyond the time at which it began.
        self.expires = started + min(
            self.lifetime,
            max(0.0, lease_remaining) if lease_remaining is not None else self.lifetime,
        )

    def invalidate(self) -> None:
        self.expires = 0.0
