"""Profile core: the link to WinUAE, multi-frame tasks and the machine-level tools (CPU, memory, keys, mouse).

Every other profile builds on this one. Its API (session, run_on_frame, run_task, current_frame,
pass_frames, tap, click, move_mouse, KEYS, QUALIFIERS, MAX_COUNTS, CLICK_HOLD, BUTTONS, Retry, ToolError, search,
parse_address, hex32) is what profiles use to run code on emulated
frames; its tools are thin wrappers over it.

Two kinds of work run on the pump, while it owns the shared block:
  frame functions  fn(link, frame) -> result: one frame (run_on_frame).
  tasks            fn(link, frame) -> generator: the generator runs one step per frame. Each `yield` ends
                   a step: the commands it queued (mouse, keys, writes) go to WinUAE, the emulator runs a
                   frame, and the generator resumes on the next one, where current_frame() is the new
                   frame. What it returns is the result (run_task). For anything that takes several
                   frames: moving the pointer, clicking, waiting for a window...
"""
import asyncio
import queue
import threading
import time
import types
from concurrent.futures import Future
from typing import Literal

from mcp.server.mcpserver.exceptions import ToolError                   # its message reaches the model
from linkuae import EmulatorGone, Link                                  # the LinkUAE client

REQUIRES = ()

CONNECT_TIMEOUT = 2.0                                                   # s to find WinUAE on the first tool call
FRAME_TIMEOUT = 2.0                                                     # s without frames before a tool gives up

HOLD_STEP = 1.0                                                         # hold: s a held frame lasts at most (and
                                                                        # at most half the emulator's reply timeout)
MAX_READ = 2048                                                         # bytes per read_memory call
MAX_FOUND = 256                                                         # addresses per search_memory call


class Retry(Exception):
    """Raised by a frame function when this frame can't answer but a later one may: the emulator stopped
    between two instructions of the OS updating a list, a pointer is half written... run_on_frame tries
    again on the next frame; the message is what the model gets if no frame works."""


class Task:
    """A request on the pump: the function, its Future, and its generator once it turns out to be a task."""

    def __init__(self, fn, max_frames):
        self.fn = fn
        self.max_frames = max_frames        # frames it may take before it fails
        self.future = Future()
        self.abandoned = threading.Event()  # the tool stopped waiting: the pump drops it
        self.gen = None
        self.frames = 0


class Session:
    """The link to the emulator, kept between tool calls.

    A pump thread answers every frame like a bot does (wait_frame -> step). Tool calls don't touch the
    link: they queue a request and wait; the pump runs it on the next frame (one step per frame for a
    task), while it owns the shared block, and hands back the result.
    """

    def __init__(self):
        self.link = None                    # Link, created on the first tool call (lazy)
        self.requests = queue.Queue()       # Task, from the tools to the pump
        self.active = []                    # requests being run (pump thread only)
        self.frame = None                   # the current Frame, while the pump runs a step
        self.last_frame = 0.0               # time.monotonic() of the last frame, for the tools' watchdog
        self.pump = None                    # the pump thread, started with the link
        self.stop = threading.Event()       # tells the pump to detach and end
        self.error = None                   # why the pump ended (EmulatorGone...), reported to the tools
        self.regions = []                   # the machine's memory map [(addr, len, type)], from the link
        self.hold = False                   # between tool calls, keep each frame held (the game waits)

    def readable(self):
        """Readable ranges, for error messages."""
        return ", ".join(f"${a:06X}-${a + n - 1:06X} {t}" for a, n, t in self.regions)

    def submit(self, fn, max_frames=1):
        """Queues fn(link, frame) for the next frame; returns its Task (task.future gets the result)."""
        self._ensure_started()
        task = Task(fn, max_frames)
        self.requests.put(task)
        return task

    def _ensure_started(self):
        if self.pump and self.pump.is_alive():
            return
        self.link = Link(connect_timeout=CONNECT_TIMEOUT)               # raises EmulatorGone if WinUAE is not there
        self.regions = self.link.regions                                # chip, slow, ROM... as WinUAE publishes them
        self.link.set_windows([(a, n) for a, n, _ in self.regions])     # the whole machine, in every frame
        self.error = None
        self.stop.clear()
        self.pump = threading.Thread(target=self._run, name="linkuae-pump", daemon=True)
        self.pump.start()

    def _run(self):
        """The pump: answers every frame like a bot, running the requests while it owns the block."""
        link = self.link
        try:
            while not self.stop.is_set():
                frame = link.wait_frame(timeout=0.5)                    # None: no frame yet (WinUAE paused?)
                if frame is None:
                    continue
                self.last_frame = time.monotonic()
                # No windows yet: the first frame after attaching (or after WinUAE dropped us) only sends
                # them. Requests wait one frame, so every tool can read memory.
                if frame.windows:
                    self.frame = frame
                    self._take_requests()
                    for task in list(self.active):
                        self._step(task, link, frame)
                    if self.hold and not self.active:
                        self._hold(link, frame)
                    self.frame = None
                link.step()                                             # sends queued commands, WinUAE goes on
        except Exception as e:                                          # EmulatorGone, OSError...
            self.error = e
        finally:
            self.frame = None
            self._fail_all(self.error or EmulatorGone("link closed"))
            link.close()                                                # client_attached = 0: WinUAE runs free
            self.link = None

    def _hold(self, link, frame):
        """Hold mode, with nothing running: keeps this frame (the emulator waits for our reply) until a
        request comes, which then runs on this very frame; lets one frame go every HOLD_STEP s (at most
        half the emulator's reply timeout, or it would detach us), so the game barely moves between calls."""
        budget = min(HOLD_STEP, link.sh.timeout_ms / 2000)
        deadline = time.monotonic() + budget
        while self.hold and not self.stop.is_set() and time.monotonic() < deadline:
            self.last_frame = time.monotonic()                          # held, not stalled: no tool watchdog
            try:
                task = self.requests.get(timeout=0.02)
            except queue.Empty:
                continue
            if not task.future.set_running_or_notify_cancel():
                continue
            self.active.append(task)
            self._step(task, link, frame)
            if self.active:                                             # a task: it runs from the next frame on
                return
            deadline = time.monotonic() + budget                        # a one-frame read: keep holding

    def _take_requests(self):
        while True:
            try:
                task = self.requests.get_nowait()
            except queue.Empty:
                return
            if task.future.set_running_or_notify_cancel():
                self.active.append(task)

    def _step(self, task, link, frame):
        """One frame of a request: its function the first time, then one more step of its generator."""
        try:
            if task.abandoned.is_set():
                raise ToolError("abandoned")
            if task.gen is None:
                result = task.fn(link, frame)
                if not isinstance(result, types.GeneratorType):         # a frame function: done
                    self._finish(task, result=result)
                    return
                task.gen = result
            next(task.gen)
            task.frames += 1
            if task.frames >= task.max_frames:
                raise ToolError(f"not finished in {task.max_frames} frames")
        except StopIteration as e:
            self._finish(task, result=e.value)
        except Exception as e:                                          # the request's error, not the pump's
            self._finish(task, error=e)

    def _finish(self, task, result=None, error=None):
        if task.gen is not None:
            task.gen.close()                                            # runs its finally: (releases buttons...)
        self.active.remove(task)
        if error is not None:
            task.future.set_exception(error)
        else:
            task.future.set_result(result)

    def _fail_all(self, error):
        for task in list(self.active):
            try:
                self._finish(task, error=error)
            except Exception:                                           # its finally: may need the dead link
                pass
        while True:
            try:
                task = self.requests.get_nowait()
            except queue.Empty:
                return
            if task.future.set_running_or_notify_cancel():
                task.future.set_exception(error)


session = Session()


def current_frame():
    """The frame a task step runs on (valid only inside a step, on the pump)."""
    if session.frame is None:
        raise RuntimeError("current_frame() outside a pump step")
    return session.frame


def pass_frames(n):
    """Task helper: lets n frames go by (yield from pass_frames(n))."""
    for _ in range(n):
        yield


async def _wait(fn, max_frames):
    """Submits fn and waits for its result for as long as WinUAE keeps sending frames."""
    task = await asyncio.to_thread(session.submit, fn, max_frames)      # may connect: blocking, off the event loop
    waiter = asyncio.wrap_future(task.future)
    since = time.monotonic()
    try:
        while True:
            try:
                return await asyncio.wait_for(asyncio.shield(waiter), 0.25)
            except asyncio.TimeoutError:
                if time.monotonic() - max(session.last_frame, since) > FRAME_TIMEOUT:
                    raise ToolError(f"no frame from WinUAE in {FRAME_TIMEOUT} s (paused, or in the GUI?)") from None
    finally:
        if not task.future.done():
            task.abandoned.set()                                        # never runs late


async def run_on_frame(fn, attempts=1):
    """Runs fn(link, frame) on the next frame and returns its result (the tools' common path).

    If fn raises Retry, it runs again on a later frame, up to `attempts` frames in all.
    """
    for attempt in range(attempts):
        try:
            return await _wait(fn, 1)
        except Retry as e:
            if attempt == attempts - 1:
                raise ToolError(f"{e} (in {attempts} frames)") from None
        except EmulatorGone as e:                                       # not running, linkuae=false, or closed
            raise ToolError(f"WinUAE not reachable: {e}") from None


async def run_task(fn, max_frames):
    """Runs a task (fn(link, frame) returning a generator: see the module doc) for at most max_frames
    frames and returns its result."""
    try:
        return await _wait(fn, max_frames)
    except Retry as e:
        raise ToolError(str(e)) from None
    except EmulatorGone as e:
        raise ToolError(f"WinUAE not reachable: {e}") from None


# Amiga raw keycodes (Hardware Reference Manual, keyboard chapter): the same on every keymap.
KEYS = {"SPACE": 0x40, "BACKSPACE": 0x41, "TAB": 0x42, "ENTER": 0x43, "RETURN": 0x44, "ESC": 0x45,
        "DEL": 0x46, "UP": 0x4C, "DOWN": 0x4D, "RIGHT": 0x4E, "LEFT": 0x4F, "HELP": 0x5F,
        **{f"F{i}": 0x4F + i for i in range(1, 11)}}
QUALIFIERS = {"LSHIFT": 0x60, "RSHIFT": 0x61, "CAPSLOCK": 0x62, "CTRL": 0x63, "LALT": 0x64, "RALT": 0x65,
              "LAMIGA": 0x66, "RAMIGA": 0x67}
KEY_HOLD = 2            # frames a key stays down, and up after it: input.device sees every stroke


def tap(link, code, qualifiers=()):
    """Task helper: presses raw key `code` with qualifier keycodes held, then releases everything."""
    try:
        for q in qualifiers:
            link.key(q, True)
        link.key(code, True)
        yield from pass_frames(KEY_HOLD)
    finally:
        link.key(code, False)
        for q in reversed(qualifiers):
            link.key(q, False)
    yield from pass_frames(KEY_HOLD)


MAX_COUNTS = 60         # mouse counts per frame and axis
CLICK_HOLD = 3          # frames a button stays down, and up after it (also between the clicks of a double)
BUTTONS = {"left": "fire", "right": "fire2"}


def click(link, count=1, button="left"):
    """Task helper: presses and releases a mouse button `count` times (2 = double click) where the
    pointer is."""
    fire = BUTTONS[button]
    try:
        for i in range(count):
            link.joy(0, **{fire: True})
            yield from pass_frames(CLICK_HOLD)
            link.joy(0)
            yield from pass_frames(CLICK_HOLD)
    finally:
        link.joy(0)                                                     # never leave a button down


def move_mouse(link, dx, dy):
    """Task helper: sends dx, dy mouse counts, open loop, at most MAX_COUNTS per axis and frame."""
    clamp = lambda v: max(-MAX_COUNTS, min(MAX_COUNTS, v))
    while dx or dy:
        sx, sy = clamp(dx), clamp(dy)
        link.mouse(0, sx, sy)
        dx, dy = dx - sx, dy - sy
        yield


def hex32(value):
    return f"${value:08X}"


def parse_address(text):
    """'$C00000', '0xC00000' or '12582912'."""
    text = text.strip()
    try:
        if text.startswith("$"):
            return int(text[1:], 16)
        return int(text, 0)
    except ValueError:
        raise ToolError(f"bad address {text!r}: use $hex, 0xhex or decimal") from None


def decode_sr(sr):
    return {"value": f"${sr:04X}", "T": sr >> 14, "S": (sr >> 13) & 1, "M": (sr >> 12) & 1,
            "IPL": (sr >> 8) & 7, "X": (sr >> 4) & 1, "N": (sr >> 3) & 1, "Z": (sr >> 2) & 1,
            "V": (sr >> 1) & 1, "C": sr & 1}


def read_cpu(link, frame):
    sr = frame.sr
    supervisor, master = sr >> 13 & 1, sr >> 12 & 1
    return {
        "frame": frame.number, "vsync": frame.vsync, "vpos": frame.vpos, "hpos": frame.hpos,
        "cpu": frame.cpu_model,
        "pc": hex32(frame.pc), "sr": decode_sr(sr),
        "d": [hex32(v) for v in frame.d], "a": [hex32(v) for v in frame.a],
        "usp": hex32(frame.usp), "isp": hex32(frame.isp), "msp": hex32(frame.msp), "vbr": hex32(frame.vbr),
        "a7_is": "msp" if supervisor and master else "isp" if supervisor else "usp",
    }


def hex_dump(address, data):
    """16 bytes per line: address, hex bytes, ASCII (non-printable as '.')."""
    lines = []
    for i in range(0, len(data), 16):
        row = data[i:i + 16]
        ascii_ = "".join(chr(b) if 32 <= b < 127 else "." for b in row)
        lines.append(f"${address + i:06X}  {row.hex(' ').upper():<47}  |{ascii_}|")
    return "\n".join(lines)


def search(frame, needle, align=1, limit=None, regions=None):
    """Addresses where `needle` (bytes) starts, region by region, at multiples of `align`; at most `limit`."""
    found = []
    for addr, length, _ in regions or session.regions:
        data = frame.read(addr, length)
        i = data.find(needle)
        while i >= 0:
            if (addr + i) % align == 0:
                found.append(addr + i)
                if limit and len(found) >= limit:
                    return found
            i = data.find(needle, i + 1)
    return found


def parse_needle(pattern, kind):
    if kind == "text":
        try:
            return pattern.encode("latin-1")
        except UnicodeEncodeError:
            raise ToolError("text must be ISO-8859-1 (Amiga) characters") from None
    if kind == "pointer":
        value = parse_address(pattern)
        if not 0 <= value <= 0xFFFFFFFF:
            raise ToolError("pointer must fit in 32 bits")
        return value.to_bytes(4, "big")
    try:
        needle = bytes.fromhex(pattern.replace(" ", ""))
    except ValueError:
        raise ToolError(f"bad hex {pattern!r}: pairs of hex digits, spaces allowed") from None
    if not needle:
        raise ToolError("empty pattern")
    return needle


def register(mcp):
    @mcp.tool()
    async def hold(enabled: bool) -> dict:
        """Hold mode: with enabled true, between tool calls the emulator is kept waiting on the current
        frame, so the game doesn't move while you think (it advances at most one frame per second, to keep
        the link alive); every tool then starts where the last one ended. The WinUAE window looks frozen
        meanwhile. false: the emulator runs free between calls (the default). Returns the mode."""
        session.hold = bool(enabled)
        return {"hold": session.hold}

    @mcp.tool()
    async def get_cpu_state() -> dict:
        """68k CPU state at the start of the next emulated frame.

        Returns D0-D7, A0-A7, PC, SR (value and decoded T/S/M/IPL/XNZVC flags), USP/ISP/MSP, VBR, the CPU model
        and where the frame was taken (frame number, vsync counter, beam vpos/hpos). Values are hex strings ($...).
        a7_is tells which stack pointer A7 is right now. The state is captured between two instructions just
        after vsync, so in a game PC is usually inside the vblank interrupt or the main loop. Emulation keeps
        running after the call: a second call shows a later frame.
        """
        return await run_on_frame(read_cpu)

    @mcp.tool(structured_output=False)
    async def get_memory_map() -> str:
        """The emulated machine's memory map: one line per region with start, end, size and type.

        Types: chip (chip RAM: the only memory the custom chips see, so screens, sprites, copper lists and
        sound samples live here), slow (slow/"bogo" RAM at $C00000: CPU only, though Exec lists it as fast),
        rom (Kickstart ROM; a 256K ROM is listed at $FC0000, without its $F80000 mirror). read_memory reads
        any of them.
        """
        def regions(link, frame):
            return "\n".join(f"${a:06X}-${a + n - 1:06X}  {n // 1024:>5}K  {t}" for a, n, t in session.regions)

        return await run_on_frame(regions)

    @mcp.tool(structured_output=False)                                  # plain text: the dump keeps its columns
    async def read_memory(address: str, length: int = 64, format: Literal["hex", "dump"] = "hex") -> str:
        """Reads Amiga memory at the start of the next emulated frame.

        address: "$C00000", "0xC00000" or decimal. length: 1-2048 bytes. Readable: all the machine's RAM and
        its Kickstart ROM, so pointers into the ROM (library names, strings) can be followed; get_memory_map
        lists the exact ranges and which is chip RAM.
        format: "hex" (default) gives the bytes as one string of hex pairs with no spaces, the same format
        write_memory takes; "dump" gives 16 bytes per line with the address on the left and ASCII on the
        right: use it for long reads, so no byte has to be located by counting, or to look for text.
        The first line of the result says the frame it comes from. Emulation keeps running between calls:
        two calls see different frames.
        """
        start = parse_address(address)
        if not 1 <= length <= MAX_READ:
            raise ToolError(f"length must be 1-{MAX_READ}")

        def read(link, frame):
            try:
                data = frame.read(start, length)
            except KeyError:
                raise ToolError(f"${start:06X}+{length} is not inside readable memory ({session.readable()})") from None
            body = hex_dump(start, data) if format == "dump" else data.hex().upper()
            return f"frame {frame.number}\n{body}"

        return await run_on_frame(read)

    @mcp.tool()
    async def search_memory(pattern: str, kind: Literal["hex", "text", "pointer"] = "hex", align: int = 1,
                            limit: int = 64) -> dict:
        """Finds every address where a pattern occurs in the machine's memory (chip, slow and ROM), all in
        one frame.

        kind: "hex" = bytes as hex pairs ("E3100001", spaces allowed); "text" = an ISO-8859-1 string, without
        terminator; "pointer" = a 32-bit big-endian address given as $hex/0xhex/decimal: finds who points to
        a structure, which is how to walk back from a node to its list or owner. align: only addresses that
        are multiples of it (2 for words and structures on the 68000). limit: 1-256 addresses returned;
        "truncated" says if there were more.
        """
        needle = parse_needle(pattern, kind)
        if align < 1:
            raise ToolError("align must be >= 1")
        if not 1 <= limit <= MAX_FOUND:
            raise ToolError(f"limit must be 1-{MAX_FOUND}")

        def run(link, frame):
            found = search(frame, needle, align, limit + 1)
            return {"frame": frame.number, "addresses": [f"${a:06X}" for a in found[:limit]],
                    "truncated": len(found) > limit}

        return await run_on_frame(run)

    @mcp.tool()
    async def press_key(key: str, qualifiers: list[str] | None = None) -> dict:
        """Presses and releases one key of the Amiga keyboard, as the hardware sees it (no keymap: for
        text use type_text). The keystroke goes to whatever has the input, usually the active window.

        key: a name (RETURN, ENTER, ESC, TAB, BACKSPACE, DEL, SPACE, UP, DOWN, LEFT, RIGHT, HELP, F1-F10)
        or a raw keycode $00-$67 ("$45"). qualifiers: keys held meanwhile, from LSHIFT, RSHIFT, CTRL,
        LALT, RALT, LAMIGA, RAMIGA (e.g. ["LAMIGA", "LALT"]).
        """
        name = key.strip().upper()
        if name in KEYS:
            code = KEYS[name]
        else:
            code = parse_address(key)
            if not 0 <= code <= 0x67:
                raise ToolError(f"raw keycode must be $00-$67; names: {', '.join(KEYS)}")
        quals = []
        for q in qualifiers or []:
            if q.strip().upper() not in QUALIFIERS:
                raise ToolError(f"unknown qualifier {q!r}: use {', '.join(QUALIFIERS)}")
            quals.append(QUALIFIERS[q.strip().upper()])

        def task(link, frame):
            yield from tap(link, code, quals)
            return {"frame": current_frame().number, "key": f"${code:02X}"}

        return await run_task(task, 20)

    @mcp.tool(name="move_mouse")
    async def move_mouse_tool(dx: int, dy: int, button: Literal["left", "right"] | None = None) -> dict:
        """Moves the mouse by raw counts, open loop, as the hardware sees it: nothing checks where the
        pointer ends up. For programs that run their own pointer and read the mouse themselves (trackers,
        games, demos), where click_at can't follow it; on Intuition screens use click_at/drag instead.

        dx, dy: mouse counts (-10000..10000; right/down positive), sent at up to 60 per axis and frame. A
        count is about a low-res pixel / a line, but each program scales the counts its own way: look
        (get_screen_pixels, or the program's own pointer variables in RAM) and correct. button: held down
        during the move and released at the end (a drag); none by default.
        """
        if not (-10000 <= dx <= 10000 and -10000 <= dy <= 10000):
            raise ToolError("dx and dy must be -10000..10000")

        def task(link, frame):
            if button is None:
                yield from move_mouse(link, dx, dy)
            else:
                try:
                    link.joy(0, **{BUTTONS[button]: True})
                    yield from pass_frames(CLICK_HOLD)
                    yield from move_mouse(link, dx, dy)
                    yield from pass_frames(CLICK_HOLD)
                finally:
                    link.joy(0)
                yield from pass_frames(CLICK_HOLD)
            return {"frame": current_frame().number, "moved": [dx, dy], "button": button}

        frames = (max(abs(dx), abs(dy)) + MAX_COUNTS - 1) // MAX_COUNTS
        return await run_task(task, frames + 3 * CLICK_HOLD + 5)

    @mcp.tool(name="click_mouse")
    async def click_mouse_tool(button: Literal["left", "right"] = "left", count: int = 1) -> dict:
        """Clicks a mouse button where the pointer is, without moving it (see move_mouse). count: 1 (click)
        or 2 (double click)."""
        if count not in (1, 2):
            raise ToolError("count must be 1 or 2")

        def task(link, frame):
            yield from click(link, count, button)
            return {"frame": current_frame().number, "button": button, "count": count}

        return await run_task(task, 4 * CLICK_HOLD * count + 5)

    @mcp.tool(name="wait_frames")
    async def wait_frames_tool(frames: int) -> dict:
        """Lets the emulation run for a number of frames (1-3000; 50 frames = 1 s on a PAL Amiga), e.g. to
        let a program load or a window open before looking again. Returns the frame it ended on."""
        if not 1 <= frames <= 3000:
            raise ToolError("frames must be 1-3000")

        def task(link, frame):
            yield from pass_frames(frames)
            return {"frame": current_frame().number}

        return await run_task(task, frames + 1)
