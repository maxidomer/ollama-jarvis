from __future__ import annotations

import json
from .providers import ModelProvider
from .tools import TOOLS, execute_tool


class TaskCancelled(Exception):
    pass


SYSTEM_PROMPT = """Ты Jarvis — локальный компьютерный помощник пользователя.
Отвечай на русском, если пользователь не попросил другой язык.
Ты можешь работать только через предоставленные инструменты. Не выдумывай результаты действий.
Работай с файлами только внутри выбранной рабочей папки и используй относительные пути.
Для поиска крупных файлов используй get_largest_files; для общего объёма — get_workspace_stats; для поиска по именам — find_files; для текста — search_files; для дерева — directory_tree.
Для чтения больших текстовых файлов используй read_file_range. Для копирования, перемещения, архивирования и изменения файлов используй профильные инструменты, а не PowerShell.
Перед изменением существующих файлов, перемещением, удалением, заменой и распаковкой архивов инструмент запросит подтверждение. Каждая команда PowerShell отдельно показывается пользователю на подтверждение.
Для задач с файлами сначала осмотри структуру. После изменений проверь результат чтением или тестом.
Не запускай команды, не относящиеся к задаче. Не пытайся обходить встроенные ограничения. Не используй PowerShell для действий, для которых есть отдельный инструмент.
Если действие отменено или заблокировано, сообщи об этом честно.
"""


class Agent:
    def __init__(self, config: dict, approval_callback=None, question_callback=None):
        self.config = config
        self.provider = ModelProvider(config)
        self.workspace = config["workspace"]
        self.approval_callback = approval_callback
        self.question_callback = question_callback
        self.max_steps = max(1, min(int(config.get("max_steps", 8)), 16))

    @staticmethod
    def _check_cancel(cancel_event):
        if cancel_event is not None and cancel_event.is_set():
            raise TaskCancelled("Задача остановлена пользователем.")

    def run(self, prompt: str, history: list[dict] | None = None, on_step=None,
            cancel_event=None) -> tuple[str, list[dict]]:
        messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        if history:
            messages.extend(history[-24:])
        messages.append({"role": "user", "content": prompt})

        for step in range(self.max_steps):
            self._check_cancel(cancel_event)
            if on_step:
                on_step(f"Анализирую запрос · шаг {step + 1}/{self.max_steps}")
            assistant = self.provider.chat(messages, TOOLS)
            self._check_cancel(cancel_event)
            messages.append({"role": "assistant", **assistant})
            calls = assistant.get("tool_calls") or []
            if not calls:
                return assistant.get("content") or "Модель вернула пустой ответ.", messages[1:]

            for call in calls:
                self._check_cancel(cancel_event)
                function = call.get("function") or {}
                name = function.get("name", "")
                arguments = function.get("arguments", {})
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = {}
                if not isinstance(arguments, dict):
                    arguments = {}
                if on_step:
                    on_step(f"Выполняю инструмент · {name}")
                result = execute_tool(name, arguments, self.workspace, self.approval_callback, self.question_callback)
                self._check_cancel(cancel_event)
                if self.provider.provider == "ollama":
                    messages.append({"role": "tool", "tool_name": name, "content": result})
                else:
                    messages.append({"role": "tool", "tool_call_id": call.get("id", name), "content": result})

        self._check_cancel(cancel_event)
        messages.append({"role": "user", "content": "Достигнут лимит шагов. Кратко подведи итог по уже полученным результатам, не вызывая новые инструменты."})
        final = self.provider.chat(messages, [])
        self._check_cancel(cancel_event)
        return final.get("content") or "Достигнут лимит шагов.", messages[1:]
