#!/usr/bin/env python3
"""
drift-clock: 一个会漂移的终端 ASCII 时钟
时间不再精确，而是有点活的。
"""

import curses
import math
import time
import random
import os
import datetime
from pathlib import Path

LOG_FILE = Path.home() / ".drift_clock_log.txt"
CLOCK_RADIUS = 10
REFRESH_INTERVAL = 0.1  # seconds

# Color pair IDs
COLOR_CLOCK    = 1
COLOR_DRIFT    = 2   # yellow
COLOR_FAST     = 3   # green
COLOR_SLOW     = 4   # red
COLOR_DIM      = 5   # dim white
COLOR_SECOND   = 6   # cyan (drifting seconds)
COLOR_BORDER   = 7   # blue


def load_today_log():
    """Load today's drift log entries from the log file."""
    today = datetime.date.today().isoformat()
    entries = []
    cumulative = 0
    if LOG_FILE.exists():
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = line.split(",")
                if len(parts) >= 4 and parts[0] == today:
                    date_str, time_str, direction, cum_str = parts[0], parts[1], parts[2], parts[3]
                    try:
                        cumulative = int(cum_str)
                    except ValueError:
                        pass
                    entries.append({
                        "time": time_str,
                        "direction": direction,
                        "cumulative": int(cum_str),
                    })
    return entries, cumulative


def append_log(time_str: str, direction: str, cumulative: int):
    """Append a drift event to the log file."""
    today = datetime.date.today().isoformat()
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"{today},{time_str},{direction},{cumulative}\n")


def build_clock_grid(radius: int):
    """Build the empty circle grid, returns (grid, cx, cy)."""
    h = radius * 2 + 3
    w = radius * 4 + 5  # chars are roughly half as wide as tall
    grid = [[" "] * w for _ in range(h)]
    cx = w // 2
    cy = h // 2
    # Draw circle border
    for deg in range(360):
        rad = math.radians(deg)
        x = cx + round(radius * 2 * math.sin(rad))
        y = cy - round(radius * math.cos(rad))
        if 0 <= y < h and 0 <= x < w:
            grid[y][x] = "·"
    # Dial numbers: 12, 3, 6, 9
    marks = {12: (0, -1), 3: (1, 0), 6: (0, 1), 9: (-1, 0)}
    for num, (sx, sy) in marks.items():
        nx = cx + round((radius * 2 + 1) * sx)
        ny = cy + round((radius + 1) * sy)
        label = str(num)
        for i, ch in enumerate(label):
            px = nx - len(label) // 2 + i
            if 0 <= ny < h and 0 <= px < w:
                grid[ny][px] = ch
    return grid, cx, cy


def draw_hand(grid, cx, cy, angle_deg, length, char, scale_x=2.0):
    """Draw a clock hand using Bresenham-like stepping."""
    rad = math.radians(angle_deg - 90)
    ex = cx + round(length * scale_x * math.cos(rad))
    ey = cy + round(length * math.sin(rad))
    h = len(grid)
    w = len(grid[0])
    steps = max(abs(ex - cx), abs(ey - cy), 1) * 2
    for i in range(steps + 1):
        t = i / steps
        px = round(cx + t * (ex - cx))
        py = round(cy + t * (ey - cy))
        if 0 <= py < h and 0 <= px < w:
            if grid[py][px] in (" ", "·"):
                grid[py][px] = char
    # Mark endpoint distinctly for second hand
    if 0 <= ey < h and 0 <= ex < w:
        if char in ("·", "."):
            grid[ey][ex] = "o"


def clock_grid_with_hands(display_time: datetime.datetime, radius: int):
    """Build a complete clock grid with hands drawn."""
    grid, cx, cy = build_clock_grid(radius)

    total_secs = display_time.hour * 3600 + display_time.minute * 60 + display_time.second
    # Hour hand: 0..43200 → 360°
    hour_angle = (total_secs / 43200) * 360
    # Minute hand: 0..3600 → 360°
    min_angle = ((display_time.minute * 60 + display_time.second) / 3600) * 360
    # Second hand: 0..60 → 360°
    sec_angle = (display_time.second / 60) * 360

    draw_hand(grid, cx, cy, hour_angle,   round(radius * 0.55), "#")
    draw_hand(grid, cx, cy, min_angle,    round(radius * 0.85), "-")
    draw_hand(grid, cx, cy, sec_angle,    round(radius * 0.95), "·")

    # Center dot
    grid[cy][cx] = "+"

    return grid


class DriftClock:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.display_offset = 0       # cumulative drift from today's history
        self.drift_log, self.cumulative = load_today_log()
        self.display_offset = self.cumulative

        self.next_drift_at = time.time() + random.uniform(8, 20)
        self.drift_message = None
        self.drift_message_until = 0.0
        self.drifting_second = False   # True during drift message display

        self._setup_colors()
        curses.curs_set(0)
        self.stdscr.nodelay(True)
        self.stdscr.keypad(True)

    def _setup_colors(self):
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(COLOR_CLOCK,   curses.COLOR_WHITE,  -1)
        curses.init_pair(COLOR_DRIFT,   curses.COLOR_YELLOW, -1)
        curses.init_pair(COLOR_FAST,    curses.COLOR_GREEN,  -1)
        curses.init_pair(COLOR_SLOW,    curses.COLOR_RED,    -1)
        curses.init_pair(COLOR_DIM,     curses.COLOR_WHITE,  -1)
        curses.init_pair(COLOR_SECOND,  curses.COLOR_CYAN,   -1)
        curses.init_pair(COLOR_BORDER,  curses.COLOR_BLUE,   -1)

    def maybe_drift(self, now: float):
        """Check if it's time for a drift event."""
        if now < self.next_drift_at:
            return
        direction = random.choice([+1, -1])
        self.display_offset += direction
        self.cumulative = self.display_offset

        real_time = datetime.datetime.now()
        time_str = real_time.strftime("%H:%M:%S")
        if direction == -1:
            label = "秒针偷懒"
            msg = "秒针偷懒了一下  (-1s)"
        else:
            label = "秒针抢跑"
            msg = "秒针抢跑了一步  (+1s)"

        self.drift_log.append({
            "time": time_str,
            "direction": label,
            "cumulative": self.cumulative,
        })
        append_log(time_str, label, self.cumulative)

        self.drift_message = msg
        self.drift_message_until = now + 1.5
        self.drifting_second = True
        self.next_drift_at = now + random.uniform(8, 20)

    def run(self):
        while True:
            key = self.stdscr.getch()
            if key in (ord("q"), ord("Q")):
                break

            now = time.time()
            self.maybe_drift(now)

            if now > self.drift_message_until:
                self.drift_message = None
                self.drifting_second = False

            self.render(now)
            time.sleep(REFRESH_INTERVAL)

    def render(self, now: float):
        scr = self.stdscr
        scr.erase()
        max_y, max_x = scr.getmaxyx()

        if max_y < 30 or max_x < 80:
            msg = "终端太小啦，请调整到至少 80×30 再运行 :)"
            try:
                scr.addstr(max_y // 2, max(0, (max_x - len(msg)) // 2), msg)
            except curses.error:
                pass
            scr.refresh()
            return

        # Compute display time (real + offset)
        real_dt = datetime.datetime.now()
        display_dt = real_dt + datetime.timedelta(seconds=self.display_offset)

        # --- Clock grid ---
        radius = min(CLOCK_RADIUS, (max_y - 16) // 2, (max_x - 4) // 4)
        radius = max(4, radius)
        grid = clock_grid_with_hands(display_dt, radius)
        clock_h = len(grid)
        clock_w = len(grid[0]) if grid else 0
        clock_start_y = 1
        clock_start_x = max(0, (max_x - clock_w) // 2)

        for row_i, row in enumerate(grid):
            y = clock_start_y + row_i
            if y >= max_y - 1:
                break
            line = "".join(row)
            try:
                scr.addstr(y, clock_start_x, line, curses.color_pair(COLOR_CLOCK))
            except curses.error:
                pass

        # --- Digital time ---
        dtime_y = clock_start_y + clock_h + 1
        hh = display_dt.strftime("%H")
        mm = display_dt.strftime("%M")
        ss = display_dt.strftime("%S")
        drift_tag = "（漂移中）" if self.drift_message else ""

        dtime_str = f"{hh}:{mm}:"
        sec_color = curses.color_pair(COLOR_SECOND) | curses.A_BOLD if self.drifting_second else curses.color_pair(COLOR_CLOCK)
        drift_color = curses.color_pair(COLOR_DRIFT) | curses.A_BOLD

        total_len = len(dtime_str) + len(ss) + len(drift_tag)
        dx = max(0, (max_x - total_len) // 2)
        if dtime_y < max_y - 1:
            try:
                scr.addstr(dtime_y, dx, dtime_str, curses.color_pair(COLOR_CLOCK) | curses.A_BOLD)
                scr.addstr(dtime_y, dx + len(dtime_str), ss, sec_color)
                if drift_tag:
                    scr.addstr(dtime_y, dx + len(dtime_str) + len(ss), drift_tag, drift_color)
            except curses.error:
                pass

        # --- Drift message popup ---
        msg_y = dtime_y + 1
        if self.drift_message and msg_y < max_y - 1:
            mx = max(0, (max_x - len(self.drift_message)) // 2)
            try:
                scr.addstr(msg_y, mx, self.drift_message, curses.color_pair(COLOR_DRIFT) | curses.A_BOLD)
            except curses.error:
                pass

        # --- Drift log ---
        log_start_y = msg_y + 2
        header = "── 今日漂移记录 " + "─" * max(0, max_x - 18)
        if log_start_y < max_y - 3:
            try:
                scr.addstr(log_start_y, 0, header[:max_x - 1], curses.color_pair(COLOR_DIM) | curses.A_DIM)
            except curses.error:
                pass
            log_start_y += 1

        # Show last N entries that fit
        available_rows = max_y - log_start_y - 2
        visible_entries = self.drift_log[-available_rows:] if available_rows > 0 else []
        for i, entry in enumerate(visible_entries):
            ly = log_start_y + i
            if ly >= max_y - 2:
                break
            cum = entry["cumulative"]
            cum_str = f"+{cum}s" if cum >= 0 else f"{cum}s"
            direction = entry["direction"]
            entry_line = f"  {entry['time']}  {direction}  累计 {cum_str}"
            col = curses.color_pair(COLOR_FAST) if cum >= 0 else curses.color_pair(COLOR_SLOW)
            try:
                scr.addstr(ly, 0, entry_line[:max_x - 1], col)
            except curses.error:
                pass

        # --- Bottom status bar ---
        status_y = max_y - 2
        cum = self.cumulative
        cum_str = f"+{cum}s" if cum >= 0 else f"{cum}s"
        cum_label = f"今日累计漂移：{cum_str}"
        quit_hint = "  按 q 退出"
        status_line = cum_label + quit_hint
        cum_color = curses.color_pair(COLOR_FAST) if cum > 0 else (curses.color_pair(COLOR_SLOW) if cum < 0 else curses.color_pair(COLOR_CLOCK))
        if status_y < max_y:
            try:
                scr.addstr(status_y, 0, " " * (max_x - 1), curses.color_pair(COLOR_CLOCK))
                scr.addstr(status_y, 0, cum_label, cum_color | curses.A_BOLD)
                scr.addstr(status_y, len(cum_label), quit_hint, curses.color_pair(COLOR_DIM))
            except curses.error:
                pass

        scr.refresh()


def main(stdscr):
    clock = DriftClock(stdscr)
    clock.run()


if __name__ == "__main__":
    curses.wrapper(main)
