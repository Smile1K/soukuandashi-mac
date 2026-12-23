from __future__ import annotations
import queue
import re
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tkinter import (filedialog, messagebox, ttk)
from .clients import (Ali1688Client, VerificationRequired, parse_inputs, row_from_legacy)
from .config import (BRAND_BLACKLIST_FILE, EXPORT_DIR, ITEM_BLACKLIST_FILE, SETTINGS_FILE, CONFIG_DIR, TITLE_BLACKLIST_FILE, ensure_files, import_legacy_setsoft, load_lines, load_settings, save_lines, save_settings)
from .cookies import (extract_x5sec_cookie, load_cookie_json, merge_cookie_preserving_login)
from .exporter import (append_freight, append_image_search, export_freight, export_image_search, read_legacy_csv)
try:
    from .exporter import export_freight_xlsx, export_image_search_xlsx
except ImportError:
    export_freight_xlsx = None
    export_image_search_xlsx = None
from .filters import (evaluate_row, to_float, wash_row)
from .models import (ProductRow, RunOptions, timestamp_name)
ALI1688_LOGIN_URL = 'https://login.1688.com/member/signin.htm'
TABLE_COLUMN_WIDTHS = {'idx': 54, 'source_url': 190, 'source_title': 260, 'source_price': 70, 'source_sales': 76, 'source_image': 220, 'platform': 64, 'offer_url': 190, 'offer_title': 280, 'offer_price': 76, 'offer_sales': 78, 'offer_image': 220, 'price_diff': 78, 'multiple': 70, 'pickup_rate_48h': 96, 'similarity': 88, 'parse_freight': 70, 'parse_brand': 90, 'parse_item_no': 100, 'parse_seller_wangwang': 86, 'parse_delivery_hours': 82, 'parse_pickup_rate_24h': 96, 'parse_pickup_rate_48h': 96, 'parse_support_platforms': 190, 'parse_seven_day_return': 112, 'parse_category': 150, 'parse_min_order': 70, 'parse_trust_pass': 78, 'parse_result': 170, 'freight': 64, 'brand': 90, 'item_no': 100, 'seller_wangwang': 86, 'delivery_hours': 82, 'pickup_rate_24h': 96, 'pickup_rate_48h': 96, 'support_platforms': 190, 'seven_day_return': 112, 'category': 150, 'min_order': 70, 'trust_pass': 78, 'result': 170}
TABLE_NUMERIC_COLUMNS = {'idx', 'freight', 'multiple', 'min_order', 'price_diff', 'similarity', 'trust_pass', 'offer_price', 'offer_sales', 'source_price', 'source_sales', 'delivery_hours'}
TABLE_DISPLAY_LIMIT = 1200
LOG_DISPLAY_LIMIT = 2000
IS_MAC = sys.platform == 'darwin'
IS_WIN = sys.platform == 'win32'
UI_FONT = 'PingFang SC' if IS_MAC else 'Microsoft YaHei UI'
UI_FONT_SERIF = 'Songti SC' if IS_MAC else 'SimSun'

class RoundedButton(tk.Canvas):
    COLORS = {'primary': ('#2563eb', '#1d4ed8', '#ffffff'), 'success': ('#0f9f7a', '#0b8567', '#ffffff'), 'soft': ('#e8f1ff', '#dbeafe', '#1d4ed8'), 'danger': ('#ef4444', '#dc2626', '#ffffff')}
    def __init__(self, parent: 'tk.Widget', text: 'str', command=None, variant: 'str'='primary', width: 'int'=118, height: 'int'=34, radius: 'int'=15) -> 'None':
        super().__init__(parent, width=width, height=height, bg=self._parent_bg(parent), highlightthickness=0, bd=0)
        self.command = command
        self.text = text
        self.radius = radius
        self.width_px = width
        self.height_px = height
        self.base, self.hover, self.fg = self.COLORS.get(variant, self.COLORS['primary'])
        self._draw(self.base)
        self.configure(cursor='hand2')
        self.bind('<Enter>', (lambda _event: self._draw(self.hover)))
        self.bind('<Leave>', (lambda _event: self._draw(self.base)))
        self.bind('<Button-1>', self._click)

    @staticmethod
    def _parent_bg(parent: 'tk.Widget') -> 'str':
        try:
            return str(parent.cget('background'))
        except Exception:
            return '#f5f7fb'

    def _draw(self, color: 'str') -> 'None':
        self.delete('all')
        self._round_rect(1, 1, self.width_px - 1, self.height_px - 1, self.radius, fill=color, outline=color)
        self.create_text(self.width_px // 2, self.height_px // 2, text=self.text, fill=self.fg, font=(UI_FONT, 10, 'bold'))

    def _round_rect(self, x1: 'int', y1: 'int', x2: 'int', y2: 'int', radius: 'int', **kwargs: 'object') -> 'None':
        points = [x1 + radius, y1, x2 - radius, y1, x2, y1, x2, y1 + radius, x2, y2 - radius, x2, y2, x2 - radius, y2, x1 + radius, y2, x1, y2, x1, y2 - radius, x1, y1 + radius, x1, y1]
        self.create_polygon(points, smooth=True, splinesteps=18, **kwargs)

    def _click(self, _event: 'tk.Event') -> 'None':
        if self.command:
            self.command()

    def set_text(self, text: 'str') -> 'None':
        self.text = text
        self._draw(self.base)

    def set_command(self, command) -> 'None':
        self.command = command

    def set_variant(self, variant: 'str') -> 'None':
        self.base, self.hover, self.fg = self.COLORS.get(variant, self.COLORS['primary'])
        self._draw(self.base)


class RoundedNavButton(RoundedButton):
    def __init__(self, parent: 'tk.Widget', text: 'str', command=None, width: 'int'=134, height: 'int'=40) -> 'None':
        super().__init__(parent, text=text, command=command, variant='soft', width=width, height=height, radius=18)
        self.selected = False
        self.base = '#ffffff'
        self.hover = '#eef6ff'
        self.fg = '#334155'
        self._draw(self.base)

    def set_selected(self, selected: 'bool') -> 'None':
        self.selected = selected
        self.fg = '#1d4ed8' if selected else '#334155'
        if selected:
            self._draw('#dbeafe')
            return
        self._draw(self.base)

    def _draw(self, color: 'str') -> 'None':
        if getattr(self, 'selected', False):
            color = '#dbeafe'
        super()._draw(color)


class App(tk.Tk):
    def __init__(self) -> 'None':
        _set_windows_app_id()
        super().__init__()
        ensure_files()
        self.settings = load_settings()
        self.title('搜款大师')
        self.geometry('1330x722')
        self.minsize(1120, 660)
        self._set_window_icon()
        self._last_normal_geometry = str(self.settings.get('window_geometry') or '1330x722')
        self._restore_window_geometry()
        self.title_blacklist = load_lines(TITLE_BLACKLIST_FILE)
        self.brand_blacklist = load_lines(BRAND_BLACKLIST_FILE)
        self.item_blacklist = load_lines(ITEM_BLACKLIST_FILE)
        self.rows = []
        self.input_rows = []
        self.freight_rows = []
        self.wash_rows = []
        self.market_rows = []
        self.events = queue.Queue()
        self.worker = None
        self.stop_flag = threading.Event()
        self.verification_event = threading.Event()
        self.verification_event.set()
        self._vars = {}
        self._auto_save_after_id = None
        self._auto_save_traced_keys = set()
        self._suspend_auto_save = False
        self.export_dir_status_var = tk.StringVar(value=f'保存目录：{self._export_root()}')
        self.image_run_status_var = tk.StringVar(value='待开始')
        self._image_running = False
        self._image_total = 0
        self._image_done = 0
        self._pending_image_auto_parse_rows = []
        self.image_autosave_path = None
        self.image_merged_export_path = None
        self.image_merged_export_xlsx_path = None
        self.freight_autosave_path = None
        self.freight_autosave_xlsx_path = None
        self._event_drain_limit = 120
        self.freight_run_status_var = tk.StringVar(value='待开始')
        self._freight_running = False
        self._freight_paused = False
        self._freight_total = 0
        self._freight_done = 0
        self._activity_frames = ('', '·', '··', '···')
        self._activity_index = 0
        self._style()
        self._main()
        self.bind('<Configure>', self._remember_window_geometry)
        self.protocol('WM_DELETE_WINDOW', self._on_close)
        self.after(120, self._drain_events)
        self.after(1000, self._poll_login_cookie)
        self.after(250, self._tick_activity)

    def _set_window_icon(self) -> 'None':
        root = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
        ico = root / 'app_icon.ico'
        png = root / 'app_icon.png'
        try:
            if ico.exists():
                self.iconbitmap(default=str(ico))
        except Exception:
            pass
        try:
            if png.exists():
                self._window_icon = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._window_icon)
                return
        except Exception:
            pass

    def _restore_window_geometry(self) -> 'None':
        geometry = str(self.settings.get('window_geometry') or '').strip()
        if not geometry:
            return
        if not re.fullmatch('\\d+x\\d+(?:[+-]\\d+[+-]\\d+)?', geometry):
            return
        try:
            self.geometry(geometry)
            return
        except Exception:
            return

    def _remember_window_geometry(self, _event: 'tk.Event') -> 'None':
        try:
            if self.state() == 'normal':
                self._last_normal_geometry = self.winfo_geometry()
                return
        except Exception:
            pass

    def _on_close(self) -> 'None':
        self.stop_flag.set()
        self.verification_event.set()
        try:
            if self._auto_save_after_id is not None:
                self.after_cancel(self._auto_save_after_id)
                self._auto_save_after_id = None
            self._save_config_from_ui(silent=True, log_message=False)
            geometry = self._last_normal_geometry or self.winfo_geometry()
            if geometry:
                self.settings['window_geometry'] = geometry
                save_settings(self.settings)
        except Exception:
            pass
        self.destroy()

    def _style(self) -> 'None':
        self.configure(bg='#f5f7fb')
        self.option_add('*Text.Background', '#ffffff')
        self.option_add('*Text.Foreground', '#1f2937')
        self.option_add('*Text.BorderWidth', 1)
        self.option_add('*Text.Relief', 'solid')
        self.option_add('*Entry.Background', '#ffffff')
        self.option_add('*Entry.Relief', 'flat')
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('.', font=(UI_FONT, 10), background='#f5f7fb', foreground='#263241')
        style.configure('App.TFrame', background='#f5f7fb')
        style.configure('Panel.TFrame', background='#ffffff')
        style.configure('TFrame', background='#f5f7fb')
        style.configure('TLabel', background='#f5f7fb', foreground='#263241')
        style.configure('TCheckbutton', background='#f5f7fb', foreground='#263241')
        style.map('TCheckbutton', background=[('active', '#f5f7fb')])
        style.configure('TLabelframe', background='#ffffff', bordercolor='#dce3ed', relief='solid')
        style.configure('TLabelframe.Label', background='#ffffff', foreground='#334155', font=(UI_FONT, 10, 'bold'))
        style.configure('TEntry', fieldbackground='#ffffff', bordercolor='#cfd8e3', lightcolor='#cfd8e3', darkcolor='#cfd8e3', padding=(6, 4))
        style.configure('Green.TButton', foreground='white', background='#0f9f7a', borderwidth=0, focusthickness=0, padding=(14, 7), font=(UI_FONT, 10, 'bold'))
        style.map('Green.TButton', background=[('active', '#0b8567'), ('pressed', '#087458')], foreground=[('disabled', '#d7dee8')])
        style.configure('Blue.TButton', foreground='white', background='#2563eb', borderwidth=0, focusthickness=0, padding=(14, 7), font=(UI_FONT, 10, 'bold'))
        style.map('Blue.TButton', background=[('active', '#1d4ed8'), ('pressed', '#1e40af')], foreground=[('disabled', '#d7dee8')])
        style.configure('Title.TLabel', foreground='white', background='#0f9f7a', font=(UI_FONT, 10, 'bold'))
        style.configure('Hint.TLabel', foreground='#2563eb', background='#f5f7fb')
        style.configure('Warn.TLabel', foreground='#dc2626', background='#f5f7fb')
        style.configure('Treeview', rowheight=30, background='#ffffff', fieldbackground='#ffffff', foreground='#1f2937', bordercolor='#cfd8e3', lightcolor='#cfd8e3', darkcolor='#cfd8e3', borderwidth=1, relief='solid', font=(UI_FONT, 9))
        style.configure('Treeview.Heading', font=(UI_FONT, 9, 'bold'), background='#eef3f8', foreground='#334155', relief='solid', borderwidth=1, padding=(8, 7))
        style.map('Treeview', background=[('selected', '#dbeafe')], foreground=[('selected', '#111827')])
        style.layout('LeftNav.TNotebook.Tab', [])
        style.configure('LeftNav.TNotebook', tabmargins=0, background='#f5f7fb', borderwidth=0)

    def _login(self) -> 'None':
        self.login_frame = tk.Frame(self, bg='#ffffff')
        self.login_frame.pack(fill='both', expand=True)
        top = tk.Frame(self.login_frame, bg='#009966', height=8)
        top.pack(fill='x')
        top.pack_propagate(False)
        header = tk.Frame(self.login_frame, bg='#1f1f1f', height=28)
        header.pack(fill='x')
        header.pack_propagate(False)
        tk.Label(header, text='提示：如果浏览器页面空白，未能显示出登陆页面，请在页面空白处随意右击一下，或者滚动鼠标滑轮，即可显现出来', fg='#ff3b6b', bg='#1f1f1f', font=(UI_FONT_SERIF, 10)).pack(side='left', padx=4)
        tk.Label(header, text='【请登录 淘宝 或 1688 买家账号，不建议登录商家账号】', fg='#ff3b6b', bg='#1f1f1f', font=(UI_FONT_SERIF, 10, 'bold')).pack(side='right', padx=18)
        body = tk.Frame(self.login_frame, bg='#ffffff')
        body.pack(fill='both', expand=True)
        left = tk.Frame(body, bg='#edf5ff', width=535)
        left.pack(side='left', fill='both')
        left.pack_propagate(False)
        self._draw_qianniu_release(left)
        right = tk.Frame(body, bg='#ffffff')
        right.pack(side='left', fill='both', expand=True)
        tk.Label(right, text='关于千牛', bg='#ffffff', fg='#111111', font=(UI_FONT, 12)).pack(anchor='ne', padx=62, pady=(32, 28))
        title = tk.Frame(right, bg='#ffffff')
        title.pack(anchor='n', pady=(0, 28))
        tk.Label(title, text='欢迎登录', bg='#ffffff', fg='#303030', font=(UI_FONT, 22)).pack(side='left')
        tk.Label(title, text=' 做生意上千牛', bg='#ffffff', fg='#888888', font=(UI_FONT, 12)).pack(side='left', padx=(12, 0))
        card = tk.Frame(right, bg='#ffffff', highlightbackground='#eeeeee', highlightthickness=1, padx=44, pady=34)
        card.pack(anchor='n')
        tabs = tk.Frame(card, bg='#ffffff')
        tabs.pack(fill='x', pady=(0, 34))
        tk.Label(tabs, text='密码登录', bg='#ffffff', fg='#2f5fba', font=(UI_FONT, 12, 'underline')).pack(side='left')
        tk.Label(tabs, text='短信登录', bg='#ffffff', fg='#7d7d7d', font=(UI_FONT, 12)).pack(side='left', padx=24)
        tk.Label(tabs, text='扫码登录更便捷', bg='#eef5ff', fg='#3b75ff', font=(UI_FONT, 9)).pack(side='right')
        self._vars['account'] = tk.StringVar(value=str(self.settings.get('account') or ''))
        self._vars['password'] = tk.StringVar()
        self._vars['remember_password'] = tk.BooleanVar(value=bool(self.settings.get('remember_password', True)))
        tk.Entry(card, textvariable=self._vars['account'], width=38, relief='flat', bg='#f6f7fb', font=(UI_FONT, 11)).pack(fill='x', ipady=17)
        tk.Label(card, text='', bg='#ffffff').pack(pady=8)
        tk.Entry(card, textvariable=self._vars['password'], width=38, relief='flat', bg='#f6f7fb', show='*', font=(UI_FONT, 11)).pack(fill='x', ipady=17)
        links = tk.Frame(card, bg='#ffffff')
        links.pack(fill='x', pady=(8, 28))
        tk.Label(links, text='忘记密码', bg='#ffffff', fg='#666666', font=(UI_FONT, 9)).pack(side='left', padx=(14, 0))
        tk.Label(links, text='忘记账号', bg='#ffffff', fg='#666666', font=(UI_FONT, 9)).pack(side='left', padx=18)
        login_btn = tk.Button(card, text='登录', command=self._do_login, bg='#3d7cff', fg='#ffffff', activebackground='#2f6df0', relief='flat', font=(UI_FONT, 13))
        login_btn.pack(fill='x', ipady=14)
        tk.Label(card, text='0元开店   入驻天猫', bg='#ffffff', fg='#5874ff', font=(UI_FONT, 12)).pack(pady=(28, 0))

    def _draw_qianniu_release(self, parent: 'tk.Frame') -> 'None':
        tk.Label(parent, text='  千牛', bg='#edf5ff', fg='#202733', font=(UI_FONT, 24, 'bold')).pack(anchor='nw', padx=30, pady=(36, 0))
        hero = tk.Canvas(parent, bg='#edf5ff', highlightthickness=0)
        hero.pack(fill='both', expand=True)
        def draw(_event: 'tk.Event | None'=None) -> 'None':
            hero.delete('all')
            w, h = hero.winfo_width(), hero.winfo_height()
            hero.create_text(w / 2, 85, text='全新发布', fill='#111111', font=(UI_FONT, 24, 'bold'))
            hero.create_text(w / 2 + 112, 82, text='v9.0', fill='#ffffff', font=(UI_FONT, 13, 'bold'))
            hero.create_rectangle(w / 2 + 82, 62, w / 2 + 154, 104, fill='#4383ff', outline='', width=0)
            hero.create_text(w / 2, 132, text='回归核心经营链路 聚焦体验与服务升级', fill='#79808d', font=(UI_FONT, 12, 'bold'))
            hero.create_oval(18, 288, w - 62, h - 58, outline='#d8eafd', width=2)
            hero.create_polygon(110, 285, 312, 256, 346, 438, 142, 470, fill='#87e4f5', outline='#6bcfe8', width=3)
            hero.create_rectangle(218, 320, 380, 374, fill='#e7f9ff', outline='#b9e8f3', width=2)
            hero.create_rectangle(272, 395, 426, 560, fill='#3b76e8', outline='#2f64c9', width=3)
            hero.create_rectangle(234, 468, 342, 530, fill='#b8ddff', outline='#99c9f1', width=2)
            hero.create_text(160, 390, text='牛', fill='#ffffff', font=(UI_FONT, 38, 'bold'))
            hero.create_text(356, 450, text='NEW', fill='#ffffff', font=(UI_FONT, 18, 'bold'))
            for x, y in ((146, 560), (420, 548), (422, 286), (177, 214)):
                hero.create_polygon(x, y - 34, x - 16, y, x + 16, y, fill='#a9ecff', outline='')

        hero.bind('<Configure>', draw)

    def _draw_hero(self, canvas: 'tk.Canvas') -> 'None':
        def draw(_event: 'tk.Event | None'=None) -> 'None':
            canvas.delete('all')
            w, h = canvas.winfo_width(), canvas.winfo_height()
            canvas.create_polygon(0, h, 0, h * 0.68, w * 0.26, h, fill='#e8f3ff', outline='')
            canvas.create_line(w * 0.18, h * 0.72, w * 0.42, h * 0.48, w * 0.56, h * 0.58, w * 0.76, h * 0.33, fill='#6633ee', width=16, arrow='last')
            for x, y, r in ((0.15, 0.42, 34), (0.32, 0.59, 26), (0.52, 0.64, 32), (0.74, 0.68, 28), (0.9, 0.75, 22)):
                cx, cy = w * x, h * y
                canvas.create_oval(cx - r, cy - r, cx + r, cy + r, fill='#ffd85a', outline='#ff9900', width=3)
                canvas.create_line(cx - r * 0.78, cy, cx + r * 0.78, cy, fill='#e5a400', width=2)
            canvas.create_text(w * 0.1, h * 0.18, text='1688', font=(UI_FONT, 42, 'bold'), fill='#1677ff', anchor='w')
            canvas.create_text(w * 0.1, h * 0.3, text='搜款 / 过滤 / 导出', font=(UI_FONT, 22, 'bold'), fill='#1f2a44', anchor='w')

        canvas.bind('<Configure>', draw)

    def _do_login(self) -> 'None':
        self.settings['account'] = self._vars['account'].get()
        self.settings['remember_password'] = self._vars['remember_password'].get()
        save_settings(self.settings)
        self.login_frame.destroy()
        self._main()

    def _main(self) -> 'None':
        root = ttk.Frame(self, style='App.TFrame')
        root.pack(fill='both', expand=True)
        header = tk.Frame(root, bg='#102033', height=54)
        header.pack(fill='x')
        header.pack_propagate(False)
        tk.Label(header, text='搜款大师', fg='#ffffff', bg='#102033', font=(UI_FONT, 16, 'bold')).pack(side='left', padx=(22, 8))
        tk.Label(header, text='1688搜同款 / 数据解析 / 实时导出', fg='#a7b6c8', bg='#102033', font=(UI_FONT, 10)).pack(side='left')
        tk.Label(header, text='接口模式  ', fg='#dbeafe', bg='#102033', font=(UI_FONT, 10, 'bold')).pack(side='right', padx=(0, 18))
        body = ttk.Frame(root, style='App.TFrame')
        body.pack(fill='both', expand=True, padx=12, pady=12)
        nav = tk.Frame(body, width=154, bg='#ffffff', highlightbackground='#dce3ed', highlightthickness=1)
        nav.pack(side='left', fill='y', padx=(0, 12))
        nav.pack_propagate(False)
        tk.Label(nav, text='功能菜单', bg='#ffffff', fg='#64748b', font=(UI_FONT, 10, 'bold')).pack(anchor='w', padx=18, pady=(18, 6))
        self.nav_buttons = {}
        self.nav_buttons['login'] = self._nav_button(nav, '登陆账号', self._open_login_page)
        self.nav_buttons['search'] = self._nav_button(nav, '1688搜同款', (lambda: self._show_page('search')), fg='blue', bold=True)
        self.nav_buttons['parse'] = self._nav_button(nav, '1688解析', (lambda: self._show_page('parse')), fg='blue', bold=True)
        work = ttk.Frame(body, style='Panel.TFrame', padding=(12, 12, 12, 12))
        work.pack(side='left', fill='both', expand=True)
        self.tabs = ttk.Notebook(work, style='LeftNav.TNotebook')
        self.tabs.pack(fill='both', expand=True)
        self._tab_login_browser()
        self._tab_image()
        self._tab_data_analysis()
        self._page_indexes = {'login': 0, 'search': 1, 'parse': 2}
        self._show_page('search')
        self._footer(root)

    def _nav_button(self, parent: 'tk.Widget', text: 'str', command, fg: 'str'='black', bold: 'bool'=False) -> 'RoundedNavButton':
        button = RoundedNavButton(parent, text=text, command=command)
        button.pack(fill='x', padx=10, pady=(8, 2))
        return button

    def _rounded_button(self, parent: 'tk.Widget', text: 'str', command=None, variant: 'str'='primary', width: 'int'=118, height: 'int'=34) -> 'RoundedButton':
        return RoundedButton(parent, text=text, command=command, variant=variant, width=width, height=height)

    def _show_page(self, name: 'str') -> 'None':
        if not (hasattr(self, 'tabs') and hasattr(self, '_page_indexes')):
            return
        self.tabs.select(self._page_indexes[name])
        for key, button in getattr(self, 'nav_buttons', {}).items():
            if isinstance(button, RoundedNavButton):
                button.set_selected(key == name)

    def _open_login_page(self) -> 'None':
        self._show_page('login')
        self._open_login_url(ALI1688_LOGIN_URL)

    def _footer(self, parent: 'tk.Widget') -> 'None':
        footer = tk.Frame(parent, bg='#eef3f8', height=34)
        footer.pack(fill='x')
        footer.pack_propagate(False)
        _account_text = self.settings.get('account') or '-'
        tk.Label(footer, text=f'当前用户：{_account_text}', bg='#eef3f8', fg='#475569', font=(UI_FONT, 9)).pack(side='left', padx=22)
        tk.Label(footer, text='当前版本：v8.6', bg='#eef3f8', fg='#475569', font=(UI_FONT, 9)).pack(side='left', padx=34)
        tk.Label(footer, text='数据实时保存开启', bg='#eef3f8', fg='#0f766e', font=(UI_FONT, 9, 'bold')).pack(side='left', padx=34)
        tk.Label(footer, text='滑块验证会暂停并弹窗提醒', bg='#eef3f8', fg='#475569', font=(UI_FONT, 9)).pack(side='right', padx=24)

    def _open_account_login(self) -> 'None':
        self._open_login_url(ALI1688_LOGIN_URL)

    def _tab_login_browser(self) -> 'None':
        tab = ttk.Frame(self.tabs, style='Panel.TFrame')
        self.tabs.add(tab, text='登录')
        top = tk.Frame(tab, bg='#102033', height=36)
        top.pack(fill='x')
        top.pack_propagate(False)
        tk.Label(top, text='提示：这里打开 1688 登录页面，获取 Cookie 供【1688解析】使用，不是软件账号登录。', fg='#ff3b6b', bg='#102033', font=(UI_FONT, 10, 'bold')).pack(side='left', padx=14)
        body = ttk.Frame(tab, style='Panel.TFrame', padding=18)
        body.pack(fill='both', expand=True)
        browser_box = ttk.LabelFrame(body, text='内置浏览器登录')
        browser_box.pack(fill='both', expand=True)
        ttk.Label(browser_box, text='点击左侧【登陆账号】会直接打开内置浏览器的 1688 登录页面（Windows 为 WebView2，macOS 为 WKWebView），不启动谷歌浏览器。登录后 Cookie 会自动暂存。', style='Hint.TLabel').pack(anchor='w', padx=10, pady=(10, 6))
        actions = ttk.Frame(browser_box)
        actions.pack(anchor='w', padx=10, pady=8)
        self._rounded_button(actions, '重新打开1688登录', (lambda: self._open_login_url(ALI1688_LOGIN_URL)), 'success', 150).pack(side='left', padx=4)
        self._rounded_button(actions, '读取Cookie', self._load_webview_cookie, 'primary', 116).pack(side='left', padx=8)
        self.login_cookie_text = tk.Text(browser_box, height=5)
        self.login_cookie_text.pack(fill='x', padx=10, pady=(6, 10))
        self.login_cookie_text.insert('1.0', str(self.settings.get('x5sec') or ''))

    def _open_login_url(self, url: 'str', verification: 'bool'=False) -> 'None':
        try:
            url = _normalize_verification_url(getattr(self, '_last_verification_url', ''), url) if verification else _normalize_login_url(url)
            args = ['--verification', url] if verification else [url]
            python_exec = _windowless_python(sys.executable)
            command = [python_exec, '--login-browser', *args] if getattr(sys, 'frozen', False) else [python_exec, '-m', 'app.login_browser', *args]
            creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
            _close_existing_login_browsers(creationflags)
            popen_kwargs = {'stdout': subprocess.DEVNULL, 'stderr': subprocess.DEVNULL, 'creationflags': creationflags}
            if not getattr(sys, 'frozen', False):
                popen_kwargs['cwd'] = str(Path(__file__).resolve().parents[1])
            subprocess.Popen(command, **popen_kwargs)
            _mode_text = '滑块验证' if verification else '登录'
            self._log(f'已打开内置浏览器{_mode_text}窗口：{url}')
            return
        except Exception as exc:
            messagebox.showerror('内置浏览器启动失败', f'无法打开内置浏览器：\n{exc}')
            self._log(f'内置浏览器启动失败：{exc}')

    def _load_webview_cookie(self) -> 'None':
        self._load_cookie_from_webview_file(silent=False)

    def _load_cookie_from_webview_file(self, silent: 'bool'=False) -> 'bool':
        cookie_file = CONFIG_DIR / 'login_browser_cookie.txt'
        cookie_json = load_cookie_json(CONFIG_DIR / 'cookies.json')
        file_cookie = cookie_file.read_text(encoding='utf-8', errors='ignore').strip() if cookie_file.exists() else ''
        cookie = cookie_json or file_cookie
        if not cookie:
            if not silent:
                messagebox.showwarning('提示', '还没有读取到内置浏览器 Cookie，请先在内置浏览器里完成登录。')
            return False
        self.settings['cookie'] = merge_cookie_preserving_login(str(self.settings.get('cookie') or ''), cookie)
        x5sec_cookie = extract_x5sec_cookie(cookie)
        if x5sec_cookie:
            self.settings['x5sec'] = x5sec_cookie
            if 'x5sec' in self._vars:
                self._vars['x5sec'].set(x5sec_cookie)
        save_settings(self.settings)
        if hasattr(self, 'login_cookie_text'):
            self.login_cookie_text.delete('1.0', 'end')
            self.login_cookie_text.insert('1.0', str(self.settings.get('cookie') or ''))
        self._log('已读取内置浏览器 Cookie 到当前配置。')
        return True

    def _poll_login_cookie(self) -> 'None':
        cookie_file = CONFIG_DIR / 'login_browser_cookie.txt'
        last_mtime = getattr(self, '_login_cookie_mtime', 0)
        if cookie_file.exists():
            mtime = cookie_file.stat().st_mtime
            if mtime > last_mtime:
                self._login_cookie_mtime = mtime
                self._load_cookie_from_webview_file(silent=True)
        self.after(3000, self._poll_login_cookie)

    def _load_legacy_x5sec(self) -> 'None':
        legacy = Path('E:\\淘宝软件\\1688搜款\\1688搜款大师程序\\data\\setsoft.ini')
        if not legacy.exists():
            messagebox.showwarning('提示', '未找到原程序 data\\setsoft.ini。')
            return
        text = legacy.read_text(encoding='gbk', errors='ignore')
        match = re.search('编辑框_cookie暂放=(.+)', text)
        if not match:
            messagebox.showwarning('提示', '原程序配置里未找到 x5sec。')
            return
        value = match.group(1).strip()
        self.settings['x5sec'] = value
        save_settings(self.settings)
        if hasattr(self, 'login_cookie_text'):
            self.login_cookie_text.delete('1.0', 'end')
            self.login_cookie_text.insert('1.0', value)
        if 'x5sec' in self._vars:
            self._vars['x5sec'].set(value)
        self._log('已读取原程序 x5sec 到当前配置。')

    def _tab_image(self) -> 'None':
        tab = ttk.Frame(self.tabs, style='Panel.TFrame')
        self.tabs.add(tab, text='1688搜款')
        ttk.Label(tab, text='提示：以图搜货找同款功能暂时支持：淘宝、天猫，1688导入链接自动获取主图连接搜同款；商品链接 及 主图连接，导入格式商品链接—商品标题—价格—销量—主图链接', style='Hint.TLabel').pack(anchor='w')
        split = ttk.Frame(tab, style='Panel.TFrame')
        split.pack(fill='both', expand=True)
        left = ttk.Frame(split)
        left.pack(side='left', fill='both', expand=True)
        checks = ttk.Frame(left)
        checks.pack(fill='x')
        self._follow_list = tk.BooleanVar(value=True)
        ttk.Checkbutton(checks, text='跟随列表滚动显示', variable=self._follow_list).pack(side='left')
        self.image_table = self._table(left, ('idx', 'source_url', 'source_title', 'source_price', 'source_sales', 'source_image', 'platform', 'offer_url', 'offer_title', 'offer_price', 'offer_sales', 'offer_image', 'price_diff', 'multiple', 'pickup_rate_48h', 'similarity', 'result', 'parse_freight', 'parse_brand', 'parse_item_no', 'parse_seller_wangwang', 'parse_delivery_hours', 'parse_pickup_rate_24h', 'parse_pickup_rate_48h', 'parse_support_platforms', 'parse_seven_day_return', 'parse_category', 'parse_min_order', 'parse_trust_pass', 'parse_result'), ('序号', '原商品链接', '原标题', '原价', '原销量', '原主图链接', '平台', '1688链接', '1688标题', '1688代发价格', '1688销量', '1688主图链接', '价格差', '倍数', '48小时揽收率', '标题相似度', '运行结果', '解析运费', '解析品牌', '解析货号', '解析一件代发', '解析发货时间', '解析24小时揽收率', '解析48小时揽收率', '解析支持面单', '解析7天无理由退换', '解析类目', '解析起批量', '解析诚信通', '解析运行结果'), height=9)
        self.same_table = self._table(left, ('idx', 'source_url', 'source_title', 'source_price', 'source_sales', 'source_image', 'platform', 'result'), ('序号', '商品链接', '商品标题', '价格', '销量', '主图链接', '平台', '搜索结果'), height=5)
        self.image_table.bind('<Double-1>', (lambda _event: self._toggle(self.image_table, self.rows)))
        self._image_settings(left)

    def _image_settings(self, parent: 'tk.Widget') -> 'None':
        box = ttk.Frame(parent)
        box.pack(fill='x', pady=(4, 0))
        left = ttk.LabelFrame(box, text='设置栏')
        left.pack(side='left', fill='x', expand=True, padx=(0, 4))
        row1 = ttk.Frame(left)
        row1.pack(fill='x', pady=2)
        self._setting_inline(row1, 'pages', '提取', 4)
        ttk.Label(row1, text='页内，倍数在').pack(side='left', padx=(0, 2))
        self._setting_inline(row1, 'min_multiple', '', 5)
        ttk.Label(row1, text='-').pack(side='left')
        self._setting_inline(row1, 'max_multiple', '', 5)
        ttk.Label(row1, text='的').pack(side='left', padx=(0, 2))
        self._setting_inline(row1, 'extract_count', '', 4)
        ttk.Label(row1, text='个商品').pack(side='left')
        self._setting_inline(row1, 'min_sales', '保留1688销量在', 6)
        ttk.Label(row1, text='-').pack(side='left')
        self._setting_inline(row1, 'max_sales', '', 9)
        ttk.Label(row1, text='的商品').pack(side='left')
        row2 = ttk.Frame(left)
        row2.pack(fill='x', pady=2)
        self._setting_inline(row2, 'min_price', '保留1688价格在', 5)
        ttk.Label(row2, text='-').pack(side='left')
        self._setting_inline(row2, 'max_price', '', 7)
        ttk.Label(row2, text='的商品   价格差、倍数公式切换：').pack(side='left')
        ttk.Button(row2, text='切换公式', style='Green.TButton').pack(side='left')
        row3 = ttk.Frame(left)
        row3.pack(fill='x', pady=2)
        ttk.Label(row3, text='接口选择：').pack(side='left')
        self._setting_inline(row3, 'interface', '', 44)
        for text in ('对比图片相似度', '对比标题相似度', '对比标题相似度时只取原标题的前'):
            ttk.Checkbutton(row3, text=text).pack(side='left', padx=4)
        row4 = ttk.Frame(left)
        row4.pack(fill='x', pady=2)
        ttk.Checkbutton(row4, text='按48小时揽收率二次筛选', variable=self._bool_var('image_pickup_rate_filter', False)).pack(side='left')
        self._setting_inline(row4, 'image_min_pickup_rate_48h', '大于', 5)
        ttk.Label(row4, text='%').pack(side='left')
        ttk.Checkbutton(row4, text='搜完自动解析', variable=self._bool_var('image_auto_parse', True)).pack(side='left', padx=(14, 0))
        self._input_actions(box)

    def _input_actions(self, parent: 'tk.Widget') -> 'None':
        actions = ttk.LabelFrame(parent, text='批量搜索栏（自动保存符合要求的数据）')
        actions.pack(side='left', fill='y')
        top = ttk.Frame(actions)
        top.pack(fill='x', pady=2)
        self._rounded_button(top, '粘贴链接/图片URL', self._paste_image_inputs, 'primary', 154).pack(side='left', padx=2)
        self._rounded_button(top, '导入文件', self._import_image_inputs, 'soft', 96).pack(side='left', padx=6)
        self.image_start_button = self._rounded_button(top, '开始', self._toggle_image_search, 'success', 82)
        self.image_start_button.pack(side='left', padx=8)
        self.image_import_status_var = tk.StringVar(value='未导入商品链接')
        ttk.Label(actions, textvariable=self.image_import_status_var, style='Hint.TLabel').pack(anchor='w', padx=4)
        ttk.Label(actions, textvariable=self.image_run_status_var, style='Hint.TLabel').pack(anchor='w', padx=4)
        ttk.Label(actions, text='每行一条：淘宝链接[TAB]淘宝标题[TAB]淘宝价格[TAB]淘宝销量[TAB]淘宝主图链接；也支持只粘主图链接').pack(anchor='w', padx=4)
        self.image_input = tk.Text(actions, height=4, width=48)
        self.image_input.pack(fill='x', padx=4, pady=(0, 4))
        mid = ttk.Frame(actions)
        mid.pack(fill='x', pady=2)
        self._rounded_button(mid, '保存勾选数据', (lambda: self._export_image(True)), 'primary', 128).pack(side='left', padx=2)
        self._rounded_button(mid, '全不选', (lambda: self._select_rows(self.rows, self.image_table, False)), 'soft', 78).pack(side='left', padx=4)
        self._rounded_button(mid, '全选', (lambda: self._select_rows(self.rows, self.image_table, True)), 'soft', 70).pack(side='left', padx=4)
        self._rounded_button(mid, '结束', self._stop_work, 'danger', 76).pack(side='left', padx=8)
        save_row = ttk.Frame(actions)
        save_row.pack(fill='x', pady=5)
        self._rounded_button(save_row, '打开保存目录', self._open_export_dir, 'success', 152).pack(side='left', padx=2)
        self._rounded_button(save_row, '设置保存目录', self._choose_export_dir, 'soft', 152).pack(side='left', padx=6)
        ttk.Label(actions, textvariable=self.export_dir_status_var, style='Hint.TLabel', wraplength=520).pack(anchor='w', padx=4)

    def _tab_title_wash(self) -> 'None':
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text='1688链接反洗(标题找同款)')
        self.wash_table = self._table(tab, ('idx', 'source_title', 'source_url', 'source_price', 'source_sales', 'source_image', 'offer_title', 'offer_url', 'offer_price', 'offer_sales', 'offer_image', 'brand', 'price_diff', 'multiple', 'similarity', 'result'), ('序号', '原标题', '原链接', '原价格', '原销量', '原主图链接', '1688标题', '1688链接', '1688价格', '1688销量', '1688主图链接', '1688商家资质', '价格差(利润)', '倍数', '标题相似度', '图片相似度'), height=16)
        bottom = ttk.Frame(tab)
        bottom.pack(fill='both', expand=False, pady=(4, 0))
        paste = ttk.LabelFrame(bottom, text='复制中关键词点击粘贴按钮（关键词一行一个奥）')
        paste.pack(side='left', fill='both', expand=True, padx=(0, 6))
        self.wash_input = tk.Text(paste, height=6)
        self.wash_input.pack(fill='both', expand=True)
        ttk.Label(paste, text='功能介绍：导入淘宝或其他平台数据，实现用标题在1688平台搜索同款。\n导入数据格式：标题—链接—价格—销量—主图链接，或链接—标题—价格—销量—主图链接。', style='Hint.TLabel').pack(anchor='w')
        ops = ttk.LabelFrame(bottom, text='采集设置')
        ops.pack(side='left', fill='y')
        self._setting_inline(ops, 'pages', '翻页次数', 5)
        ttk.Checkbutton(ops, text='滚动显示').pack(anchor='w')
        ttk.Button(ops, text='开始', style='Green.TButton', command=self._start_wash).pack(side='left', padx=6, pady=8)
        ttk.Button(ops, text='结束', style='Green.TButton', command=self._stop_work).pack(side='left', padx=6, pady=8)
        ttk.Button(ops, text='粘贴导入数据', style='Blue.TButton', command=self._import_wash_csv).pack(fill='x', pady=2)
        ttk.Button(ops, text='导出全部数据', style='Green.TButton', command=self._export_wash).pack(fill='x', pady=2)
        ttk.Button(ops, text='打开保存目录', style='Green.TButton', command=self._open_export_dir).pack(fill='x', pady=2)
        ttk.Button(ops, text='设置保存目录', style='Green.TButton', command=self._choose_export_dir).pack(fill='x', pady=2)

    def _tab_market(self, name: 'str') -> 'None':
        tab = ttk.Frame(self.tabs)
        self.tabs.add(tab, text=f'模拟版-{name}信息查询')
        table = self._table(tab, ('idx', 'source_url', 'source_title', 'source_image', 'result'), ('序号', '商品链接', '标题', '主图链接', '运行结果'), height=20)
        if name == '抖音':
            self.douyin_table = table
        else:
            self.jd_table = table
        bar = ttk.Frame(tab)
        bar.pack(fill='x', pady=8)
        ttk.Button(bar, text='启动谷歌浏览器', style='Green.TButton').pack(side='left', padx=22)
        ttk.Button(bar, text='开始', style='Green.TButton', command=(lambda: self._log(f'{name}信息查询入口已保留。'))).pack(side='left', padx=8)
        ttk.Button(bar, text='结束', style='Green.TButton', command=self._stop_work).pack(side='left', padx=8)
        ttk.Button(bar, text='粘贴导入商品链接', style='Blue.TButton').pack(side='left', padx=28)
        self._setting_inline(bar, 'delay_seconds', '延迟时间', 5)
        ttk.Label(bar, text='秒，建议设置4到5秒').pack(side='left')
        ttk.Checkbutton(bar, text='开启验证提示音').pack(side='left', padx=24)
        ttk.Checkbutton(bar, text='跟随列表显示').pack(side='left', padx=8)
        ttk.Button(bar, text='打开保存目录', style='Green.TButton', command=self._open_export_dir).pack(side='left', padx=22)
        ttk.Button(bar, text='设置保存目录', style='Green.TButton', command=self._choose_export_dir).pack(side='left', padx=8)
        ttk.Button(bar, text='导出全部数据', style='Green.TButton').pack(side='left', padx=8)
        ttk.Button(bar, text='复制已查询到的商品信息', style='Green.TButton').pack(side='left', padx=8)
        ttk.Label(tab, text='列表内已经查询到数据的商品，再次点击开始按钮不会重复查询；需要再次查询请重新粘贴导入商品链接后点击开始。', style='Hint.TLabel').pack(anchor='w', padx=20)

    def _tab_data_analysis(self) -> 'None':
        tab = ttk.Frame(self.tabs, style='Panel.TFrame')
        self.tabs.add(tab, text='1688解析')
        ttk.Label(tab, text='1688运费价格、分析过滤', foreground='blue').pack(anchor='w', padx=8, pady=(4, 0))
        split = ttk.Frame(tab, style='Panel.TFrame')
        split.pack(fill='both', expand=True)
        left = ttk.Frame(split)
        right = ttk.Frame(split, width=255)
        split.columnconfigure(0, weight=1)
        split.columnconfigure(1, weight=0, minsize=255)
        split.rowconfigure(0, weight=1)
        left.grid(row=0, column=0, sticky='nsew')
        right.grid(row=0, column=1, sticky='ns', padx=(6, 0))
        right.grid_propagate(False)
        hint = '显示栏（复制中链接点击粘贴按钮（链接一行一个奥）商品链接格式：https://detail.1688.com/offer/637357810004.html）也可以将【1688搜同款】保存的表格内的全部数据直接复制粘贴进来，进行分析'
        ttk.Label(left, text=hint).pack(anchor='w', padx=4)
        self.freight_table = self._table(left, ('idx', 'offer_url', 'offer_title', 'offer_price', 'offer_sales', 'freight', 'brand', 'item_no', 'seller_wangwang', 'delivery_hours', 'pickup_rate_24h', 'pickup_rate_48h', 'support_platforms', 'seven_day_return', 'category', 'min_order', 'offer_image', 'trust_pass', 'result'), ('序号', '商品链接', '标题', '代发价', '销量', '运费', '品牌', '货号', '一件代发', '发货时间', '24小时揽收率', '48小时揽收率', '支持面单', '7天无理由退换', '类目', '起批量', '主图链接', '诚信通', '运行结果'), height=26)
        # macOS 的 ttk.Treeview 一次插入几千行 × 19 列容易崩溃/卡死，限制可见行数（数据仍全部保存在内存和导出文件）
        setattr(self.freight_table, '_display_limit', 600)
        self.freight_status_var = tk.StringVar(value='未导入链接')
        ttk.Label(left, textvariable=self.freight_status_var, style='Hint.TLabel').pack(anchor='w', pady=(0, 2))
        self.freight_input = tk.Text(left, height=5)
        self.freight_input.pack(fill='x', pady=(3, 0))
        self.freight_input.insert('1.0', '在这里粘贴1688商品链接，或点击右侧【粘贴导入链接】从剪贴板导入。')
        bottom = ttk.Frame(left)
        bottom.pack(fill='x', pady=(3, 0))
        ttk.Label(bottom, text='【1688数据分析】如遇滑块，请先到左侧【登陆账号】用内置浏览器登录，再回来继续解析。', style='Warn.TLabel').pack(anchor='w')
        ttk.Label(bottom, text='如用外部浏览器手动过滑块时，请先将浏览器全屏操作，然后再过滑块', style='Warn.TLabel').pack(anchor='w')
        x5 = ttk.Frame(bottom)
        x5.pack(fill='x', pady=(2, 0))
        ttk.Label(x5, text='x5sec参数栏').pack(side='left')
        self._setting_inline(x5, 'x5sec', '', 120)
        btn_row1 = ttk.Frame(right)
        btn_row1.pack(fill='x', pady=(28, 8))
        self.freight_start_button = self._rounded_button(btn_row1, '开始解析', self._toggle_freight_run, 'success', 104)
        self.freight_start_button.pack(side='left', padx=(0, 12))
        self._rounded_button(btn_row1, '粘贴导入链接', self._paste_freight_inputs, 'primary', 132).pack(side='left')
        btn_row2 = ttk.Frame(right)
        btn_row2.pack(fill='x', pady=(0, 8))
        self.freight_resume_button = self._rounded_button(btn_row2, '继续解析', self._resume_after_verification, 'danger', 104)
        self.freight_resume_button.pack(side='left', padx=(0, 12))
        self._rounded_button(btn_row2, '导出全部数据', (lambda: self._export_freight(False)), 'soft', 132).pack(side='left')
        self._rounded_button(btn_row2, '读取Cookie', self._load_webview_cookie, 'primary', 132).pack(side='left', padx=12)
        ttk.Label(right, textvariable=self.freight_run_status_var, style='Hint.TLabel').pack(anchor='w', pady=(0, 8))
        ttk.Label(right, text='软件执行过程中自动保存符合要求的数据\n如需全部保存，请点击【导出全部数据】按钮', style='Hint.TLabel').pack(anchor='w', pady=(4, 26))
        opts = ttk.Frame(right)
        opts.pack(fill='x', pady=(6, 0))
        top_opts = ttk.Frame(opts)
        top_opts.pack(fill='x', pady=2)
        self._analysis_entry(top_opts, '工作线程：', 'workers', 5)
        self._rounded_button(top_opts, '打开保存目录', self._open_export_dir, 'success', 126).pack(side='right')
        self._rounded_button(top_opts, '设置保存目录', self._choose_export_dir, 'soft', 126).pack(side='right', padx=6)
        ttk.Label(opts, textvariable=self.export_dir_status_var, style='Hint.TLabel', wraplength=360).pack(anchor='w')
        line_delay = ttk.Frame(opts)
        line_delay.pack(fill='x', pady=2)
        self._analysis_entry(line_delay, '48小时揽收率大于', 'min_pickup_rate_48h', 5, '%')
        ttk.Checkbutton(line_delay, text='跟随列表显示', variable=self._bool_var('follow_analysis_list', True)).pack(side='right')
        self._analysis_entry(opts, '保留发货时间≤', 'max_delivery_hours', 7, '小时')
        self._analysis_entry(opts, '保留运费(元)≤', 'max_freight', 7, '元')
        self._analysis_entry(opts, '起批量≤', 'min_order', 7, '最小设置数字为1')
        self._analysis_range_line(opts, '保留价格：', 'min_price', 'max_price')
        self._analysis_range_line(opts, '保留销量：', 'min_sales', 'max_sales')
        checks = ttk.Frame(opts)
        checks.pack(fill='x', pady=(12, 0))
        self._analysis_check(checks, 'filter_duplicate_links', '导入商品链接时过滤重复（勾选后导入速度将变慢）')
        self._analysis_check(checks, 'filter_title_blacklist', '过滤标题黑名单(文本内一行一个)', (lambda: self._show_blacklist('title')))
        self._analysis_check(checks, 'filter_brand_blacklist', '过滤品牌黑名单(文本内一行一个)', (lambda: self._show_blacklist('brand')))
        self._analysis_check(checks, 'filter_item_blacklist', '过滤货号黑名单(文本内一行一个)', (lambda: self._show_blacklist('item')))
        self._analysis_check(checks, 'filter_no_dropship', '过滤不支持一件代发商品')
        self._analysis_check(checks, 'filter_no_return', '过滤不支持七天无理由退换商品')
        self._analysis_check(checks, 'auto_category_save', '自动保存时，自动按一级类目名将商品归类保存')
        self._analysis_check(checks, 'voice_prompt', '出现滑块后 语音提示')
        self._set_freight_controls()

    def _analysis_entry(self, parent: 'tk.Widget', label: 'str', key: 'str', width: 'int', unit: 'str'='') -> 'None':
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=2)
        ttk.Label(row, text=label, width=13).pack(side='left')
        if key not in self._vars:
            self._vars[key] = tk.StringVar(value=str(self.settings.get(key, '')))
        ttk.Entry(row, textvariable=self._vars[key], width=width).pack(side='left')
        if unit:
            ttk.Label(row, text=unit).pack(side='left', padx=(6, 0))

    def _analysis_range_line(self, parent: 'tk.Widget', label: 'str', min_key: 'str', max_key: 'str') -> 'None':
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=2)
        ttk.Label(row, text=label, width=13).pack(side='left')
        for key, width in (min_key, 7), (max_key, 9):
            if key not in self._vars:
                self._vars[key] = tk.StringVar(value=str(self.settings.get(key, '')))
            ttk.Entry(row, textvariable=self._vars[key], width=width).pack(side='left')
            if key == min_key:
                ttk.Label(row, text='-').pack(side='left', padx=4)

    def _analysis_check(self, parent: 'tk.Widget', key: 'str', text: 'str', setting_command=None) -> 'None':
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=2)
        default_enabled = key in {'voice_prompt', 'filter_no_return', 'auto_category_save', 'filter_no_dropship', 'filter_duplicate_links'}
        ttk.Checkbutton(row, text=text, variable=self._bool_var(key, default_enabled)).pack(side='left')
        if setting_command:
            ttk.Button(row, text='设置', style='Green.TButton', width=4, command=setting_command).pack(side='right')

    def _toggle_freight_run(self) -> 'None':
        if self._freight_running:
            self._freight_paused = False
            self.freight_run_status_var.set('正在停止解析')
            self._set_freight_controls()
            self._stop_work()
            return
        self._start_freight()

    def _set_freight_controls(self) -> 'None':
        if hasattr(self, 'freight_start_button'):
            if self._freight_running:
                self.freight_start_button.set_text('停止解析')
                self.freight_start_button.set_variant('danger')
            else:
                self.freight_start_button.set_text('开始解析')
                self.freight_start_button.set_variant('success')
        if hasattr(self, 'freight_resume_button'):
            self.freight_resume_button.set_variant('primary' if self._freight_paused else 'soft')

    def _toggle_image_search(self) -> 'None':
        if self._image_running:
            self.image_run_status_var.set('正在停止搜索')
            self._set_image_controls()
            self._stop_work()
            return
        self._start_image_search()

    def _set_image_controls(self) -> 'None':
        if hasattr(self, 'image_start_button'):
            if self._image_running:
                self.image_start_button.set_text('停止')
                self.image_start_button.set_variant('danger')
                return
            self.image_start_button.set_text('开始')
            self.image_start_button.set_variant('success')

    def _tick_activity(self) -> 'None':
        if self._image_running or self._freight_running:
            self._activity_index = (self._activity_index + 1) % len(self._activity_frames)
            dots = self._activity_frames[self._activity_index]
        else:
            dots = ''
        if self._image_running:
            self.image_run_status_var.set(f'搜款中{dots}  已完成 {self._image_done}/{self._image_total}')
        if self._freight_running:
            state = '等待滑块' if self._freight_paused else '解析中'
            self.freight_run_status_var.set(f'{state}{dots}  已完成 {self._freight_done}/{self._freight_total}')
        self.after(250, self._tick_activity)

    def _tab_config(self) -> 'None':
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text='配置')
        top = ttk.Frame(tab)
        top.pack(fill='x')
        ttk.Button(top, text='导入原setsoft.ini', command=self._import_legacy_config).pack(side='left')
        ttk.Button(top, text='保存配置', style='Green.TButton', command=self._save_config_from_ui).pack(side='left', padx=8)
        ttk.Label(top, text=f'配置文件：{SETTINGS_FILE}').pack(side='left', padx=12)
        main = ttk.Frame(tab)
        main.pack(fill='both', expand=True, pady=8)
        left = ttk.LabelFrame(main, text='接口与Cookie')
        left.pack(side='left', fill='both', expand=True, padx=(0, 8))
        for key, label in (('interface', '接口选择'), ('filter_interface', '过滤接口'), ('image_search_endpoint', '搜图接口'), ('offer_detail_endpoint', '详情接口'), ('province', '过滤省'), ('city', '过滤市')):
            self._setting_line(left, key, label, 60)
        ttk.Label(left, text='Cookie').pack(anchor='w')
        self.cookie_text = tk.Text(left, height=8)
        self.cookie_text.pack(fill='both', expand=True)
        self.cookie_text.insert('1.0', str(self.settings.get('cookie') or ''))
        right = ttk.Frame(main)
        right.pack(side='left', fill='both', expand=True)
        self.title_blacklist_text = self._text_box(right, '标题黑名单', self.title_blacklist)
        self.brand_blacklist_text = self._text_box(right, '品牌黑名单', self.brand_blacklist)
        self.item_blacklist_text = self._text_box(right, '货号黑名单', self.item_blacklist)

    def _tab_log(self) -> 'None':
        tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(tab, text='日志')
        self.log_text = tk.Text(tab)
        self.log_text.pack(fill='both', expand=True)
        ttk.Button(tab, text='清空日志', command=(lambda: self.log_text.delete('1.0', 'end'))).pack(anchor='e', pady=6)

    def _table(self, parent: 'tk.Widget', columns: 'tuple[str, ...]', headings: 'tuple[str, ...]', height: 'int'=8) -> 'ttk.Treeview':
        outer = tk.Frame(parent, bg='#cfd8e3', highlightbackground='#cfd8e3', highlightthickness=1, bd=0)
        outer.pack(fill='both', expand=True, padx=2, pady=4)
        frame = ttk.Frame(outer, style='Panel.TFrame', padding=(1, 1, 1, 1))
        frame.pack(fill='both', expand=True)
        tree = ttk.Treeview(frame, columns=columns, show='headings', height=height)
        ybar = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        xbar = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        tree.grid(row=0, column=0, sticky='nsew')
        ybar.grid(row=0, column=1, sticky='ns')
        xbar.grid(row=1, column=0, sticky='ew')
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        tree.tag_configure('odd', background='#ffffff')
        tree.tag_configure('even', background='#f8fafc')
        tree.tag_configure('failed', background='#fff7ed', foreground='#9a3412')
        tree.tag_configure('summary', background='#eef6ff', foreground='#2563eb')
        for col, heading in zip(columns, headings):
            anchor = 'center' if col in TABLE_NUMERIC_COLUMNS else 'w'
            width = TABLE_COLUMN_WIDTHS.get(col, 108)
            tree.heading(col, text=heading, anchor=anchor)
            tree.column(col, width=width, minwidth=48, stretch=False, anchor=anchor)
        setattr(tree, '_outer_frame', outer)
        return tree

    def _entry(self, parent: 'tk.Widget', label: 'str', var: 'tk.Variable', width: 'int', **kwargs: 'object') -> 'None':
        ttk.Label(parent, text=label).pack(anchor='w')
        ttk.Entry(parent, textvariable=var, width=width, **kwargs).pack(fill='x', pady=(3, 10))

    def _setting_inline(self, parent: 'tk.Widget', key: 'str', label: 'str', width: 'int') -> 'None':
        if key not in self._vars:
            self._vars[key] = tk.StringVar(value=str(self.settings.get(key, '')))
        self._trace_setting_var(key)
        if label:
            ttk.Label(parent, text=label).pack(side='left', padx=(4, 2))
        ttk.Entry(parent, textvariable=self._vars[key], width=width).pack(side='left', padx=(0, 4))

    def _setting_line(self, parent: 'tk.Widget', key: 'str', label: 'str', width: 'int') -> 'None':
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=3)
        ttk.Label(row, text=label, width=10).pack(side='left')
        self._setting_inline(row, key, '', width)

    def _bool_var(self, key: 'str', default: 'bool'=False) -> 'tk.BooleanVar':
        var = self._vars.get(key)
        if isinstance(var, tk.BooleanVar):
            return var
        value = self.settings.get(key, default)
        if isinstance(value, str):
            value = value.lower() in {'1', 'on', 'yes', 'true', '是'}
        bool_var = tk.BooleanVar(value=bool(value))
        self._vars[key] = bool_var
        self._trace_setting_var(key)
        return bool_var

    def _trace_setting_var(self, key: 'str') -> 'None':
        if key in self._auto_save_traced_keys:
            return
        var = self._vars.get(key)
        if var is None:
            return
        self._auto_save_traced_keys.add(key)
        var.trace_add('write', (lambda *_args: self._schedule_settings_save()))

    def _schedule_settings_save(self) -> 'None':
        if self._suspend_auto_save:
            return
        if self._auto_save_after_id is not None:
            try:
                self.after_cancel(self._auto_save_after_id)
            except Exception:
                pass
        self._auto_save_after_id = self.after(800, self._auto_save_settings_from_ui)

    def _auto_save_settings_from_ui(self) -> 'None':
        self._auto_save_after_id = None
        self._save_config_from_ui(silent=True, log_message=False)

    def _blacklist_row(self, parent: 'tk.Widget', key: 'str', text: 'str', which: 'str') -> 'None':
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=1)
        ttk.Checkbutton(row, text=text, variable=self._bool_var(key, False)).pack(side='left')
        ttk.Button(row, text='设置', style='Green.TButton', command=(lambda: self._show_blacklist(which))).pack(side='right')

    def _show_blacklist(self, which: 'str') -> 'None':
        if which == 'title':
            title, lines, target = '标题黑名单', self.title_blacklist, TITLE_BLACKLIST_FILE
        elif which == 'brand':
            title, lines, target = '品牌黑名单', self.brand_blacklist, BRAND_BLACKLIST_FILE
        else:
            title, lines, target = '货号黑名单', self.item_blacklist, ITEM_BLACKLIST_FILE
        win = tk.Toplevel(self)
        win.title(title)
        win.geometry('420x520')
        text = tk.Text(win)
        text.pack(fill='both', expand=True, padx=8, pady=8)
        text.insert('1.0', '\n'.join(lines))
        def save() -> 'None':
            updated = _lines(text)
            save_lines(target, updated)
            if which == 'title':
                self.title_blacklist = updated
            elif which == 'brand':
                self.brand_blacklist = updated
            else:
                self.item_blacklist = updated
            win.destroy()

        ttk.Button(win, text='保存', style='Green.TButton', command=save).pack(anchor='e', padx=8, pady=(0, 8))

    def _text_box(self, parent: 'tk.Widget', title: 'str', lines: 'list[str]') -> 'tk.Text':
        box = ttk.LabelFrame(parent, text=title)
        box.pack(fill='both', expand=True, pady=(0, 8))
        text = tk.Text(box, height=9)
        text.pack(fill='both', expand=True)
        text.insert('1.0', '\n'.join(lines))
        return text

    def _paste_image_inputs(self) -> 'None':
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ''
        if text:
            self._run_text_buffer = text
            if hasattr(self, 'image_input'):
                self.image_input.delete('1.0', 'end')
                self.image_input.insert('1.0', text)
            self.input_rows = self._source_rows_from_text(text)
            self._refresh(self.same_table, self.input_rows)
            if hasattr(self, 'image_import_status_var'):
                self.image_import_status_var.set(f'已导入 {len(self.input_rows)} 条商品链接/图片URL')
            self._log(f'已从剪贴板导入 {len(self.input_rows)} 条链接/图片URL。')
            return
        self._import_image_inputs()

    def _paste_freight_inputs(self) -> 'None':
        try:
            text = self.clipboard_get()
        except tk.TclError:
            text = ''
        if text:
            urls = [url for url in _urls_from_text(text) if '1688.com' in url.lower()]
            if not urls:
                self.freight_input.delete('1.0', 'end')
                self.freight_input.insert('1.0', text)
                self.freight_input.focus_set()
                if hasattr(self, 'freight_status_var'):
                    self.freight_status_var.set('已粘贴剪贴板内容，但未识别到 1688 商品链接')
                messagebox.showwarning('提示', '剪贴板内容已显示到输入框，但没有识别到 1688 商品链接。')
                self._log('剪贴板内容已显示到 1688解析 输入框，但没有识别到 1688 商品链接。')
                return
            text = '\n'.join(dict.fromkeys(urls))
            self.freight_input.delete('1.0', 'end')
            self.freight_input.insert('1.0', text)
            self.freight_input.focus_set()
            unique_urls = list(dict.fromkeys(urls))
            count = len(unique_urls)
            self._prepare_freight_rows(unique_urls)
            if hasattr(self, 'freight_status_var'):
                self.freight_status_var.set(f'已导入 {count} 条 1688 商品链接')
            self._log(f'已从剪贴板导入 {count} 条1688商品链接。')
            messagebox.showinfo('导入完成', f'已从剪贴板导入 {count} 条1688商品链接。')
            return
        self._import_freight_inputs()

    def _prepare_freight_rows(self, inputs: 'list[str]') -> 'None':
        self.freight_rows = [ProductRow(offer_url=url, result='待解析', checked=True) for url in inputs]
        self._freight_total = len(self.freight_rows)
        self._freight_done = 0
        self._refresh(self.freight_table, self.freight_rows)

    def _start_image_search(self) -> 'None':
        if self.worker and self.worker.is_alive():
            self._log('已有以图找同款任务正在运行，请先点【停止搜索】或等当前任务完成。')
            messagebox.showinfo('提示', '已有任务正在运行，请先停止或等待完成。')
            return
        self._load_cookie_from_webview_file(silent=True)
        self._save_config_from_ui(silent=True)
        if hasattr(self, 'image_input'):
            source = self.image_input.get('1.0', 'end')
        else:
            source = getattr(self, '_run_text_buffer', '')
        rows = self._source_rows_from_text(source)
        if not rows:
            path = filedialog.askopenfilename(filetypes=[('Text or CSV', '*.txt;*.csv'), ('All', '*.*')])
            if path:
                rows = self._source_rows_from_text(Path(path).read_text(encoding='utf-8', errors='ignore'))
        if not rows:
            messagebox.showwarning('提示', '请先粘贴或导入商品链接/主图链接。')
            return
        self.input_rows = rows
        self._refresh(self.same_table, self.input_rows)
        self.rows = []
        self._refresh(self.image_table, self.rows)
        self._image_total = len(self.input_rows)
        self._image_done = 0
        self._image_running = True
        self.image_run_status_var.set(f'搜款中  已完成 0/{self._image_total}')
        self._set_image_controls()
        self.image_merged_export_path = None
        self.image_merged_export_xlsx_path = None
        self.freight_autosave_path = None
        self.freight_autosave_xlsx_path = None
        self.image_autosave_path = self._new_export_path('以图找同款', timestamp_name('符合要求数据'))
        export_image_search(self.image_autosave_path, [])
        self._log(f'本次任务将实时保存符合要求数据到：{self.image_autosave_path}')
        self._run_worker('以图找同款', self._worker_image, self.input_rows)

    def _worker_image(self, inputs: 'list[ProductRow]') -> 'None':
        options = self._run_options()
        options.filter_no_return = False
        options.filter_no_dropship = False
        pickup_filter_enabled = _as_bool(self.settings.get('image_pickup_rate_filter', False))
        min_pickup_rate_48h = to_float(self.settings.get('image_min_pickup_rate_48h'), 0)
        options.min_pickup_rate_48h = 0
        requested_workers = max(1, int(options.workers or 1))
        worker_limit = 1 if pickup_filter_enabled and min_pickup_rate_48h > 0 else 4
        worker_count = max(1, min(requested_workers, worker_limit, len(inputs) or 1))
        self._thread_log(f'以图找同款使用 {worker_count} 个线程。')
        def process(source: 'ProductRow') -> 'None':
            client = None
            try:
                if self.stop_flag.is_set():
                    if client is not None:
                        client.close()
                        _sleep_between_image_requests(options.delay_seconds)
                    self.events.put(('image_progress', 1))
                    return
                client = Ali1688Client(dict(self.settings), self._thread_log)
                self._thread_log(f'处理：{source.source_url}')
                if 'detail.1688.com' in source.source_url:
                    row = client.fetch_1688_offer_with_retry(source.source_url)
                    row.source_url = source.source_url
                    row.source_title = source.source_title
                    row.source_price = source.source_price
                    row.source_sales = source.source_sales
                    row.source_image = source.source_image
                    row.platform = source.platform
                    Ali1688Client._fill_price_math(row)
                    evaluate_row(row, options, self.title_blacklist, self.brand_blacklist, self.item_blacklist)
                    if not row.checked:
                        self._thread_log(f'{source.source_url}：{row.result}')
                        if client is not None:
                            client.close()
                            _sleep_between_image_requests(options.delay_seconds)
                        self.events.put(('image_progress', 1))
                        return
                    if pickup_filter_enabled and min_pickup_rate_48h > 0:
                        client._enrich_offer_consign_info(row)
                        pickup_rate = to_float(row.pickup_rate_48h, 0)
                        if not str(row.pickup_rate_48h or '').strip():
                            reason = row.consign_info_status or '未取到48小时揽收率'
                            self._thread_log(f'{source.source_url}：{reason}，已跳过')
                            if client is not None:
                                client.close()
                                _sleep_between_image_requests(options.delay_seconds)
                            self.events.put(('image_progress', 1))
                            return
                        if pickup_rate < min_pickup_rate_48h:
                            self._thread_log(f'{source.source_url}：48小时揽收率 {row.pickup_rate_48h} 低于 {min_pickup_rate_48h}%')
                            if client is not None:
                                client.close()
                                _sleep_between_image_requests(options.delay_seconds)
                            self.events.put(('image_progress', 1))
                            return
                    self.events.put(('image_row', row))
                    if client is not None:
                        client.close()
                        _sleep_between_image_requests(options.delay_seconds)
                    self.events.put(('image_progress', 1))
                    return
                original_source_url = source.source_url
                for _verify_attempt in range(3):
                    try:
                        if not source.source_image and not _looks_image(source.source_url):
                            source = client.resolve_source(source.source_url)
                    except VerificationRequired as exc:
                        if not self._pause_for_verification_blocking(exc.url or original_source_url, str(exc)):
                            pass
                        continue
                    break
                image = source.source_image or (source.source_url if _looks_image(source.source_url) else '')
                if not image:
                    if not source.result or not source.result.startswith('未取到'):
                        source.result = '未取到主图，无法搜同款'
                    self._thread_log(f'{source.source_url}：{source.result}')
                    if client is not None:
                        client.close()
                        _sleep_between_image_requests(options.delay_seconds)
                    self.events.put(('image_progress', 1))
                    return
                found = client.search_by_image(source.source_url, image)
                if not found:
                    source.result = '接口未返回同款，可能被1688临时限流'
                    self._thread_log(f'{source.source_url}：{source.result}')
                    if client is not None:
                        client.close()
                        _sleep_between_image_requests(options.delay_seconds)
                    self.events.put(('image_progress', 1))
                    return
                qualified_count = 0
                rejected_reasons = []
                for row in found:
                    row.source_title = row.source_title or source.source_title
                    row.source_price = row.source_price or source.source_price
                    row.source_sales = row.source_sales or source.source_sales
                    row.source_image = row.source_image or source.source_image
                    row.platform = source.platform or row.platform
                    client.ensure_offer_main_image(row)
                    Ali1688Client._fill_price_math(row)
                    evaluate_row(row, options, self.title_blacklist, self.brand_blacklist, self.item_blacklist)
                    if not row.checked:
                        rejected_reasons.append(row.result)
                        continue
                    if pickup_filter_enabled and min_pickup_rate_48h > 0:
                        client._enrich_offer_consign_info(row)
                        pickup_rate_text = str(row.pickup_rate_48h or '').strip()
                        pickup_rate = to_float(row.pickup_rate_48h, 0)
                        if not pickup_rate_text:
                            rejected_reasons.append(row.consign_info_status or '未取到48小时揽收率')
                            continue
                        if pickup_rate < min_pickup_rate_48h:
                            rejected_reasons.append(f'48小时揽收率低于{min_pickup_rate_48h}%')
                            continue
                    self.events.put(('image_row', row))
                    qualified_count += 1
                    if qualified_count >= options.extract_count:
                        break
                if qualified_count == 0:
                    unique_reasons = list(dict.fromkeys(rejected_reasons))
                    if unique_reasons:
                        _reasons_text = '；'.join(unique_reasons[:3])
                        source.result = f'未找到符合条件商品：{_reasons_text}'
                    else:
                        source.result = '未找到符合条件商品'
                    self._thread_log(f'{source.source_url}：{source.result}')
            except Exception as exc:
                source.result = f'处理失败：{exc}'
                self._thread_log(source.result)
            if client is not None:
                client.close()
                _sleep_between_image_requests(options.delay_seconds)
            self.events.put(('image_progress', 1))

        executor = ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix='image-search')
        try:
            futures = [executor.submit(process, source) for source in inputs]
            for future in as_completed(futures):
                if self.stop_flag.is_set():
                    break
                try:
                    future.result()
                except Exception as exc:
                    self._thread_log(f'线程处理失败：{exc}')
                    continue
        finally:
            stopped = self.stop_flag.is_set()
            executor.shutdown(wait=not stopped, cancel_futures=stopped)
        self._thread_log('以图找同款任务完成。')
        self.events.put(('image_done', {'total': len(inputs), 'stopped': self.stop_flag.is_set()}))

    def _start_freight(self) -> 'None':
        self._load_cookie_from_webview_file(silent=True)
        self._save_config_from_ui(silent=True)
        inputs = [url for url in _urls_from_text(self.freight_input.get('1.0', 'end')) if '1688.com' in url.lower()]
        if _as_bool(self.settings.get('filter_duplicate_links', True)):
            inputs = list(dict.fromkeys(inputs))
        if hasattr(self, 'freight_status_var'):
            self.freight_status_var.set(f'准备解析 {len(inputs)} 条 1688 商品链接')
        if not inputs:
            messagebox.showwarning('提示', '请先输入或导入1688商品链接。')
            return
        self._prepare_freight_rows(inputs)
        self.freight_autosave_path = self._new_export_path('1688', '运费价格解析', timestamp_name('符合要求数据'))
        self.freight_autosave_xlsx_path = self.freight_autosave_path.with_suffix('.xlsx')
        export_freight(self.freight_autosave_path, [])
        self._log(f'本次任务将实时保存符合要求数据到：{self.freight_autosave_path}（完成后同步生成 xlsx）')
        self._freight_running = True
        self._freight_paused = False
        self._set_freight_controls()
        self._run_worker('运费价格解析', self._worker_freight, inputs)

    def _start_auto_parse_after_image(self, rows: 'list[ProductRow]') -> 'None':
        targets = [row for row in rows if row.offer_url.strip()]
        if not targets:
            self._log('搜同款自动解析已跳过：没有可解析的1688链接。')
            return
        if self.worker and self.worker.is_alive() and getattr(self.worker, 'name', '') != '以图找同款':
            self._pending_image_auto_parse_rows = list(targets)
            self._log('搜同款自动解析已排队，等待当前解析任务完成。')
            return
        if self.worker and self.worker.is_alive() and getattr(self.worker, 'name', '') == '以图找同款':
            self.worker.join(timeout=5)
            self.worker = None
        self._prepare_freight_rows([row.offer_url for row in targets])
        if hasattr(self, 'freight_status_var'):
            self.freight_status_var.set(f'已从搜同款自动导入 {len(targets)} 条 1688 商品链接')
        self.freight_autosave_path = self._new_export_path('1688', '运费价格解析', timestamp_name('搜同款自动解析符合要求数据'))
        self.freight_autosave_xlsx_path = self.freight_autosave_path.with_suffix('.xlsx')
        export_freight(self.freight_autosave_path, [])
        self._log(f'搜同款自动解析将实时保存符合要求数据到：{self.freight_autosave_path}（完成后同步生成 xlsx）')
        self.image_merged_export_path = self._new_export_path('以图找同款', timestamp_name('搜同款自动解析合并数据'))
        self.image_merged_export_xlsx_path = self.image_merged_export_path.with_suffix('.xlsx')
        export_image_search(self.image_merged_export_path, self.rows)
        self._log(f'搜同款自动解析合并文件已创建：{self.image_merged_export_path}')
        self._freight_running = True
        self._freight_paused = False
        self._freight_total = len(targets)
        self._freight_done = 0
        self._set_freight_controls()
        self._run_worker('搜同款自动解析', self._worker_image_auto_parse, targets)

    def _worker_image_auto_parse(self, rows: 'list[ProductRow]') -> 'None':
        options = self._run_options()
        total = len(rows)
        completed = 0
        qualified_count = 0
        requested_workers = max(1, int(options.workers or 1))
        worker_count = max(1, min(requested_workers, len(rows) or 1))
        self._thread_log(f'搜同款自动解析使用 {worker_count} 个线程。')
        def process(item: 'ProductRow') -> 'ProductRow | None':
            client = Ali1688Client(self.settings, self._thread_log)
            try:
                while True:
                    if not self.stop_flag.is_set():
                        self.verification_event.wait()
                        client.close()
                        return client.fetch_1688_offer_with_retry(item.offer_url)
                    client.close()
                    return
            except VerificationRequired as exc:
                self.events.put(('verification_required', {'url': exc.url or item.offer_url, 'message': str(exc), 'source': 'freight'}))
                self.verification_event.clear()
                while not (self.stop_flag.is_set() or self.verification_event.wait(1) or self.verification_event.wait(1)):
                    pass
                client.settings = self.settings
            except RuntimeError as exc:
                client.close()
                return ProductRow(offer_url=item.offer_url, result=str(exc), checked=False)
            finally:
                client.close()

        executor = ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix='image-auto-parse')
        try:
            futures = {executor.submit(process, item): (index, item) for index, item in enumerate(rows)}
            for future in as_completed(futures):
                if self.stop_flag.is_set():
                    break
                index, item = futures[future]
                try:
                    parsed = future.result()
                except Exception as exc:
                    parsed = ProductRow(offer_url=item.offer_url, result=f'自动解析失败：{exc}', checked=False)
                if parsed is None:
                    continue
                evaluate_row(parsed, options, self.title_blacklist, self.brand_blacklist, self.item_blacklist)
                if parsed.consign_info_status:
                    parsed.result = f'{parsed.result}；{parsed.consign_info_status}' if parsed.result else parsed.consign_info_status
                self._apply_image_parse_result(item, parsed)
                if parsed.checked:
                    qualified_count += 1
                if index < len(self.freight_rows):
                    self.freight_rows[index] = parsed
                    self.events.put(('freight_row', {'index': index, 'row': parsed}))
                try:
                    image_index = self.rows.index(item)
                except ValueError:
                    image_index = index
                self.events.put(('image_parse_row', {'index': image_index, 'row': item}))
                completed += 1
                self._freight_done = completed
                _sleep_between_image_requests(options.delay_seconds)
        finally:
            stopped = self.stop_flag.is_set()
            executor.shutdown(wait=not stopped, cancel_futures=stopped)
        self._thread_log(f'搜同款自动解析完成。共解析 {completed}/{total} 条。')
        self.events.put(('image_parse_done', {'total': total, 'completed': completed}))
        self.events.put(('freight_done', {'total': total, 'qualified': qualified_count, 'filtered': total - qualified_count, 'stopped': self.stop_flag.is_set()}))

    @staticmethod
    def _apply_image_parse_result(target: 'ProductRow', parsed: 'ProductRow') -> 'None':
        target.parse_freight = parsed.freight
        target.parse_brand = parsed.brand
        target.parse_item_no = parsed.item_no
        target.parse_seller_wangwang = parsed.seller_wangwang
        target.parse_delivery_hours = parsed.delivery_hours
        target.parse_pickup_rate_24h = parsed.pickup_rate_24h
        target.parse_pickup_rate_48h = parsed.pickup_rate_48h
        target.parse_support_platforms = parsed.support_platforms
        target.parse_seven_day_return = parsed.seven_day_return
        target.parse_category = parsed.category
        target.parse_min_order = parsed.min_order
        target.parse_trust_pass = parsed.trust_pass
        target.parse_result = parsed.result

    def _worker_freight(self, inputs: 'list[str]') -> 'None':
        options = self._run_options()
        total_count = 0
        qualified_count = 0
        filtered_count = 0
        worker_count = max(1, min(int(options.workers or 1), 8, len(inputs) or 1))
        self._thread_log(f'1688解析使用 {worker_count} 个线程。')
        def process(url: 'str') -> 'ProductRow | None':
            client = Ali1688Client(self.settings, self._thread_log)
            try:
                while True:
                    if not self.stop_flag.is_set():
                        self.verification_event.wait()
                        client.close()
                        return client.fetch_1688_offer_with_retry(url)
                    client.close()
                    return
            except VerificationRequired as exc:
                self.events.put(('verification_required', {'url': exc.url or url, 'message': str(exc), 'source': 'freight'}))
                self.verification_event.clear()
                while not (self.stop_flag.is_set() or self.verification_event.wait(1) or self.verification_event.wait(1)):
                    pass
                client.settings = self.settings
            except RuntimeError as exc:
                client.close()
                return ProductRow(offer_url=url, result=str(exc), checked=False)
            finally:
                client.close()

        executor = ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix='freight-parse')
        try:
            futures = {executor.submit(process, url): (index, url) for index, url in enumerate(inputs)}
            for future in as_completed(futures):
                if self.stop_flag.is_set():
                    break
                index, url = futures[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = ProductRow(offer_url=url, result=f'处理失败：{exc}', checked=False)
                if row is None:
                    continue
                evaluate_row(row, options, self.title_blacklist, self.brand_blacklist, self.item_blacklist)
                if row.consign_info_status:
                    row.result = f'{row.result}；{row.consign_info_status}' if row.result else row.consign_info_status
                total_count += 1
                self._freight_done = total_count
                if row.checked:
                    qualified_count += 1
                else:
                    filtered_count += 1
                    self._thread_log(f'已过滤：{url}，原因：{row.result}')
                self.events.put(('freight_row', {'index': index, 'row': row}))
                _sleep_between_image_requests(options.delay_seconds)
                continue
        finally:
            stopped = self.stop_flag.is_set()
            executor.shutdown(wait=not stopped, cancel_futures=stopped)
        self._thread_log(f'运费价格解析任务完成。共解析 {total_count} 条，符合 {qualified_count} 条，过滤 {filtered_count} 条。')
        self.events.put(('freight_done', {'total': total_count, 'qualified': qualified_count, 'filtered': filtered_count, 'stopped': self.stop_flag.is_set()}))

    def _start_wash(self) -> 'None':
        self._save_config_from_ui(silent=True)
        for row in self.wash_rows:
            wash_row(row, self.settings)
        self._refresh(self.wash_table, self.wash_rows)
        self._log('1688链接反洗完成。')

    def _run_worker(self, name: 'str', target, *args: 'object') -> 'None':
        if self.worker and self.worker.is_alive():
            messagebox.showinfo('提示', '已有任务正在运行。')
            return
        self.stop_flag.clear()
        self.verification_event.set()
        self.worker = threading.Thread(target=target, args=args, name=name, daemon=True)
        self.worker.start()
        self._log(f'任务启动：{name}')

    def _stop_work(self) -> 'None':
        self.stop_flag.set()
        self.verification_event.set()
        if self._image_running:
            self.image_run_status_var.set('正在停止搜索')
            self._set_image_controls()
        self._log('已请求停止任务。')

    def _resume_after_verification(self) -> 'None':
        self._load_cookie_from_webview_file(silent=True)
        self._freight_paused = False
        self._set_freight_controls()
        self.verification_event.set()
        self._log('已手动继续采集。')

    def _pause_for_verification_blocking(self, url: 'str', message: 'str') -> 'bool':
        self.events.put(('verification_required', {'url': url, 'message': message}))
        self.verification_event.clear()
        while not self.stop_flag.is_set():
            if self.verification_event.wait(1):
                return True
        return False

    def _drain_events(self) -> 'None':
        image_changed = False
        freight_changed = False
        freight_follow_index = None
        processed_events = 0
        try:
            while True:
                if processed_events >= self._event_drain_limit:
                    break
                kind, payload = self.events.get_nowait()
                processed_events += 1
                if kind == 'log':
                    self._log(str(payload))
                elif kind == 'image_row':
                    row = payload
                    if isinstance(row, ProductRow) and row.checked:
                        self.rows.append(row)
                        if self.image_autosave_path:
                            append_image_search(self.image_autosave_path, [row])
                        image_changed = True
                elif kind == 'image_progress':
                    self._image_done = min(self._image_total, self._image_done + int(payload or 0))
                elif kind == 'image_done':
                    self._image_running = False
                    self._set_image_controls()
                    summary = payload if isinstance(payload, dict) else {}
                    stopped = bool(summary.get('stopped'))
                    qualified = sum((1 for row in self.rows if isinstance(row, ProductRow) if row.checked))
                    _done_word = '已停止' if stopped else '已完成'
                    self.image_run_status_var.set(f'{_done_word}：共 {self._image_total} 条，输出 {len(self.rows)} 条，符合 {qualified} 条')
                    self._pending_image_auto_parse_rows = []
                    if not stopped and _as_bool(self.settings.get('image_auto_parse', False)):
                        pending = [row for row in self.rows if isinstance(row, ProductRow) if row.checked if row.offer_url.strip()]
                        if pending:
                            if self.worker and self.worker.is_alive() and getattr(self.worker, 'name', '') == '以图找同款':
                                self.worker.join(timeout=5)
                            self._start_auto_parse_after_image(pending)
                elif kind == 'image_parse_row':
                    if isinstance(payload, dict):
                        index = int(payload.get('index', -1))
                        row = payload.get('row')
                        if isinstance(row, ProductRow) and 0 <= index < len(self.rows):
                            self._upsert_table_row(self.image_table, index, row)
                            image_changed = True
                elif kind == 'image_parse_done':
                    summary = payload if isinstance(payload, dict) else {}
                    total = int(summary.get('total', 0))
                    completed = int(summary.get('completed', 0))
                    if self.image_merged_export_path:
                        export_image_search(self.image_merged_export_path, self.rows)
                        self._log(f'搜同款自动解析完成：{completed}/{total}，已生成合并文件：{self.image_merged_export_path}')
                    if self.image_merged_export_xlsx_path and export_image_search_xlsx:
                        export_image_search_xlsx(self.image_merged_export_xlsx_path, self.rows)
                        self._log(f'搜同款自动解析合并 Excel 已生成：{self.image_merged_export_xlsx_path}')
                    self.image_run_status_var.set(f'搜款+解析已完成：共 {len(self.rows)} 条')
                elif kind == 'freight_row':
                    if isinstance(payload, dict):
                        index = int(payload.get('index', -1))
                        row = payload.get('row')
                        if isinstance(row, ProductRow) and 0 <= index < len(self.freight_rows):
                            self.freight_rows[index] = row
                            if row.checked and self.freight_autosave_path:
                                append_freight(self.freight_autosave_path, [row])
                            self._upsert_table_row(self.freight_table, index, row)
                            freight_changed = True
                            freight_follow_index = index
                elif kind == 'freight_done':
                    self._freight_running = False
                    self._freight_paused = False
                    self._set_freight_controls()
                    summary = payload if isinstance(payload, dict) else {}
                    total = int(summary.get('total', 0))
                    qualified = int(summary.get('qualified', 0))
                    filtered = int(summary.get('filtered', 0))
                    stopped = bool(summary.get('stopped'))
                    _done_word = '已停止' if stopped else '已完成'
                    if self.freight_autosave_xlsx_path and not stopped and export_freight_xlsx:
                        export_freight_xlsx(self.freight_autosave_xlsx_path, [row for row in self.freight_rows if row.checked])
                        self._log(f'解析符合要求 Excel 已生成：{self.freight_autosave_xlsx_path}')
                    self.freight_run_status_var.set(f'{_done_word}：共 {total} 条，符合 {qualified} 条，过滤 {filtered} 条')
                elif kind == 'verification_required':
                    self._handle_verification_required(payload)
        except queue.Empty:
            pass
        if image_changed:
            self._refresh(self.image_table, self.rows, follow=bool(self._follow_list.get()))
        if freight_changed and bool(self._bool_var('follow_analysis_list', True).get()):
            self._see_table_row(self.freight_table, freight_follow_index)
        self.after(120, self._drain_events)

    def _handle_verification_required(self, payload: 'object') -> 'None':
        if not isinstance(payload, dict):
            return
        url = str(payload.get('url') or '').strip()
        if _looks_product_page_url(url):
            self._last_verification_url = url
        url = _normalize_verification_url(getattr(self, '_last_verification_url', ''), url)
        message = str(payload.get('message') or '需要登录或滑块验证')
        self._log(f'采集已暂停：{message}。当前出现滑块，请拖动滑块验证。')
        if str(payload.get('source') or '') == 'freight' or getattr(self.worker, 'name', '') == '运费价格解析':
            self._freight_paused = True
            self._set_freight_controls()
        if getattr(self, '_verification_dialog_open', False):
            return
        self._verification_dialog_open = True
        try:
            self._play_verification_alert()
            if messagebox.askokcancel('滑块验证', '当前出现滑块，请拖动滑块验证。\n\n点击“确定”打开内置浏览器，到页面完成滑块；通过后程序会自动继续采集。'):
                self._open_login_url(url, verification=True)
                self._wait_for_cookie_refresh()
        finally:
            self._verification_dialog_open = False

    def _play_verification_alert(self) -> 'None':
        try:
            if IS_MAC:
                subprocess.Popen(['afplay', '/System/Library/Sounds/Glass.aiff'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass
        try:
            self.bell()
        except Exception:
            pass
        if not bool(self._bool_var('voice_prompt', True).get()):
            return
        threading.Thread(target=self._speak_verification_message, args=('出现活动滑块，请人工滑动滑块。',), name='verification-voice', daemon=True).start()

    def _speak_verification_message(self, text: 'str') -> 'None':
        try:
            if IS_MAC:
                subprocess.run(['say', str(text)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
                return
            if sys.platform.startswith('linux'):
                subprocess.run(['spd-say', str(text)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20, check=False)
                return
            import win32com.client
            speaker = win32com.client.Dispatch('SAPI.SpVoice')
            speaker.Speak(str(text))
            return
        except Exception:
            return

    def _wait_for_cookie_refresh(self) -> 'None':
        cookie_file = CONFIG_DIR / 'login_browser_cookie.txt'
        state_file = CONFIG_DIR / 'login_browser_state.json'
        start_mtime = cookie_file.stat().st_mtime if cookie_file.exists() else 0
        start_state_mtime = state_file.stat().st_mtime if state_file.exists() else 0
        def poll() -> 'None':
            if self.stop_flag.is_set():
                self.verification_event.set()
                return
            cookie = ''
            state_url = ''
            verification_passed = False
            if state_file.exists() and state_file.stat().st_mtime > start_state_mtime:
                try:
                    import json
                    state = json.loads(state_file.read_text(encoding='utf-8', errors='ignore'))
                    cookie = str(state.get('cookie') or '')
                    state_url = str(state.get('url') or '')
                    verification_passed = bool(state.get('verification_passed'))
                except Exception:
                    cookie = ''
                    verification_passed = False
            if not cookie:
                if cookie_file.exists() and cookie_file.stat().st_mtime > start_mtime:
                    cookie = cookie_file.read_text(encoding='utf-8', errors='ignore').strip()
            if cookie:
                if verification_passed or not _looks_login_or_verify_url(state_url):
                    self.settings['cookie'] = merge_cookie_preserving_login(str(self.settings.get('cookie') or ''), cookie)
                    x5sec_cookie = extract_x5sec_cookie(cookie)
                    if x5sec_cookie:
                        self.settings['x5sec'] = x5sec_cookie
                        if 'x5sec' in self._vars:
                            self._vars['x5sec'].set(x5sec_cookie)
                    save_settings(self.settings)
                    if hasattr(self, 'login_cookie_text'):
                        self.login_cookie_text.delete('1.0', 'end')
                        self.login_cookie_text.insert('1.0', str(self.settings.get('cookie') or ''))
                    self._log('滑块/登录验证已通过，已更新 Cookie，继续采集。')
                    self.verification_event.set()
                    return
            self.after(1500, poll)

        poll()

    def _refresh(self, table: 'ttk.Treeview', rows: 'list[ProductRow]', follow: 'bool'=False) -> 'None':
        table.delete(*table.get_children())
        display_limit = getattr(table, '_display_limit', TABLE_DISPLAY_LIMIT)
        if isinstance(display_limit, int) and display_limit > 0:
            start_index = max(0, len(rows) - display_limit)
        else:
            start_index = 0
        visible_rows = rows[start_index:]
        for actual_index, row in enumerate(visible_rows, start=start_index):
            values = [_value(row, col, actual_index + 1) for col in table['columns']]
            tags = ('even' if (actual_index + 1) % 2 == 0 else 'odd',)
            if isinstance(row, ProductRow) and not row.checked:
                tags = ('failed',)
            table.insert('', 'end', iid=str(actual_index), values=values, tags=tags)
        if isinstance(display_limit, int) and display_limit > 0 and rows and len(rows) > display_limit:
            table.insert('', 0, iid=f'summary-{len(rows)}', values=[f'仅显示最近 {display_limit} 条，全部 {len(rows)} 条已实时保存'] + [''] * (len(table['columns']) - 1), tags=('summary',))
        if follow:
            children = table.get_children()
            if children:
                table.see(children[-1])

    def _upsert_table_row(self, table: 'ttk.Treeview', index: 'int', row: 'ProductRow') -> 'None':
        values = [_value(row, col, index + 1) for col in table['columns']]
        tags = ('even' if (index + 1) % 2 == 0 else 'odd',)
        if not row.checked:
            tags = ('failed',)
        iid = str(index)
        if table.exists(iid):
            table.item(iid, values=values, tags=tags)
            return
        table.insert('', 'end', iid=iid, values=values, tags=tags)

    def _see_table_row(self, table: 'ttk.Treeview', index: 'int | None') -> 'None':
        if index is None:
            return
        iid = str(index)
        if table.exists(iid):
            table.see(iid)

    def _toggle(self, table: 'ttk.Treeview', rows: 'list[ProductRow]') -> 'None':
        selected = table.selection()
        if selected:
            if not str(selected[0]).isdigit():
                return
            row = rows[int(selected[0])]
            row.checked = not row.checked
            self._refresh(table, rows)

    def _select_rows(self, rows: 'list[ProductRow]', table: 'ttk.Treeview', checked: 'bool') -> 'None':
        for row in rows:
            row.checked = checked
        self._refresh(table, rows)

    def _source_rows(self, inputs: 'list[str]') -> 'list[ProductRow]':
        rows = []
        for item in inputs:
            row = ProductRow(source_url=item, source_image=item if _looks_image(item) else '', platform=_platform_from_url(item), result='已导入')
            rows.append(row)
        return rows

    def _source_rows_from_text(self, text: 'str') -> 'list[ProductRow]':
        rows = []
        for line in text.splitlines():
            row = _parse_source_record(line)
            if row:
                rows.append(row)
        if rows:
            return rows
        return self._source_rows(_urls_from_text(text) or parse_inputs(text))

    def _import_image_inputs(self) -> 'None':
        path = filedialog.askopenfilename(filetypes=[('Text or CSV', '*.txt;*.csv'), ('All', '*.*')])
        if path:
            self._run_text_buffer = Path(path).read_text(encoding='utf-8', errors='ignore')
            if hasattr(self, 'image_input'):
                self.image_input.delete('1.0', 'end')
                self.image_input.insert('1.0', self._run_text_buffer)
            self.input_rows = self._source_rows_from_text(self._run_text_buffer)
            self._refresh(self.same_table, self.input_rows)
            if hasattr(self, 'image_import_status_var'):
                self.image_import_status_var.set(f'已导入 {len(self.input_rows)} 条商品链接/图片URL')
            self._log(f'已导入：{path}，共 {len(self.input_rows)} 条')

    def _import_freight_inputs(self) -> 'None':
        path = filedialog.askopenfilename(filetypes=[('Text or CSV', '*.txt;*.csv'), ('All', '*.*')])
        if path:
            text = Path(path).read_text(encoding='utf-8', errors='ignore')
            self.freight_input.delete('1.0', 'end')
            self.freight_input.insert('1.0', text)
            urls = [url for url in _urls_from_text(text) if '1688.com' in url.lower()]
            self._prepare_freight_rows(urls)
            count = len(urls)
            if hasattr(self, 'freight_status_var'):
                self.freight_status_var.set(f'已导入 {count} 条 1688 商品链接' if count else '已导入文件，但未识别到 1688 商品链接')
            self._log(f'已导入：{path}，识别到 {count} 条1688商品链接')

    def _import_wash_csv(self) -> 'None':
        path = filedialog.askopenfilename(filetypes=[('CSV', '*.csv'), ('All', '*.*')])
        if path:
            _headers, raw_rows = read_legacy_csv(path)
            self.wash_rows = [row_from_legacy(row) for row in raw_rows]
            self._refresh(self.wash_table, self.wash_rows)
            self._log(f'已导入反洗数据：{len(self.wash_rows)} 条')

    def _import_legacy_config(self) -> 'None':
        path = filedialog.askopenfilename(initialdir='E:\\淘宝软件\\1688搜款\\1688搜款大师程序\\data', filetypes=[('INI', '*.ini'), ('All', '*.*')])
        if path:
            self.settings = import_legacy_setsoft(path)
            save_settings(self.settings)
            messagebox.showinfo('完成', '已导入原setsoft.ini，重启本程序后配置页会刷新。')

    def _export_image(self, checked_only: 'bool') -> 'None':
        rows = [row for row in self.rows if row.checked] if checked_only else self.rows
        if not rows:
            messagebox.showwarning('提示', '没有可导出的数据。')
            return
        path = self._export_path('以图找同款', timestamp_name('勾选中的数据' if checked_only else '符合要求数据'))
        export_image_search(path, rows)
        self._log(f'已导出：{path}')

    def _export_freight(self, checked_only: 'bool') -> 'None':
        rows = [row for row in self.freight_rows if row.checked] if checked_only else self.freight_rows
        if not rows:
            messagebox.showwarning('提示', '没有可导出的数据。')
            return
        path = self._export_path('1688', '运费价格解析', timestamp_name('符合要求数据' if checked_only else '全部数据'))
        export_freight(path, rows)
        self._log(f'已导出：{path}')

    def _export_wash(self) -> 'None':
        rows = [row for row in self.wash_rows if row.checked] or self.wash_rows
        if not rows:
            messagebox.showwarning('提示', '没有可导出的数据。')
            return
        path = self._export_path('1688链接反洗', timestamp_name('符合要求数据'))
        export_image_search(path, rows)
        self._log(f'已导出：{path}')

    def _save_config_from_ui(self, silent: 'bool'=False, log_message: 'bool'=True) -> 'None':
        for key, var in self._vars.items():
            if key != 'password':
                self.settings[key] = _coerce(var.get())
        if hasattr(self, 'cookie_text'):
            self.settings['cookie'] = self.cookie_text.get('1.0', 'end').strip()
        if hasattr(self, 'title_blacklist_text'):
            self.title_blacklist = _lines(self.title_blacklist_text)
            self.brand_blacklist = _lines(self.brand_blacklist_text)
            self.item_blacklist = _lines(self.item_blacklist_text)
            save_lines(TITLE_BLACKLIST_FILE, self.title_blacklist)
            save_lines(BRAND_BLACKLIST_FILE, self.brand_blacklist)
            save_lines(ITEM_BLACKLIST_FILE, self.item_blacklist)
        save_settings(self.settings)
        if not silent:
            messagebox.showinfo('完成', '配置已保存。')
        if log_message:
            self._log('配置已保存。')

    def _run_options(self) -> 'RunOptions':
        return RunOptions(pages=int(to_float(self.settings.get('pages'), 1)), extract_count=int(to_float(self.settings.get('extract_count'), 2)), min_multiple=to_float(self.settings.get('min_multiple'), 1.2), max_multiple=to_float(self.settings.get('max_multiple'), 30), min_order=int(to_float(self.settings.get('min_order'), 1)), max_freight=to_float(self.settings.get('max_freight'), 6), max_delivery_hours=int(to_float(self.settings.get('max_delivery_hours'), 48)), min_pickup_rate_48h=to_float(self.settings.get('min_pickup_rate_48h'), 0), min_sales=int(to_float(self.settings.get('min_sales'), 3)), max_sales=int(to_float(self.settings.get('max_sales'), 9999999)), min_price=to_float(self.settings.get('min_price'), 3), max_price=to_float(self.settings.get('max_price'), 9999999), delay_seconds=to_float(self.settings.get('delay_seconds'), 0), workers=int(to_float(self.settings.get('workers'), 1)), filter_duplicate_links=_as_bool(self.settings.get('filter_duplicate_links', True)), filter_title_blacklist=_as_bool(self.settings.get('filter_title_blacklist', False)), filter_brand_blacklist=_as_bool(self.settings.get('filter_brand_blacklist', False)), filter_item_blacklist=_as_bool(self.settings.get('filter_item_blacklist', False)), filter_no_return=_as_bool(self.settings.get('filter_no_return', False)), filter_no_dropship=_as_bool(self.settings.get('filter_no_dropship', False)))

    def _thread_log(self, message: 'str') -> 'None':
        self.events.put(('log', message))

    def _log(self, message: 'str') -> 'None':
        if hasattr(self, 'log_text'):
            self.log_text.insert('end', message + '\n')
            line_count = int(float(self.log_text.index('end-1c').split('.', 1)[0]))
            if line_count > LOG_DISPLAY_LIMIT:
                self.log_text.delete('1.0', f'{line_count - LOG_DISPLAY_LIMIT}.0')
            self.log_text.see('end')

    def _export_root(self) -> 'Path':
        raw = str(self.settings.get('export_dir') or '').strip()
        path = Path(raw) if raw else EXPORT_DIR
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _export_path(self, *parts: 'str') -> 'Path':
        return self._export_root().joinpath(*parts)

    def _new_export_path(self, *parts: 'str') -> 'Path':
        path = self._export_path(*parts)
        if not path.exists():
            return path
        for index in range(2, 1000):
            candidate = path.with_name(f'{path.stem}_{index}{path.suffix}')
            if candidate.exists():
                continue
            return candidate
        return path.with_name(f'{path.stem}_{int(time.time())}{path.suffix}')

    def _open_export_dir(self) -> 'None':
        self._open_dir(self._export_root())

    def _choose_export_dir(self) -> 'None':
        current = self._export_root()
        selected = filedialog.askdirectory(title='设置保存目录', initialdir=str(current))
        if not selected:
            return
        path = Path(selected)
        path.mkdir(parents=True, exist_ok=True)
        self.settings['export_dir'] = str(path)
        save_settings(self.settings)
        self.export_dir_status_var.set(f'保存目录：{path}')
        self._log(f'保存目录已设置为：{path}')

    def _open_dir(self, path: 'Path') -> 'None':
        path.mkdir(parents=True, exist_ok=True)
        import os
        if IS_MAC:
            subprocess.Popen(['open', str(path)])
        elif os.name == 'nt':
            os.startfile(str(path))
        else:
            subprocess.Popen(['xdg-open', str(path)])


def _value(row: 'ProductRow', column: 'str', idx: 'int') -> 'str':
    if column == 'idx':
        return str(idx)
    if column == 'checked':
        return '是' if row.checked else '否'
    if column in {'seller_wangwang', 'seven_day_return'}:
        return _support_mark(str(getattr(row, column, '')))
    return str(getattr(row, column, ''))

def _support_mark(value: 'str') -> 'str':
    text = str(value or '').strip().lower()
    if not text:
        return '×'
    if any((token in text for token in ('不支持', '不包', '不可', '不能', 'false', '否', '×', '✕'))):
        return '×'
    if text in {'0', 'n', 'no', 'none', 'null'}:
        return '×'
    if any((token in text for token in ('支持', 'true', 'yes', 'y', '是', '有', '1', '√', '✔', '✓', '一件代发', '先采后付', '七天', '7天', '无理由', '退换', '退货'))):
        return '✔'
    return value

def _looks_login_or_verify_url(url: 'str') -> 'bool':
    text = str(url or '').lower()
    return any((token in text for token in ('login', 'punish', 'sec.taobao', 'passport', 'verify', 'captcha')))

def _normalize_login_url(url: 'str', verification: 'bool'=False) -> 'str':
    text = str(url or '').strip()
    if not text:
        return ALI1688_LOGIN_URL
    lower = text.lower()
    if 'loginmyseller.taobao.com' in lower or 'login.taobao.com' in lower:
        return ALI1688_LOGIN_URL
    if verification and '1688.com' not in lower and 'alibaba.com' not in lower:
        return ALI1688_LOGIN_URL
    return text

def _normalize_verification_url(last_url: 'str', current_url: 'str') -> 'str':
    current = str(current_url or '').strip()
    if _looks_product_page_url(current):
        return current
    remembered = str(last_url or '').strip()
    if _looks_product_page_url(remembered):
        return remembered
    current_lower = current.lower()
    if '1688.com' in current_lower or 'alibaba.com' in current_lower:
        return current
    return 'https://www.1688.com/'

def _looks_product_page_url(url: 'str') -> 'bool':
    text = str(url or '').strip().lower()
    if not text:
        return False
    if 'detail.1688.com/offer/' in text:
        return True
    if '1688.com' in text:
        if not any((token in text for token in ('login.', '/member/signin', 'passport', 'captcha', 'verify', 'punish'))):
            return True
    if 'alibaba.com' in text:
        if not any((token in text for token in ('login.', 'passport', 'captcha', 'verify', 'punish'))):
            return True
    return False

def _lines(widget: 'tk.Text') -> 'list[str]':
    return [line.strip() for line in widget.get('1.0', 'end').splitlines() if line.strip()]

def _coerce(value: 'str') -> 'object':
    if isinstance(value, bool):
        return value
    try:
        number = float(value)
    except ValueError:
        return value
    if number.is_integer():
        return int(number)
    return number

def _as_bool(value: 'object') -> 'bool':
    if isinstance(value, str):
        return value.lower() in {'1', 'on', 'yes', 'true', '是'}
    return bool(value)

def _set_windows_app_id() -> 'None':
    if not IS_WIN:
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('custom.soukuandashi.app')
        return
    except Exception:
        return

def _windowless_python(executable: 'str') -> 'str':
    path = Path(executable)
    if sys.platform == 'win32' and path.name.lower() == 'python.exe':
        alt = path.with_name('pythonw.exe')
        if alt.exists():
            return str(alt)
    return str(path)

def _close_existing_login_browsers(creationflags: 'int'=0) -> 'None':
    current_pid = os.getpid()
    if IS_WIN:
        script = '$pidToKeep = ' + str(current_pid) + "; Get-CimInstance Win32_Process | Where-Object { ($_.CommandLine -like '*app.login_browser*' -or $_.CommandLine -like '*--login-browser*') -and ($_.Name -match '^(python|pythonw)' -or $_.Name -like '*搜款*') -and $_.ProcessId -ne $pidToKeep } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"
        try:
            subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False, creationflags=creationflags)
            return
        except Exception:
            return
    # macOS / Linux: locate previous login-browser helper processes via ps and terminate them
    try:
        completed = subprocess.run(['ps', '-axww', '-o', 'pid=,command='], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=False)
        output = (completed.stdout or b'').decode('utf-8', errors='replace')
    except Exception:
        return
    for line in output.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2 or not parts[0].isdigit():
            continue
        pid = int(parts[0])
        command = parts[1]
        if pid == current_pid:
            continue
        if '--login-browser' not in command and 'app.login_browser' not in command:
            continue
        try:
            os.kill(pid, 15)
        except Exception:
            pass

def _sleep_between_image_requests(delay_value: 'float') -> 'None':
    delay = delay_value / 1000 if delay_value > 20 else delay_value
    if delay > 0:
        time.sleep(delay)

def _parse_source_record(line: 'str') -> 'ProductRow | None':
    line = line.strip().strip('﻿')
    if not line:
        return
    columns = _split_source_columns(line)
    if len(columns) >= 5:
        source_url = columns[0]
        image = _first_image(columns[1:]) or columns[-1]
        image_index = next((idx for idx, value in enumerate(columns) if image if image in value), len(columns) - 1)
        middle = columns[1:image_index]
        if len(middle) >= 3:
            title = '，'.join(middle[:-2])
            price = middle[-2]
            sales = middle[-1]
        else:
            title = columns[1]
            price = columns[2]
            sales = columns[3]
        return ProductRow(source_url=source_url, source_title=title, source_price=price, source_sales=sales, source_image=image, platform=_platform_from_url(source_url), result='已导入')
    row = _parse_source_record_by_urls(line)
    if row:
        return row
    urls = _urls_from_text(line)
    if not urls:
        return
    image = _first_image(urls)
    source_url = next((url for url in urls if url != image), urls[0])
    return ProductRow(source_url=source_url, source_image=image or (source_url if _looks_image(source_url) else ''), platform=_platform_from_url(source_url), result='已导入')

def _parse_source_record_by_urls(line: 'str') -> 'ProductRow | None':
    matches = list(re.finditer('https?://[^\\s,，|]+', line))
    if not matches:
        return
    image_match = next((match for match in reversed(matches) if _looks_image(match.group(0))), None)
    source_match = next((match for match in matches if match != image_match), matches[0])
    image = image_match.group(0) if image_match else ''
    source_url = source_match.group(0)
    if not image:
        if _looks_image(source_url):
            image = source_url
    title = price = sales = ''
    if image_match and source_match.end() <= image_match.start():
        middle = line[source_match.end():image_match.start()].strip(' \t,，|')
        match = re.match('^(.+)\\s+([￥¥]?\\d+(?:\\.\\d+)?)\\s+(.+)$', middle)
        if match:
            title, price, sales = (part.strip() for part in match.groups())
        else:
            title = middle
    return ProductRow(source_url=source_url, source_title=title, source_price=price, source_sales=sales, source_image=image, platform=_platform_from_url(source_url), result='已导入')

def _split_source_columns(line: 'str') -> 'list[str]':
    separators = ['\t', '<|>', '----', '——', '—', '|', '，', ',']
    for sep in separators:
        if sep in line:
            parts = [part.strip() for part in line.split(sep)]
            parts = [part for part in parts if part]
            if not len(parts) >= 5:
                continue
            return parts
    return []

def _urls_from_text(text: 'str') -> 'list[str]':
    urls = []
    for match in re.finditer('https?://[^\\s<>\'\\"]+', text):
        url = match.group(0).strip().rstrip('，,。；;、)）]】?')
        if url:
            urls.append(url)
    return urls

def _first_image(values: 'list[str]') -> 'str':
    for value in reversed(values):
        urls = _urls_from_text(value) or [value]
        for url in reversed(urls):
            if not _looks_image(url):
                continue
            return url
    return ''

def _looks_image(value: 'str') -> 'bool':
    lower = value.lower()
    return lower.endswith(('.jpg', '.jpeg', '.png', '.webp', '.gif')) or 'alicdn.com' in lower

def _platform_from_url(value: 'str') -> 'str':
    lower = value.lower()
    if 'tmall.com' in lower:
        return '天猫'
    if 'taobao.com' in lower:
        return '淘宝'
    if '1688.com' in lower:
        return '1688'
    if 'jd.com' in lower:
        return '京东'
    if 'yangkeduo.com' in lower:
        return '拼多多'
    return '淘宝'

def main() -> 'None':
    App().mainloop()

# WARNING: Decompyle incomplete
