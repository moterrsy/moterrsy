#!/usr/bin/env python3
"""Office 365 Email TUI Client - Full-featured terminal email client for Microsoft Office 365"""

import asyncio
import json
import os
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from html.parser import HTMLParser

from textual.app import ComposeResult, on
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import Header, Footer, Button, Input, Static, Label, TextArea, ListView, ListItem
from textual.screen import Screen
from textual.binding import Binding
from textual.app import App
from textual.reactive import reactive
from dotenv import load_dotenv
from azure.identity import DeviceCodeCredential, InteractiveClientCredential, DefaultAzureCredential
import aiohttp
import html2text

load_dotenv()

CACHE_DIR = Path.home() / ".cache" / "office365_tui"
DB_PATH = CACHE_DIR / "mail_cache.db"
TOKEN_CACHE_PATH = CACHE_DIR / "token_cache.json"

GRAPH_API_BASE = "https://graph.microsoft.com/v1.0"
TENANT_ID = os.getenv("AZURE_TENANT_ID", "common")
CLIENT_ID = os.getenv("AZURE_CLIENT_ID", "")
SCOPES = ["Mail.Read", "Mail.ReadWrite", "Mail.Send", "Calendars.Read", "Calendars.ReadWrite"]


class HTMLToTextParser(HTMLParser):
    """Parse HTML to plain text"""
    def __init__(self):
        super().__init__()
        self.text = []

    def handle_data(self, data):
        text = data.strip()
        if text:
            self.text.append(text)

    def get_text(self):
        return "\n".join(self.text)


class GraphAPIClient:
    """Microsoft Graph API client"""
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

    async def get_messages(self, folder: str = "inbox", skip: int = 0, top: int = 20) -> Dict[str, Any]:
        """Get messages from mailbox"""
        endpoint = f"/me/mailFolders/{folder}/messages"
        params = {"$skip": skip, "$top": top, "$orderby": "receivedDateTime desc"}
        return await self.request("GET", f"{endpoint}?{'&'.join(f'${k}={v}' for k, v in params.items())}")

    async def get_message(self, message_id: str) -> Dict[str, Any]:
        """Get full message content"""
        return await self.request("GET", f"/me/messages/{message_id}")

    async def send_message(self, to_recipients: List[str], subject: str, body: str,
                          cc: Optional[List[str]] = None, bcc: Optional[List[str]] = None) -> bool:
        """Send email message"""
        message = {
            "message": {
                "subject": subject,
                "body": {"contentType": "HTML", "content": body},
                "toRecipients": [{"emailAddress": {"address": addr}} for addr in to_recipients],
                "ccRecipients": [{"emailAddress": {"address": addr}} for addr in (cc or [])],
                "bccRecipients": [{"emailAddress": {"address": addr}} for addr in (bcc or [])]
            },
            "saveToSentItems": True
        }
        await self.request("POST", "/me/sendMail", json=message)
        return True

    async def update_message(self, message_id: str, **kwargs) -> bool:
        """Update message properties"""
        await self.request("PATCH", f"/me/messages/{message_id}", json=kwargs)
        return True

    async def delete_message(self, message_id: str) -> bool:
        """Delete message"""
        await self.request("DELETE", f"/me/messages/{message_id}")
        return True

    async def get_folders(self) -> List[Dict[str, Any]]:
        """Get all mail folders"""
        result = await self.request("GET", "/me/mailFolders?$top=50")
        return result.get("value", [])

    async def search_messages(self, query: str) -> List[Dict[str, Any]]:
        """Search messages"""
        endpoint = f"/me/messages?$search=\"{query}\"&$top=20"
        result = await self.request("GET", endpoint)
        return result.get("value", [])

    async def get_events(self, start_date: str = None, end_date: str = None) -> List[Dict[str, Any]]:
        """Get calendar events"""
        params = []
        if start_date:
            params.append(f"$filter=start/dateTime ge '{start_date}'")
        if end_date:
            params.append(f"and end/dateTime le '{end_date}'")

        query = "&".join(params) if params else ""
        endpoint = f"/me/events?{query}&$top=50" if query else "/me/events?$top=50"
        result = await self.request("GET", endpoint)
        return result.get("value", [])

    async def close(self):
        """Close session"""
        if self.session:
            await self.session.close()


class EmailListItem(ListItem):
    """List item for email"""
    def __init__(self, email_data: Dict[str, Any]):
        self.email_data = email_data
        super().__init__()

    def render(self) -> str:
        sender = self.email_data.get("from", {}).get("emailAddress", {}).get("name", "Unknown")
        subject = self.email_data.get("subject", "(No subject)")
        received = self.email_data.get("receivedDateTime", "")
        is_read = self.email_data.get("isRead", True)

        try:
            dt = datetime.fromisoformat(received.replace("Z", "+00:00"))
            time_str = dt.strftime("%H:%M")
        except:
            time_str = ""

        read_indicator = " " if is_read else "●"
        return f"{read_indicator} [{time_str}] {sender[:20]:20} | {subject[:50]}"


class MessageViewWidget(ScrollableContainer):
    """Widget to display message content"""
    def __init__(self, message: Dict[str, Any]):
        super().__init__()
        self.message = message

    def render(self) -> str:
        subject = self.message.get("subject", "")
        sender = self.message.get("from", {}).get("emailAddress", {}).get("name", "")
        sender_email = self.message.get("from", {}).get("emailAddress", {}).get("address", "")
        received = self.message.get("receivedDateTime", "")
        body = self.message.get("bodyPreview", "")

        try:
            dt = datetime.fromisoformat(received.replace("Z", "+00:00"))
            date_str = dt.strftime("%Y-%m-%d %H:%M:%S")
        except:
            date_str = received

        content = f"""
{'='*80}
From: {sender} <{sender_email}>
Subject: {subject}
Date: {date_str}
{'='*80}

{body}
"""
        return content.strip()


class ComposeDialog(Screen):
    """Compose email dialog"""
    def __init__(self, to: str = "", subject: str = ""):
        super().__init__()
        self.to = to
        self.subject = subject
        self.result = None

    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("To:", id="to_label"),
            Input(value=self.to, id="to_input"),
            Label("CC:", id="cc_label"),
            Input(id="cc_input"),
            Label("Subject:", id="subject_label"),
            Input(value=self.subject, id="subject_input"),
            Label("Body:", id="body_label"),
            TextArea(id="body_input", text=""),
            Horizontal(
                Button("Send", id="send_btn", variant="primary"),
                Button("Cancel", id="cancel_btn"),
                id="compose_buttons"
            ),
            id="compose_container"
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "send_btn":
            self.result = {
                "to": self.query_one("#to_input", Input).value,
                "cc": self.query_one("#cc_input", Input).value,
                "subject": self.query_one("#subject_input", Input).value,
                "body": self.query_one("#body_input", TextArea).text
            }
            self.dismiss()
        elif event.button.id == "cancel_btn":
            self.dismiss()


class SearchDialog(Screen):
    """Search emails dialog"""
    def __init__(self):
        super().__init__()
        self.result = None

    def compose(self) -> ComposeResult:
        yield Vertical(
            Label("Search query:", id="search_label"),
            Input(id="search_input"),
            Horizontal(
                Button("Search", id="search_btn", variant="primary"),
                Button("Cancel", id="cancel_btn"),
            ),
        )

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "search_btn":
            self.result = self.query_one("#search_input", Input).value
            self.dismiss()
        elif event.button.id == "cancel_btn":
            self.dismiss()


class EmailTUIClient(App):
    """Main Email TUI Application"""

    BINDINGS = [
        Binding("j", "next_email", "Down"),
        Binding("k", "prev_email", "Up"),
        Binding("enter", "open_email", "Open"),
        Binding("c", "compose", "Compose"),
        Binding("r", "reply", "Reply"),
        Binding("f", "forward", "Forward"),
        Binding("slash", "search", "Search"),
        Binding("d", "delete", "Delete"),
        Binding("a", "archive", "Archive"),
        Binding("m", "toggle_read", "Toggle Read"),
        Binding("tab", "switch_panel", "Switch"),
        Binding("q", "quit", "Quit"),
    ]

    CSS = """
    Screen {
        layout: grid;
        grid-size: 2 1;
    }

    #email_list {
        width: 40%;
        border: solid $accent;
    }

    #message_view {
        width: 60%;
        border: solid $accent;
    }

    #status_bar {
        dock: bottom;
        height: 1;
    }

    #compose_container {
        width: 100%;
        height: 100%;
        border: solid $primary;
    }

    #to_label, #cc_label, #subject_label, #body_label {
        text-style: bold;
    }

    #compose_buttons {
        height: 1;
    }
    """

    current_folder = reactive("inbox")
    current_messages = []
    selected_index = 0

    def __init__(self):
        super().__init__()
        self.api_client = GraphAPIClient()
        self.messages = []
        self.folders = []
        self.current_message = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Horizontal(
            ListView(id="email_list"),
            Static(id="message_view"),
            id="main_area"
        )
        yield Label("Ready", id="status_bar")
        yield Footer()

    async def on_mount(self):
        """Initialize app on mount"""
        self.title = "Office 365 Email TUI Client"
        await self._update_status("Initializing...")

        try:
            await self.api_client.initialize()
            await self._update_status("Authenticated. Loading inbox...")
            await self._load_messages()
            await self._update_status("Ready")
        except Exception as e:
            await self._update_status(f"Error: {e}")

    async def _update_status(self, msg: str):
        """Update status bar"""
        self.query_one("#status_bar", Label).update(msg)

    async def _load_messages(self):
        """Load messages from current folder"""
        try:
            result = await self.api_client.get_messages(self.current_folder, skip=0, top=20)
            self.messages = result.get("value", [])

            list_view = self.query_one("#email_list", ListView)
            list_view.clear()

            for msg in self.messages:
                list_view.append(EmailListItem(msg))

            await self._update_status(f"Loaded {len(self.messages)} messages from {self.current_folder}")
        except Exception as e:
            await self._update_status(f"Error loading messages: {e}")

    def action_next_email(self):
        """Move to next email"""
        list_view = self.query_one("#email_list", ListView)
        if self.selected_index < len(self.messages) - 1:
            self.selected_index += 1
            list_view.index = self.selected_index
            self._show_message()

    def action_prev_email(self):
        """Move to previous email"""
        list_view = self.query_one("#email_list", ListView)
        if self.selected_index > 0:
            self.selected_index -= 1
            list_view.index = self.selected_index
            self._show_message()

    def action_open_email(self):
        """Open selected email"""
        self._show_message()

    def _show_message(self):
        """Display selected message"""
        if 0 <= self.selected_index < len(self.messages):
            self.current_message = self.messages[self.selected_index]
            view = self.query_one("#message_view", Static)
            view.update(MessageViewWidget(self.current_message).render())

    def action_compose(self):
        """Open compose dialog"""
        self.app.push_screen(ComposeDialog())

    async def action_reply(self):
        """Reply to current email"""
        if self.current_message:
            sender = self.current_message.get("from", {}).get("emailAddress", {}).get("address", "")
            subject = f"Re: {self.current_message.get('subject', '')}"
            self.app.push_screen(ComposeDialog(to=sender, subject=subject))

    async def action_forward(self):
        """Forward current email"""
        if self.current_message:
            subject = f"Fwd: {self.current_message.get('subject', '')}"
            body = self.current_message.get("bodyPreview", "")
            self.app.push_screen(ComposeDialog(subject=subject))

    async def action_search(self):
        """Search emails"""
        self.app.push_screen(SearchDialog())

    async def action_delete(self):
        """Delete current email"""
        if self.current_message:
            try:
                await self.api_client.delete_message(self.current_message["id"])
                await self._load_messages()
                await self._update_status("Email deleted")
            except Exception as e:
                await self._update_status(f"Error: {e}")

    async def action_archive(self):
        """Archive current email"""
        if self.current_message:
            try:
                await self.api_client.update_message(self.current_message["id"], categories=["archived"])
                await self._load_messages()
                await self._update_status("Email archived")
            except Exception as e:
                await self._update_status(f"Error: {e}")

    async def action_toggle_read(self):
        """Toggle read status"""
        if self.current_message:
            try:
                is_read = self.current_message.get("isRead", True)
                await self.api_client.update_message(
                    self.current_message["id"],
                    isRead=not is_read
                )
                self.current_message["isRead"] = not is_read
                await self._load_messages()
                await self._update_status("Read status updated")
            except Exception as e:
                await self._update_status(f"Error: {e}")

    def action_switch_panel(self):
        """Switch between panels"""
        pass

    async def on_unmount(self):
        """Cleanup on exit"""
        await self.api_client.close()


def main():
    """Run the application"""
    if not CLIENT_ID:
        print("Error: AZURE_CLIENT_ID not set in environment variables")
        return

    app = EmailTUIClient()
    app.run()


if __name__ == "__main__":
    main()
