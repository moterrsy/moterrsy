# WordStar v2.0 - Retro Text Editor with Tuition Interface

A modern web-based recreation of the classic WordStar text editor with an interactive tuition/tutorial system. This application captures the retro aesthetic of 1980s-90s computing while providing a fully functional text editor with keyboard shortcuts and helpful guides.

## Features

### Core Editing
- **Rich Text Editing**: Full-featured textarea with line numbering and character tracking
- **File Management**: Create, open, save, and save-as functionality
- **Undo/Redo**: Support for basic text operations
- **Find & Replace**: Search for text within documents
- **Line Navigation**: Jump to specific line numbers
- **Indentation**: Tab-based indentation with Shift+Tab for unindent

### User Interface
- **Retro Aesthetic**: Authentic 1980s computing look with cyan/blue/yellow color scheme
- **Status Bar**: Real-time display of character count, word count, line/column position
- **Tuition Panel**: Interactive sidebar showing all available keyboard shortcuts
- **Command Palette**: Quick access to all commands (Ctrl+P)
- **Toast Notifications**: Feedback for user actions

### Keyboard Shortcuts

#### File Operations
- `Ctrl+N` - New document
- `Ctrl+O` - Open file
- `Ctrl+S` - Save document
- `Ctrl+Shift+S` - Save as new filename
- `Ctrl+X` - Exit application

#### Editing
- `Ctrl+Z` - Undo
- `Ctrl+Y` - Redo
- `Ctrl+A` - Select all
- `Ctrl+C` - Copy
- `Ctrl+V` - Paste
- `Tab` - Indent line
- `Shift+Tab` - Unindent line

#### Navigation & Search
- `Ctrl+F` - Find text
- `Ctrl+G` - Go to line
- `Ctrl+,` - Settings (coming soon)

#### Interface
- `Ctrl+H` - Show/hide help panel
- `Ctrl+P` - Open command palette
- `Alt+D` - Display current line info

## How to Use

### Opening the Application
1. Simply open `index.html` in your web browser
2. The app will launch in full screen with the tuition panel visible

### Learning the Interface
1. **Read the Tuition Panel**: On the left side, you'll see all available commands with their keyboard shortcuts
2. **Click Tutorial Items**: Click any command in the tuition panel to highlight it
3. **Press Shortcuts**: Start typing or use any of the listed keyboard shortcuts
4. **Check the Status Bar**: The bottom shows real-time information about your document

### Basic Workflow
1. **Start Typing**: Click in the editor area and begin typing
2. **Use Commands**: Press `Ctrl+P` to open the command palette
3. **Save Your Work**: Press `Ctrl+S` to save (you'll be prompted for a filename if it's a new document)
4. **Open Files**: Press `Ctrl+O` to open a text file from your computer

## Technical Stack

- **HTML5**: Semantic markup and modern standards
- **CSS3**: Grid layout, animations, and responsive design
- **Vanilla JavaScript**: No external dependencies
- **Local File System**: Browser's FileAPI for opening/saving files

## Features by Category

### File Operations
- Create new documents
- Open existing text files
- Save to disk (downloads file)
- Save with different names
- Support for .txt, .doc, .docx, .md files

### Editor Features
- Real-time character/word count
- Line and column position tracking
- Find text functionality
- Go to line navigation
- Tab-based indentation
- Text selection and manipulation

### User Experience
- Retro 8-bit inspired visual design
- Responsive layout (works on mobile/tablet)
- Smooth animations and transitions
- Glowing text effects
- Toast notifications
- Command palette for quick access

## Color Scheme

The application uses an authentic retro palette:
- **Primary Background**: Deep blue (#0000AA)
- **Primary Text**: Cyan (#00FFFF)
- **Secondary Text**: Yellow (#FFFF55)
- **Highlights**: Red (#FF5555)
- **Success**: Green (#55FF55)

## Browser Compatibility

Works on:
- Chrome/Chromium 90+
- Firefox 88+
- Safari 14+
- Edge 90+

## Local Development

No build process required! Just open `index.html` in your browser.

### File Structure
```
wordstar/
├── index.html      # Main HTML structure
├── styles.css      # Retro styling and layout
├── app.js         # Application logic and event handling
└── README.md      # This file
```

## Future Enhancements

- [ ] Syntax highlighting for code
- [ ] Dark/light theme toggle
- [ ] Word count statistics
- [ ] Spell checker
- [ ] Find and replace functionality
- [ ] Document templates
- [ ] Settings panel
- [ ] Keyboard shortcut customization
- [ ] Export to PDF/HTML
- [ ] Cloud save integration

## Tips & Tricks

1. **Quick Save**: Keep your hands on the keyboard - use `Ctrl+S`
2. **Command Palette**: Forget a shortcut? Press `Ctrl+P`
3. **Search**: Use `Ctrl+F` to find text quickly
4. **Navigate**: `Ctrl+G` jumps you to any line
5. **Help**: `Ctrl+H` toggles the tuition panel for quick reference

## License

This is a recreation/homage to the classic WordStar editor. Created as a modern web application.

---

**Enjoy the retro computing experience!** 🖥️✨
