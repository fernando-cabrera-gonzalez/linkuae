"""Profile wb: Workbench 1.x icons, read from Workbench's own objects in RAM.

API, reading (frame functions): find_root, objects, icons, find_icon.
API, acting (task generators, with `yield from` inside run_task): open_icon.
Tools: list_icons, open_icon.

Workbench 1.x keeps one object per icon (disk, drawer, tool, project, trashcan) in a master Exec list.
The structure is private (not in the includes): its layout below was worked out from live RAM on
Kickstart/Workbench 1.3 and cross-checked on several objects; offsets are from the object's start.
Nothing is at a fixed address: the root object is found from Intuition (see find_root).
"""
from dataclasses import dataclass

from linkuae_mcp import amigaos, core
from linkuae_mcp.amigaos import Reader, Retry
from linkuae_mcp.core import ToolError, hex32, run_on_frame

REQUIRES = (amigaos,)

# Workbench object (private, 1.x)
WO_MASTERNODE = 0       # struct Node: every object, root first
WO_SIBLINGS = 14        # struct Node: the objects of the same drawer
WO_SELECTNODE = 28      # struct Node: the selected objects
WO_UTILITYNODE = 42     # struct Node
NODE_NAMES = (10, 24, 38, 52)   # ln_Name of the four nodes: all point to the object's name
WO_PARENT = 56          # the drawer (or disk) object that holds it; NULL for the root
WO_FLAGS = 60           # UBYTE: $20 set while the icon is selected (seen after a double click)
WO_TYPE = 61            # UBYTE, WBDISK... as in workbench/workbench.h; 0 for the root
WO_NAME = 64            # char *
WO_ICONWIN = 80         # struct Window * where its icon is shown
WO_GADGET = 96          # struct Gadget: the icon's hit box
GG_LEFTEDGE, GG_TOPEDGE, GG_WIDTH, GG_HEIGHT = 4, 6, 8, 10      # relative to WO_ICONWIN

TYPES = {1: "disk", 2: "drawer", 3: "tool", 4: "project", 5: "trashcan", 6: "device", 7: "kick"}

root_cache = None       # address of the root object; checked again on every use


def is_root(r, obj, title):
    """True if obj is Workbench's root object: named like the backdrop window, no parent, and the head
    of the master list its ln_Pred points to."""
    try:
        if any(r.u32(obj + o) != title for o in NODE_NAMES + (WO_NAME,)) or r.u32(obj + WO_PARENT):
            return False
        header = r.u32(obj + WO_MASTERNODE + 4)                         # ln_Pred of the first node = the List
        return bool(header) and r.u32(header) == obj                    # lh_Head
    except KeyError:                                                    # not inside readable memory
        return False


def find_root(r):
    """The root object, found from Intuition: the Workbench backdrop window's title pointer is also the
    root object's name, so the root is among the places that point to it."""
    global root_cache
    backdrop = next((w for w in amigaos.windows(r) if {"BACKDROP", "WBENCHWINDOW"} <= set(w.flags)), None)
    if backdrop is None:
        raise Retry("no Workbench backdrop window: is Workbench loaded?")
    title = r.u32(backdrop.address + amigaos.WD_TITLE)
    if root_cache and is_root(r, root_cache, title):
        return root_cache
    for addr in core.search(r.frame, title.to_bytes(4, "big"), align=2):
        obj = addr - NODE_NAMES[0]
        if is_root(r, obj, title):
            root_cache = obj
            return obj
    raise Retry("Workbench's root object not found")


@dataclass
class WBObject:
    address: int
    name: str
    type: str
    parent: int
    window: int             # where its icon is shown
    left: int               # icon box, relative to that window
    top: int
    width: int
    height: int


def objects(r):
    """Every Workbench object, root first, from the master list."""
    out = []
    root = find_root(r)
    for obj in r.nodes(root, WO_MASTERNODE, "wo_MasterNode"):
        if not r.ptr(obj + WO_MASTERNODE, "wo_MasterNode"):             # the list's tail node: end
            break
        g = obj + WO_GADGET
        kind = r.u8(obj + WO_TYPE)
        out.append(WBObject(
            address=obj, name=r.cstr(r.str_ptr(obj + WO_NAME, "wo_Name")), type=TYPES.get(kind, str(kind)),
            parent=r.ptr(obj + WO_PARENT, "wo_Parent"), window=r.u32(obj + WO_ICONWIN),
            left=r.s16(g + GG_LEFTEDGE), top=r.s16(g + GG_TOPEDGE),
            width=r.s16(g + GG_WIDTH), height=r.s16(g + GG_HEIGHT),
        ))
    return out


def icons(r):
    """[(WBObject, Window)] for every icon shown right now: objects whose window is open."""
    live = {w.address: w for w in amigaos.windows(r)}
    return [(o, live[o.window]) for o in objects(r) if o.window in live and o.parent]


def find_icon(r, name, window=None):
    """(WBObject, Window) of the icon `name` shown now (in `window`, a title, if given); ToolError if
    there is none or several."""
    shown = icons(r)
    found = [(o, w) for o, w in shown if o.name == name and (window is None or w.title == window)]
    if not found:
        names = ", ".join(sorted({f"{o.name!r} in {w.title!r}" for o, w in shown}))
        raise ToolError(f"no icon {name!r}" + (f" in {window!r}" if window else "") + f"; shown: {names}")
    if len(found) > 1:
        raise ToolError(f"{len(found)} icons named {name!r} (in {', '.join(repr(w.title) for _, w in found)}): "
                        "say which window")
    return found[0]


OPEN_FRAMES = 1000      # 20 s: a program may load from floppy
SETTLE_FRAMES = 50      # then up to 1 s for the new window to get its title and be activated
ICON_FRAMES = 250       # 5 s for the icon to show up (a drawer just opened is still reading its icons)


def open_icon(link, name, window=None, frames=OPEN_FRAMES):
    """Double-clicks an icon and waits for the window it opens; returns (WBObject, Window, already_open).
    A disk or drawer whose window is already open is not clicked: Workbench would only bring it to front."""
    def look(r):
        if not any(o.name == name for o, _ in icons(r)):
            return None                                                 # not yet: keep waiting
        o, w = find_icon(r, name, window)
        wins = amigaos.windows(r)
        existing = next((x for x in wins if x.title == name and "WBENCHWINDOW" in x.flags), None)
        return o, w, {x.address for x in wins}, existing

    # A drawer's window opens before Workbench has read all its icons from disk: give it time to show up
    try:
        found = yield from amigaos.wait_until(look, ICON_FRAMES, f"no icon {name!r}")
    except ToolError:
        yield from amigaos.read_now(lambda r: find_icon(r, name, window))     # fails saying which icons there are
        found = yield from amigaos.read_now(look)
    o, w, before, existing = found
    if existing and o.type in ("disk", "drawer", "trashcan"):
        return o, existing, True
    cx, cy = w.left + o.left + o.width // 2, w.top + o.top + o.height // 2
    cover = yield from amigaos.read_now(lambda r: covered_by(r, o, w))
    if cover:
        raise ToolError(f"icon {name!r} is covered by {cover} at its center ({cx}, {cy}): move or close that "
                        "window first")
    yield from amigaos.click_at(link, w.screen, cx, cy, 2)
    new = yield from amigaos.wait_until(lambda r: [x for x in amigaos.windows(r) if x.address not in before],
                                        frames, f"icon {name!r} opened no window")
    # Caught the frame it appeared: the program may still be setting its title, Intuition activating it
    opened = new[0]
    for _ in range(SETTLE_FRAMES):
        yield
        try:
            now = next((x for x in amigaos.windows(Reader(core.current_frame())) if x.address == opened.address), None)
        except Retry:
            continue
        if now is None:                                                 # closed again: report what was seen
            break
        opened = now
        if now.active and now.title is not None:
            break
    return o, opened, False


def covered_by(r, o, w):
    """What hides the icon's center, as text ("window 'Utilities'", "the screen's title bar"), or None if
    the icon's own window is the front-most there (clicking it reaches the icon)."""
    top = amigaos.window_at(r, w.screen, w.left + o.left + o.width // 2, w.top + o.top + o.height // 2)
    if top == w.address:
        return None
    if not top:
        return "the screen's title bar"
    title = next((x.title for x in amigaos.windows(r) if x.address == top), None)
    return f"window {title!r}"


def icon_info(o, w, cover):
    x, y = w.left + o.left, w.top + o.top
    return {"name": o.name, "type": o.type, "window": w.title,
            "position": [x, y], "size": [o.width, o.height], "center": [x + o.width // 2, y + o.height // 2],
            "covered_by": cover, "address": hex32(o.address)}


def register(mcp):
    @mcp.tool()
    async def list_icons(window: str | None = None) -> dict:
        """Workbench icons shown right now, read from Workbench's own objects in RAM (the real state: it
        doesn't matter whether the label is visible or covered).

        window: only the icons of the window with this title (as list_windows gives it, e.g. "Workbench"
        for the desktop with the disk icons, or a drawer's name); all open windows if omitted.
        Each icon: name, type (disk/drawer/tool/project/trashcan...), the window it is in, position and
        size of its image in screen pixels, its center (where to click), covered_by (null if a click on the
        center reaches the icon, else what is in front of it, e.g. "window 'Utilities'": move or close
        that first) and the object's address.
        """
        def run(link, frame):
            r = Reader(frame)
            shown = [(o, w) for o, w in icons(r) if window is None or w.title == window]
            return {"frame": frame.number, "icons": [icon_info(o, w, covered_by(r, o, w)) for o, w in shown]}

        return await run_on_frame(run, amigaos.ATTEMPTS)

    @mcp.tool(name="open_icon")
    async def open_icon_tool(name: str, window: str | None = None) -> dict:
        """Opens a Workbench icon the way a user does: moves the pointer onto it, double-clicks and waits
        (up to 20 s of emulation, a program may load from floppy) for the window it opens.

        name: the icon's name, as list_icons gives it. window: the title of the window it is in; only
        needed if several open windows show an icon with that name.
        Returns the icon and the window that opened (as list_windows describes windows). For a disk or
        drawer whose window is already open nothing is clicked and that window is returned, with
        already_open true. Fails without clicking if another window covers the icon (it says which); fails
        if no window appears (a tool that opens none, or Workbench busy).
        """
        def task(link, frame):
            o, w, already = yield from open_icon(link, name, window)
            r = Reader(core.current_frame())
            titles = {s.address: s.name for s in amigaos.screens(r)}
            return {"frame": core.current_frame().number, "icon": {"name": o.name, "type": o.type},
                    "window": amigaos.window_info(w, titles), "already_open": already}

        return await core.run_task(task, 1500)
