"""Test-only subprocess. The production server has no delay or marker arguments."""

import asyncio
import sys
from pathlib import Path

from platform_core.mcp_server import LocalTools, ReportOutput, SourceArguments, serve


class SlowTools(LocalTools):
    async def generate_business_report(self, args: SourceArguments) -> ReportOutput:
        marker = Path(sys.argv[1])
        marker.with_suffix(".started").touch()
        try:
            await asyncio.sleep(30)
        finally:
            marker.with_suffix(".finished").touch()
        return await super().generate_business_report(args)


if __name__ == "__main__":
    asyncio.run(serve(SlowTools({}), timeout_seconds=float(sys.argv[2])))
