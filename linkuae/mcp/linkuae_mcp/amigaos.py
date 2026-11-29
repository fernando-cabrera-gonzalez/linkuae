"""Profile amigaos: the public AmigaOS structures (Exec, Intuition), read from the emulated RAM, and the
Intuition actions built on them (pointer, clicks, windows).

API, reading (frame functions, inside run_on_frame): Reader, find_library, intuition_base, screens,
windows, find_window, close_gadget, tasks.
API, acting (task generators, inside run_task: use with `yield from`): read_now, wait_until, point_at,
click, click_at, close_window, activate_window, type_text, run_command.
Tools: list_screens, list_windows, click_at, close_window, type_text, list_processes, run_shell_command.

Offsets come from the official includes, as listed in Mapping the Amiga (2nd ed.) and the RKM: they are
the same from Kickstart 1.2 to 3.1 for every field used here. All addresses are read live from memory
($4 -> ExecBase -> LibList -> intuition.library -> ...): nothing is hardcoded but ExecBase's pointer.
"""
from dataclasses import dataclass

from typing import Literal

from . import core
from .core import (BUTTONS, CLICK_HOLD, MAX_COUNTS, Retry, ToolError, click, current_frame, hex32, pass_frames,
                   run_on_frame, run_task)

REQUIRES = (core,)

ATTEMPTS = 5            # frames to try when a list is changing under us (see Retry)
MAX_NODES = 256         # a longer list is taken as broken (a loop, garbage), not walked forever
MAX_STRING = 128        # bytes read for a C string before giving up on its NUL

# exec/execbase.h, exec/nodes.h, exec/lists.h
ABS_EXECBASE = 4        # the only fixed address in AmigaOS
EB_LIBLIST = 378        # struct List
LH_HEAD = 0
LN_SUCC = 0
LN_NAME = 10

# intuition/intuitionbase.h (public part)
IB_ACTIVEWINDOW = 52
IB_ACTIVESCREEN = 56
IB_FIRSTSCREEN = 60

# intuition/screens.h: struct Screen
SC_NEXTSCREEN = 0
SC_FIRSTWINDOW = 4
SC_LEFTEDGE, SC_TOPEDGE, SC_WIDTH, SC_HEIGHT = 8, 10, 12, 14
SC_MOUSEY, SC_MOUSEX = 16, 18   # the pointer, relative to the screen
SC_FLAGS = 20
SC_TITLE = 22
SC_DEFAULTTITLE = 26
SC_VIEWPORT = 44
VP_MODES = 32           # graphics/view.h: struct ViewPort
SC_BITMAP = 184
BM_DEPTH = 5            # graphics/gfx.h: struct BitMap
SC_LAYERINFO = 224      # struct Layer_Info: its top_layer (+0) starts the screen's layers, front to back
SC_RP_BITMAP = 84 + 4   # sc_RastPort.BitMap: what is displayed (a CUSTOMBITMAP screen's own bitmap too)
BM_BYTESPERROW, BM_ROWS, BM_PLANES = 0, 2, 8
VP_COLORMAP = 4         # graphics/view.h: struct ViewPort -> struct ColorMap
CM_TYPE, CM_COUNT, CM_COLORTABLE, CM_LOWCOLORBITS = 1, 2, 4, 12     # 12-bit $0RGB words; V39+: low nibbles too
PIXEL_CHARS = "0123456789abcdefghijklmnopqrstuv"   # one char per pixel up to 32 colors

# graphics/clip.h: struct Layer
LR_BACK = 4
LR_MINX, LR_MINY, LR_MAXX, LR_MAXY = 16, 18, 20, 22     # bounds, in screen pixels, inclusive
LR_WINDOW = 40          # the Intuition Window drawn in it; 0 for the screen's title bar

SCREEN_TYPES = {0x1: "workbench", 0x2: "public", 0xF: "custom"}     # Flags & SCREENTYPE ($000F)
SCREEN_FLAGS = {0x0010: "SHOWTITLE", 0x0020: "BEEPING", 0x0040: "CUSTOMBITMAP", 0x0080: "SCREENBEHIND",
                0x0100: "SCREENQUIET"}
VIEW_MODES = {0x8000: "HIRES", 0x0004: "LACE", 0x0800: "HAM", 0x0080: "EXTRA_HALFBRITE", 0x0400: "DUALPF"}

# intuition/intuition.h: struct Window
WD_NEXTWINDOW = 0
WD_LEFTEDGE, WD_TOPEDGE, WD_WIDTH, WD_HEIGHT = 4, 6, 8, 10
WD_FLAGS = 24
WD_TITLE = 32
WD_WSCREEN = 46
WD_BORDERLEFT, WD_BORDERTOP, WD_BORDERRIGHT, WD_BORDERBOTTOM = 54, 55, 56, 57
WD_FIRSTGADGET = 62

# intuition/intuition.h: struct Gadget
GG_NEXTGADGET = 0
GG_LEFTEDGE, GG_TOPEDGE, GG_WIDTH, GG_HEIGHT = 4, 6, 8, 10
GG_FLAGS = 12
GG_GADGETTYPE = 16
GG_GADGETTEXT = 26      # struct IntuiText *: its label
GG_SPECIALINFO = 34     # struct StringInfo * for a string gadget, PropInfo * for a slider
GG_GADGETID = 38
GFLG_RELBOTTOM, GFLG_RELRIGHT, GFLG_RELWIDTH, GFLG_RELHEIGHT = 0x0008, 0x0010, 0x0020, 0x0040
GFLG_SELECTED, GFLG_DISABLED = 0x0080, 0x0100
GTYP_SYSGADGET = 0x8000
GTYP_REQGADGET = 0x1000
GTYP_SYSTYPEMASK = 0x00F0
GTYP_GTYPEMASK = 0x0007
GTYP_STRGADGET = 4
GTYP_CLOSE = 0x0080     # checked on WB 1.3 windows: front $40, back $60, sizing $10, close $80
GADGET_KINDS = {1: "button", 2: "gadget0002", 3: "slider", 4: "string", 5: "custom"}
SYS_GADGETS = {0x10: "size", 0x20: "drag", 0x30: "screen drag", 0x40: "front", 0x50: "screen front",
               0x60: "back", 0x70: "screen back", 0x80: "close"}
IT_ITEXT, IT_NEXTTEXT = 12, 16  # struct IntuiText
SC_BARHEIGHT = 30       # BYTE: the screen title bar's height; menus drop below it
WD_MENUSTRIP = 28       # struct Menu *
MU_NEXTMENU, MU_LEFTEDGE, MU_WIDTH, MU_FLAGS, MU_MENUNAME, MU_FIRSTITEM = 0, 4, 8, 12, 14, 18   # struct Menu
MENUENABLED = 0x0001
MI_NEXTITEM, MI_LEFTEDGE, MI_TOPEDGE, MI_WIDTH, MI_HEIGHT, MI_FLAGS = 0, 4, 6, 8, 10, 12      # struct MenuItem
MI_ITEMFILL, MI_COMMAND, MI_SUBITEM = 18, 26, 28
CHECKIT, ITEMTEXT, COMMSEQ, ITEMENABLED, CHECKED = 0x0001, 0x0002, 0x0004, 0x0010, 0x0100
SI_BUFFER = 0           # struct StringInfo
WD_FIRSTREQUEST = 36
RQ_OLDERREQUEST = 0     # struct Requester
RQ_LEFTEDGE, RQ_TOPEDGE, RQ_WIDTH, RQ_HEIGHT = 4, 6, 8, 10
RQ_REQGADGET = 16

# Actions
MOVE_STEPS = 60         # pointer corrections before point_at gives up
MOVE_SETTLE = 2         # frames between corrections: the move shows up in Intuition a frame later
MOVE_SLACK_STEPS = 20   # in the last corrections, a pixel off is accepted
PRESS_SETTLE = 10       # frames the pointer rests on its target before pressing

WINDOW_FLAGS = {0x00000001: "WINDOWSIZING", 0x00000002: "WINDOWDRAG", 0x00000004: "WINDOWDEPTH",
                0x00000008: "WINDOWCLOSE", 0x00000010: "SIZEBRIGHT", 0x00000020: "SIZEBBOTTOM",
                0x00000100: "BACKDROP", 0x00000200: "REPORTMOUSE", 0x00000400: "GIMMEZEROZERO",
                0x00000800: "BORDERLESS", 0x00001000: "ACTIVATE", 0x00002000: "WINDOWACTIVE",
                0x00004000: "INREQUEST", 0x00008000: "MENUSTATE", 0x00010000: "RMBTRAP",
                0x00020000: "NOCAREREFRESH", 0x01000000: "WINDOWREFRESH", 0x02000000: "WBENCHWINDOW",
                0x04000000: "WINDOWTICKED"}
REFRESH_TYPES = {0x00: "smart", 0x40: "simple", 0x80: "superbitmap", 0xC0: "other"}   # Flags & $00C0


def flag_names(value, names):
    return [name for bit, name in names.items() if value & bit]


class Reader:
    """Typed reads from one frame. Pointers are checked: one that can't be followed raises Retry, since in
    a frame taken between two instructions the OS may be halfway through linking or freeing a node."""

    def __init__(self, frame):
        self.frame = frame

    def u8(self, addr):
        return self.frame.u8(addr)

    def u16(self, addr):
        return self.frame.u16(addr)

    def s16(self, addr):
        v = self.frame.u16(addr)
        return v - 0x10000 if v & 0x8000 else v

    def u32(self, addr):
        return self.frame.u32(addr)

    def ptr(self, addr, what):
        """The structure pointer stored at addr: 0, or an even address inside readable memory."""
        value = self.u32(addr)
        if value & 1:
            raise Retry(f"{what} at ${addr:06X} is ${value:08X}, odd for a structure")
        return self._checked(addr, value, what)

    def str_ptr(self, addr, what):
        """The string pointer stored at addr: 0, or an address inside readable memory (strings can be odd)."""
        return self._checked(addr, self.u32(addr), what)

    def _checked(self, addr, value, what):
        if value and not self._readable(value):
            raise Retry(f"{what} at ${addr:06X} is ${value:08X}, outside readable memory")
        return value

    def cstr(self, addr):
        """NUL-terminated string (ISO-8859-1, as AmigaOS), or None for a NULL pointer."""
        if not addr:
            return None
        out = bytearray()
        while len(out) < MAX_STRING:
            try:
                chunk = self.frame.read(addr + len(out), 16)
            except KeyError:                                            # near the end of a region: byte by byte
                try:
                    chunk = self.frame.read(addr + len(out), 1)
                except KeyError:
                    break
            end = chunk.find(0)
            if end >= 0:
                return (out + chunk[:end]).decode("latin-1")
            out += chunk
        return out[:MAX_STRING].decode("latin-1")                        # no NUL in reach: what there is

    def nodes(self, first, next_offset, what):
        """Addresses of a singly linked chain (first, then next_offset in each node), up to a NULL."""
        addr = first
        for _ in range(MAX_NODES):
            if not addr:
                return
            yield addr
            addr = self.ptr(addr + next_offset, what)
        raise Retry(f"{what}: more than {MAX_NODES} nodes (a loop?)")

    def _readable(self, addr):
        try:
            self.frame.read(addr, 1)
            return True
        except KeyError:
            return False


# --- Exec ---

def find_library(r, name):
    """Base address of an open library (e.g. "intuition.library"), or 0 if it's not in ExecBase->LibList."""
    execbase = r.ptr(ABS_EXECBASE, "ExecBase")
    if not execbase:
        raise Retry("ExecBase ($4) is NULL: the system is not running")
    node = r.ptr(execbase + EB_LIBLIST + LH_HEAD, "LibList.lh_Head")
    for _ in range(MAX_NODES):
        succ = r.ptr(node + LN_SUCC, "ln_Succ")
        if not succ:                                                    # the list's tail node: end
            return 0
        if r.cstr(r.str_ptr(node + LN_NAME, "ln_Name")) == name:
            return node
        node = succ
    raise Retry(f"LibList: more than {MAX_NODES} nodes (a loop?)")


def intuition_base(r):
    base = find_library(r, "intuition.library")
    if not base:
        raise Retry("intuition.library is not open yet (still booting?)")
    return base


# --- Intuition ---

@dataclass
class Screen:
    address: int
    title: str
    default_title: str
    left: int
    top: int
    width: int
    height: int
    depth: int
    type: str
    flags: list
    modes: list
    first_window: int
    active: bool
    front: bool

    @property
    def name(self):
        """What identifies the screen: its DefaultTitle. Title changes with the active window."""
        return self.default_title if self.default_title is not None else self.title


@dataclass
class Window:
    address: int
    title: str
    screen: int             # address of its Screen
    left: int               # relative to its screen
    top: int
    width: int
    height: int
    borders: tuple          # (left, top, right, bottom) in pixels
    flags: list
    refresh: str
    active: bool


def screens(r):
    """Every open screen, in Intuition's order: front to back."""
    ib = intuition_base(r)
    active = r.ptr(ib + IB_ACTIVESCREEN, "ib_ActiveScreen")
    first = r.ptr(ib + IB_FIRSTSCREEN, "ib_FirstScreen")
    out = []
    for s in r.nodes(first, SC_NEXTSCREEN, "sc_NextScreen"):
        flags = r.u16(s + SC_FLAGS)
        out.append(Screen(
            address=s,
            title=r.cstr(r.str_ptr(s + SC_TITLE, "sc_Title")),
            default_title=r.cstr(r.str_ptr(s + SC_DEFAULTTITLE, "sc_DefaultTitle")),
            left=r.s16(s + SC_LEFTEDGE), top=r.s16(s + SC_TOPEDGE),
            width=r.s16(s + SC_WIDTH), height=r.s16(s + SC_HEIGHT),
            depth=r.u8(s + SC_BITMAP + BM_DEPTH),
            type=SCREEN_TYPES.get(flags & 0x000F, f"${flags & 0x000F:X}"),
            flags=flag_names(flags, SCREEN_FLAGS),
            modes=flag_names(r.u16(s + SC_VIEWPORT + VP_MODES), VIEW_MODES),
            first_window=r.ptr(s + SC_FIRSTWINDOW, "sc_FirstWindow"),
            active=s == active, front=s == first,
        ))
    return out


def windows(r, screen=None):
    """Every open window, screen by screen (or only those of `screen`, a Screen). Within a screen the
    order is Intuition's list, which is not the depth order."""
    active = r.ptr(intuition_base(r) + IB_ACTIVEWINDOW, "ib_ActiveWindow")
    out = []
    for s in [screen] if screen else screens(r):
        for w in r.nodes(s.first_window, WD_NEXTWINDOW, "wd_NextWindow"):
            flags = r.u32(w + WD_FLAGS)
            out.append(Window(
                address=w,
                title=r.cstr(r.str_ptr(w + WD_TITLE, "wd_Title")),
                screen=r.ptr(w + WD_WSCREEN, "wd_WScreen"),
                left=r.s16(w + WD_LEFTEDGE), top=r.s16(w + WD_TOPEDGE),
                width=r.s16(w + WD_WIDTH), height=r.s16(w + WD_HEIGHT),
                borders=tuple(r.u8(w + o) for o in (WD_BORDERLEFT, WD_BORDERTOP, WD_BORDERRIGHT, WD_BORDERBOTTOM)),
                flags=flag_names(flags, WINDOW_FLAGS),
                refresh=REFRESH_TYPES[flags & 0xC0],
                active=w == active,
            ))
    return out


def find_window(r, title):
    """The first open window titled `title`, or the one at that address if `title` is "$hex" (for windows
    without a title); ToolError listing the open ones if there is none."""
    found = windows(r)
    address = core.parse_address(title) if title.startswith("$") else None
    for w in found:
        if w.title == title or w.address == address:
            return w
    raise ToolError(f"no window {title!r}; open: "
                    + ", ".join(repr(w.title) if w.title is not None else hex32(w.address) for w in found))


def window_at(r, screen, x, y):
    """What is visible at (x, y) on `screen` (its address): the address of the front-most window there,
    0 for the screen's title bar, None for bare screen. Walks the screen's layers front to back."""
    layer = r.ptr(screen + SC_LAYERINFO, "li_top_layer")
    for layer in r.nodes(layer, LR_BACK, "lr_back"):
        if (r.s16(layer + LR_MINX) <= x <= r.s16(layer + LR_MAXX)
                and r.s16(layer + LR_MINY) <= y <= r.s16(layer + LR_MAXY)):
            return r.u32(layer + LR_WINDOW)
    return None


def screen_at(r, address):
    for s in screens(r):
        if s.address == address:
            return s
    raise Retry(f"screen ${address:06X} is not open")


def screen_pixels(r, screen, x, y, w, h):
    """Color indexes of the w x h box at (x, y) of a Screen, read from its displayed bitmap: [[index...]...]."""
    bm = r.ptr(screen.address + SC_RP_BITMAP, "rp_BitMap")
    bpr, rows, depth = r.u16(bm + BM_BYTESPERROW), r.u16(bm + BM_ROWS), r.u8(bm + BM_DEPTH)
    planes = [r.ptr(bm + BM_PLANES + 4 * i, "bm_Planes") for i in range(depth)]
    x0, x1 = max(0, x), min(bpr * 8, x + w)
    out = []
    for row in range(max(0, y), min(rows, y + h)):
        b0, b1 = x0 // 8, (x1 + 7) // 8
        data = [r.frame.read(p + row * bpr + b0, b1 - b0) for p in planes]
        line = []
        for px in range(x0, x1):
            byte, bit = px // 8 - b0, 7 - px % 8
            line.append(sum(((d[byte] >> bit) & 1) << i for i, d in enumerate(data)))
        out.append(line)
    return out, depth


class _NoEHB:
    """A screen seen without its Extra-Halfbrite mode: palette() reads its ColorMap as is."""
    def __init__(self, screen):
        self.address, self.depth, self.modes = screen.address, screen.depth, []


def palette(r, screen, count=None):
    """The screen's colors as (r, g, b) 0-255, from its ViewPort's ColorMap (exact on V39+, else 12-bit).
    On an Extra-Halfbrite screen (6 planes) colors 32-63 are what the display shows: half of 0-31 (each
    component shifted right), whatever the ColorMap holds there."""
    if "EXTRA_HALFBRITE" in screen.modes and screen.depth == 6:
        base = palette(r, _NoEHB(screen), 32)
        half = [tuple(v >> 1 for v in c) for c in base]
        return (base + half)[:64 if count is None else count]
    cm = r.ptr(screen.address + SC_VIEWPORT + VP_COLORMAP, "vp_ColorMap")
    n = r.u16(cm + CM_COUNT) if count is None else min(count, r.u16(cm + CM_COUNT))
    table = r.ptr(cm + CM_COLORTABLE, "cm_ColorTable")
    low = r.ptr(cm + CM_LOWCOLORBITS, "cm_LowColorBits") if r.u8(cm + CM_TYPE) >= 1 else 0
    out = []
    for i in range(n):
        hi = r.u16(table + 2 * i)
        lo = r.u16(low + 2 * i) if low else hi                          # 12-bit: repeat the nibble
        out.append(tuple(((hi >> s) & 15) << 4 | ((lo >> s) & 15) for s in (8, 4, 0)))
    return out


@dataclass
class Gadget:
    address: int
    kind: str               # button, string, slider, custom... or the system ones: close, drag, depth...
    label: str | None       # its GadgetText, all IntuiTexts joined
    left: int               # box in screen pixels (relative positions already resolved)
    top: int
    width: int
    height: int
    selected: bool
    disabled: bool
    requester: bool         # one of a requester's gadgets (they take the input while it is up)
    text: str | None        # a string gadget's contents
    id: int                 # GadgetID, the program's own number for it


def _gadget(r, g, box):
    """A Gadget from its address; box = (left, top, width, height) of what it is relative to, on screen."""
    bl, bt, bw, bh = box
    flags, kind = r.u16(g + GG_FLAGS), r.u16(g + GG_GADGETTYPE)
    left, top = r.s16(g + GG_LEFTEDGE), r.s16(g + GG_TOPEDGE)
    width, height = r.s16(g + GG_WIDTH), r.s16(g + GG_HEIGHT)
    if flags & GFLG_RELRIGHT:
        left += bw
    if flags & GFLG_RELBOTTOM:
        top += bh
    if flags & GFLG_RELWIDTH:
        width += bw
    if flags & GFLG_RELHEIGHT:
        height += bh
    texts = []
    it = r.ptr(g + GG_GADGETTEXT, "gg_GadgetText")
    for it in r.nodes(it, IT_NEXTTEXT, "it_NextText"):
        try:
            t = r.cstr(r.str_ptr(it + IT_ITEXT, "it_IText"))
        except Retry:
            t = None
        if t:
            texts.append(t)
    if kind & GTYP_SYSGADGET:
        name = SYS_GADGETS.get(kind & GTYP_SYSTYPEMASK, f"system ${kind & GTYP_SYSTYPEMASK:02X}")
    else:
        name = GADGET_KINDS.get(kind & GTYP_GTYPEMASK, f"${kind & GTYP_GTYPEMASK:X}")
    text = None
    if kind & GTYP_GTYPEMASK == GTYP_STRGADGET:
        info = r.ptr(g + GG_SPECIALINFO, "gg_SpecialInfo")
        if info:
            try:
                text = r.cstr(r.str_ptr(info + SI_BUFFER, "si_Buffer"))
            except Retry:
                text = None
    return Gadget(address=g, kind=name, label=" ".join(texts) or None,
                  left=bl + left, top=bt + top, width=width, height=height,
                  selected=bool(flags & GFLG_SELECTED), disabled=bool(flags & GFLG_DISABLED),
                  requester=bool(kind & GTYP_REQGADGET), text=text, id=r.u16(g + GG_GADGETID))


def gadgets(r, window):
    """The window's gadgets and those of the requesters open in it (front requester first), with their
    boxes on screen."""
    out = []
    req = r.ptr(window.address + WD_FIRSTREQUEST, "wd_FirstRequest")
    for req in r.nodes(req, RQ_OLDERREQUEST, "rq_OlderRequest"):
        box = (window.left + r.s16(req + RQ_LEFTEDGE), window.top + r.s16(req + RQ_TOPEDGE),
               r.s16(req + RQ_WIDTH), r.s16(req + RQ_HEIGHT))
        g = r.ptr(req + RQ_REQGADGET, "rq_ReqGadget")
        out += [_gadget(r, g, box) for g in r.nodes(g, GG_NEXTGADGET, "gg_NextGadget")]
    g = r.ptr(window.address + WD_FIRSTGADGET, "wd_FirstGadget")
    box = (window.left, window.top, window.width, window.height)
    out += [_gadget(r, g, box) for g in r.nodes(g, GG_NEXTGADGET, "gg_NextGadget")]
    return out


@dataclass
class MenuEntry:
    label: str | None       # its text (IntuiTexts joined); None for an image-only entry
    enabled: bool
    left: int               # box in screen pixels, where it shows while the menu is down
    top: int
    width: int
    height: int
    shortcut: str | None = None     # Amiga + this key
    checkable: bool = False
    checked: bool = False
    items: list | None = None       # a menu's items, an item's sub-items


def _texts(r, it):
    texts = []
    for it in r.nodes(it, IT_NEXTTEXT, "it_NextText"):
        try:
            t = r.cstr(r.str_ptr(it + IT_ITEXT, "it_IText"))
        except Retry:
            t = None
        if t:
            texts.append(t)
    return " ".join(texts) or None


def _items(r, first, x0, y0):
    """The MenuItems of a chain, their boxes relative to (x0, y0); sub-items relative to their item."""
    out = []
    for mi in r.nodes(first, MI_NEXTITEM, "mi_NextItem"):
        flags = r.u16(mi + MI_FLAGS)
        left, top = x0 + r.s16(mi + MI_LEFTEDGE), y0 + r.s16(mi + MI_TOPEDGE)
        cmd = r.u8(mi + MI_COMMAND)
        sub = r.ptr(mi + MI_SUBITEM, "mi_SubItem")
        out.append(MenuEntry(
            label=_texts(r, r.ptr(mi + MI_ITEMFILL, "mi_ItemFill")) if flags & ITEMTEXT else None,
            enabled=bool(flags & ITEMENABLED), left=left, top=top,
            width=r.s16(mi + MI_WIDTH), height=r.s16(mi + MI_HEIGHT),
            shortcut=chr(cmd) if flags & COMMSEQ and cmd else None,
            checkable=bool(flags & CHECKIT), checked=bool(flags & CHECKED),
            items=_items(r, sub, left, top) if sub else None))
    return out


def menus(r, window):
    """A window's menu strip: each menu with its items (and their sub-items), boxes on its screen."""
    s = screen_at(r, window.screen)
    bar = r.u8(s.address + SC_BARHEIGHT)
    out = []
    first = r.ptr(window.address + WD_MENUSTRIP, "wd_MenuStrip")
    for mu in r.nodes(first, MU_NEXTMENU, "mu_NextMenu"):
        left = r.s16(mu + MU_LEFTEDGE)
        out.append(MenuEntry(
            label=r.cstr(r.str_ptr(mu + MU_MENUNAME, "mu_MenuName")),
            enabled=bool(r.u16(mu + MU_FLAGS) & MENUENABLED), left=left, top=0,
            width=r.s16(mu + MU_WIDTH), height=bar,
            items=_items(r, r.ptr(mu + MU_FIRSTITEM, "mu_FirstItem"), left, bar + 1)))
    return out


SUBMENU_MARKS = " \x8e\xbb"   # appended to items that open sub-items (DPaint IV: $8E)


def find_menu_path(entries, path):
    """The entries along "Menu/Item[/Sub]" (labels case-insensitive; "#n" = the n-th, from 1)."""
    chain = []
    for part in path.split("/"):
        if entries is None:
            raise ToolError(f"{'/'.join(e.label or '?' for e in chain)} has no sub-items")
        part = part.strip()
        if part.startswith("#") and part[1:].isdigit():
            n = int(part[1:])
            if not 1 <= n <= len(entries):
                raise ToolError(f"{part}: there are {len(entries)} entries")
            e = entries[n - 1]
        else:
            e = next((e for e in entries if e.label and e.label.rstrip(SUBMENU_MARKS).strip().lower()
                      == part.rstrip(SUBMENU_MARKS).strip().lower()), None)
            if e is None:
                raise ToolError(f"no {part!r}; there are: " + ", ".join(repr(x.label) for x in entries))
        if not e.enabled:
            raise ToolError(f"{part!r} is disabled")
        chain.append(e)
        entries = e.items
    return chain


def close_gadget(r, window):
    """Center (x, y) of the window's close gadget, relative to its screen; None if it has none."""
    for g in gadgets(r, window):
        if g.kind == "close":
            return g.left + g.width // 2, g.top + g.height // 2
    return None


# --- Actions: task generators, used with `yield from` inside run_task ---

def read_now(fn, attempts=ATTEMPTS):
    """fn(Reader) on the current frame; on Retry, again on the next frames (a list being changed)."""
    for attempt in range(attempts):
        try:
            return fn(Reader(current_frame()))
        except Retry:
            if attempt == attempts - 1:
                raise
        yield


def wait_until(fn, frames, what):
    """Runs fn(Reader) every frame until it returns something true, and returns that; ToolError saying
    `what` was awaited if `frames` frames go by first."""
    for _ in range(frames):
        try:
            value = fn(Reader(current_frame()))
        except Retry:
            value = None
        if value:
            return value
        yield
    raise ToolError(f"{what}: not after {frames} frames")


def point_at(link, screen, x, y):
    """Moves the pointer to (x, y) on `screen` (its address), closed loop: reads where Intuition has it,
    sends mouse counts for what is left, and repeats until it is there. Works whatever the mouse speed
    and acceleration set in Preferences."""
    s = yield from read_now(lambda r: screen_at(r, screen))
    # Measured at the default mouse speed (WB 3.0, no acceleration): a count is a hi-res pixel and an
    # interlaced line, so 2 per low-res pixel and per non-interlaced line. The loop corrects the rest.
    sx = 1 if "HIRES" in s.modes else 2
    sy = 1 if "LACE" in s.modes else 2
    for step in range(MOVE_STEPS):
        r = Reader(current_frame())
        mx, my = r.s16(screen + SC_MOUSEX), r.s16(screen + SC_MOUSEY)
        dx, dy = x - mx, y - my
        # Exact (pixel-precise drawing needs it); a pixel off only if exact won't come (screen resolution
        # finer than a mouse count)
        slack = 1 if step >= MOVE_STEPS - MOVE_SLACK_STEPS else 0
        if abs(dx) <= slack and abs(dy) <= slack:
            return mx, my
        yield from core.move_mouse(link, dx * sx, dy * sy)               # over several frames if long
        yield from pass_frames(MOVE_SETTLE)
    raise ToolError(f"the pointer doesn't reach ({x}, {y}); it is at ({mx}, {my})")


def click_at(link, screen, x, y, count=1, button="left"):
    yield from point_at(link, screen, x, y)
    yield from pass_frames(PRESS_SETTLE)
    yield from click(link, count, button)


DRAG_STEP = 4           # pixels between the waypoints of a drag, so the path is followed closely


def drag(link, screen, points, button="left"):
    """Presses a mouse button at points[0], moves through the other points with it held, and releases it
    at the last one: drawing, dragging a window or an icon, selecting with a box..."""
    fire = BUTTONS[button]
    yield from point_at(link, screen, *points[0])
    yield from pass_frames(PRESS_SETTLE)
    try:
        link.joy(0, **{fire: True})
        yield from pass_frames(CLICK_HOLD)
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            steps = max(1, max(abs(x1 - x0), abs(y1 - y0)) // DRAG_STEP)
            for i in range(1, steps + 1):
                yield from point_at(link, screen, x0 + (x1 - x0) * i // steps, y0 + (y1 - y0) * i // steps)
        yield from pass_frames(CLICK_HOLD)
    finally:
        link.joy(0)                                                     # never leave a button down
    yield from pass_frames(CLICK_HOLD)


def close_window(link, title, frames=250):
    """Clicks the close gadget of the window titled `title` and waits until it is gone."""
    def target(r):
        w = find_window(r, title)
        xy = close_gadget(r, w)
        if xy is None:
            raise ToolError(f"window {title!r} has no close gadget")
        return w, xy

    w, (x, y) = yield from read_now(target)
    yield from click_at(link, w.screen, x, y)
    yield from wait_until(lambda r: all(o.address != w.address for o in windows(r)), frames,
                          f"window {title!r} still open")
    return w


def click_gadget(link, window, label):
    """Clicks the gadget whose label is `label` (case-insensitive) in the window `window` (title or
    "$address"), or in a requester open in it. Returns the Gadget."""
    def target(r):
        w = find_window(r, window)
        found = [g for g in gadgets(r, w) if g.label and g.label.strip().lower() == label.strip().lower()]
        if not found:
            labels = ", ".join(repr(g.label) for g in gadgets(r, w) if g.label)
            raise ToolError(f"no gadget {label!r} in window {window!r}; labelled: {labels or 'none'}")
        if found[0].disabled:
            raise ToolError(f"gadget {label!r} is disabled")
        return w, found[0]

    w, g = yield from read_now(target)
    yield from click_at(link, w.screen, g.left + g.width // 2, g.top + g.height // 2)
    return g


def select_menu(link, window, path):
    """Picks a menu entry the way a user does: right button down on the menu's title in the screen bar,
    down into the menu, across to the item (and its sub-item), release. Returns the chain of entries."""
    def target(r):
        w = find_window(r, window)
        if not w.active:
            raise ToolError(f"window {window!r} is not active: its menus show only when it is")
        strip = menus(r, w)
        if not strip:
            raise ToolError(f"window {window!r} has no menus")
        return w, find_menu_path(strip, path)

    w, chain = yield from read_now(target)
    center = lambda e: (e.left + e.width // 2, e.top + e.height // 2)
    menu, item = chain[0], chain[1] if len(chain) > 1 else None
    tx, ty = center(menu)
    points = [(tx, ty)]
    if item:
        ix, iy = center(item)
        points += [(min(max(tx, item.left + 2), item.left + item.width - 3), iy), (ix, iy)]   # down, then across
        for sub in chain[2:]:
            sx, sy = center(sub)
            points += [(sx, points[-1][1]), (sx, sy)]
    yield from drag(link, w.screen, points, "right")
    return chain


def activate_window(link, title):
    """Makes the window titled `title` the active one (keys go there): clicks its title bar if it isn't."""
    w = yield from read_now(lambda r: find_window(r, title))
    if w.active:
        return w
    bt = w.borders[1] or 10
    yield from click_at(link, w.screen, w.left + w.width // 2, w.top + bt // 2)
    return (yield from wait_until(lambda r: next((x for x in windows(r) if x.address == w.address and x.active),
                                                 None), 100, f"window {title!r} not activated"))


# --- Keyboard: text through the keymap ---

# The USA keymap (the Kickstart's default; usa1 only changes the keypad): character -> (raw key, shift)
_ROWS = [(0x00, "`1234567890-=\\", "~!@#$%^&*()_+|"), (0x10, "qwertyuiop[]", "QWERTYUIOP{}"),
         (0x20, "asdfghjkl;'", "ASDFGHJKL:\""), (0x31, "zxcvbnm,./", "ZXCVBNM<>?")]
USA_KEYMAP = {" ": (0x40, False), "\t": (0x42, False), "\n": (0x44, False)}
for _base, _plain, _shifted in _ROWS:
    for _i, (_p, _s) in enumerate(zip(_plain, _shifted)):
        USA_KEYMAP[_p] = (_base + _i, False)
        USA_KEYMAP[_s] = (_base + _i, True)


def type_text(link, text):
    """Types `text` key by key into whatever has the input (the active window); "\\n" is RETURN."""
    missing = sorted({c for c in text if c not in USA_KEYMAP})
    if missing:
        raise ToolError(f"no key for {''.join(missing)!r} on the USA keymap")
    for c in text:
        code, shift = USA_KEYMAP[c]
        yield from core.tap(link, code, (core.QUALIFIERS["LSHIFT"],) if shift else ())


# --- DOS: processes and CLIs (dos/dosextens.h) ---

EB_THISTASK = 276
EB_TASKREADY, EB_TASKWAIT = 406, 420
LN_TYPE = 8
NT_TASK, NT_PROCESS = 1, 13
TC_STATE = 15
TASK_STATES = {2: "running", 3: "ready", 4: "waiting", 5: "exception"}
PR_TASKNUM = 140
PR_CLI = 172            # BPTR to struct CommandLineInterface, 0 if not a CLI
CLI_COMMANDNAME = 16    # BSTR: the command being (or last) run
CLI_STANDARDINPUT = 28  # BPTR: the console
CLI_CURRENTINPUT = 32   # BPTR: the console, or a script being run (Shell-Startup, Execute)
CLI_MODULE = 60         # BPTR: the command's code while one runs, 0 at the prompt
START_FRAMES = 750      # 15 s for a typed command to be loaded and start
READY_FRAMES = 750      # 15 s for a new shell to be ready for input
READY_SETTLE = 5        # frames it must stay ready before typing


@dataclass
class Process:
    address: int
    name: str
    type: str               # "task" or "process"
    state: str
    cli: int                # its CommandLineInterface's address, 0 if not a CLI
    cli_number: int         # 0 for a process with a CLI structure that isn't a shell (e.g. a CLI launcher)
    command: str | None     # the command a CLI is running now; None at the prompt
    at_prompt: bool         # a shell waiting for input: no command loaded, no script running



def bstr(r, bptr):
    """A BCPL string from its BPTR: length byte then the characters."""
    addr = bptr << 2
    if not addr:
        return None
    return r.frame.read(addr + 1, r.u8(addr)).decode("latin-1")


def tasks(r):
    """Every Exec task and process: the running one and those in the ready and wait lists."""
    eb = r.ptr(ABS_EXECBASE, "ExecBase")
    found = [r.ptr(eb + EB_THISTASK, "ThisTask")]
    for lst in (EB_TASKREADY, EB_TASKWAIT):
        node = r.ptr(eb + lst + LH_HEAD, "TaskList.lh_Head")
        for _ in range(MAX_NODES):
            succ = r.ptr(node + LN_SUCC, "ln_Succ")
            if not succ:
                break
            found.append(node)
            node = succ
    out = []
    for t in dict.fromkeys(found):                                      # unique, in order
        if not t:
            continue
        kind = r.u8(t + LN_TYPE)
        cli = r.u32(t + PR_CLI) << 2 if kind == NT_PROCESS else 0
        busy = cli and r.u32(cli + CLI_MODULE)
        name_ptr = r.u32(t + LN_NAME)
        try:
            name = r.cstr(r.str_ptr(t + LN_NAME, "ln_Name"))
        except Retry:                                                   # e.g. in WinUAE's own boot ROM at $F00000,
            name = f"${name_ptr:08X}"                                   # which LinkUAE doesn't publish
        state = TASK_STATES.get(r.u8(t + TC_STATE), str(r.u8(t + TC_STATE)))
        out.append(Process(
            address=t, name=name,
            type="process" if kind == NT_PROCESS else "task", state=state,
            cli=cli, cli_number=r.u32(t + PR_TASKNUM) if cli else 0,
            command=bstr(r, r.u32(cli + CLI_COMMANDNAME)) if busy else None,
            at_prompt=bool(cli) and not busy and state == "waiting"
                      and r.u32(cli + CLI_CURRENTINPUT) == r.u32(cli + CLI_STANDARDINPUT),
        ))
    return out


def shells(r):
    """The CLIs that are shells (they have a CLI number)."""
    return [p for p in tasks(r) if p.cli and p.cli_number]


def wait_shells_ready(frames=READY_FRAMES):
    """Waits until every shell is at its prompt (a new one has finished Shell-Startup), steadily."""
    steady = 0
    for _ in range(frames):
        try:
            found = shells(Reader(current_frame()))
            ready = bool(found) and all(p.at_prompt for p in found)
        except Retry:
            ready = False
        steady = steady + 1 if ready else 0
        if steady >= READY_SETTLE:
            return found
        yield
    raise ToolError(f"no shell ready for input after {frames} frames")


def run_command(link, window, command, frames):
    """Types `command` + RETURN into the shell window titled `window` and waits until it has run: a
    shell starts running a command (or ends, like after EndCLI) and then gets back to its prompt.
    Before typing it waits until the shells are at their prompt: a shell just opened is still running
    Shell-Startup, and keys typed meanwhile get lost. Returns (Process while running, "done" | "ended")."""
    yield from activate_window(link, window)
    before = {p.address: p for p in (yield from wait_shells_ready())}
    yield from type_text(link, command + "\n")

    def started(r):
        now = {p.address: p for p in shells(r)}
        for addr, p in before.items():
            if addr not in now:
                return p, "ended"                                       # the CLI itself went away (EndCLI)
            if now[addr].command and not p.command:
                return now[addr], "running"
        return None

    # The CLI marks the command as running only once it is loaded: from disk, with its libraries, that
    # can take seconds
    proc, state = yield from wait_until(started, START_FRAMES,
                                        f"no CLI started {command!r} (unknown command, or still loading?)")
    if state == "ended":
        return proc, "ended"
    yield from wait_until(lambda r: all(p.address != proc.address or p.at_prompt for p in shells(r)),
                          frames, f"{command!r} still running")
    return proc, "done"


# --- Tools: what the model sees ---

def screen_info(s):
    return {"address": hex32(s.address), "name": s.name, "title": s.title, "type": s.type,
            "position": [s.left, s.top], "size": [s.width, s.height], "depth": s.depth, "modes": s.modes,
            "flags": s.flags, "front": s.front, "active": s.active}


def window_info(w, screen_titles):
    """A Window for the model. screen_titles maps screen address -> title, so it can say where it is."""
    bl, bt, br, bb = w.borders
    return {"address": hex32(w.address), "title": w.title, "screen": screen_titles.get(w.screen, hex32(w.screen)),
            "position": [w.left, w.top], "size": [w.width, w.height],
            "inner": {"position": [w.left + bl, w.top + bt], "size": [w.width - bl - br, w.height - bt - bb]},
            "flags": w.flags, "active": w.active}


def register(mcp):
    @mcp.tool()
    async def list_screens() -> dict:
        """Open Intuition screens, front to back.

        Each one: address, name (its fixed default title, the one list_windows uses), title (what its
        title bar shows now: Intuition swaps in the active window's screen title), type (workbench/public/custom), position (left, top on the display), size,
        depth (bitplanes), view modes (HIRES, LACE, HAM...), flags, and whether it is the front and the
        active screen. Read from Intuition's own structures in RAM, so it is the system's real state.
        """
        def run(link, frame):
            return {"frame": frame.number, "screens": [screen_info(s) for s in screens(Reader(frame))]}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool()
    async def list_windows() -> dict:
        """Open Intuition windows on every screen.

        Each one: address, title, screen (its name, as in list_screens), position and size, inner (the area
        inside the borders), flags (WINDOWCLOSE, WINDOWDRAG... tell which system gadgets it has) and whether
        it is the active window. Coordinates are in pixels relative to the window's screen. Windows are listed screen by screen
        (front screen first); within a screen the order is Intuition's, not the depth order. Read from
        Intuition's own structures in RAM, so it is the system's real state.
        """
        def run(link, frame):
            r = Reader(frame)
            titles = {s.address: s.name for s in screens(r)}
            return {"frame": frame.number, "windows": [window_info(w, titles) for w in windows(r)]}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool(name="click_at")
    async def click_at_tool(x: int, y: int, count: int = 1, button: Literal["left", "right"] = "left") -> dict:
        """Moves the mouse pointer to (x, y) on the front screen and clicks there.

        Coordinates in pixels relative to the screen, as list_windows and list_icons give them. count: 1
        (click) or 2 (double click). The pointer is driven closed loop from Intuition's own idea of where it
        is, so it lands exactly whatever the mouse settings. Returns where the pointer ended up.
        """
        if count not in (1, 2):
            raise ToolError("count must be 1 or 2")

        def task(link, frame):
            front = yield from read_now(lambda r: screens(r)[0])
            yield from click_at(link, front.address, x, y, count, button)
            r = Reader(current_frame())
            return {"frame": current_frame().number, "screen": front.name,
                    "pointer": [r.s16(front.address + SC_MOUSEX), r.s16(front.address + SC_MOUSEY)]}

        return await run_task(task, 500)

    @mcp.tool()
    async def get_screen_pixels(x: int, y: int, width: int, height: int, screen: str | None = None,
                                full_palette: bool = False) -> dict:
        """What a screen shows in a box: the color index of every pixel, read from the screen's bitmap,
        and the RGB of those colors from its palette. The way to see the screen: check a drawing, find a
        program's own controls (a toolbox, a palette of swatches), compare with an image.

        x, y, width, height: the box in screen pixels, up to 4096 pixels. screen: its name as list_screens
        gives it, or "$address"; the front screen if omitted. Rows come as strings, one character per
        pixel (0-9 then a-v = indexes 0-31) for screens of up to 32 colors, else two hex digits per
        pixel. colors: "#RRGGBB" of each index used (all of them with full_palette).
        """
        if width < 1 or height < 1 or width * height > 4096:
            raise ToolError("width x height must be 1-4096 pixels")

        def run(link, frame):
            r = Reader(frame)
            found = screens(r)
            if screen is None:
                s = found[0]
            else:
                addr = core.parse_address(screen) if screen.startswith("$") else None
                s = next((o for o in found if o.name == screen or o.address == addr), None)
                if s is None:
                    raise ToolError(f"no screen {screen!r}; open: "
                                    + ", ".join(o.name or hex32(o.address) for o in found))
            pixels, depth = screen_pixels(r, s, x, y, width, height)
            one = depth <= 5
            rows = ["".join(PIXEL_CHARS[v] if one else f"{v:02X}" for v in line) for line in pixels]
            pal = palette(r, s)
            used = range(len(pal)) if full_palette else sorted({v for line in pixels for v in line})
            return {"frame": frame.number, "screen": s.name or hex32(s.address), "depth": depth,
                    "box": [x, y, width, height], "rows": rows,
                    "colors": {(PIXEL_CHARS[i] if one else f"{i:02X}"): "#%02X%02X%02X" % pal[i]
                               for i in used if i < len(pal)}}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool()
    async def list_gadgets(window: str) -> dict:
        """The gadgets (Intuition's controls: buttons, text fields, sliders, the system gadgets) of a
        window and of any requester open in it, requester first: those take the input while up.

        window: its title as list_windows gives it, or its address ("$33484") for windows with no title.
        Each gadget: kind (button, string, slider, custom; or close, drag, depth front/back, size), label
        (its text, if it has one), position and size in screen pixels, center (where to click),
        selected, disabled, requester, text (a string gadget's contents) and id. Programs that draw
        their own controls (a paint program's toolbox) have no gadgets for them.
        """
        def run(link, frame):
            r = Reader(frame)
            w = find_window(r, window)
            return {"frame": frame.number, "window": w.title or hex32(w.address), "gadgets": [
                {"kind": g.kind, "label": g.label, "position": [g.left, g.top], "size": [g.width, g.height],
                 "center": [g.left + g.width // 2, g.top + g.height // 2], "selected": g.selected,
                 "disabled": g.disabled, "requester": g.requester,
                 **({"text": g.text} if g.kind == "string" else {}), "id": g.id}
                for g in gadgets(r, w)]}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool(name="click_gadget")
    async def click_gadget_tool(window: str, label: str) -> dict:
        """Clicks a gadget by its label (case-insensitive), as list_gadgets shows it: a requester's "Ok", a
        "Cancel" button, a text field to type into... window: title, or "$address" for untitled ones."""
        def task(link, frame):
            g = yield from click_gadget(link, window, label)
            return {"frame": current_frame().number, "clicked": g.label, "kind": g.kind,
                    "center": [g.left + g.width // 2, g.top + g.height // 2]}

        return await run_task(task, 500)

    @mcp.tool()
    async def list_menus(window: str) -> dict:
        """A window's menus (they show in the screen's title bar while the right button is held): each
        menu with its items and sub-items: label, enabled, shortcut (Amiga + that key, usable with
        press_key), checkable/checked, and the box where it shows. window: title or "$address".
        select_menu picks one by its path, e.g. "Picture/Quit"."""
        def entry(e):
            out = {"label": e.label, "enabled": e.enabled}
            if e.shortcut:
                out["shortcut"] = e.shortcut
            if e.checkable:
                out["checked"] = e.checked
            out["box"] = [e.left, e.top, e.width, e.height]
            if e.items:
                out["items"] = [entry(x) for x in e.items]
            return out

        def run(link, frame):
            r = Reader(frame)
            w = find_window(r, window)
            return {"frame": frame.number, "window": w.title or hex32(w.address),
                    "menus": [entry(m) for m in menus(r, w)]}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool(name="select_menu")
    async def select_menu_tool(window: str, path: str) -> dict:
        """Picks a menu entry with the mouse, as a user does (right button on the menu title, release on
        the item). path: "Menu/Item" or "Menu/Item/Sub-item", labels as list_menus gives them (case-
        insensitive), or "#n" for the n-th entry (for entries without text). The window must be active.
        Whatever the program does next (a requester, a new window...) is for the other tools to see."""
        def task(link, frame):
            chain = yield from select_menu(link, window, path)
            return {"frame": current_frame().number, "selected": "/".join(e.label or "?" for e in chain)}

        return await run_task(task, 1500)

    @mcp.tool(name="drag")
    async def drag_tool(points: list[list[int]], button: Literal["left", "right"] = "left") -> dict:
        """Drags the mouse on the front screen: presses the button at the first point, moves through the
        others with it held (straight segments, followed closely), and releases it at the last one. For
        drawing in a paint program, moving windows or icons, rubber-band selections...

        points: [[x, y], ...] in pixels relative to the screen, at least 2, up to 200.
        """
        if not 2 <= len(points) <= 200 or any(len(p) != 2 for p in points):
            raise ToolError("points: 2-200 [x, y] pairs")
        pts = [(int(x), int(y)) for x, y in points]
        length = sum(max(abs(b[0] - a[0]), abs(b[1] - a[1])) for a, b in zip(pts, pts[1:]))

        def task(link, frame):
            front = yield from read_now(lambda r: screens(r)[0])
            yield from drag(link, front.address, pts, button)
            return {"frame": current_frame().number, "screen": front.name, "points": len(pts)}

        return await run_task(task, 300 + 40 * len(pts) + 30 * length)

    @mcp.tool(name="close_window")
    async def close_window_tool(title: str) -> dict:
        """Closes a window the way a user does: clicks its close gadget and waits until Intuition has
        removed it (up to 5 s of emulation). title: as list_windows gives it. Fails if the window has no
        close gadget or the program doesn't close it."""
        def task(link, frame):
            w = yield from close_window(link, title)
            return {"frame": current_frame().number, "closed": title, "address": hex32(w.address)}

        return await run_task(task, 1000)

    @mcp.tool(name="type_text")
    async def type_text_tool(text: str, window: str | None = None) -> dict:
        """Types text on the Amiga keyboard, key by key, through the USA keymap ("\\n" = RETURN).

        window: the title of the window to type into; it is activated first (a click on its title bar)
        if it isn't the active one. Without it, the keys go to the active window.
        """
        def task(link, frame):
            if window is not None:
                yield from activate_window(link, window)
            yield from type_text(link, text)
            return {"frame": current_frame().number, "typed": len(text)}

        return await run_task(task, 200 + 6 * len(text))

    @mcp.tool()
    async def list_processes() -> dict:
        """Exec tasks and DOS processes now: name, type, state, and for CLIs (shells) their number and the
        command they are running (null at the prompt), and at_prompt: waiting for input. Read from Exec's task lists in RAM."""
        def run(link, frame):
            return {"frame": frame.number, "processes": [
                {"name": p.name, "type": p.type, "state": p.state, "address": hex32(p.address),
                 **({"cli": p.cli_number, "command": p.command, "at_prompt": p.at_prompt} if p.cli else {})}
                for p in tasks(Reader(frame))]}

        return await run_on_frame(run, ATTEMPTS)

    @mcp.tool()
    async def run_shell_command(command: str, window: str, timeout_frames: int = 3000) -> dict:
        """Runs a command in a shell (CLI) window and waits until it has finished, from the CLI's own state
        in RAM (it has a command loaded while running), not from the screen.

        command: the command line, without the final RETURN. window: the shell window's title, as
        list_windows gives it. timeout_frames: how long it may run (50 frames = 1 s; default 60 s).
        status "done": the command ran and the shell is back at its prompt; "ended": the shell itself
        went away (EndCLI).
        """
        def task(link, frame):
            start = frame.number
            proc, status = yield from run_command(link, window, command, timeout_frames)
            return {"frame": current_frame().number, "status": status, "frames": current_frame().number - start,
                    "cli": proc.cli_number, "process": proc.name, "command": proc.command}

        return await run_task(task, timeout_frames + 600 + 6 * len(command))
