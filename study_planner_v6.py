
"""
Planner de Estudos — LITE v6.5 (Gamified)
Objetivo: manter exatamente o mesmo comportamento da versão v6.5,
mas com código mais legível: cabeçalho curto, docstrings, comentários
pontuais, e organização mais limpa.
"""

from __future__ import annotations

import csv
import json
import os
import platform
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple, Protocol, Callable, Generic, TypeVar

import tkinter as tk
from tkinter import ttk, messagebox
from tkinter import font as tkfont

# ------------------------------
# Utilitários
# ------------------------------

T = TypeVar("T")


class RingBuffer(Generic[T]):
    """Buffer circular simples para reter N itens (usado no log recente)."""

    def __init__(self, cap: int):
        self.cap = max(1, int(cap))
        self._data: List[T] = []

    def push(self, x: T) -> None:
        self._data.append(x)
        if len(self._data) > self.cap:
            self._data.pop(0)

    def __iter__(self):
        return iter(self._data)


class Event:
    """Evento simples com nome e carga (payload) opcional."""

    def __init__(self, name: str, payload: Optional[dict] = None):
        self.name = name
        self.payload = payload or {}


class EventBus:
    """Barramento de eventos mínimo para desacoplar engine e UI."""

    def __init__(self):
        self._subs: Dict[str, List[Callable[[Event], None]]] = {}

    def subscribe(self, name: str, fn: Callable[[Event], None]) -> None:
        self._subs.setdefault(name, []).append(fn)

    def publish(self, name: str, **payload) -> None:
        for fn in self._subs.get(name, []):
            fn(Event(name, payload))


BUS = EventBus()

# ------------------------------
# Modelo (Tarefas e Perfil)
# ------------------------------


@dataclass
class BaseTask:
    """Tarefa base com título, matéria e estimativa de minutos."""

    id: str
    title: str
    subject: str
    est_minutes: int = 25
    created_at: float = field(default_factory=lambda: time.time())

    def task_type(self) -> str:
        return "Study"

    def xp_multiplier(self) -> float:
        return 1.0


@dataclass
class StudyTask(BaseTask):
    """Tarefa de estudo com contadores acumulados."""

    pomodoros_completed: int = 0
    total_focus_min: int = 0

    def task_type(self) -> str:
        return "Study"

    def xp_multiplier(self) -> float:
        # +5% por pomodoro concluído, até +40%
        return 1.0 + min(0.4, 0.05 * self.pomodoros_completed)


@dataclass
class ReadingTask(StudyTask):
    def task_type(self) -> str:
        return "Reading"

    def xp_multiplier(self) -> float:
        return super().xp_multiplier() * 1.05


@dataclass
class CodingTask(StudyTask):
    def task_type(self) -> str:
        return "Coding"

    def xp_multiplier(self) -> float:
        return super().xp_multiplier() * 1.10


@dataclass
class ReviewTask(StudyTask):
    def task_type(self) -> str:
        return "Review"

    def xp_multiplier(self) -> float:
        return super().xp_multiplier() * 1.03


class TaskFactory:
    """Cria tarefas do tipo solicitado (centraliza a lógica de instância)."""

    _next = 1

    @classmethod
    def create(cls, kind: str, title: str, subject: str, est_minutes: int) -> StudyTask:
        tid = f"t{cls._next:04d}"
        cls._next += 1
        k = (kind or "Study").lower()
        if k == "reading":
            return ReadingTask(tid, title, subject, est_minutes)
        if k == "coding":
            return CodingTask(tid, title, subject, est_minutes)
        if k == "review":
            return ReviewTask(tid, title, subject, est_minutes)
        return StudyTask(tid, title, subject, est_minutes)


@dataclass
class Profile:
    """Perfil do usuário: XP, nível, streak e badges obtidas."""

    xp: int = 0
    level: int = 1
    streak_days: int = 0
    last_study_date: Optional[str] = None
    badges: List[str] = field(default_factory=list)

    def add_xp(self, amt: int) -> None:
        self.xp += max(0, int(amt))
        new_level = max(1, 1 + self.xp // 100)
        if new_level != self.level:
            self.level = new_level
            BUS.publish("log", text=f"Level up para {self.level}.")
            try:
                APP.refresh_theme_options()
            except Exception:
                pass

    def touch_streak(self) -> None:
        today = date.today().isoformat()
        if not self.last_study_date:
            self.streak_days = 1
        else:
            delta = (date.today() - date.fromisoformat(self.last_study_date)).days
            if delta == 0:
                pass
            elif delta == 1:
                self.streak_days += 1
            else:
                self.streak_days = 1
        self.last_study_date = today


class Repo:
    """Persistência simples em arquivo JSON no diretório atual."""

    def __init__(self, path: str = "study_lite_data_v6_5.json"):
        self.path = path

    def load(self) -> dict:
        def defaults() -> dict:
            return {
                "profile": Profile().__dict__,
                "last_title": "Sessão Rápida",
                "last_subject": "Geral",
                "last_mode": "Pomodoro (25/5)",
                "last_flow": 40,
                "prefs": {
                    "sound": True,
                    "minimize": True,
                    "demo": False,
                    "theme": "dark",
                    "contrast": False,
                    "font_scale": 1.0,
                    "mini_timer": False,
                },
                "stats": {
                    "date": date.today().isoformat(),
                    "minutes": 0,
                    "cycles": 0,
                    "no_pause_blocks": 0,
                    "combo": 0,
                },
                "goals": {"daily_minutes_goal": 60},
                "quests": {
                    "date": date.today().isoformat(),
                    "q1_claimed": False,
                    "q2_claimed": False,
                    "q3_claimed": False,
                },
                "bests": {
                    "max_minutes_day": 0,
                    "max_cycles_day": 0,
                    "max_streak": 0,
                },
                "history": {},
                "tasks": [],
                "current_task_id": None,
            }

        if not os.path.exists(self.path):
            return defaults()

        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            data.setdefault("prefs", {}).setdefault("minimize", True)
            for k, v in {
                "demo": False,
                "theme": "dark",
                "contrast": False,
                "font_scale": 1.0,
                "mini_timer": False,
            }.items():
                data["prefs"].setdefault(k, v)
            data.setdefault(
                "stats",
                {
                    "date": date.today().isoformat(),
                    "minutes": 0,
                    "cycles": 0,
                    "no_pause_blocks": 0,
                    "combo": 0,
                },
            )
            data["stats"].setdefault("combo", 0)
            data.setdefault("goals", {"daily_minutes_goal": 60})
            data.setdefault(
                "quests",
                {
                    "date": date.today().isoformat(),
                    "q1_claimed": False,
                    "q2_claimed": False,
                    "q3_claimed": False,
                },
            )
            data.setdefault(
                "bests",
                {"max_minutes_day": 0, "max_cycles_day": 0, "max_streak": 0},
            )
            data.setdefault("history", {})
            data.setdefault("tasks", [])
            data.setdefault("current_task_id", None)
            return data
        except Exception:
            return defaults()

    def save(self, **kwargs) -> None:
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(kwargs, f, ensure_ascii=False, indent=2)


# ------------------------------
# Estratégias de timer (Strategy)
# ------------------------------


class TimerStrategy(Protocol):
    name: str

    def compute_next(self, focus_minutes_input: Optional[int] = None) -> Tuple[int, int]:
        ...


class PomodoroStrategy:
    name = "Pomodoro (25/5)"

    def compute_next(self, focus_minutes_input=None) -> Tuple[int, int]:
        return (25, 5)


class FlowtimeStrategy:
    name = "Flowtime (defina foco)"

    def compute_next(self, focus_minutes_input=None) -> Tuple[int, int]:
        f = int(focus_minutes_input or 40)
        b = max(5, min(20, int(f * 0.2)))
        return (f, b)


STRATEGIES = {
    PomodoroStrategy.name: PomodoroStrategy(),
    FlowtimeStrategy.name: FlowtimeStrategy(),
}

# ------------------------------
# Cálculo de XP (Decorator)
# ------------------------------


class XpCalculator(Protocol):
    def calc(self, mins: int, task: Optional[StudyTask]) -> int: ...


class BaseXpCalculator:
    def calc(self, mins: int, task: Optional[StudyTask]) -> int:
        base = 5 * int(mins)
        if task:
            base = int(base * task.xp_multiplier())
        return max(0, base)


class XpDecorator(XpCalculator):
    def __init__(self, inner: XpCalculator):
        self.inner = inner

    def calc(self, mins: int, task: Optional[StudyTask]) -> int:
        return self.inner.calc(mins, task)


class StreakBonusDecorator(XpDecorator):
    def calc(self, mins: int, task: Optional[StudyTask]) -> int:
        base = self.inner.calc(mins, task)
        mult = APP.streak_multiplier() if "APP" in globals() else 1.0
        return int(base * mult + 0.0001)


class ComboDecorator(XpDecorator):
    """Bônus de +2% por combo (blocos seguidos sem pausar)."""

    def calc(self, mins: int, task: Optional[StudyTask]) -> int:
        base = self.inner.calc(mins, task)
        combo = int(APP.stats.get("combo", 0)) if "APP" in globals() else 0
        return int(base * (1.0 + 0.02 * max(0, combo)) + 0.0001)


# ------------------------------
# Máquina de estados do timer (State)
# ------------------------------


class SessionState(Protocol):
    name: str

    def start(self, e: "SessionEngine"): ...
    def tick(self, e: "SessionEngine"): ...
    def pause(self, e: "SessionEngine"): ...
    def resume(self, e: "SessionEngine"): ...
    def stop(self, e: "SessionEngine"): ...


class SessionEngine:
    """Controla o ciclo Foco/Pausa e orquestra transições de estado."""

    def __init__(self, on_tick: Callable[[int], None]):
        self.on_tick = on_tick
        self.state: SessionState = None  # type: ignore
        self.remaining = 0
        self.total_block = 0
        self.task: Optional[StudyTask] = None
        self.strategy: TimerStrategy = STRATEGIES[PomodoroStrategy.name]
        self.focus_minutes_input: Optional[int] = None
        self._after_id = None
        self._paused = False
        self.had_pause_in_block = False
        self.demo_speed = 1
        self.change(IdleState())

    # setters
    def set_strategy(self, s: TimerStrategy) -> None:
        self.strategy = s

    def set_task(self, t: Optional[StudyTask]) -> None:
        self.task = t

    def set_focus_input(self, minutes: Optional[int]) -> None:
        self.focus_minutes_input = minutes

    def set_demo(self, on: bool) -> None:
        self.demo_speed = 60 if on else 1

    # agendamento/troca de estado
    def change(self, new_state: SessionState) -> None:
        self.state = new_state
        BUS.publish("session_state", state=self.state.name)

    def schedule_tick(self, root: tk.Tk) -> None:
        if self._paused:
            return
        if self._after_id:
            try:
                root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        self._after_id = root.after(1000, self.tick)

    def cancel_tick(self, root: tk.Tk) -> None:
        if self._after_id:
            try:
                root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    # transições principais
    def start_focus(self, root: tk.Tk) -> None:
        self.cancel_tick(root)
        f, _ = self.strategy.compute_next(self.focus_minutes_input)
        self.remaining = f * 60
        self.total_block = self.remaining
        self.had_pause_in_block = False
        self.change(FocusState())
        APP.on_focus_begin()
        self.schedule_tick(root)

    def start_break(self, root: tk.Tk) -> None:
        self.cancel_tick(root)
        _, b = self.strategy.compute_next(self.focus_minutes_input)
        self.remaining = b * 60
        self.total_block = self.remaining
        self.change(BreakState())
        APP.on_break_begin(b)
        self.schedule_tick(root)

    # delegações de estado
    def start(self, root: tk.Tk) -> None:
        self.state.start(self)

    def tick(self) -> None:
        self.state.tick(self)

    def pause(self) -> None:
        self.state.pause(self)

    def resume(self, root: tk.Tk) -> None:
        self.state.resume(self)

    def stop(self) -> None:
        self.state.stop(self)


class IdleState:
    name = "Idle"

    def start(self, e: SessionEngine) -> None:
        BUS.publish("log", text="Início do foco.")
        APP.sound("focus_start")
        e.start_focus(APP.root)
        APP.set_running(True)

    # nos outros eventos, não há ação
    def tick(self, e): ...
    def pause(self, e): ...
    def resume(self, e): ...
    def stop(self, e): ...


class FocusState:
    name = "Foco"

    def start(self, e): ...

    def tick(self, e: SessionEngine) -> None:
        e.remaining -= max(1, e.demo_speed)
        APP.on_tick(e.remaining)

        if e.remaining <= 0:
            mins = max(1, e.total_block // 60)
            if mins >= 10:
                if e.task:
                    e.task.pomodoros_completed += 1
                    e.task.total_focus_min += mins
                APP.after_focus_awards(mins, e.task, no_pause=(not e.had_pause_in_block))
            else:
                BUS.publish("log", text="Bloco muito curto (<10 min). XP não contabilizado.")
            APP.sound("focus_end")
            e.start_break(APP.root)
        else:
            e.schedule_tick(APP.root)

    def pause(self, e: SessionEngine) -> None:
        e._paused = True
        e.had_pause_in_block = True
        e.cancel_tick(APP.root)
        e.change(PausedState(prev=FocusState()))
        BUS.publish("log", text="Pausado.")

    def resume(self, e): ...

    def stop(self, e: SessionEngine) -> None:
        e.cancel_tick(APP.root)
        e.change(IdleState())
        APP.set_running(False)
        BUS.publish("log", text="Sessão parada.")


class BreakState:
    name = "Pausa"

    def start(self, e): ...

    def tick(self, e: SessionEngine) -> None:
        e.remaining -= max(1, e.demo_speed)
        APP.on_tick(e.remaining)

        if e.remaining <= 0:
            BUS.publish("log", text="Pausa concluída. Clique Iniciar para novo foco.")
            APP.sound("break_end")
            e.cancel_tick(APP.root)
            e.change(IdleState())
            APP.set_running(False)
        else:
            e.schedule_tick(APP.root)

    def pause(self, e: SessionEngine) -> None:
        e._paused = True
        e.cancel_tick(APP.root)
        e.change(PausedState(prev=BreakState()))
        BUS.publish("log", text="Pausa pausada.")

    def resume(self, e): ...

    def stop(self, e: SessionEngine) -> None:
        e.cancel_tick(APP.root)
        e.change(IdleState())
        APP.set_running(False)
        BUS.publish("log", text="Sessão parada.")


class PausedState:
    name = "Pausado"

    def __init__(self, prev):
        self.prev = prev

    def start(self, e): ...
    def tick(self, e): ...
    def pause(self, e): ...

    def resume(self, e: SessionEngine) -> None:
        e._paused = False
        BUS.publish("log", text="Retomado.")
        e.change(self.prev if isinstance(self.prev, (FocusState, BreakState)) else FocusState())
        e.schedule_tick(APP.root)

    def stop(self, e: SessionEngine) -> None:
        e.cancel_tick(APP.root)
        e.change(IdleState())
        APP.set_running(False)
        BUS.publish("log", text="Sessão parada.")


# ------------------------------
# Aplicação (Tkinter)
# ------------------------------


class App:
    """Janela principal, UI e integração com engine/persistência."""

    def __init__(self):
        # dados
        self.repo = Repo()
        data = self.repo.load()

        self.profile = Profile(**data.get("profile", {}))
        self.prefs = data.get("prefs", {})
        self.stats = data.get(
            "stats",
            {"date": date.today().isoformat(), "minutes": 0, "cycles": 0, "no_pause_blocks": 0, "combo": 0},
        )
        self.goals = data.get("goals", {"daily_minutes_goal": 60})
        self.quests = data.get(
            "quests",
            {"date": date.today().isoformat(), "q1_claimed": False, "q2_claimed": False, "q3_claimed": False},
        )
        self.bests = data.get("bests", {"max_minutes_day": 0, "max_cycles_day": 0, "max_streak": 0})
        self.history = data.get("history", {})
        self.tasks_data = data.get("tasks", [])
        self.current_task_id = data.get("current_task_id", None)

        self.tasks: Dict[str, StudyTask] = {}
        self._deserialize_tasks()

        # janela
        self.root = tk.Tk()
        self.W, self.H = 740, 720
        self.root.title("Planner de Estudos — LITE v6.5 (Gamified)")
        self.root.geometry(f"{self.W}x{self.H}")
        self.style = ttk.Style()
        try:
            self.style.theme_use("clam")
        except Exception:
            pass
        self.style.layout(
            "TButton",
            [
                (
                    "Button.border",
                    {
                        "sticky": "nswe",
                        "children": [("Button.padding", {"sticky": "nswe", "children": [("Button.label", {"sticky": "nswe"})]})],
                    },
                )
            ],
        )

        # engine
        self.engine = SessionEngine(on_tick=self.on_tick)
        self.recent_logs = RingBuffer[str](100)

        # preferências/estados
        self.sound_on = tk.BooleanVar(value=bool(self.prefs.get("sound", True)))
        self.minimize_on_focus = tk.BooleanVar(value=bool(self.prefs.get("minimize", True)))
        self.demo_on = tk.BooleanVar(value=bool(self.prefs.get("demo", False)))
        self.theme_name = tk.StringVar(value=str(self.prefs.get("theme", "dark")))
        self.contrast_on = tk.BooleanVar(value=bool(self.prefs.get("contrast", False)))
        self.font_scale = tk.DoubleVar(value=float(self.prefs.get("font_scale", 1.0)))
        self.mini_on = tk.BooleanVar(value=bool(self.prefs.get("mini_timer", False)))
        self.engine.set_demo(self.demo_on.get())
        self._running = False
        self._mini_win = None

        # UI
        self._build_ui(data)
        self._bind_events()
        self.update_profile_ui()
        self.on_mode_change()
        self.update_next_hint()
        self.update_goal_ui()
        self.center_on_screen()
        self._update_current_task_label()
        self.apply_theme_and_fonts()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        # atalhos
        self.root.bind("<Control-i>", lambda e: self.quick_start())
        self.root.bind("<Control-p>", lambda e: self.pause())
        self.root.bind("<Control-r>", lambda e: self.resume())
        self.root.bind("<Control-s>", lambda e: self.stop())

    # ---------- carga/serialização de tarefas ----------

    def _deserialize_tasks(self) -> None:
        self.tasks.clear()
        for td in self.tasks_data:
            kind = td.get("kind", "Study")
            cls = {"Study": StudyTask, "Reading": ReadingTask, "Coding": CodingTask, "Review": ReviewTask}.get(kind, StudyTask)
            t = cls(
                id=td["id"],
                title=td["title"],
                subject=td["subject"],
                est_minutes=td.get("est_minutes", 25),
                created_at=td.get("created_at", time.time()),
                pomodoros_completed=td.get("pomodoros_completed", 0),
                total_focus_min=td.get("total_focus_min", 0),
            )
            self.tasks[t.id] = t

        if self.current_task_id and self.current_task_id not in self.tasks:
            self.current_task_id = None

        if not self.tasks and not self.current_task_id:
            t = TaskFactory.create("Study", "Sessão Rápida", "Geral", 25)
            self.tasks[t.id] = t
            self.current_task_id = t.id
            self.tasks_data = [self._task_to_dict(t)]

    def _task_to_dict(self, t: StudyTask) -> dict:
        return {
            "id": t.id,
            "title": t.title,
            "subject": t.subject,
            "est_minutes": t.est_minutes,
            "created_at": t.created_at,
            "pomodoros_completed": t.pomodoros_completed,
            "total_focus_min": t.total_focus_min,
            "kind": t.task_type(),
        }

    def _serialize_tasks(self) -> None:
        self.tasks_data = [self._task_to_dict(t) for t in self.tasks.values()]

    # ---------- tema/fontes ----------

    def palette(self) -> Dict[str, str]:
        """Paletas de cor por tema e alternativa de alto contraste."""
        theme = self.theme_name.get()

        if theme == "light":
            pal = {"bg": "#f5f7fb", "mid": "#e9edf6", "fg": "#111", "muted": "#333", "accent": "#6aa0ff", "log": "#ffffff"}
        elif theme == "solar":
            pal = {"bg": "#fff7e6", "mid": "#ffe7b8", "fg": "#3b2f1b", "muted": "#6b5b3e", "accent": "#ffb300", "log": "#fffaf0"}
        else:  # dark
            pal = {"bg": "#202532", "mid": "#2a3142", "fg": "#f6f7fb", "muted": "#c9cbd6", "accent": "#9ab1ff", "log": "#2b3040"}

        if self.contrast_on.get():
            if theme in ("light", "solar"):
                pal = {"bg": "#ffffff", "mid": "#ffffff", "fg": "#000", "muted": "#000", "accent": "#0000ff", "log": "#ffffff"}
            else:
                pal = {"bg": "#000000", "mid": "#000000", "fg": "#fff", "muted": "#fff", "accent": "#ffff00", "log": "#000000"}

        return pal

    def apply_theme_and_fonts(self) -> None:
        """Aplica paleta nos widgets e ajuste global de fonte."""
        pal = self.palette()

        try:
            self.root.configure(bg=pal["bg"])
        except Exception:
            pass
        try:
            self.txt_log.configure(bg=pal["log"], fg=pal["fg"], insertbackground=pal["fg"])
        except Exception:
            pass

        s = self.style
        s.configure("TFrame", background=pal["bg"])
        s.configure("TLabel", background=pal["bg"], foreground=pal["fg"])
        s.configure("TButton", background=pal["mid"], foreground=pal["fg"], padding=4, relief="flat")
        s.map("TButton", background=[("active", pal["accent"])], foreground=[("active", "#000")])
        s.configure("TCheckbutton", background=pal["bg"], foreground=pal["muted"])
        s.configure("TEntry", fieldbackground=pal["mid"], foreground=pal["fg"])
        s.configure("TCombobox", fieldbackground=pal["mid"], foreground=pal["fg"])
        try:
            s.configure("TSpinbox", fieldbackground=pal["mid"], foreground=pal["fg"])
        except Exception:
            pass
        s.configure("Horizontal.TProgressbar", troughcolor=pal["mid"])

        def recolor_tk(w: tk.Misc) -> None:
            try:
                if isinstance(w, tk.Frame):
                    w.configure(bg=pal["bg"])
                elif isinstance(w, tk.Label):
                    w.configure(bg=pal["bg"], fg=pal["fg"])
                elif isinstance(w, tk.Text):
                    w.configure(bg=pal["log"], fg=pal["fg"], insertbackground=pal["fg"])
                elif isinstance(w, tk.Checkbutton):
                    w.configure(bg=pal["bg"], fg=pal["muted"], selectcolor=pal["mid"])
            except Exception:
                pass
            for c in w.winfo_children():
                recolor_tk(c)

        recolor_tk(self.root)

        scale = max(0.8, min(1.6, float(self.font_scale.get())))
        try:
            self.lbl_timer.configure(font=("Segoe UI", int(42 * scale), "bold"))
        except Exception:
            pass
        for fname in ["TkDefaultFont", "TkTextFont", "TkFixedFont", "TkMenuFont", "TkHeadingFont"]:
            try:
                f = tkfont.nametofont(fname)
                base = f.cget("size") or 9
                f.configure(size=int(round(base * scale)))
            except Exception:
                pass

        if self._mini_win and self._mini_win.winfo_exists():
            try:
                self._mini_win.configure(bg=pal["bg"])
                self._mini_lbl.configure(bg=pal["bg"], fg=pal["fg"])
            except Exception:
                pass

    def refresh_theme_options(self) -> None:
        """Inclui o tema 'solar' quando o nível for ≥ 7."""
        items = ["dark", "light"]
        if self.profile.level >= 7 or self.theme_name.get() == "solar":
            if "solar" not in items:
                items.append("solar")
        current = self.theme_name.get()
        self.cmb_theme["values"] = items
        if current not in items:
            self.theme_name.set("dark")
        self.apply_theme_and_fonts()

    # ---------- construção e eventos da UI ----------

    def center_on_screen(self) -> None:
        self.root.update_idletasks()
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = (sw - self.W) // 2, (sh - self.H) // 2
        self.root.geometry(f"{self.W}x{self.H}+{x}+{y}")

    def _build_ui(self, data: dict) -> None:
        # topo
        self.top_bar = tk.Frame(self.root)
        self.top_bar.pack(fill=tk.X, padx=10, pady=(10, 8))
        tk.Label(self.top_bar, text="Planner de Estudos (LITE v6.5)", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)

        prof = tk.Frame(self.top_bar)
        prof.pack(side=tk.RIGHT)
        self.lbl_xp = tk.Label(prof, text="XP: 0")
        self.lbl_xp.grid(row=0, column=0, padx=6)
        self.lbl_lvl = tk.Label(prof, text="Level 1")
        self.lbl_lvl.grid(row=0, column=1, padx=6)
        self.lbl_str = tk.Label(prof, text="Streak 0🔥 (x1.0)")
        self.lbl_str.grid(row=0, column=2, padx=6)

        # formulário da sessão
        self.form = tk.Frame(self.root)
        self.form.pack(fill=tk.X, padx=10, pady=(6, 0))
        tk.Label(self.form, text="Título").grid(row=0, column=0, sticky="w")
        self.ent_title = ttk.Entry(self.form, width=32)
        self.ent_title.grid(row=1, column=0, padx=(0, 8))
        self.ent_title.insert(0, data.get("last_title", "Sessão Rápida"))

        tk.Label(self.form, text="Matéria").grid(row=0, column=1, sticky="w")
        self.ent_subject = ttk.Entry(self.form, width=20)
        self.ent_subject.grid(row=1, column=1, padx=(0, 8))
        self.ent_subject.insert(0, data.get("last_subject", "Geral"))

        ttk.Button(self.form, text="Tarefas…", command=self.open_tasks).grid(row=1, column=2, padx=4)
        self.lbl_curr_task = tk.Label(self.form, text="")
        self.lbl_curr_task.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # modo/estratégia
        self.mode_bar = tk.Frame(self.root)
        self.mode_bar.pack(fill=tk.X, padx=10, pady=(8, 0))
        tk.Label(self.mode_bar, text="Modo").pack(side=tk.LEFT)

        self.cmb_mode = ttk.Combobox(self.mode_bar, values=list(STRATEGIES.keys()), state="readonly", width=24)
        try:
            last_mode = data.get("last_mode", "Pomodoro (25/5)")
            self.cmb_mode.current(list(STRATEGIES.keys()).index(last_mode))
        except Exception:
            self.cmb_mode.current(0)
        self.cmb_mode.pack(side=tk.LEFT, padx=8)
        self.cmb_mode.bind("<<ComboboxSelected>>", lambda e: (self.on_mode_change(), self.update_next_hint()))

        self.lbl_flow = tk.Label(self.mode_bar, text="Foco (min)")
        self.spn_flow = ttk.Spinbox(self.mode_bar, from_=15, to=120, width=5)
        self.spn_flow.delete(0, "end")
        self.spn_flow.insert(0, int(data.get("last_flow", 40)))

        # presets
        self.presets_bar = tk.Frame(self.root)
        self.presets_bar.pack(fill=tk.X, padx=10, pady=(6, 0))
        ttk.Button(self.presets_bar, text="Preset: Pomodoro 25/5", command=self.set_preset_pomodoro).pack(side=tk.LEFT, padx=2)
        ttk.Button(self.presets_bar, text="Preset: Flow 45/10", command=self.set_preset_flow45).pack(side=tk.LEFT, padx=2)
        ttk.Button(self.presets_bar, text="Missões do dia", command=self.show_quests).pack(side=tk.RIGHT, padx=2)

        # timer
        self.timer_area = tk.Frame(self.root)
        self.timer_area.pack(pady=(10, 4))
        self.lbl_state = tk.Label(self.timer_area, text="Idle")
        self.lbl_state.pack()
        self.lbl_timer = tk.Label(self.timer_area, text="00:00", font=("Segoe UI", 42, "bold"))
        self.lbl_timer.pack()
        self.pb = ttk.Progressbar(self.timer_area, length=600, mode="determinate", maximum=100)
        self.pb.pack(pady=(4, 0))
        self.lbl_hint = tk.Label(self.timer_area, text="")
        self.lbl_hint.pack(pady=(2, 0))

        # controles
        self.controls_bar = tk.Frame(self.root)
        self.controls_bar.pack(pady=(6, 2))
        self.btn_start = ttk.Button(self.controls_bar, text="Iniciar", command=self.quick_start)
        self.btn_start.grid(row=0, column=0, padx=4)
        ttk.Button(self.controls_bar, text="Pausar", command=self.pause).grid(row=0, column=1, padx=4)
        ttk.Button(self.controls_bar, text="Retomar", command=self.resume).grid(row=0, column=2, padx=4)
        ttk.Button(self.controls_bar, text="Parar", command=self.stop).grid(row=0, column=3, padx=4)
        ttk.Button(self.controls_bar, text="Relatórios…", command=self.open_reports).grid(row=0, column=4, padx=4)
        tk.Label(self.root, text="Atalhos: Ctrl+I Iniciar • Ctrl+P Pausar • Ctrl+R Retomar • Ctrl+S Parar").pack(pady=(2, 0))

        # meta diária
        self.goal_bar = tk.Frame(self.root)
        self.goal_bar.pack(fill=tk.X, padx=10, pady=(6, 0))
        tk.Label(self.goal_bar, text="Meta do dia (min)").pack(side=tk.LEFT)
        self.spn_goal = ttk.Spinbox(self.goal_bar, from_=20, to=600, width=5, command=self.save_goal)
        self.spn_goal.delete(0, "end")
        self.spn_goal.insert(0, int(self.goals.get("daily_minutes_goal", 60)))
        self.spn_goal.pack(side=tk.LEFT, padx=6)
        self.pb_goal = ttk.Progressbar(self.goal_bar, length=440, maximum=100)
        self.pb_goal.pack(side=tk.LEFT, padx=8)
        self.lbl_goal = tk.Label(self.goal_bar, text="")
        self.lbl_goal.pack(side=tk.LEFT)

        # toggles
        self.toggles_bar = tk.Frame(self.root)
        self.toggles_bar.pack(fill=tk.X, padx=10, pady=(0, 6))
        tk.Checkbutton(self.toggles_bar, text="Som", variable=self.sound_on, command=self.save_prefs).pack(side=tk.LEFT, padx=(0, 8))
        tk.Checkbutton(self.toggles_bar, text="Minimizar no foco", variable=self.minimize_on_focus, command=self.save_prefs).pack(side=tk.LEFT, padx=(0, 8))
        tk.Checkbutton(self.toggles_bar, text="Modo Demo x60", variable=self.demo_on, command=self.toggle_demo).pack(side=tk.LEFT, padx=(0, 8))
        tk.Checkbutton(self.toggles_bar, text="Mini-timer flutuante", variable=self.mini_on, command=self.save_prefs).pack(side=tk.LEFT, padx=(0, 8))

        # aparência
        self.appearance_bar = tk.Frame(self.root)
        self.appearance_bar.pack(fill=tk.X, padx=10, pady=(0, 8))
        tk.Label(self.appearance_bar, text="Tema").pack(side=tk.LEFT)
        self.cmb_theme = ttk.Combobox(self.appearance_bar, values=["dark", "light"], state="readonly", width=8, textvariable=self.theme_name)
        self.cmb_theme.pack(side=tk.LEFT, padx=6)
        self.cmb_theme.bind("<<ComboboxSelected>>", lambda e: self.on_theme_change())
        tk.Checkbutton(self.appearance_bar, text="Alto contraste", variable=self.contrast_on, command=self.on_theme_change).pack(side=tk.LEFT, padx=8)
        tk.Label(self.appearance_bar, text="Fonte").pack(side=tk.LEFT, padx=(16, 0))
        self.cmb_font = ttk.Combobox(self.appearance_bar, values=["100%", "115%", "130%", "150%"], state="readonly", width=6)
        fs = float(self.prefs.get("font_scale", 1.0))
        close = min(["100%", "115%", "130%", "150%"], key=lambda s: abs(float(s.strip("%")) / 100.0 - fs))
        self.cmb_font.set(close)
        self.cmb_font.pack(side=tk.LEFT, padx=6)
        self.cmb_font.bind("<<ComboboxSelected>>", lambda e: self.on_font_change())

        # badges / log
        self.lbl_badges = tk.Label(self.root, text="Insígnias: (nenhuma ainda)")
        self.lbl_badges.pack(anchor="w", padx=10, pady=(0, 6))

        tk.Label(self.root, text="Log").pack(anchor="w", padx=10, pady=(6, 0))
        self.txt_log = tk.Text(self.root, height=8)
        self.txt_log.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))

    def _bind_events(self) -> None:
        BUS.subscribe("log", self.on_log)
        BUS.subscribe("session_state", lambda e: (self.lbl_state.config(text=e.payload.get("state", "")), self.update_next_hint()))

    # ---------- aparência ----------

    def on_theme_change(self) -> None:
        self._save_all()
        self.apply_theme_and_fonts()

    def on_font_change(self) -> None:
        try:
            self.font_scale.set(float(self.cmb_font.get().strip("%")) / 100.0)
        except Exception:
            self.font_scale.set(1.0)
        self._save_all()
        self.apply_theme_and_fonts()

    def toggle_demo(self) -> None:
        self.engine.set_demo(self.demo_on.get())
        BUS.publish("log", text=f"Modo Demo: {'ON (x60)' if self.demo_on.get() else 'OFF'}")
        self._save_all()

    # ---------- preparação da engine ----------

    def on_mode_change(self) -> None:
        """Mostra/esconde o campo de foco conforme a estratégia selecionada."""
        show = self.cmb_mode.get().startswith("Flowtime")
        if show:
            self.lbl_flow.pack(side=tk.LEFT, padx=8)
            self.spn_flow.pack(side=tk.LEFT)
        else:
            self.lbl_flow.pack_forget()
            self.spn_flow.pack_forget()
        self._save_all()

    def _prepare_engine(self) -> None:
        """Garante tarefa corrente e configura estratégia/tempo do bloco."""
        t = self.tasks.get(self.current_task_id) if self.current_task_id else None
        if not t:
            t = TaskFactory.create(
                "Study",
                self.ent_title.get().strip() or "Sessão Rápida",
                self.ent_subject.get().strip() or "Geral",
                25,
            )
            self.tasks[t.id] = t
            self.current_task_id = t.id
            self.tasks_data = [self._task_to_dict(t)]
        self.engine.set_task(t)

        mode = self.cmb_mode.get()
        self.engine.set_strategy(STRATEGIES[mode])
        if mode.startswith("Flowtime"):
            try:
                self.engine.set_focus_input(int(self.spn_flow.get()))
            except Exception:
                self.engine.set_focus_input(40)
        else:
            self.engine.set_focus_input(None)

        self._save_all()

    # ---------- ações ----------

    def quick_start(self) -> None:
        if self._running:
            messagebox.showinfo("Em execução", "Já existe uma sessão em andamento.")
            return
        self._prepare_engine()
        self.engine.cancel_tick(self.root)
        self.engine.change(IdleState())
        self.engine.start(self.root)

    def set_preset_pomodoro(self) -> None:
        self.cmb_mode.set("Pomodoro (25/5)")
        self.on_mode_change()
        self.update_next_hint()
        BUS.publish("log", text="Preset aplicado: Pomodoro 25/5. Clique Iniciar para começar.")

    def set_preset_flow45(self) -> None:
        self.cmb_mode.set("Flowtime (defina foco)")
        self.on_mode_change()
        self.spn_flow.delete(0, "end")
        self.spn_flow.insert(0, "45")
        self.update_next_hint()
        BUS.publish("log", text="Preset aplicado: Flow 45/10. Clique Iniciar para começar.")

    def pause(self) -> None:
        self.engine.pause()

    def resume(self) -> None:
        self.engine.resume(self.root)

    def stop(self) -> None:
        self.engine.stop()
        self.on_tick(0)
        self._destroy_mini()

    # ---------- gamificação ----------

    def streak_multiplier(self) -> float:
        """Multiplicador por streak (dias seguidos)."""
        d = self.profile.streak_days
        if d <= 2:
            return 1.0
        if d <= 4:
            return 1.1
        if d <= 6:
            return 1.2
        return 1.3

    def after_focus_awards(self, mins: int, task: Optional[StudyTask], no_pause: bool) -> None:
        """Aplica XP, badges, metas e PRs após a conclusão de um bloco de foco."""
        self.maybe_rollover()

        # combo
        if no_pause:
            self.stats["combo"] = int(self.stats.get("combo", 0)) + 1
            BUS.publish("log", text=f"Combo aumentado: x{self.stats['combo']} (+{int(self.stats['combo'] * 2)}% XP).")
        else:
            self.stats["combo"] = 0

        # cálculo do XP: Base -> Streak -> Combo
        calc = ComboDecorator(StreakBonusDecorator(BaseXpCalculator()))
        reward = calc.calc(mins, task)

        # bônus fim de semana
        weekend = date.today().weekday() >= 5
        if weekend:
            reward = int(reward * 1.10 + 0.0001)

        # aplica ao perfil e tarefa
        self.profile.add_xp(reward)
        self.profile.touch_streak()
        if task:
            task.pomodoros_completed += 0  # já incrementado no estado
        BUS.publish("log", text=f"Foco concluído. +{reward} XP" + (" (bônus fim de semana +10%)" if weekend else ""))

        # estatísticas do dia
        self.stats["minutes"] = int(self.stats.get("minutes", 0)) + int(mins)
        self.stats["cycles"] = int(self.stats.get("cycles", 0)) + 1
        if no_pause:
            self.stats["no_pause_blocks"] = int(self.stats.get("no_pause_blocks", 0)) + 1

        today = date.today().isoformat()
        h = self.history.get(today, {"minutes": 0, "cycles": 0, "no_pause_blocks": 0, "note": ""})
        h["minutes"] += int(mins)
        h["cycles"] += 1
        if no_pause:
            h["no_pause_blocks"] += 1
        self.history[today] = h

        # recordes pessoais (PRs)
        self.bests["max_minutes_day"] = max(self.bests.get("max_minutes_day", 0), h["minutes"])
        self.bests["max_cycles_day"] = max(self.bests.get("max_cycles_day", 0), h["cycles"])
        self.bests["max_streak"] = max(self.bests.get("max_streak", 0), self.profile.streak_days)

        # badges
        if "Primeira Sessão" not in self.profile.badges:
            self.profile.badges.append("Primeira Sessão")
            BUS.publish("log", text="Insígnia: Primeira Sessão")
        if self.profile.streak_days >= 3 and "Streak 3 dias" not in self.profile.badges:
            self.profile.badges.append("Streak 3 dias")
            BUS.publish("log", text="Insígnia: Streak 3 dias")
        if self.profile.streak_days >= 7 and "Streak 7 dias" not in self.profile.badges:
            self.profile.badges.append("Streak 7 dias")
            BUS.publish("log", text="Insígnia: Streak 7 dias")
        if self.profile.streak_days >= 14 and "Streak 14 dias" not in self.profile.badges:
            self.profile.badges.append("Streak 14 dias")
            BUS.publish("log", text="Insígnia: Streak 14 dias")
        if self.profile.streak_days >= 30 and "Streak 30 dias" not in self.profile.badges:
            self.profile.badges.append("Streak 30 dias")
            BUS.publish("log", text="Insígnia: Streak 30 dias")

        if h["minutes"] >= 100 and "100 min num dia" not in self.profile.badges:
            self.profile.badges.append("100 min num dia")
            BUS.publish("log", text="Insígnia: 100 min num dia")
        if h["cycles"] >= 10 and "10 blocos num dia" not in self.profile.badges:
            self.profile.badges.append("10 blocos num dia")
            BUS.publish("log", text="Insígnia: 10 blocos num dia")
        if self.stats.get("combo", 0) >= 3 and "3 sem pausar" not in self.profile.badges:
            self.profile.badges.append("3 sem pausar")
            BUS.publish("log", text="Insígnia: 3 blocos seguidos sem pausar")

        # missões/meta/refresh
        self.update_profile_ui()
        self.evaluate_quests_and_reward()
        self.update_goal_ui()
        self._save_all()

    def evaluate_quests_and_reward(self) -> None:
        """Avalia missões do dia e concede XP quando atingidas."""
        self.maybe_rollover()
        cycles = self.stats.get("cycles", 0)
        mins = self.stats.get("minutes", 0)
        npb = self.stats.get("no_pause_blocks", 0)
        threshold = max(60, int(self.goals.get("daily_minutes_goal", 60)))
        q1 = cycles >= 2
        q2 = mins >= threshold
        q3 = npb >= 1
        if q1 and not self.quests.get("q1_claimed", False):
            self.profile.add_xp(50)
            self.quests["q1_claimed"] = True
            BUS.publish("log", text="Missão: Concluir 2 blocos — +50 XP")
        if q2 and not self.quests.get("q2_claimed", False):
            self.profile.add_xp(60)
            self.quests["q2_claimed"] = True
            BUS.publish("log", text=f"Missão: Somar {threshold} min — +60 XP")
        if q3 and not self.quests.get("q3_claimed", False):
            self.profile.add_xp(40)
            self.quests["q3_claimed"] = True
            BUS.publish("log", text="Missão: 1 bloco sem pausar — +40 XP")
        self.update_profile_ui()
        self._save_all()

    # ---------- missões ----------

    def show_quests(self) -> None:
        self.maybe_rollover()
        win = tk.Toplevel(self.root)
        win.title("Missões do dia")
        win.geometry("520x260")
        win.transient(self.root)

        f = tk.Frame(win)
        f.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        def line(done: bool, claim: bool, text: str) -> str:
            mark = "✓" if done else "•"
            claim_s = "(resgatada)" if claim else "(pendente)" if done else "(—)"
            return f"{mark} {text} {claim_s}"

        cycles = self.stats.get("cycles", 0)
        mins = self.stats.get("minutes", 0)
        npb = self.stats.get("no_pause_blocks", 0)
        threshold = max(60, int(self.goals.get("daily_minutes_goal", 60)))
        q1 = cycles >= 2
        q2 = mins >= threshold
        q3 = npb >= 1

        txt = "\n".join(
            [
                line(q1, self.quests.get("q1_claimed", False), "Concluir 2 blocos de foco"),
                line(q2, self.quests.get("q2_claimed", False), f"Somar {threshold} min de foco no dia"),
                line(q3, self.quests.get("q3_claimed", False), "Concluir 1 bloco sem pausar"),
            ]
        )
        tk.Label(f, text=txt, justify="left").pack(anchor="w")

        b = tk.Frame(f)
        b.pack(pady=8, anchor="e")
        ttk.Button(b, text="Reiniciar missões do dia", command=lambda: (self.reset_quests(), win.destroy())).pack(side=tk.LEFT, padx=6)
        ttk.Button(b, text="Fechar", command=win.destroy).pack(side=tk.LEFT, padx=6)

    def reset_quests(self) -> None:
        today = date.today().isoformat()
        self.quests = {"date": today, "q1_claimed": False, "q2_claimed": False, "q3_claimed": False}
        BUS.publish("log", text="Missões do dia reiniciadas.")
        self._save_all()

    # ---------- meta diária ----------

    def save_goal(self) -> None:
        try:
            self.goals["daily_minutes_goal"] = max(20, int(self.spn_goal.get()))
        except Exception:
            self.goals["daily_minutes_goal"] = 60
        self.update_goal_ui()
        self._save_all()

    def update_goal_ui(self) -> None:
        goal = max(1, int(self.goals.get("daily_minutes_goal", 60)))
        done = int(self.stats.get("minutes", 0))
        pct = min(100, int(done / goal * 100))
        self.pb_goal["value"] = pct
        self.lbl_goal.config(text=f"{done}/{goal} min ({pct}%)")

    def maybe_rollover(self) -> None:
        """Rollover diário de stats/quests/history."""
        today = date.today().isoformat()
        if self.stats.get("date") != today:
            self.stats = {"date": today, "minutes": 0, "cycles": 0, "no_pause_blocks": 0, "combo": 0}
        if self.quests.get("date") != today:
            self.quests = {"date": today, "q1_claimed": False, "q2_claimed": False, "q3_claimed": False}
        if today not in self.history:
            self.history[today] = {"minutes": 0, "cycles": 0, "no_pause_blocks": 0, "note": ""}
        else:
            self.history[today].setdefault("note", "")
        self._save_all()

    # ---------- dicas e UX ----------

    def update_next_hint(self) -> None:
        """Atualiza a dica sobre o próximo passo (foco/pausa)."""
        mode = self.cmb_mode.get()
        if mode.startswith("Flowtime"):
            try:
                f = int(self.spn_flow.get())
            except Exception:
                f = 40
            b = max(5, min(20, int(f * 0.2)))
        else:
            f, b = 25, 5

        st = self.lbl_state.cget("text")
        if st == "Foco":
            self.lbl_hint.config(text=f"Você está em FOCO. Próximo: Pausa de {b} min.")
        elif st == "Pausa":
            self.lbl_hint.config(text=f"Você está em PAUSA. Próximo: Foco de {f} min.")
        else:
            self.lbl_hint.config(text=f"Pronto para começar — Foco de {f} min, depois Pausa de {b} min.")

    def on_focus_begin(self) -> None:
        """Ações ao iniciar foco (minimizar e mini-timer, se habilitado)."""
        if self.minimize_on_focus.get():
            try:
                self.root.iconify()
            except Exception:
                pass
        if self.mini_on.get():
            self._ensure_mini()

    def on_break_begin(self, break_minutes: int) -> None:
        """Ações ao iniciar pausa (trazer janela, som e toast)."""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass
        self.sound("break_start")
        self.toast(f"Pausa iniciada — {break_minutes} min", ms=2500)
        if self.mini_on.get():
            self._ensure_mini()

    def toast(self, text: str, ms: int = 2000) -> None:
        """Notificação discreta no canto inferior direito da janela."""
        try:
            tw = tk.Toplevel(self.root)
            tw.overrideredirect(True)
            tw.attributes("-topmost", True)
            tk.Label(tw, text=text, padx=12, pady=8).pack()
            self.root.update_idletasks()
            rx, ry = self.root.winfo_x(), self.root.winfo_y()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            tw.update_idletasks()
            ww, wh = tw.winfo_width(), tw.winfo_height()
            tw.geometry(f"+{rx+rw-ww-20}+{ry+rh-wh-20}")
            tw.after(ms, tw.destroy)
        except Exception:
            BUS.publish("log", text=text)

    def sound(self, kind: str = "default") -> None:
        """Sinal sonoro simples (Windows usa winsound; fallback para bell)."""
        if not self.sound_on.get():
            return
        done = False
        if platform.system().lower().startswith("win"):
            try:
                import winsound

                tones = {
                    "focus_start": (880, 120),
                    "focus_end": (988, 120),
                    "break_start": (1319, 160),
                    "break_end": (784, 140),
                    "default": (1000, 120),
                }
                f, d = tones.get(kind, tones["default"])
                winsound.Beep(f, d)
                done = True
            except Exception:
                done = False
        if not done:
            try:
                self.root.bell()
            except Exception:
                pass

    # mini-timer

    def _ensure_mini(self) -> None:
        if not self.mini_on.get():
            self._destroy_mini()
            return
        if self._mini_win is None or not self._mini_win.winfo_exists():
            w = tk.Toplevel(self.root)
            w.overrideredirect(True)
            w.attributes("-topmost", True)
            w.configure(bg=self.palette()["bg"])
            self._mini_lbl = tk.Label(
                w,
                text="00:00",
                font=("Segoe UI", 18, "bold"),
                bg=self.palette()["bg"],
                fg=self.palette()["fg"],
            )
            self._mini_lbl.pack(padx=10, pady=6)
            self.root.update_idletasks()
            rx, ry = self.root.winfo_x(), self.root.winfo_y()
            rw, rh = self.root.winfo_width(), self.root.winfo_height()
            w.update_idletasks()
            ww, wh = w.winfo_width(), w.winfo_height()
            w.geometry(f"+{rx+rw-ww-20}+{ry+rh-wh-20}")
            self._mini_win = w
        try:
            pal = self.palette()
            self._mini_win.configure(bg=pal["bg"])
            self._mini_lbl.configure(bg=pal["bg"], fg=pal["fg"])
        except Exception:
            pass

    def _destroy_mini(self) -> None:
        try:
            if self._mini_win and self._mini_win.winfo_exists():
                self._mini_win.destroy()
        except Exception:
            pass
        self._mini_win = None

    def _update_mini_time(self, text: str) -> None:
        if self._mini_win and self._mini_win.winfo_exists():
            try:
                self._mini_lbl.configure(text=text)
            except Exception:
                pass

    # ---------- UI helpers ----------

    def on_tick(self, remaining: int) -> None:
        total = max(1, self.engine.total_block)
        rem = max(0, remaining)
        m, s = rem // 60, rem % 60
        txt = f"{m:02d}:{s:02d}"
        self.lbl_timer.config(text=txt)
        self._update_mini_time(txt)
        self.pb["value"] = int(100 * (total - rem) / total)
        mult = self.streak_multiplier()
        self.lbl_str.config(text=f"Streak {self.profile.streak_days}🔥 (x{mult:.1f})")
        self.lbl_timer.configure(fg="#000" if self.theme_name.get() == "light" else "#fff")

    def on_log(self, e: Event) -> None:
        msg = e.payload.get("text", "")
        self.recent_logs.push(msg)
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)

    def update_profile_ui(self) -> None:
        self.lbl_xp.config(text=f"XP: {self.profile.xp}")
        self.lbl_lvl.config(text=f"Level {self.profile.level}")
        mult = self.streak_multiplier()
        self.lbl_str.config(text=f"Streak {self.profile.streak_days}🔥 (x{mult:.1f})")
        self.lbl_badges.config(text=f"Insígnias: {', '.join(self.profile.badges) if self.profile.badges else '(nenhuma ainda)'}")
        self.refresh_theme_options()

    def save_prefs(self) -> None:
        self._save_all()

    def _save_all(self) -> None:
        self._serialize_tasks()
        self.repo.save(
            profile=self.profile.__dict__,
            last_title=self.ent_title.get(),
            last_subject=self.ent_subject.get(),
            last_mode=self.cmb_mode.get(),
            last_flow=int(self.spn_flow.get() or 40),
            prefs={
                "sound": bool(self.sound_on.get()),
                "minimize": bool(self.minimize_on_focus.get()),
                "demo": bool(self.demo_on.get()),
                "theme": self.theme_name.get(),
                "contrast": bool(self.contrast_on.get()),
                "font_scale": float(self.font_scale.get()),
                "mini_timer": bool(self.mini_on.get()),
            },
            stats=self.stats,
            goals=self.goals,
            quests=self.quests,
            history=self.history,
            tasks=self.tasks_data,
            current_task_id=self.current_task_id,
            bests=self.bests,
        )

    def set_running(self, running: bool) -> None:
        self._running = running
        self.btn_start.config(state=(tk.DISABLED if running else tk.NORMAL))

    # ---------- tarefas ----------

    def _update_current_task_label(self) -> None:
        t = self.tasks.get(self.current_task_id)
        self.lbl_curr_task.config(
            text=f"Tarefa atual: [{t.task_type()}] {t.title} — {t.subject}" if t else "Tarefa atual: (nenhuma)"
        )

    def open_tasks(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Tarefas")
        win.geometry("640x420")

        frame = tk.Frame(win)
        frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        cols = ("id", "tipo", "titulo", "materia", "est", "pomodoros", "min_totais")
        tree = ttk.Treeview(frame, columns=cols, show="headings", height=12)
        for c, w in zip(cols, (80, 80, 180, 140, 60, 90, 90)):
            tree.heading(c, text=c)
            tree.column(c, width=w, anchor="w")
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        sb.pack(side=tk.LEFT, fill=tk.Y)
        tree.configure(yscrollcommand=sb.set)

        def refresh() -> None:
            for i in tree.get_children():
                tree.delete(i)
            for t in self.tasks.values():
                tree.insert(
                    "",
                    tk.END,
                    iid=t.id,
                    values=(t.id, t.task_type(), t.title, t.subject, t.est_minutes, t.pomodoros_completed, t.total_focus_min),
                )

        refresh()

        right = tk.Frame(frame)
        right.pack(side=tk.RIGHT, fill=tk.Y, padx=(8, 0))

        tk.Label(right, text="Nova/Editar").pack(anchor="w", pady=(0, 6))
        tk.Label(right, text="Tipo").pack(anchor="w")
        cmb_kind = ttk.Combobox(right, values=["Study", "Reading", "Coding", "Review"], state="readonly", width=14)
        cmb_kind.current(0)
        cmb_kind.pack(anchor="w", pady=(0, 6))

        tk.Label(right, text="Título").pack(anchor="w")
        ent_title = ttk.Entry(right, width=22)
        ent_title.pack(anchor="w", pady=(0, 6))

        tk.Label(right, text="Matéria").pack(anchor="w")
        ent_subject = ttk.Entry(right, width=22)
        ent_subject.pack(anchor="w", pady=(0, 6))

        tk.Label(right, text="Estimativa (min)").pack(anchor="w")
        spn_est = ttk.Spinbox(right, from_=10, to=240, width=6)
        spn_est.delete(0, "end")
        spn_est.insert(0, 25)
        spn_est.pack(anchor="w", pady=(0, 10))

        btns = tk.Frame(right)
        btns.pack(anchor="w")

        def add_or_update() -> None:
            title = ent_title.get().strip() or "Nova Tarefa"
            subject = ent_subject.get().strip() or "Geral"
            try:
                est = int(spn_est.get())
            except Exception:
                est = 25

            sel = tree.selection()
            if sel:
                tid = sel[0]
                t = self.tasks.get(tid)
                if t:
                    new_kind = cmb_kind.get()
                    if t.task_type() != new_kind:
                        cls = {"Study": StudyTask, "Reading": ReadingTask, "Coding": CodingTask, "Review": ReviewTask}[new_kind]
                        t2 = cls(
                            id=t.id,
                            title=title,
                            subject=subject,
                            est_minutes=est,
                            created_at=t.created_at,
                            pomodoros_completed=t.pomodoros_completed,
                            total_focus_min=t.total_focus_min,
                        )
                        self.tasks[t.id] = t2
                    else:
                        t.title = title
                        t.subject = subject
                        t.est_minutes = est
                else:
                    t = TaskFactory.create(cmb_kind.get(), title, subject, est)
                    self.tasks[t.id] = t
            else:
                t = TaskFactory.create(cmb_kind.get(), title, subject, est)
                self.tasks[t.id] = t

            refresh()
            self._serialize_tasks()
            self._save_all()

        def remove_sel() -> None:
            sel = tree.selection()
            if not sel:
                return
            tid = sel[0]
            if messagebox.askyesno("Remover", "Remover tarefa selecionada?"):
                if tid in self.tasks:
                    del self.tasks[tid]
                if self.current_task_id == tid:
                    self.current_task_id = None
                refresh()
                self._serialize_tasks()
                self._save_all()
                self._update_current_task_label()

        def pick_as_current() -> None:
            sel = tree.selection()
            if not sel:
                return
            self.current_task_id = sel[0]
            self._save_all()
            self._update_current_task_label()
            BUS.publish("log", text=f"Tarefa atual definida: {self.tasks[self.current_task_id].title}")

        ttk.Button(btns, text="Salvar/Adicionar", command=add_or_update).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Remover", command=remove_sel).pack(side=tk.LEFT, padx=4)
        ttk.Button(btns, text="Usar na sessão", command=pick_as_current).pack(side=tk.LEFT, padx=4)
        tree.bind("<Double-1>", lambda e: pick_as_current())

    # ---------- relatórios ----------

    def open_reports(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Relatórios")
        win.geometry("640x460")
        win.transient(self.root)

        f = tk.Frame(win)
        f.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        rows = []
        today = date.today()
        goal = max(1, int(self.goals.get("daily_minutes_goal", 60)))
        total_min = 0
        total_cycles = 0

        for i in range(6, -1, -1):
            d = (today - timedelta(days=i)).isoformat()
            h = self.history.get(d, {"minutes": 0, "cycles": 0, "no_pause_blocks": 0, "note": ""})
            mins, cyc = int(h.get("minutes", 0)), int(h.get("cycles", 0))
            total_min += mins
            total_cycles += cyc
            pct = min(100, int(mins / goal * 100)) if goal else 0
            rows.append((d, mins, cyc, pct, h.get("note", "")))

        cols = ("data", "minutos", "blocos", "%meta", "nota")
        tree = ttk.Treeview(f, columns=cols, show="headings", height=12)
        for c, w in zip(cols, (120, 120, 100, 100, 220)):
            tree.heading(c, text=c)
            tree.column(c, width=w, anchor="w")
        for r in rows:
            tree.insert("", tk.END, values=r)
        tree.pack(fill=tk.BOTH, expand=True)

        summary = tk.Label(f, text=f"Total (7 dias): {total_min} min, {total_cycles} blocos")
        summary.pack(anchor="w", pady=(6, 2))

        prs = tk.Label(
            f,
            text=(
                f"PRs — minutos/dia: {self.bests.get('max_minutes_day', 0)} | "
                f"blocos/dia: {self.bests.get('max_cycles_day', 0)} | "
                f"maior streak: {self.bests.get('max_streak', 0)}"
            ),
        )
        prs.pack(anchor="w", pady=(0, 6))

        btns = tk.Frame(f)
        btns.pack(anchor="e")
        ttk.Button(btns, text="Exportar CSV", command=self.export_csv).pack(side=tk.LEFT, padx=6)
        ttk.Button(btns, text="Fechar", command=win.destroy).pack(side=tk.LEFT, padx=6)

    def export_csv(self) -> None:
        path = os.path.abspath("study_report.csv")
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["data", "minutos", "blocos", "no_pause_blocks", "nota"])
            for d in sorted(self.history.keys()):
                h = self.history.get(d, {})
                w.writerow([d, int(h.get("minutes", 0)), int(h.get("cycles", 0)), int(h.get("no_pause_blocks", 0)), h.get("note", "")])
        BUS.publish("log", text=f"CSV exportado em: {path}")
        self.toast(f"CSV exportado: {path}", ms=2500)

    # ---------- resumo ao fechar ----------

    def on_close(self) -> None:
        self.show_daily_summary(on_exit=True)

    def show_daily_summary(self, on_exit: bool = False) -> None:
        today = date.today().isoformat()
        goal = max(1, int(self.goals.get("daily_minutes_goal", 60)))
        mins = int(self.stats.get("minutes", 0))
        cyc = int(self.stats.get("cycles", 0))
        pct = min(100, int(mins / goal * 100)) if goal else 0

        cycles = cyc
        npb = int(self.stats.get("no_pause_blocks", 0))
        threshold = max(60, int(self.goals.get("daily_minutes_goal", 60)))
        q1 = cycles >= 2
        q2 = mins >= threshold
        q3 = npb >= 1
        q1c = self.quests.get("q1_claimed", False)
        q2c = self.quests.get("q2_claimed", False)
        q3c = self.quests.get("q3_claimed", False)

        win = tk.Toplevel(self.root)
        win.title("Resumo do dia")
        win.geometry("560x360")
        win.grab_set()
        win.transient(self.root)

        tk.Label(win, text=f"Hoje ({today})", font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=12, pady=(10, 6))
        tk.Label(win, text=f"Tempo focado: {mins} min   |   Blocos: {cyc}   |   Meta: {pct}%").pack(anchor="w", padx=12)

        def line(name: str, done: bool, claim: bool) -> str:
            mark = "✓" if done else "•"
            claim_s = "(resgatada)" if claim else "(pendente)" if done else "(—)"
            return f"{mark} {name} {claim_s}"

        lines = [
            line("Concluir 2 blocos de foco", q1, q1c),
            line(f"Somar {threshold} min no dia", q2, q2c),
            line("Concluir 1 bloco sem pausar", q3, q3c),
        ]

        tk.Label(win, text="Missões do dia:", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12, pady=(12, 4))
        tk.Label(win, text="\n".join(lines), justify="left").pack(anchor="w", padx=20)

        tk.Label(win, text="Nota/Resumo do dia:", font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12, pady=(12, 2))
        txt_note = tk.Text(win, height=4, width=64)
        curr = self.history.get(today, {}).get("note", "")
        txt_note.insert("1.0", curr)
        txt_note.pack(anchor="w", padx=12)

        def _save_note_and_close(close_fn: Callable[[], None]) -> None:
            self.history.setdefault(today, {}).setdefault("note", "")
            self.history[today]["note"] = txt_note.get("1.0", "end").strip()
            self._save_all()
            close_fn()

        btns = tk.Frame(win)
        btns.pack(fill=tk.X, padx=12, pady=12)

        if on_exit:
            ttk.Button(btns, text="Exportar CSV", command=self.export_csv).pack(side=tk.LEFT, padx=6)
            ttk.Button(btns, text="Sair", command=lambda: _save_note_and_close(lambda: (win.destroy(), self.root.destroy()))).pack(side=tk.RIGHT, padx=6)
            ttk.Button(btns, text="Cancelar", command=win.destroy).pack(side=tk.RIGHT, padx=6)
        else:
            ttk.Button(btns, text="Fechar", command=lambda: _save_note_and_close(win.destroy)).pack(side=tk.RIGHT, padx=6)


# --------------
# Execução
# --------------

APP: App


def main() -> None:
    global APP
    APP = App()
    APP.root.mainloop()


if __name__ == "__main__":
    main()
