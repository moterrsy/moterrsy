#!/usr/bin/env python3
"""Office 365 Calendar Tool - CLI utility for managing Office 365 calendar events"""

import asyncio
import json
import os
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
import calendar as py_calendar

import click
from dotenv import load_dotenv
from azure.identity import DeviceCodeCredential, InteractiveClientCredential, DefaultAzureCredential
import aiohttp

load_dotenv()

GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"
TENANT_ID = os.getenv("AZURE_TENANT_ID", "common")
CLIENT_ID = os.getenv("AZURE_CLIENT_ID", "")
SCOPES = ["Calendars.Read", "Calendars.ReadWrite"]


class CalendarAPIClient:
    """Office 365 Calendar API client"""

    def __init__(self):
        self.session: Optional[aiohttp.ClientSession] = None
        self.credential = None
        self.access_token = None

    async def initialize(self):
        """Initialize authentication and session"""
        self.session = aiohttp.ClientSession()
        try:
            self.credential = InteractiveClientCredential(
                tenant_id=TENANT_ID,
                client_id=CLIENT_ID
            )
        except Exception:
            self.credential = DefaultAzureCredential()

        await self._refresh_token()

    async def _refresh_token(self):
        """Refresh access token"""
        try:
            token = self.credential.get_token(*SCOPES)
            self.access_token = token.token
        except Exception as e:
            raise Exception(f"Authentication failed: {e}")

    async def request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        """Make authenticated request to Graph API"""
        if not self.session:
            raise Exception("Client not initialized")

        url = f"{GRAPH_API_BASE}{endpoint}"
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json"
        }

        async with self.session.request(method, url, headers=headers, **kwargs) as resp:
            if resp.status == 401:
                await self._refresh_token()
                headers["Authorization"] = f"Bearer {self.access_token}"
                async with self.session.request(method, url, headers=headers, **kwargs) as retry:
                    return await retry.json()

            if resp.status >= 400:
                text = await resp.text()
                raise Exception(f"API Error {resp.status}: {text}")

            return await resp.json() if resp.status != 204 else {}

    async def get_events(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """Get calendar events for date range"""
        filter_query = f"start/dateTime ge '{start_date}' and end/dateTime le '{end_date}'"
        endpoint = f"/me/events?$filter={filter_query}&$orderby=start/dateTime&$top=100"
        result = await self.request("GET", endpoint)
        return result.get("value", [])

    async def get_event_by_id(self, event_id: str) -> Dict[str, Any]:
        """Get single event by ID"""
        return await self.request("GET", f"/me/events/{event_id}")

    async def create_event(self, title: str, start: str, end: str,
                          description: str = "", location: str = "",
                          is_reminder: bool = True) -> Dict[str, Any]:
        """Create calendar event"""
        event = {
            "subject": title,
            "start": {"dateTime": start, "timeZone": "UTC"},
            "end": {"dateTime": end, "timeZone": "UTC"},
            "bodyPreview": description,
            "location": {"displayName": location} if location else None,
            "isReminderOn": is_reminder,
            "reminderMinutesBeforeStart": 15
        }
        if not location:
            del event["location"]

        return await self.request("POST", "/me/events", json=event)

    async def update_event(self, event_id: str, **kwargs) -> Dict[str, Any]:
        """Update event"""
        return await self.request("PATCH", f"/me/events/{event_id}", json=kwargs)

    async def delete_event(self, event_id: str) -> bool:
        """Delete event"""
        await self.request("DELETE", f"/me/events/{event_id}")
        return True

    async def search_events(self, query: str) -> List[Dict[str, Any]]:
        """Search events"""
        endpoint = f"/me/events?$search=\"{query}\"&$top=50"
        result = await self.request("GET", endpoint)
        return result.get("value", [])

    async def close(self):
        """Close session"""
        if self.session:
            await self.session.close()


def format_event(event: Dict[str, Any]) -> str:
    """Format event for display"""
    subject = event.get("subject", "(No title)")
    start = event.get("start", {}).get("dateTime", "")
    end = event.get("end", {}).get("dateTime", "")
    location = event.get("location", {}).get("displayName", "")
    organizer = event.get("organizer", {}).get("emailAddress", {}).get("name", "")

    try:
        start_dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end_dt = datetime.fromisoformat(end.replace("Z", "+00:00"))
        start_str = start_dt.strftime("%H:%M")
        end_str = end_dt.strftime("%H:%M")
    except:
        start_str = start
        end_str = end

    location_str = f" @ {location}" if location else ""
    organizer_str = f" (by {organizer})" if organizer else ""

    return f"  {start_str}-{end_str}: {subject}{location_str}{organizer_str}"


async def get_today_events(client: CalendarAPIClient) -> List[Dict[str, Any]]:
    """Get today's events"""
    now = datetime.utcnow()
    start_date = now.date().isoformat()
    end_date = (now.date() + timedelta(days=1)).isoformat()

    start_iso = f"{start_date}T00:00:00"
    end_iso = f"{end_date}T23:59:59"

    return await client.get_events(start_iso, end_iso)


async def get_week_events(client: CalendarAPIClient, date_str: Optional[str] = None) -> List[Dict[str, Any]]:
    """Get week's events"""
    if date_str:
        try:
            target_date = datetime.fromisoformat(date_str).date()
        except:
            target_date = datetime.utcnow().date()
    else:
        target_date = datetime.utcnow().date()

    # Get Monday of this week
    monday = target_date - timedelta(days=target_date.weekday())
    sunday = monday + timedelta(days=6)

    start_iso = f"{monday.isoformat()}T00:00:00"
    end_iso = f"{sunday.isoformat()}T23:59:59"

    return await client.get_events(start_iso, end_iso)


async def get_month_events(client: CalendarAPIClient, month: Optional[int] = None,
                          year: Optional[int] = None) -> List[Dict[str, Any]]:
    """Get month's events"""
    now = datetime.utcnow()
    month = month or now.month
    year = year or now.year

    first_day = datetime(year, month, 1)
    last_day = first_day + timedelta(days=32)
    last_day = last_day.replace(day=1) - timedelta(days=1)

    start_iso = f"{first_day.date().isoformat()}T00:00:00"
    end_iso = f"{last_day.date().isoformat()}T23:59:59"

    return await client.get_events(start_iso, end_iso)


def print_today(events: List[Dict[str, Any]]):
    """Print today's events"""
    now = datetime.utcnow()
    click.echo(f"\n📅 Today's Events - {now.strftime('%Y-%m-%d')}")
    click.echo("=" * 80)

    if not events:
        click.echo("  No events scheduled for today")
        return

    for event in events:
        click.echo(format_event(event))


def print_week(events: List[Dict[str, Any]], start_date: datetime):
    """Print week view"""
    monday = start_date - timedelta(days=start_date.weekday())
    sunday = monday + timedelta(days=6)

    click.echo(f"\n📅 Week View - {monday.date()} to {sunday.date()}")
    click.echo("=" * 80)

    if not events:
        click.echo("  No events scheduled this week")
        return

    # Group by date
    events_by_date = {}
    for event in events:
        start = event.get("start", {}).get("dateTime", "")
        try:
            event_date = datetime.fromisoformat(start.replace("Z", "+00:00")).date()
            if event_date not in events_by_date:
                events_by_date[event_date] = []
            events_by_date[event_date].append(event)
        except:
            pass

    for day_offset in range(7):
        current_date = monday + timedelta(days=day_offset)
        day_name = current_date.strftime("%A")
        click.echo(f"\n{day_name} ({current_date}):")

        if current_date in events_by_date:
            for event in sorted(events_by_date[current_date],
                              key=lambda e: e.get("start", {}).get("dateTime", "")):
                click.echo(format_event(event))
        else:
            click.echo("  No events")


def print_month(events: List[Dict[str, Any]], year: int, month: int):
    """Print month view"""
    click.echo(f"\n📅 Month View - {datetime(year, month, 1).strftime('%B %Y')}")
    click.echo("=" * 80)

    # Group events by date
    events_by_date = {}
    for event in events:
        start = event.get("start", {}).get("dateTime", "")
        try:
            event_date = datetime.fromisoformat(start.replace("Z", "+00:00")).date()
            if event_date not in events_by_date:
                events_by_date[event_date] = []
            events_by_date[event_date].append(event)
        except:
            pass

    # Print calendar
    cal = py_calendar.monthcalendar(year, month)
    weekdays = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    click.echo(" ".join(f"{day:>3}" for day in weekdays))
    click.echo("-" * 28)

    for week in cal:
        week_str = ""
        for day in week:
            if day == 0:
                week_str += "    "
            else:
                has_event = any(
                    d.day == day for d in events_by_date.keys()
                    if d.month == month and d.year == year
                )
                marker = "*" if has_event else " "
                week_str += f"{day:2}{marker} "
        click.echo(week_str)

    # Print events for the month
    if events_by_date:
        click.echo("\n📌 Events this month:")
        for date_key in sorted(events_by_date.keys()):
            click.echo(f"\n  {date_key.strftime('%A, %B %d')}:")
            for event in events_by_date[date_key]:
                click.echo(format_event(event))


@click.group()
def cli():
    """Office 365 Calendar Management Tool"""
    pass


@cli.command()
def today():
    """Show today's events"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            events = await get_today_events(client)
            print_today(events)
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("date", required=False)
def week(date: Optional[str]):
    """Show week view"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            if date:
                try:
                    target_date = datetime.fromisoformat(date)
                except:
                    click.echo(f"Invalid date format: {date}. Use YYYY-MM-DD")
                    return
            else:
                target_date = datetime.utcnow()

            events = await get_week_events(client, date)
            print_week(events, target_date)
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("month", type=int, required=False)
@click.argument("year", type=int, required=False)
def month(month: Optional[int], year: Optional[int]):
    """Show month view"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            now = datetime.utcnow()
            month_val = month or now.month
            year_val = year or now.year
            events = await get_month_events(client, month_val, year_val)
            print_month(events, year_val, month_val)
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("start_date")
@click.argument("end_date")
def list_events(start_date: str, end_date: str):
    """List events in date range (YYYY-MM-DD format)"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            start_iso = f"{start_date}T00:00:00"
            end_iso = f"{end_date}T23:59:59"
            events = await client.get_events(start_iso, end_iso)

            click.echo(f"\n📅 Events from {start_date} to {end_date}")
            click.echo("=" * 80)

            if not events:
                click.echo("  No events found")
                return

            for event in events:
                click.echo(format_event(event))
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("title")
@click.argument("start_date")
@click.argument("end_date")
@click.option("--description", default="", help="Event description")
@click.option("--location", default="", help="Event location")
def create(title: str, start_date: str, end_date: str, description: str, location: str):
    """Create calendar event"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            try:
                start_dt = datetime.fromisoformat(start_date)
                end_dt = datetime.fromisoformat(end_date)
            except:
                click.echo("Invalid date format. Use ISO format (YYYY-MM-DDTHH:MM:SS)")
                return

            event = await client.create_event(
                title, start_dt.isoformat(), end_dt.isoformat(),
                description, location
            )
            click.echo(f"✓ Event created: {event.get('subject')}")
            click.echo(f"  ID: {event.get('id')}")
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("event_id")
def delete(event_id: str):
    """Delete calendar event"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            await client.delete_event(event_id)
            click.echo("✓ Event deleted")
        finally:
            await client.close()

    asyncio.run(run())


@cli.command()
@click.argument("query")
def search(query: str):
    """Search calendar events"""
    async def run():
        client = CalendarAPIClient()
        try:
            await client.initialize()
            events = await client.search_events(query)

            click.echo(f"\n📅 Search Results for '{query}'")
            click.echo("=" * 80)

            if not events:
                click.echo("  No events found")
                return

            for event in events:
                click.echo(format_event(event))
        finally:
            await client.close()

    asyncio.run(run())


if __name__ == "__main__":
    if not CLIENT_ID:
        print("Error: AZURE_CLIENT_ID not set in environment variables")
    else:
        cli()
