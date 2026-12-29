"""The progress window for --play --update on Linux (Batocera and other front ends start the game this way), and the pieces
of it that need no window: what a build's @@ lines mean, download speed and time left, and when cancelling is still safe.
builder/linux/wondershot.py runs this only when a desktop is there; without one its plain command-line path is used."""
import os
import signal
import subprocess
import sys
import threading
import time

# (nothing of the installed game changes before these: cancelling is safe until then)
INSTALL_STAGES = ("files", "layer", "assemble", "hdr", "shader-census", "shaders", "finish")
COUNTDOWN = 15


def duration(seconds):
    if seconds < 60:
        return "less than a minute left"
    if seconds < 90:
        return "about a minute left"
    return f"about {round(seconds / 60)} minutes left"


class Cancelled(Exception):
    pass


class Model:
    """What the window shows. percent None: no figure yet (the bar runs without one)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.title, self.detail = "Checking for updates…", ""
        self.percent = None
        self.installing = self.restored = False
        self.error = ""
        self.tail = []
        self.stage_id = self.files = self.eta = ""
        self.started = None

    def step(self, title, detail="", percent=None):
        self.title, self.detail, self.percent = title, detail, percent
        self.files = self.eta = ""
        self.started = None

    def download(self, done, total):
        """A download's bytes: percentage, speed and time left"""
        now = self.clock()
        if self.started is None or done < self.started[1]:
            self.started = (now, done)
        seconds, moved = now - self.started[0], done - self.started[1]
        parts = []
        self.percent = min(100, 100 * done // total) if total else None
        parts.append(f"{done / 1e6:.0f} of {total / 1e6:.0f} MB" if total else f"{done / 1e6:.0f} MB")
        if seconds >= 1 and moved > 0:
            rate = moved / seconds
            parts.append(f"{rate / 1e6:.1f} MB/s")
            if total and seconds >= 3:
                parts.append(duration((total - done) / rate))
        self.detail = " · ".join(parts)

    def phase(self, name):
        if name == "install":
            self.installing = True
            self.step("Installing the update…", "Please don't turn the computer off.")
        elif name == "restored":
            self.restored = True
        elif name in ("download", "verify", "extract"):
            self.step({"download": "Downloading…", "verify": "Verifying the download…", "extract": "Unpacking…"}[name])

    def feed(self, line):
        """One line of nx2/make_wonder.py"""
        words = line.split()
        if not line.startswith("@@"):
            if line.strip():
                self.tail = (self.tail + [line])[-12:]
            return
        kind, rest = words[0], line[len(words[0]):].strip()
        try:
            if kind == "@@stage":
                self.stage_id, _, text = rest.partition(" ")
                self.installing = self.stage_id in INSTALL_STAGES
                self.step(text or self.stage_id)
            elif kind == "@@progress":
                value = float(rest)
                if 0 <= value <= 1:
                    self.percent = int(value * 100 + 1e-9)
            elif kind == "@@files":
                done, total = (int(x) for x in words[1:3])
                self.files = f"{done} of {total} files"
            elif kind == "@@eta":
                self.eta = duration(float(rest))
            elif kind == "@@bytes":
                self.download(int(words[1]), int(words[2]))
                return
            elif kind == "@@phase":
                self.phase(rest)
                return
            elif kind == "@@error":
                self.error = rest
                return
            else:
                return
        except (ValueError, IndexError, OverflowError):
            return
        self.detail = " · ".join(x for x in (self.files, self.eta) if x)


class Flow:
    """The work itself, on a thread of its own: the Builder's update, then the game's rebuild. .outcome is what to do when the
    window closes: "play", "restart" (the new AppImage carries on) or "exit"."""

    def __init__(self, launcher, args, folder, have, updates):
        self.launcher, self.args, self.folder = launcher, args, folder
        self.have, self.updates = have, updates
        self.model = Model()
        self.lock = threading.Lock()
        self.cancelled = False
        self.process = None
        self.image = None
        self.outcome = "play"
        self.problem = ""   # (shown before playing; empty: straight into the game)
        self.intact = True

    def cancel(self):
        """False once the install is being changed"""
        with self.lock:
            if self.model.installing:
                return False
            self.cancelled = True
            process = self.process
        if process is not None:
            stop(process)
        return True

    def _checkpoint(self):
        if self.cancelled:
            raise Cancelled

    def _phase(self, name, size=0):
        with self.lock:
            self._checkpoint()
            self.model.phase(name)
        self.size = size

    def _percent(self, percent):
        self._checkpoint()
        self.model.download(self.size * percent // 100, self.size)

    def run(self):
        try:
            if self.args.update and self.updates and self._builder():
                self.outcome = "restart"
                return
            if self.updates:
                self._rebuild()
        except Cancelled:
            pass
        except Exception as exc:   # (whatever stopped it: say why, and the game is still started if it is intact)
            self.intact = self.model.restored or not self.model.installing
            self.problem = str(exc) or type(exc).__name__

    def _builder(self):
        found = self.launcher.find_update(self.have)
        self._checkpoint()
        if not found:
            return False
        self.image, update = found
        self.size = update[2]
        try:
            self.launcher.install(self.image, update, self._percent, self._phase)
        except Cancelled:
            raise
        except Exception as exc:
            self.model.installing = False   # (the AppImage is replaced in one step: it is whole either way)
            self.problem = f"The update could not be installed: {exc}\nYou can still play version {self.have}."
            print(self.problem, file=sys.stderr, flush=True)
            return False
        return True

    def _rebuild(self):
        launcher, folder = self.launcher, self.folder
        if not launcher.pending(folder, self.have):
            return
        self.model.step("Checking your game…")
        rebuild = launcher.rebuild_args(folder, self.have, include_fsr4=True)
        self._checkpoint()
        if not rebuild:
            self.problem = ("Your original game files were not found, so the game could not be updated.\n"
                            "Open the Builder and choose your game again.")
            return
        game, mode, had_fsr4 = rebuild
        self.args.enable_linux_fsr4 |= had_fsr4
        launcher.keep_choices(self.args, launcher.pending(folder, self.have) or {})
        self.model.step("Updating your game…")
        print(f"Rebuilding your game for {self.have}…", flush=True)
        command = launcher.build_command(self.args, folder, game.expanduser().resolve(), mode)
        with self.lock:
            self._checkpoint()
            self.process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                            encoding="utf-8", errors="replace", start_new_session=os.name == "posix")
        with self.process.stdout as lines:
            for line in lines:
                line = line.rstrip("\r\n")
                print(line, flush=True)
                with self.lock:
                    self.model.feed(line)
        code = self.process.wait()
        self._checkpoint()
        if code:
            self.intact = self.model.restored or not self.model.installing
            why = self.model.error or "\n".join(self.model.tail[-4:]) or f"The build stopped (exit code {code})."
            self.problem = "The game could not be updated.\n" + why


def stop(process):
    """The build and the compilers it started"""
    if process.poll() is not None:
        return
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGTERM)
            threading.Timer(5, lambda: process.poll() is None and os.killpg(process.pid, signal.SIGKILL)).start()
        else:
            process.kill()
    except OSError:
        pass


def available():
    """Whether Qt can open a window here. Asked of a child: a failing platform plugin aborts the process, it raises nothing."""
    try:
        return subprocess.run([sys.executable, "-I", "-B", "-c",
                               "from PySide6.QtWidgets import QApplication; QApplication([])"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run(launcher, args, folder, have, updates):
    """Show the window over the work; then play, restart into the new AppImage, or leave"""
    flow = Flow(launcher, args, folder, have, updates)
    show(flow)
    if flow.outcome == "restart":
        try:
            launcher.restart(flow.image)
        except OSError as exc:
            print(f"The new Builder could not be started ({exc}).", file=sys.stderr)
            flow.outcome = "play"
    if flow.outcome == "play":
        launcher.play(folder)
    return 1 if flow.problem else 0


def show(flow):
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QProgressBar, QPushButton
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wonder_gui as gui
    from wonder_pad import Pads, show_prompts

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    gui.load_fonts()

    class Window(QDialog):
        def __init__(self):
            super().__init__()
            self.launcher = flow.launcher   # (Pads finds the bundled SDL through it)
            self.finished_work = self.skip_armed = False
            self.left = 0
            self.setWindowTitle("Updating Wondershot")
            self.setObjectName("window")
            self.setStyleSheet(gui.STYLE)
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
            self.setFixedWidth(500)
            layout = gui.box(self, margin=28, gap=12)
            gui.label(layout, "WONDERSHOT", "brand")
            self.status = gui.label(layout, "", "step", True)
            self.bar = QProgressBar()
            self.bar.setTextVisible(False)
            self.bar.setFixedHeight(10)
            layout.addWidget(self.bar)
            self.detail = gui.label(layout, "", "soft", True)
            row = QHBoxLayout()
            layout.addLayout(row)
            self.hint = gui.label(row, "", "dim")
            row.addStretch()
            self.play_now = QPushButton("Play")
            self.play_now.setObjectName("primary")
            self.play_now.clicked.connect(lambda: self.finish("play"))
            self.play_now.hide()
            row.addWidget(self.play_now)
            self.skip = QPushButton("Skip update")
            self.skip.setAutoDefault(False)
            self.skip.clicked.connect(lambda: self.back())
            row.addWidget(self.skip)

        def refresh(self):
            if self.finished_work:
                return
            with flow.lock:
                m = flow.model
                title, detail, percent, installing = m.title, m.detail, m.percent, m.installing
            if flow.cancelled:
                title, detail, percent = "Skipping the update…", "", None
            self.status.setText(title)
            self.detail.setText(" · ".join(x for x in (None if percent is None else f"{percent}%", detail) if x))
            if percent is None:
                self.bar.setRange(0, 0)
            else:
                self.bar.setRange(0, 100)
                self.bar.setValue(percent)
            self.skip.setEnabled(not installing and not flow.cancelled)

        def back(self):
            if self.finished_work:
                return self.finish("exit")
            if not self.skip_armed:
                # (one stray press, or a child mashing buttons, skips nothing)
                self.skip_armed = True
                self.skip.setText("Press again to skip")
                QTimer.singleShot(3000, self.disarm)
            elif flow.cancel():
                self.skip.setEnabled(False)

        def disarm(self):
            self.skip_armed = False
            if not self.finished_work:
                self.skip.setText("Skip update")

        def done_working(self):
            self.finished_work = True
            if flow.outcome == "restart" or not flow.problem:
                return self.finish(flow.outcome)
            self.status.setText("Update stopped")
            self.bar.hide()
            self.detail.setText(flow.problem)
            self.skip.setText("Close")
            self.skip.setEnabled(True)
            self.play_now.setVisible(True)
            self.play_now.setFocus(Qt.TabFocusReason)
            if flow.intact:
                self.left = COUNTDOWN
                self.count()
            else:
                self.detail.setText(flow.problem + "\nThe game may be incomplete.")
                self.play_now.setText("Try to play")
                self.skip.setFocus(Qt.TabFocusReason)

        def count(self):
            if self.left <= 0:
                return self.finish("play")
            self.play_now.setText(f"Play ({self.left})")
            self.left -= 1
            QTimer.singleShot(1000, self.count)

        def finish(self, outcome):
            flow.outcome = outcome
            self.left = COUNTDOWN
            self.accept()

        def reject(self):   # (Esc and the window manager's close)
            self.back()

        def closeEvent(self, event):
            if self.finished_work:
                flow.outcome = "exit"
                event.accept()
                return
            if flow.cancel():   # (closing the window ends it all: no game starts)
                self.closed = True
            event.ignore()

        closed = False

        def pad(self, key):
            if key == "back":
                self.back()
            elif key == "confirm":
                focus = QApplication.focusWidget()
                if isinstance(focus, QPushButton) and focus.isEnabled():
                    focus.click()
            elif key in ("left", "right", "up", "down"):
                self.focusNextChild() if key in ("right", "down") else self.focusPreviousChild()

    class WindowPads(Pads):
        """The same pads as the Builder's window, one press at a time, focused or not (a front end's window may be neither)"""

        def tick(self):
            s = self.sdl
            s.SDL_PumpEvents()
            s.SDL_FlushEvents(0, 0xffff)
            now = time.monotonic()
            if now >= self.scan:
                self.scan = now + .75
                for index, pad in list(self.pads.items()):
                    if not s.SDL_GameControllerGetAttached(pad):
                        s.SDL_GameControllerClose(self.pads.pop(index))
                for i in range(s.SDL_NumJoysticks()):
                    index = s.SDL_JoystickGetDeviceInstanceID(i)
                    if index not in self.pads and (pad := s.SDL_GameControllerOpen(i)):
                        self.pads[index] = pad
                        self.blocked = True   # (a button already held does nothing until it is let go)
                        show_prompts(self.prompt, s.SDL_GameControllerGetType(pad) in (4, 7), False, False)
            key = next(filter(None, map(self.read, self.pads.values())), None)
            if not key:
                self.blocked = False
            elif not self.blocked:
                self.blocked = True
                self.owner.pad(key)

    window = Window()
    pads = WindowPads(window, window.hint)
    worker = threading.Thread(target=flow.run, daemon=True)

    def poll():
        window.refresh()
        if not worker.is_alive() and not window.finished_work:
            if window.closed:
                flow.outcome = "exit"
                window.accept()
            else:
                window.done_working()

    def terminate(*_):
        flow.cancel()
        if flow.process is not None:
            stop(flow.process)
        flow.outcome = "exit"
        window.accept()

    previous = {s: signal.signal(s, terminate) for s in (signal.SIGINT, signal.SIGTERM)}
    timer = QTimer(window, interval=100)
    timer.timeout.connect(poll)
    worker.start()
    timer.start()
    window.show()
    window.raise_()
    window.activateWindow()
    try:
        window.exec()
    finally:
        pads.stop()
        timer.stop()
        for number, handler in previous.items():
            signal.signal(number, handler)
    app.processEvents()
