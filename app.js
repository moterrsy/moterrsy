// WordStar Tuition Interface - Main Application

class WordStarApp {
    constructor() {
        this.editor = document.getElementById('editor');
        this.sidebar = document.getElementById('sidebar');
        this.filenameModal = document.getElementById('filenameModal');
        this.commandModal = document.getElementById('commandModal');
        this.toast = document.getElementById('toast');
        this.filename = 'Untitled.doc';
        this.isDirty = false;
        this.sidebarHidden = false;
        this.tutorMode = true;
        this.highlightedTutorialKey = null;

        this.commands = [
            { keys: 'Ctrl+N', name: 'New', desc: 'Create a new document' },
            { keys: 'Ctrl+O', name: 'Open', desc: 'Open a file (downloads file from browser)' },
            { keys: 'Ctrl+S', name: 'Save', desc: 'Save the current document' },
            { keys: 'Ctrl+Shift+S', name: 'Save As', desc: 'Save with a new filename' },
            { keys: 'Ctrl+Z', name: 'Undo', desc: 'Undo last action' },
            { keys: 'Ctrl+Y', name: 'Redo', desc: 'Redo last action' },
            { keys: 'Ctrl+X', name: 'Exit', desc: 'Exit the application' },
            { keys: 'Ctrl+H', name: 'Help', desc: 'Show/hide help panel' },
            { keys: 'Ctrl+A', name: 'Select All', desc: 'Select all text' },
            { keys: 'Ctrl+C', name: 'Copy', desc: 'Copy selected text' },
            { keys: 'Ctrl+V', name: 'Paste', desc: 'Paste from clipboard' },
            { keys: 'Ctrl+F', name: 'Find', desc: 'Find text in document' },
            { keys: 'Ctrl+G', name: 'Go To', desc: 'Go to line number' },
            { keys: 'Ctrl+P', name: 'Command Palette', desc: 'Open command palette' },
            { keys: 'Ctrl+,', name: 'Settings', desc: 'Open settings' },
            { keys: 'Tab', name: 'Indent', desc: 'Indent current line' },
            { keys: 'Shift+Tab', name: 'Unindent', desc: 'Unindent current line' },
        ];

        this.init();
    }

    init() {
        this.setupEventListeners();
        this.updateTuition();
        this.updateStats();
        this.showToast('WordStar v2.0 Ready! Press Ctrl+H for help.', 'success');
    }

    setupEventListeners() {
        // Editor events
        this.editor.addEventListener('input', () => this.onEditorInput());
        this.editor.addEventListener('keydown', (e) => this.onEditorKeydown(e));
        this.editor.addEventListener('keyup', () => this.updateStats());

        // Modal events
        document.getElementById('saveBtn').addEventListener('click', () => this.saveFile());
        document.getElementById('cancelBtn').addEventListener('click', () => this.closeModal('filenameModal'));
        document.getElementById('filenameInput').addEventListener('keypress', (e) => {
            if (e.key === 'Enter') this.saveFile();
            if (e.key === 'Escape') this.closeModal('filenameModal');
        });

        // Sidebar
        document.getElementById('closeSidebar').addEventListener('click', () => this.toggleSidebar());

        // Command palette
        document.getElementById('commandInput').addEventListener('input', (e) => this.filterCommands(e.target.value));
        document.getElementById('commandInput').addEventListener('keydown', (e) => this.handleCommandInput(e));
    }

    onEditorInput() {
        this.isDirty = true;
        this.updateStats();
        this.updateUnsavedIndicator();
    }

    onEditorKeydown(e) {
        // Ctrl+N: New
        if (e.ctrlKey && e.key === 'n') {
            e.preventDefault();
            this.newDocument();
        }

        // Ctrl+O: Open
        if (e.ctrlKey && e.key === 'o') {
            e.preventDefault();
            this.openFile();
        }

        // Ctrl+S: Save
        if (e.ctrlKey && !e.shiftKey && e.key === 's') {
            e.preventDefault();
            this.triggerSave();
        }

        // Ctrl+Shift+S: Save As
        if (e.ctrlKey && e.shiftKey && e.key === 'S') {
            e.preventDefault();
            this.saveAsFile();
        }

        // Ctrl+H: Help toggle
        if (e.ctrlKey && e.key === 'h') {
            e.preventDefault();
            this.toggleSidebar();
        }

        // Ctrl+X: Exit (with warning)
        if (e.ctrlKey && e.key === 'x') {
            e.preventDefault();
            this.exitApp();
        }

        // Ctrl+P: Command Palette
        if (e.ctrlKey && e.key === 'p') {
            e.preventDefault();
            this.openCommandPalette();
        }

        // Ctrl+F: Find
        if (e.ctrlKey && e.key === 'f') {
            e.preventDefault();
            this.openFind();
        }

        // Ctrl+G: Go to line
        if (e.ctrlKey && e.key === 'g') {
            e.preventDefault();
            this.goToLine();
        }

        // Tab: Indent
        if (e.key === 'Tab') {
            e.preventDefault();
            this.indent(!e.shiftKey);
        }

        // Ctrl+,: Settings
        if (e.ctrlKey && e.key === ',') {
            e.preventDefault();
            this.openSettings();
        }

        // Alt+D: Show current line as demo
        if (e.altKey && e.key === 'd') {
            e.preventDefault();
            this.highlightCurrentTutorialKey();
        }
    }

    updateTuition() {
        const tuitionList = document.getElementById('tuitionList');
        tuitionList.innerHTML = '';

        this.commands.forEach(cmd => {
            const item = document.createElement('div');
            item.className = 'tuition-item';
            item.innerHTML = `
                <div class="tuition-item-keys">${cmd.keys}</div>
                <div class="tuition-item-desc">${cmd.desc}</div>
            `;
            item.addEventListener('click', () => {
                this.showToast(`Press ${cmd.keys} to ${cmd.desc}`, 'info');
                this.highlightTutorialItem(item);
            });
            tuitionList.appendChild(item);
        });
    }

    newDocument() {
        if (this.isDirty) {
            if (!confirm('You have unsaved changes. Do you want to create a new document anyway?')) {
                return;
            }
        }
        this.editor.value = '';
        this.filename = 'Untitled.doc';
        this.isDirty = false;
        this.updateStats();
        this.updateUnsavedIndicator();
        this.showToast('New document created', 'success');
    }

    openFile() {
        const input = document.createElement('input');
        input.type = 'file';
        input.accept = '.txt,.doc,.docx,.md';
        input.onchange = (e) => {
            const file = e.target.files[0];
            if (file) {
                const reader = new FileReader();
                reader.onload = (event) => {
                    this.editor.value = event.target.result;
                    this.filename = file.name;
                    this.isDirty = false;
                    this.updateStats();
                    this.updateUnsavedIndicator();
                    this.showToast(`Opened: ${file.name}`, 'success');
                };
                reader.readAsText(file);
            }
        };
        input.click();
    }

    triggerSave() {
        if (this.filename === 'Untitled.doc') {
            this.saveAsFile();
        } else {
            this.downloadFile();
        }
    }

    saveFile() {
        this.filename = document.getElementById('filenameInput').value || 'Untitled.doc';
        this.closeModal('filenameModal');
        this.downloadFile();
    }

    saveAsFile() {
        document.getElementById('filenameInput').value = this.filename;
        this.openModal('filenameModal');
    }

    downloadFile() {
        const content = this.editor.value;
        const blob = new Blob([content], { type: 'text/plain' });
        const url = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = this.filename;
        a.click();
        window.URL.revokeObjectURL(url);
        this.isDirty = false;
        this.updateUnsavedIndicator();
        this.showToast(`Saved: ${this.filename}`, 'success');
    }

    openFind() {
        const searchTerm = prompt('Find text:');
        if (searchTerm) {
            const text = this.editor.value;
            const index = text.indexOf(searchTerm);
            if (index !== -1) {
                this.editor.setSelectionRange(index, index + searchTerm.length);
                this.editor.focus();
                this.showToast(`Found: ${searchTerm}`, 'success');
            } else {
                this.showToast(`Not found: ${searchTerm}`, 'error');
            }
        }
    }

    goToLine() {
        const lineNum = prompt('Go to line number:');
        if (lineNum && !isNaN(lineNum)) {
            const lines = this.editor.value.split('\n');
            const line = parseInt(lineNum) - 1;
            if (line >= 0 && line < lines.length) {
                const position = this.editor.value.split('\n').slice(0, line).join('\n').length + 1;
                this.editor.setSelectionRange(position, position);
                this.editor.focus();
                this.showToast(`Jumped to line ${lineNum}`, 'success');
            } else {
                this.showToast('Line not found', 'error');
            }
        }
    }

    indent(indent = true) {
        const start = this.editor.selectionStart;
        const end = this.editor.selectionEnd;
        const text = this.editor.value;
        const lineStart = text.lastIndexOf('\n', start - 1) + 1;

        if (indent) {
            this.editor.value = text.slice(0, lineStart) + '\t' + text.slice(lineStart);
            this.editor.selectionStart = this.editor.selectionEnd = start + 1;
        } else {
            if (text[lineStart] === '\t') {
                this.editor.value = text.slice(0, lineStart) + text.slice(lineStart + 1);
                this.editor.selectionStart = this.editor.selectionEnd = start - 1;
            }
        }
        this.isDirty = true;
        this.updateStats();
    }

    openSettings() {
        this.showToast('Settings feature coming soon!', 'info');
    }

    openCommandPalette() {
        this.openModal('commandModal');
        document.getElementById('commandInput').focus();
        this.renderCommandPalette();
    }

    renderCommandPalette() {
        const commandList = document.getElementById('commandList');
        commandList.innerHTML = '';
        this.commands.forEach(cmd => {
            const item = document.createElement('div');
            item.className = 'command-item';
            item.innerHTML = `
                <div class="command-keys">${cmd.keys}</div>
                <div class="command-desc">${cmd.name}: ${cmd.desc}</div>
            `;
            item.addEventListener('click', () => {
                this.closeModal('commandModal');
                this.showToast(`Executed: ${cmd.name}`, 'success');
            });
            commandList.appendChild(item);
        });
    }

    filterCommands(query) {
        const items = document.querySelectorAll('.command-item');
        items.forEach(item => {
            const text = item.textContent.toLowerCase();
            item.style.display = text.includes(query.toLowerCase()) ? '' : 'none';
        });
    }

    handleCommandInput(e) {
        if (e.key === 'Escape') {
            this.closeModal('commandModal');
        }
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
            e.preventDefault();
            const items = document.querySelectorAll('.command-item:not([style*="display: none"])');
            const currentActive = document.querySelector('.command-item.active');
            let nextActive;

            if (e.key === 'ArrowDown') {
                nextActive = currentActive ? currentActive.nextElementSibling : items[0];
            } else {
                nextActive = currentActive ? currentActive.previousElementSibling : items[items.length - 1];
            }

            if (nextActive) {
                currentActive?.classList.remove('active');
                nextActive.classList.add('active');
                nextActive.scrollIntoView({ block: 'nearest' });
            }
        }
    }

    toggleSidebar() {
        this.sidebar.classList.toggle('hidden');
        this.sidebarHidden = !this.sidebarHidden;
        if (!this.sidebarHidden) {
            this.showToast('Help panel shown', 'info');
        }
    }

    highlightTutorialItem(element) {
        document.querySelectorAll('.tuition-item').forEach(el => {
            el.style.boxShadow = 'none';
        });
        element.style.boxShadow = '0 0 12px var(--secondary-text)';
        setTimeout(() => {
            element.style.boxShadow = 'none';
        }, 2000);
    }

    highlightCurrentTutorialKey() {
        const pos = this.editor.selectionStart;
        const text = this.editor.value;
        const lineStart = text.lastIndexOf('\n', pos) + 1;
        const lineEnd = text.indexOf('\n', pos);
        const line = text.substring(lineStart, lineEnd === -1 ? undefined : lineEnd);

        this.showToast(`Current line: "${line}"`, 'info');
    }

    updateStats() {
        const text = this.editor.value;
        const chars = text.length;
        const words = text.trim().split(/\s+/).filter(w => w).length;
        const lines = text.split('\n').length;
        const pos = this.editor.selectionStart;
        const lineNum = text.substring(0, pos).split('\n').length;
        const lineStart = text.lastIndexOf('\n', pos) + 1;
        const col = pos - lineStart;

        document.getElementById('charCount').textContent = `Chars: ${chars}`;
        document.getElementById('wordCount').textContent = `Words: ${words}`;
        document.getElementById('position').textContent = `Line: ${lineNum} Col: ${col}`;
    }

    updateUnsavedIndicator() {
        const indicator = document.getElementById('unsaved');
        if (this.isDirty) {
            indicator.textContent = '● UNSAVED';
            indicator.style.color = 'var(--highlight)';
        } else {
            indicator.textContent = '';
        }
    }

    exitApp() {
        if (this.isDirty) {
            if (!confirm('You have unsaved changes. Are you sure you want to exit?')) {
                return;
            }
        }
        this.showToast('Thank you for using WordStar!', 'success');
        setTimeout(() => {
            alert('WordStar v2.0\n\nThank you for using WordStar!\nPress OK to close.');
            // In a real app, this would close the application
        }, 500);
    }

    openModal(modalId) {
        document.getElementById(modalId).classList.add('active');
    }

    closeModal(modalId) {
        document.getElementById(modalId).classList.remove('active');
    }

    showToast(message, type = 'info') {
        this.toast.textContent = message;
        this.toast.className = `toast show ${type}`;
        setTimeout(() => {
            this.toast.classList.remove('show');
        }, 3000);
    }
}

// Initialize the app when DOM is ready
document.addEventListener('DOMContentLoaded', () => {
    new WordStarApp();
});
