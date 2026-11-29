"""Локальные команды руки. Цех и лицензии через этот пульт не ходят."""

from fastapi import APIRouter

from robot_pc.contracts.commands import ConsoleCommand

router = APIRouter(prefix="/console", tags=["console"])


@router.post("/commands")
async def submit_command(command: ConsoleCommand) -> dict[str, str]:
    return {"status": "pending", "correlation_id": command.correlation_id}
