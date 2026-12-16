import tkinter as tk
from tkinter import messagebox

from jarvis.config import ensure_workspace, load_config
from jarvis.ui import JarvisApp


def main():
    config = load_config()
    try:
        ensure_workspace(config)
    except OSError as exc:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Jarvis", f"Не удалось открыть рабочую папку:\\n{exc}")
        return
    root = tk.Tk()
    JarvisApp(root, config)
    root.mainloop()


if __name__ == "__main__":
    main()
