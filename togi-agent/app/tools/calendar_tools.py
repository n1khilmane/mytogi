"""Calendar availability and meeting tools."""
from langchain_core.tools import tool


@tool
async def get_calendar_availability(
    start_date: str,
    end_date: str,
    duration_minutes: int = 30,
) -> list:
    """Check Google Calendar for free time slots between start_date and end_date.
    Dates should be ISO format (YYYY-MM-DD). Returns available slots during business hours."""
    raise NotImplementedError("Executed via graph node")


@tool
async def list_upcoming_meetings(days: int = 7) -> list:
    """List upcoming calendar events for the next N days.
    Includes attendees, location, and meeting links."""
    raise NotImplementedError("Executed via graph node")
