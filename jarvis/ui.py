from __future__ import annotations

import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .agent import Agent
from .config import ensure_workspace, save_config
from .providers import ModelProvider, ProviderError


class JarvisApp:
    def __init__(self, root: tk.Tk, config: dict):
        self.root = root
        self.config = config
        self.history: list[dict] = []
        self.busy = False
        self.root.title("Malahitt Jarvis")
        self.root.geometry("940x700")
        self.root.minsize(720, 520)
        self.root.configure(bg="#111318")
        self._style()
        self._build()
        try:
            ensure_workspace(self.config)
        except OSError as exc:
            messagebox.showerror("Workspace", str(exc))

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TButton", padding=7, background="#292e3a", foreground="#f2f4f8")
        style.map("TButton", background=[("active", "#3b4354")])
        style.configure("TCombobox", fieldbackground="#20242d", background="#292e3a", foreground="#f2f4f8")

    def _build(self):
        top = tk.Frame(self.root, bg="#191d25", padx=14, pady=10)
        top.pack(fill="x")
        tk.Label(top, text="JARVIS", fg="#b9a2ff", bg="#191d25", font=("Segoe UI", 17, "bold")).pack(side="left")
        self.status = tk.Label(top, text="Готов", fg="#9aa3b2", bg="#191d25", font=("Segoe UI", 9))
        self.status.pack(side="left", padx=16)
        ttk.Button(top, text="Настройки", command=self.open_settings).pack(side="right")
        ttk.Button(top, text="Очистить чат", command=self.clear_chat).pack(side="right", padx=8)

        workspace_bar = tk.Frame(self.root, bg="#111318", padx=14, pady=7)
        workspace_bar.pack(fill="x")
        tk.Label(workspace_bar, text="Рабочая папка:", fg="#9aa3b2", bg="#111318").pack(side="left")
        self.workspace_label = tk.Label(workspace_bar, text=self.config["workspace"], fg="#d7dce5", bg="#111318", anchor="w")
        self.workspace_label.pack(side="left", padx=8, fill="x", expand=True)

        self.chat = tk.Text(self.root, bg="#171b22", fg="#e7eaf0", insertbackground="white", wrap="word",
                            relief="flat", padx=16, pady=14, font=("Segoe UI", 10), state="disabled")
        self.chat.pack(fill="both", expand=True, padx=14, pady=(4, 10))
        self.chat.tag_configure("user", foreground="#b9a2ff", font=("Segoe UI", 10, "bold"))
        self.chat.tag_configure("jarvis", foreground="#80d6b0", font=("Segoe UI", 10, "bold"))
        self.chat.tag_configure("meta", foreground="#8791a2", font=("Segoe UI", 9, "italic"))

        bottom = tk.Frame(self.root, bg="#111318", padx=14, pady=10)
        bottom.pack(fill="x")
        self.prompt = tk.Text(bottom, height=3, bg="#20242d", fg="#f2f4f8", insertbackground="white",
                              wrap="word", relief="flat", padx=10, pady=9, font=("Segoe UI", 10))
        self.prompt.pack(side="left", fill="x", expand=True)
        self.prompt.bind("<Control-Return>", lambda _e: self.send())
        self.send_button = ttk.Button(bottom, text="Отправить", command=self.send)
        self.send_button.pack(side="left", padx=(10, 0), fill="y")
        self._append("Jarvis", "Готов к работе. Выбери модель в настройках и напиши задачу.")

    def _append(self, who: str, text: str, tag: str | None = None):
        self.chat.configure(state="normal")
        self.chat.insert("end", who + "\n", tag or ("user" if who == "Ты" else "jarvis"))
        self.chat.insert("end", text.strip() + "\n\n")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _set_status(self, value: str):
        self.root.after(0, lambda: self.status.configure(text=value))

    def clear_chat(self):
        if self.busy:
            return
        self.history.clear()
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._append("Jarvis", "История текущего чата очищена.")

    def _approval(self, title: str, details: str) -> bool:
        event = threading.Event()
        result = {"approved": False}

        def ask():
            result["approved"] = messagebox.askyesno(title, details + "\n\nВыполнить это действие?", parent=self.root)
            event.set()

        self.root.after(0, ask)
        event.wait()
        return result["approved"]

    def send(self):
        if self.busy:
            return
        prompt = self.prompt.get("1.0", "end").strip()
        if not prompt:
            return
        self.prompt.delete("1.0", "end")
        self._append("Ты", prompt, "user")
        self.busy = True
        self.send_button.configure(state="disabled")
        self._set_status("Думаю…")

        def worker():
            try:
                agent = Agent(self.config, approval_callback=self._approval)
                answer, new_history = agent.run(prompt, self.history, on_step=self._set_status)
                self.history = new_history
                self.root.after(0, lambda: self._append("Jarvis", answer))
            except Exception as exc:
                error_text = str(exc)
                self.root.after(0, lambda message=error_text: self._append("Ошибка", message, "meta"))
            finally:
                def finish():
                    self.busy = False
                    self.send_button.configure(state="normal")
                    self.status.configure(text="Готов")
                self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()

    def open_settings(self):
        if self.busy:
            messagebox.showinfo("Настройки", "Дождись завершения текущей задачи.")
            return
        win = tk.Toplevel(self.root)
        win.title("Настройки Jarvis")
        win.geometry("620x470")
        win.configure(bg="#171b22")
        win.transient(self.root)
        win.grab_set()

        fields = {}
        labels = [
            ("provider", "Провайдер (ollama / openai)"),
            ("base_url", "Адрес API"),
            ("api_key", "API Key (для локального Ollama не нужен)"),
            ("model", "Модель"),
            ("workspace", "Рабочая папка"),
            ("max_steps", "Максимум шагов агента (1–16)"),
        ]
        body = tk.Frame(win, bg="#171b22", padx=18, pady=18)
        body.pack(fill="both", expand=True)

        for key, label in labels:
            row = tk.Frame(body, bg="#171b22")
            row.pack(fill="x", pady=6)
            tk.Label(row, text=label, width=34, anchor="w", fg="#cbd2df", bg="#171b22").pack(side="left")
            if key == "provider":
                variable = tk.StringVar(value=self.config.get(key, "ollama"))
                widget = ttk.Combobox(row, textvariable=variable, values=["ollama", "openai"], state="readonly", width=34)
            elif key == "model":
                variable = tk.StringVar(value=self.config.get(key, ""))
                widget = ttk.Combobox(row, textvariable=variable, values=[], width=34)
            else:
                variable = tk.StringVar(value=str(self.config.get(key, "")))
                widget = tk.Entry(row, textvariable=variable, width=37, show="*" if key == "api_key" else "")
                widget.configure(bg="#252b36", fg="#f2f4f8", insertbackground="white", relief="flat")
            widget.pack(side="left", fill="x", expand=True)
            fields[key] = (variable, widget)

        def browse():
            selected = filedialog.askdirectory(parent=win, initialdir=fields["workspace"][0].get() or None)
            if selected:
                fields["workspace"][0].set(selected)

        ttk.Button(body, text="Обзор…", command=browse).pack(anchor="e", pady=(0, 5))

        def refresh_models():
            try:
                draft = self.config.copy()
                for key, (var, _widget) in fields.items():
                    draft[key] = var.get()
                draft["provider"] = draft["provider"].lower().strip()
                models = ModelProvider(draft).list_models()
                widget = fields["model"][1]
                widget.configure(values=models)
                if models and not fields["model"][0].get():
                    fields["model"][0].set(models[0])
                messagebox.showinfo("Модели", f"Найдено моделей: {len(models)}", parent=win)
            except Exception as exc:
                messagebox.showerror("Ошибка API", str(exc), parent=win)

        ttk.Button(body, text="Обновить список моделей", command=refresh_models).pack(anchor="w", pady=8)
        tk.Label(body, text="Ключ API сохраняется локально в профиле Windows. Не публикуй config.json.",
                 fg="#e4b86a", bg="#171b22", wraplength=560, justify="left").pack(anchor="w", pady=8)

        def save():
            updated = self.config.copy()
            for key, (var, _widget) in fields.items():
                updated[key] = var.get().strip()
            try:
                updated["max_steps"] = max(1, min(16, int(updated["max_steps"])))
                if updated["provider"] not in ("ollama", "openai"):
                    raise ValueError("Провайдер должен быть ollama или openai.")
                if not updated["base_url"].startswith(("http://", "https://")):
                    raise ValueError("Адрес API должен начинаться с http:// или https://")
                updated["workspace"] = str(ensure_workspace(updated))
                save_config(updated)
                self.config = updated
                self.workspace_label.configure(text=updated["workspace"])
                self._append("Jarvis", "Настройки сохранены.")
                win.destroy()
            except Exception as exc:
                messagebox.showerror("Настройки", str(exc), parent=win)

        footer = tk.Frame(body, bg="#171b22")
        footer.pack(fill="x", pady=(12, 0))
        ttk.Button(footer, text="Сохранить", command=save).pack(side="right")
        ttk.Button(footer, text="Отмена", command=win.destroy).pack(side="right", padx=8)
