import cv2
import math
from pathlib import Path
from time import perf_counter
from profiles import save_profile, load_profile, PAIRS, ANTI_FLICKER


CAMERA_FIELDS = {
    'exposure': ('Exposure', cv2.CAP_PROP_EXPOSURE, 1, cv2.CAP_PROP_AUTO_EXPOSURE),
    'gain': ('Gain', cv2.CAP_PROP_GAIN, 1, None),
    'focus': ('Focus', cv2.CAP_PROP_FOCUS, 1, cv2.CAP_PROP_AUTOFOCUS),
    'white_balance': ('White balance', cv2.CAP_PROP_WB_TEMPERATURE, 100, cv2.CAP_PROP_AUTO_WB),
    'brightness': ('Brightness', cv2.CAP_PROP_BRIGHTNESS, 1, None),
    'contrast': ('Contrast', cv2.CAP_PROP_CONTRAST, 1, None),
    'saturation': ('Saturation', cv2.CAP_PROP_SATURATION, 1, None),
    'sharpness': ('Sharpness', cv2.CAP_PROP_SHARPNESS, 1, None),
    'gamma': ('Gamma', cv2.CAP_PROP_GAMMA, 1, None),
}
PROFILE_NAMES = ('1', '2', '3', '4', 'Old', 'MK2', 'real')
VIDEO_SIZES = ('640x480', '1280x720', '1920x1080')
EXPOSURE_MODES = ('', 'Auto', 'Manual')


def driver_value(cap, prop):
    value = cap.get(prop)
    if prop == cv2.CAP_PROP_AUTOFOCUS and value == 2:
        return 0
    return value if math.isfinite(value) else None


class CameraControls:
    def __init__(self, cap, profile_dir):
        import tkinter as tk
        from tkinter import ttk

        self.cap = cap
        self.root = tk.Tk()
        self.root.title('Swift QC · Camera tuning')
        self.root.protocol('WM_DELETE_WINDOW', self.root.withdraw)
        self.values = []
        self.requested = {}
        self.next_update = 0.0
        self.poll_index = 0
        self.profile_dir = profile_dir
        self.capture_requested = False
        self.cancelled = False
        self.driver_requested = False
        self.resolution = tk.StringVar(value='1920x1080')
        self.fps_input = tk.StringVar(value='60')
        self.video_status = tk.StringVar(value='Waiting for frames')
        self.profile = tk.StringVar(value='1')
        self.old_tone = False
        self.loaded_profile = None
        self.anti_flicker = tk.StringVar()
        self.exposure_mode = tk.StringVar()
        self.status = tk.StringVar(value='Read-back values depend on the camera driver.')
        for row, (name, prop, step, auto) in enumerate(CAMERA_FIELDS.values()):
            ttk.Label(self.root, text=name).grid(row=row, column=0, padx=8, pady=8)
            value = tk.StringVar()
            self.values.append((value, prop))
            ttk.Label(self.root, textvariable=value, width=26).grid(row=row, column=2)
            entry = ttk.Entry(self.root, width=8)
            entry.grid(row=row, column=7, padx=4)
            ttk.Button(self.root, text='Apply',
                       command=lambda p=prop, a=auto, e=entry: self.enter_value(p, a, e.get())).grid(row=row, column=8)
            for column, delta, label in [(1, -step, '-'), (3, step, '+')]:
                ttk.Button(self.root, text=label, width=4,
                           command=lambda p=prop, d=delta, a=auto: self.adjust(p, d, a)).grid(row=row, column=column)
            if auto is not None:
                for column, enabled in [(4, 1), (5, 0)]:
                    ttk.Button(self.root, text='Auto ON' if enabled else 'Auto OFF',
                               command=lambda p=auto, v=enabled: self.set_value(p, v)).grid(row=row, column=column, padx=4)
                auto_text = tk.StringVar()
                self.values.append((auto_text, auto))
                ttk.Label(self.root, textvariable=auto_text, width=24).grid(row=row, column=6)
        ttk.Label(self.root, text='Auto: current driver-reported value. +/- switches to manual.').grid(
            row=9, column=0, columnspan=9, padx=8, pady=4)
        ttk.Label(self.root, textvariable=self.status, wraplength=580).grid(
            row=10, column=0, columnspan=9, padx=8, pady=4)
        ttk.Label(self.root, text='Settings profile / แบบ').grid(row=12, column=0, padx=8, pady=4)
        ttk.Combobox(self.root, textvariable=self.profile, values=PROFILE_NAMES,
                     state='readonly', width=5).grid(row=12, column=1)
        ttk.Button(self.root, text='Save settings', command=self.save_settings).grid(row=12, column=2)
        ttk.Button(self.root, text='Load settings', command=self.load_settings).grid(row=12, column=3, columnspan=2)
        ttk.Button(self.root, text='Sync / อ่านจากกล้อง',
                   command=self.sync).grid(row=12, column=5, columnspan=2)
        ttk.Combobox(self.root, textvariable=self.resolution, state='readonly', width=13,
                     values=VIDEO_SIZES).grid(row=13, column=0, pady=4)
        ttk.Label(self.root, text='FPS').grid(row=13, column=1)
        ttk.Entry(self.root, textvariable=self.fps_input, width=8).grid(row=13, column=2)
        ttk.Button(self.root, text='Apply video', command=self.apply_video).grid(row=13, column=3, columnspan=2)
        ttk.Label(self.root, textvariable=self.video_status).grid(row=14, column=0, columnspan=9)
        ttk.Button(self.root, text='Anti-flicker / Low light (driver)',
                   command=self.request_driver).grid(row=15, column=3, columnspan=4)
        ttk.Label(self.root, text='Anti-flicker (จดค่าจาก D)').grid(row=16, column=0, padx=8, pady=4)
        ttk.Combobox(self.root, textvariable=self.anti_flicker, values=ANTI_FLICKER,
                     state='readonly', width=8).grid(row=16, column=1)
        ttk.Label(self.root, text='Exposure mode (ยืนยันจาก D)').grid(row=16, column=2, columnspan=2)
        ttk.Combobox(self.root, textvariable=self.exposure_mode, values=EXPOSURE_MODES,
                     state='readonly', width=8).grid(row=16, column=4)
        ttk.Button(self.root, text='Capture / ถ่ายภาพ', command=self.request_capture).grid(
            row=17, column=0, columnspan=4, pady=10)
        ttk.Button(self.root, text='Cancel / ยกเลิก', command=self.cancel).grid(
            row=17, column=5, columnspan=4, pady=10)
        self.refresh()
        self.root.after(100, self.poll)

    def set_value(self, prop, value):
        accepted = self.cap.set(prop, value)
        actual = self.cap.get(prop)
        if accepted:
            self.requested[prop] = value
            for manual, auto in PAIRS:
                if prop == auto and value == 1:
                    self.requested.pop(manual, None)
        self.status.set(f'Requested {value:g}; read back {actual:g}. ' +
                        ('Command accepted; verify read-back and image.' if accepted else 'Driver rejected command.'))
        self.refresh()

    def enter_value(self, prop, auto, text):
        try:
            value = float(text)
            if not math.isfinite(value):
                raise ValueError()
        except ValueError:
            self.status.set('Enter a finite number.')
            return
        if auto is not None:
            if not self.cap.set(auto, 0):
                self.status.set('Cannot disable Auto. Use driver settings.')
                return
            self.requested[auto] = 0
        self.set_value(prop, value)

    def apply_video(self):
        try:
            resolution = self.resolution.get()
            fps = float(self.fps_input.get())
            if resolution not in VIDEO_SIZES or not 0 < fps <= 240:
                raise ValueError()
            width, height = map(int, resolution.split('x'))
        except ValueError:
            self.status.set('Choose a listed resolution and FPS > 0, <= 240.')
            return
        failed = []
        for prop, value in [(3, width), (4, height), (5, fps)]:
            if not self.cap.set(prop, value):
                failed.append(prop)
        message = f'ขอความละเอียด {width} × {height} ที่ {fps:g} FPS'
        if failed:
            message += f' · ไดรเวอร์ปฏิเสธ {len(failed)} ค่า'
        self.status.set(message)

    def request_driver(self):
        self.driver_requested = True

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.refresh()

    def request_capture(self):
        self.capture_requested = True

    def cancel(self):
        self.cancelled = True

    def profile_path(self, name):
        return self.profile_dir / f'profile_{name}.json'

    def bundled_profile(self, name):
        return Path(__file__).parent / f'profile_{name}.json'

    def save_settings(self, *, old_tone=None):
        try:
            self.refresh()
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            path = self.profile_path(self.profile.get())
            unknown = save_profile(path, self.cap, {}, '',
                                   anti_flicker=self.anti_flicker.get(), exposure_mode=self.exposure_mode.get(),
                                   old_tone=(self.profile.get() == 'Old' if old_tone is None else old_tone))
            message = f'Saved profile {self.profile.get()} using camera read-back values.'
            if self.requested:
                message += ' ค่ารอยืนยันใช้ค่าที่อ่านกลับได้'
            if unknown:
                message += ' บางโหมด Auto อ่านไม่ได้ ให้ตรวจจาก D'
            if self.anti_flicker.get():
                message += f' | Anti-flicker {self.anti_flicker.get()} (บันทึกเป็นข้อมูลอ้างอิง)'
            self.status.set(message)
        except (OSError, ValueError, cv2.error) as exc:
            self.status.set(f'Could not save profile: {exc}')

    def load_settings(self):
        try:
            path = self.profile_path(self.profile.get())
            if not path.is_file():
                path = self.bundled_profile(self.profile.get())
            _, requested, failed, anti_flicker, unknown, old_tone, report = load_profile(
                path, self.cap, include_driver_note=True)
            self.loaded_profile = self.profile.get()
            self.old_tone = old_tone
            self.anti_flicker.set(anti_flicker)
            self.exposure_mode.set('')
            self.requested = requested
            self.refresh()
            changed, unchanged, unconfirmed, has_tone_settings = report
            message = (f'Loaded profile {self.profile.get()} | '
                       f'เปลี่ยน {len(changed)} ค่า | ตรงอยู่แล้ว {len(unchanged)} ค่า')
            if unconfirmed:
                message += f' | อ่านกลับยังไม่ตรงหรืออ่านไม่ได้ {len(unconfirmed)} ค่า'
            if failed:
                message += f' | ไดรเวอร์ปฏิเสธ {len(failed)} ค่า'
            if old_tone:
                message += ' | เปิดโทนภาพ Old'
            elif not has_tone_settings:
                message += ' | โปรไฟล์นี้ไม่มี Brightness / Contrast / Gamma'
            if unknown:
                message += ' บางโหมด Auto ไม่มีค่าที่บันทึกยืนยัน ตรวจใน D'
            if anti_flicker:
                message += f' ตั้ง Anti-flicker {anti_flicker} ใน D'
            self.status.set(message)
        except (OSError, ValueError, cv2.error) as exc:
            self.status.set(f'Could not load profile: {exc}')

    def adjust(self, prop, delta, auto):
        if auto is not None:
            if not self.cap.set(auto, 0):
                self.status.set('Cannot disable Auto. Use D for driver settings.')
                return
            self.requested[auto] = 0
        self.set_value(prop, self.requested.get(prop, self.cap.get(prop)) + delta)

    def refresh(self, reset=False, values=None):
        if reset:
            self.requested.clear()
            self.exposure_mode.set('')
        for variable, prop in self.values if values is None else values:
            actual = self.cap.get(prop)
            # DirectShow returns CameraControl_Flags_Manual (2) for autofocus.
            if prop == cv2.CAP_PROP_AUTOFOCUS and actual == 2:
                actual = 0
            requested = self.requested.get(prop)
            if requested is not None and abs(actual - requested) < 0.01:
                self.requested.pop(prop)
                requested = None
            auto_prop = dict(PAIRS).get(prop)
            if prop in {auto for _, auto in PAIRS}:
                text = 'Auto ON' if actual == 1 else 'Auto OFF' if actual == 0 else 'Auto: อ่านสถานะไม่ได้'
            elif auto_prop is not None:
                mode = self.cap.get(auto_prop)
                if mode == 1:
                    text = ('Auto: ไม่ยืนยันค่าปัจจุบัน' if prop == cv2.CAP_PROP_EXPOSURE
                            else f'Auto: {actual:g}')
                elif mode == 0 or (auto_prop == cv2.CAP_PROP_AUTOFOCUS and mode == 2):
                    text = f'Read: {actual:g}'
                else:
                    text = ('Auto: ไม่รายงานค่าปัจจุบัน' if self.requested.get(auto_prop) == 1
                            else f'Read: {actual:g} (โหมดไม่ทราบ)')
            else:
                text = f'Read: {actual:g}'
            if requested is not None:
                text += (f' | สั่ง: {requested:g}' if prop in {auto for _, auto in PAIRS} and actual not in (0, 1)
                         else f' | รอยืนยัน: {requested:g}')
            if variable.get() != text:
                variable.set(text)

    def sync(self):
        self.refresh(reset=True)
        self.status.set('ใช้ค่าที่กล้องรายงานแล้ว และยกเลิกค่ารอยืนยัน ตรวจภาพประกอบด้วย')

    def web_state(self):
        fields = []
        for key, (label, prop, step, auto_prop) in CAMERA_FIELDS.items():
            value = driver_value(self.cap, prop)
            auto = driver_value(self.cap, auto_prop) if auto_prop is not None else None
            fields.append({
                'key': key, 'label': label, 'step': step, 'value': value,
                'has_auto': auto_prop is not None, 'auto': auto if auto in (0, 1) else None,
            })
        profiles = []
        for name in PROFILE_NAMES:
            source = ('saved' if self.profile_path(name).is_file()
                      else 'built_in' if self.bundled_profile(name).is_file() else 'empty')
            profiles.append({'name': name, 'source': source})
        return {
            'fields': fields, 'profiles': profiles, 'loaded_profile': self.loaded_profile,
            'resolution': self.resolution.get(), 'resolutions': VIDEO_SIZES,
            'fps': self.fps_input.get(),
            'driver_video': {
                'width': driver_value(self.cap, cv2.CAP_PROP_FRAME_WIDTH),
                'height': driver_value(self.cap, cv2.CAP_PROP_FRAME_HEIGHT),
                'fps': driver_value(self.cap, cv2.CAP_PROP_FPS),
            },
            'anti_flicker': self.anti_flicker.get(), 'exposure_mode': self.exposure_mode.get(),
            'old_tone': self.old_tone, 'status': self.status.get(),
        }

    def web_action(self, action, fields):
        if action == 'sync':
            self.sync()
        elif action in ('set', 'auto'):
            key = fields.get('key')
            if key not in CAMERA_FIELDS:
                raise ValueError('ไม่รู้จักค่ากล้องที่เลือก')
            _, prop, _, auto_prop = CAMERA_FIELDS[key]
            value = fields.get('value')
            if action == 'auto':
                if auto_prop is None or type(value) is not bool:
                    raise ValueError('ค่าที่เลือกไม่มีโหมด Auto')
                self.set_value(auto_prop, int(value))
            else:
                if type(value) not in (int, float) or not -1_000_000 <= value <= 1_000_000:
                    raise ValueError('กรุณากรอกค่าตัวเลขที่ถูกต้อง')
                self.enter_value(prop, auto_prop, str(value))
        elif action == 'video':
            resolution, fps = fields.get('resolution'), fields.get('fps')
            if resolution not in VIDEO_SIZES or type(fps) not in (int, float) or not 0 < fps <= 240:
                raise ValueError('เลือกความละเอียดและใส่ FPS ระหว่าง 1 ถึง 240')
            self.resolution.set(resolution)
            self.fps_input.set(str(fps))
            self.apply_video()
        elif action in ('load', 'save'):
            name = fields.get('profile')
            if name not in PROFILE_NAMES:
                raise ValueError('ไม่รู้จักโปรไฟล์ที่เลือก')
            self.profile.set(name)
            if action == 'load':
                self.load_settings()
                width = driver_value(self.cap, cv2.CAP_PROP_FRAME_WIDTH)
                height = driver_value(self.cap, cv2.CAP_PROP_FRAME_HEIGHT)
                fps = driver_value(self.cap, cv2.CAP_PROP_FPS)
                if width and height:
                    resolution = f'{width:g}x{height:g}'
                    if resolution in VIDEO_SIZES:
                        self.resolution.set(resolution)
                if fps and fps > 0:
                    self.fps_input.set(f'{fps:g}')
            else:
                anti_flicker = fields.get('anti_flicker', '')
                exposure_mode = fields.get('exposure_mode', '')
                if anti_flicker not in ANTI_FLICKER or exposure_mode not in EXPOSURE_MODES:
                    raise ValueError('ค่าบันทึกจากไดรเวอร์ไม่ถูกต้อง')
                self.anti_flicker.set(anti_flicker)
                self.exposure_mode.set(exposure_mode)
                self.save_settings(old_tone=self.old_tone)
        elif action == 'tone':
            value = fields.get('value')
            if type(value) is not bool:
                raise ValueError('กรุณาเลือกเปิดหรือปิดโทนภาพ Old')
            self.old_tone = value
            self.status.set('เปิดโทนภาพ Old แล้ว' if value else 'ปิดโทนภาพ Old แล้ว')
        elif action == 'driver':
            self.request_driver()
            self.status.set('เปิดหน้าตั้งค่าไดรเวอร์ใน Windows')
        elif action != 'read':
            raise ValueError('ไม่รู้จักคำสั่งตั้งค่ากล้อง')
        return self.web_state()

    def poll(self):
        if self.root.state() == 'normal':
            self.refresh(values=[self.values[self.poll_index]])
            self.poll_index = (self.poll_index + 1) % len(self.values)
        self.root.after(100, self.poll)

    def update(self):
        now = perf_counter()
        if now >= self.next_update:
            self.root.update()
            self.next_update = perf_counter() + 0.03

    def close(self):
        self.root.destroy()
