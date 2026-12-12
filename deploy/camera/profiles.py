import json
import math

import cv2


# รหัสในไฟล์ JSON เป็นรหัส property ของ OpenCV:
# 14 = Gain: ขยายสัญญาณให้ภาพสว่างขึ้น แต่ค่าสูงอาจเพิ่ม noise
# 15 = Exposure: เวลาเปิดรับแสง; สเกล DirectShow เช่น -8 -> -9 คือสั้นลงและมืดลง
# 21 = Auto Exposure: DirectShow ใช้ 1=เปิด Auto, 0=ปรับเอง
# 28 = Focus: ค่าโฟกัส ต้องปรับตามระยะวัตถุ ไม่ใช่ยิ่งสูงยิ่งคม
# 39 = Autofocus: 1=เปิด Auto, 0=ล็อกโฟกัสเพื่อปรับเอง
# 45 = White Balance: อุณหภูมิสีหน่วย Kelvin ตามที่ไดรเวอร์รองรับ
# 44 = Auto White Balance: 1=เปิด Auto, 0=ล็อกสมดุลสีเพื่อปรับเอง
# category = ชื่อหมวดภาพสำหรับโฟลเดอร์ snapshots/<category>/
# เมื่อ Auto เป็น 1 การโหลดโปรไฟล์จะไม่บังคับค่า manual ของคู่นั้น
PAIRS = [(cv2.CAP_PROP_EXPOSURE, cv2.CAP_PROP_AUTO_EXPOSURE),
         (cv2.CAP_PROP_FOCUS, cv2.CAP_PROP_AUTOFOCUS),
         (cv2.CAP_PROP_WB_TEMPERATURE, cv2.CAP_PROP_AUTO_WB)]
PROPS = [cv2.CAP_PROP_GAIN] + [p for pair in PAIRS for p in pair]
# 10=Brightness, 11=Contrast, 12=Saturation, 20=Sharpness, 22=Gamma
# 3/4=ความกว้าง/สูง, 5=FPS ที่ไดรเวอร์รายงาน (ไม่ใช่ FPS ที่วัดได้)
EXTRA = [cv2.CAP_PROP_BRIGHTNESS, cv2.CAP_PROP_CONTRAST, cv2.CAP_PROP_SATURATION,
         cv2.CAP_PROP_SHARPNESS, cv2.CAP_PROP_GAMMA, cv2.CAP_PROP_HUE, cv2.CAP_PROP_BACKLIGHT]
VIDEO = [cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS]


ANTI_FLICKER = ('', 'Off', '50 Hz', '60 Hz', 'Auto')


def save_profile(path, cap, requested, category, *, anti_flicker='', exposure_mode='', old_tone=False):
    data = {'category': category,
            'settings': {str(p): requested.get(p, cap.get(p)) for p in PROPS + EXTRA + VIDEO}}
    if data['settings'][str(cv2.CAP_PROP_AUTOFOCUS)] == 2:
        data['settings'][str(cv2.CAP_PROP_AUTOFOCUS)] = 0
    if anti_flicker not in ANTI_FLICKER or exposure_mode not in ('', 'Auto', 'Manual'):
        raise ValueError('Invalid driver setting.')
    if anti_flicker:
        data['anti_flicker'] = anti_flicker
    if old_tone:
        data['old_tone'] = True
    exposure_key = str(cv2.CAP_PROP_AUTO_EXPOSURE)
    if exposure_mode and data['settings'][exposure_key] not in (0, 1):
        data['settings'][exposure_key] = int(exposure_mode == 'Auto')
    unknown = []
    for _, auto in PAIRS:
        key = str(auto)
        if data['settings'][key] not in (0, 1):
            data['settings'][key] = None
            unknown.append(auto)
    for prop in (cv2.CAP_PROP_HUE, cv2.CAP_PROP_BACKLIGHT):
        if data['settings'][str(prop)] == -1:
            data['settings'].pop(str(prop))
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2), encoding='utf-8')
    temporary.replace(path)
    return unknown


def load_profile(path, cap, *, include_driver_note=False):
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('category'), str):
        raise ValueError('Invalid profile category.')
    settings = data.get('settings')
    if (not isinstance(settings, dict) or not {str(p) for p in PROPS} <= set(settings)
            or not set(settings) <= {str(p) for p in PROPS + EXTRA + VIDEO}):
        raise ValueError('Invalid profile settings.')
    old_tone = data.get('old_tone', False)
    if type(old_tone) is not bool:
        raise ValueError('Invalid image tone setting.')
    anti_flicker = data.get('anti_flicker', '')
    if anti_flicker not in ANTI_FLICKER:
        raise ValueError('Invalid Anti-flicker setting.')
    auto_keys = {str(auto) for _, auto in PAIRS}
    for key, value in settings.items():
        if value is None and key in auto_keys:
            continue
        if type(value) not in (int, float) or not math.isfinite(value):
            raise ValueError('Invalid profile values.')
        if key in auto_keys and value not in (0, 1):
            raise ValueError('Invalid Auto mode (DirectShow expects 0 or 1).')
    accepted, failed = {}, []
    if include_driver_note:
        before = {int(key): cap.get(int(key)) for key, value in settings.items() if value is not None}

    def apply(prop):
        value = settings[str(prop)]
        if cap.set(prop, value):
            accepted[prop] = value
            return True
        failed.append(prop)
        return False

    for prop in VIDEO:
        if str(prop) in settings and settings[str(prop)] > 0:
            apply(prop)
    for manual, auto in PAIRS:
        mode = settings[str(auto)]
        if mode is None:
            continue
        if apply(auto) and mode == 0:
            apply(manual)
    apply(cv2.CAP_PROP_GAIN)
    for prop in EXTRA:
        if str(prop) in settings:
            apply(prop)
    result = (data['category'], accepted, failed)
    if include_driver_note:
        unknown = [auto for _, auto in PAIRS if settings[str(auto)] is None]
        changed, unchanged, unconfirmed = [], [], []
        for prop, expected in accepted.items():
            actual = cap.get(prop)
            previous = before[prop]
            if prop == cv2.CAP_PROP_AUTOFOCUS:
                actual = 0 if actual == 2 else actual
                previous = 0 if previous == 2 else previous
            if not math.isclose(actual, expected, abs_tol=0.01):
                unconfirmed.append(prop)
            elif math.isclose(previous, actual, abs_tol=0.01):
                unchanged.append(prop)
            else:
                changed.append(prop)
        has_tone_settings = any(str(prop) in settings for prop in
                                (cv2.CAP_PROP_BRIGHTNESS, cv2.CAP_PROP_CONTRAST, cv2.CAP_PROP_GAMMA))
        report = (changed, unchanged, unconfirmed, has_tone_settings)
        return (*result, anti_flicker, unknown, old_tone, report)
    return result
