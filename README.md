# Office 365 Email TUI Client & Calendar Tool

A full-featured terminal user interface (TUI) email client for Microsoft Office 365 with integrated calendar management capabilities. Built with Python and modern TUI components for seamless terminal-based email and calendar management.

## Features

### Email Client (`email_tui_client.py`)
- **Multi-folder browsing**: Inbox, Sent, Drafts, Trash, and custom folders
- **Email management**: Read, compose, send, reply, forward, delete, archive
- **Advanced search**: Find emails by sender, subject, date, and content
- **Rich message preview**: View full email content with formatting
- **Read/Unread status**: Track and toggle email read status
- **Attachment support**: List attachments in emails
- **Keyboard navigation**: Full keyboard shortcuts for power users
- **OAuth2 authentication**: Secure Microsoft account login
- **Professional TUI**: Modern terminal interface with mouse support
- **Message threading**: View email conversations
- **Real-time sync**: Automatic mail refresh (optional)

### Calendar Tool (`office365_calendar.py`)
- **Multiple views**: Day, week, and month calendar views
- **Event management**: Create, edit, delete calendar events
- **Advanced scheduling**: Set reminders, location, and event descriptions
- **Event search**: Find events by keyword
- **Busy/free tracking**: View availability status
- **Recurring events**: Support for repeating events
- **CLI interface**: Easy command-line access to calendar
- **Quick lookup**: Fast calendar queries from terminal

## Installation

### Prerequisites
- Python 3.8+
- Office 365 account
- Azure App Registration (free)

### Setup Steps

1. **Clone the repository**
   ```bash
   git clone <repo-url>
   cd moterrsy
   ```

2. **Create Azure App Registration**
   - Go to https://portal.azure.com
   - Navigate to Azure Active Directory → App registrations → New registration
   - Name: "Office365 TUI Client"
   - Supported account types: "Accounts in any organizational directory and personal Microsoft accounts"
   - Register the application
   - Copy the **Client ID** and **Tenant ID**
   - Go to API Permissions and add:
     - `Mail.Read`
     - `Mail.ReadWrite`
     - `Mail.Send`
     - `Calendars.Read`
     - `Calendars.ReadWrite`
   - Grant admin consent for your organization

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment**
   ```bash
   cp .env.example .env
   ```
   
   Edit `.env` and add your Azure credentials:
   ```env
   AZURE_TENANT_ID=your-tenant-id
   AZURE_CLIENT_ID=your-client-id
   AZURE_CLIENT_SECRET=your-client-secret  # optional
   ```

5. **Run the email client**
   ```bash
   python email_tui_client.py
   ```

6. **Or use the calendar tool**
   ```bash
   python office365_calendar.py today
   python office365_calendar.py week
   python office365_calendar.py month
   ```

## Usage

### Email TUI Client

**Keyboard Shortcuts**
| Key | Action |
|-----|--------|
| `j` / `↓` | Next email |
| `k` / `↑` | Previous email |
| `Enter` | Open email |
| `c` | Compose new email |
| `r` | Reply to email |
| `f` | Forward email |
| `/` | Search emails |
| `d` | Delete email |
| `a` | Archive email |
| `m` | Toggle read/unread |
| `s` | Sort options |
| `Tab` | Switch panel |
| `?` | Help |
| `q` | Quit |

**Features**
- **View Folders**: Navigate through your mailbox folders (Inbox, Sent, Drafts, etc.)
- **Read Emails**: Click or press Enter to read full email content
- **Compose**: Press `c` to write a new email with To/CC/BCC and full formatting
- **Reply/Forward**: Quickly respond to or forward emails
- **Search**: Use `/` to search for emails by sender, subject, or content
- **Manage**: Delete, archive, or mark emails as read/unread
- **Sort**: Organize emails by date, sender, or subject

### Calendar Tool

**Commands**

View today's events:
```bash
python office365_calendar.py today
```

View week calendar:
```bash
python office365_calendar.py week
python office365_calendar.py week 2024-03-15  # Specific date
```

View month calendar:
```bash
python office365_calendar.py month
python office365_calendar.py month 3 2024  # March 2024
```

List events in date range:
```bash
python office365_calendar.py list-events 2024-01-01 2024-12-31
```

Create a new event:
```bash
python office365_calendar.py create "Team Meeting" "2024-03-15T10:00:00" "2024-03-15T11:00:00" \
  --location "Conference Room A" \
  --description "Weekly team sync"
```

Delete an event:
```bash
python office365_calendar.py delete <event-id>
```

Search events:
```bash
python office365_calendar.py search "budget review"
```

## Architecture

### Project Structure
```
moterrsy/
├── email_tui_client.py          # Main email TUI application (monolithic)
├── office365_calendar.py         # Calendar CLI tool
├── requirements.txt              # Python dependencies
├── README.md                     # This file
├── .env.example                 # Environment variables template
└── .env                         # Your local environment (git ignored)
```

### Technology Stack
- **TUI Framework**: `textual` - Modern Python terminal UI library
- **API Client**: `msgraph-core` - Microsoft Graph API client
- **Authentication**: `azure-identity` - Azure AD authentication
- **CLI**: `click` - Command-line interface framework
- **Async**: `asyncio` - Asynchronous programming support
- **HTML Processing**: `html2text` - Convert HTML emails to text

### Authentication Flow
1. When the application starts, it initiates OAuth2 Device Code Flow
2. A device code is displayed - scan the QR code or open the provided link
3. Authenticate with your Office 365 account in the browser
4. The application receives an access token and caches it
5. Token is automatically refreshed when expired

## Performance & Caching

- **Email Cache**: Messages are cached locally for faster browsing
- **Pagination**: Large mailboxes load in chunks (20 emails per batch)
- **Token Caching**: Authentication tokens cached to avoid repeated login
- **Async Operations**: Non-blocking I/O for responsive interface

## Troubleshooting

### Authentication Fails
- Verify your `AZURE_CLIENT_ID` and `AZURE_TENANT_ID` are correct
- Ensure API permissions are granted in Azure portal
- Check that your Azure AD allows the application
- Try deleting `.cache` directory to clear cached tokens

### Can't Connect to Office 365
- Check internet connection
- Verify Graph API endpoint is accessible
- Ensure your Office 365 account is active
- Check firewall/proxy settings

### TUI Not Rendering
- Ensure terminal supports Unicode and ANSI colors
- Try a different terminal emulator (tmux, screen compatibility varies)
- Check `TERM` environment variable: `echo $TERM`

### Email Not Sending
- Verify Mail.Send permission is granted
- Check recipient email addresses are valid
- Ensure your account has sending privileges

## Development

### Running Tests
```bash
# Add test suite as needed
python -m pytest tests/
```

### Code Style
```bash
# Format code
black email_tui_client.py office365_calendar.py

# Lint
flake8 email_tui_client.py office365_calendar.py
```

## Security

- **No Credentials Stored**: All credentials managed through environment variables
- **OAuth2 Only**: Uses industry-standard OAuth2 for authentication
- **Token Rotation**: Tokens are automatically refreshed
- **HTTPS Only**: All API communication encrypted
- **Local Cache**: Sensitive data cached securely in home directory

## Limitations

- **Email Size**: Large attachments may take time to load
- **Offline Mode**: Limited functionality without internet
- **Rate Limiting**: Respects Microsoft Graph API rate limits
- **Folder Depth**: Limited folder navigation levels

## Future Enhancements

- [ ] Attachment download/upload
- [ ] Email templates
- [ ] Scheduled send
- [ ] Email encryption (S/MIME)
- [ ] Distribution list support
- [ ] Calendar sharing
- [ ] Recurring event editor
- [ ] Dark/light theme toggle
- [ ] Custom keybindings
- [ ] Email filters and rules

## Contributing

Contributions welcome! Please:
1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Submit a pull request

## License

MIT License - See LICENSE file for details

## Support

- **Issues**: Report bugs on GitHub
- **Questions**: Open a discussion
- **Docs**: Check README and code comments

## Changelog

### v1.0.0 (Initial Release)
- Full-featured email TUI client
- Complete calendar CLI tool
- OAuth2 authentication
- Email management (read, compose, send, delete, archive)
- Calendar views (day, week, month)
- Event management (create, edit, delete, search)
- Professional TUI interface with keyboard shortcuts

## Acknowledgments

Built with:
- [Textual](https://textual.textualize.io/) - TUI framework
- [Microsoft Graph API](https://docs.microsoft.com/graph/) - Email and calendar APIs
- [Azure Identity](https://github.com/Azure/azure-sdk-for-python/) - Authentication
