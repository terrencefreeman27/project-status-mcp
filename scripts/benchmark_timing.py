"""Time the tools and resources in demo mode. No network and no keys.

Every call goes through an in-process MCP client to the real server and the
real demo wiring. The numbers are server latency. They are not the time a
person or a model takes.

    .venv/bin/python scripts/benchmark_timing.py

Each row uses its own server. Setup, such as the preview that a confirm
needs, is not timed. A failed call stops the run with a nonzero exit.
"""

import argparse
import asyncio
import math
import platform
import time
from collections.abc import Awaitable, Callable
from importlib.metadata import version

from mcp import Client

from project_status.config import load_settings
from project_status.server import create_server
from project_status.wiring import build_app

STORED_PLANS = 10

# Untimed setup returns the token the timed call needs, or "".
Setup = Callable[[Client], Awaitable[str]]
Timed = Callable[[Client, str], Awaitable[None]]


async def call(client: Client, name: str, arguments: dict | None = None) -> dict:
    result = await client.call_tool(name, arguments or {})
    if result.is_error:
        raise RuntimeError(f"{name} failed: {result.content[0].text}")
    return result.structured_content


async def preview(client: Client) -> str:
    return (await call(client, "preview_status_update", {"project_key": "PORTAL"}))[
        "approval_token"
    ]


async def confirm(client: Client, token: str) -> None:
    result = await call(client, "confirm_action", {"approval_token": token})
    if result["outcome"] != "completed":
        raise RuntimeError(f"confirm_action ended {result['outcome']}.")


async def nothing(client: Client) -> str:
    return ""


async def list_projects(client: Client, token: str) -> None:
    await call(client, "list_projects")


async def get_status(client: Client, token: str) -> None:
    await call(client, "get_project_status", {"project_key": "PORTAL"})


async def preview_only(client: Client, token: str) -> None:
    await preview(client)


async def full_cycle(client: Client, token: str) -> None:
    await confirm(client, await preview(client))


async def read_projects(client: Client, token: str) -> None:
    await client.read_resource("status://projects")


async def read_approvals(client: Client, token: str) -> None:
    await client.read_resource("status://approvals")


async def read_audit(client: Client, token: str) -> None:
    await client.read_resource(f"status://audit/{token}")


# name, plans stored before the row starts, untimed setup per iteration, timed call
CASES: tuple[tuple[str, int, Setup, Timed], ...] = (
    ("list_projects", 0, nothing, list_projects),
    ("get_project_status", 0, nothing, get_status),
    ("preview_status_update", 0, nothing, preview_only),
    ("confirm_action", 0, preview, confirm),
    ("preview + confirm", 0, nothing, full_cycle),
    ("status://projects", 0, nothing, read_projects),
    ("status://approvals", STORED_PLANS, nothing, read_approvals),
    ("status://audit/{token}", STORED_PLANS, nothing, read_audit),
)


async def measure(
    stored: int, setup: Setup, timed: Timed, *, warmup: int, iterations: int
) -> list[float]:
    """Milliseconds for each measured iteration, sorted. The mode is fixed to demo."""
    server = create_server(build_app(load_settings({"STATUS_MODE": "demo"})))
    samples: list[float] = []
    async with Client(server) as client:
        seeded = ""
        for _index in range(stored):
            seeded = await preview(client)
        for index in range(warmup + iterations):
            token = await setup(client) or seeded
            started = time.perf_counter()
            await timed(client, token)
            elapsed = (time.perf_counter() - started) * 1000
            if index >= warmup:
                samples.append(elapsed)
    return sorted(samples)


def percentile(ordered: list[float], percent: int) -> float:
    """Nearest rank: always a value that was measured."""
    return ordered[math.ceil(len(ordered) * percent / 100) - 1]


def positive(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


async def main() -> None:
    parser = argparse.ArgumentParser(description="Time the demo server's tools and resources.")
    parser.add_argument("--iterations", type=positive, default=50)
    parser.add_argument("--warmup", type=positive, default=10)
    options = parser.parse_args()

    print(f"OS: {platform.platform()} ({platform.machine()})")
    print(f"Python: {platform.python_version()}, mcp {version('mcp')}")
    print(f"Mode: demo, in process. Iterations: {options.iterations} after {options.warmup} warmup")
    print()
    print("| Call | p50 ms | p95 ms | min ms | max ms |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for name, stored, setup, timed in CASES:
        ordered = await measure(
            stored, setup, timed, warmup=options.warmup, iterations=options.iterations
        )
        numbers = (percentile(ordered, 50), percentile(ordered, 95), ordered[0], ordered[-1])
        print(f"| `{name}` | " + " | ".join(f"{number:.2f}" for number in numbers) + " |")


if __name__ == "__main__":
    asyncio.run(main())
