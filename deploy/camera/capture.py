"""Windows camera preview and tuning for a single Swift QC capture."""
import argparse
import json
from contextlib import suppress
from pathlib import Path
from time import perf_counter, sleep

import cv2
import numpy as np
from controls import CameraControls

WINDOW = 'Swift QC · Camera preview'
SNAPSHOT_SIZE = (900, 850)
# shortcut: calibrated on the LRCP camera with Old's 4100 K settings and the reference image.
OLD_TONE_CURVES = (
    ((0, 0), (50, 0), (55, 10), (60, 42), (75, 87), (100, 134),
     (125, 174), (140, 193), (255, 255)),  # Blue
    ((0, 0), (30, 2), (46, 3), (50, 6), (55, 12), (60, 32), (70, 65),
     (90, 104), (110, 148), (140, 202), (160, 232), (255, 255)),  # Green
    ((0, 0), (18, 0), (24, 4), (30, 20), (40, 68), (55, 106),
     (70, 128), (100, 200), (125, 237), (255, 255)),  # Red
)
OLD_TONE_LUT = np.stack(
    [np.interp(np.arange(256), *zip(*curve)) for curve in OLD_TONE_CURVES], axis=-1
).round().astype(np.uint8).reshape(1, 256, 3)


def apply_old_tone(frame):
    toned = cv2.LUT(frame, OLD_TONE_LUT)
    gray = cv2.cvtColor(toned, cv2.COLOR_BGR2GRAY)
    return cv2.addWeighted(toned, 0.78, cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), 0.22, 0)


def open_camera():
    cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
    try:
        if not cap.isOpened():
            raise RuntimeError('เปิดกล้อง Windows ช่อง 0 ไม่ได้ กรุณาตรวจสอบการเชื่อมต่อกล้อง')
        for prop, value in [
            (cv2.CAP_PROP_FRAME_WIDTH, 1920),
            (cv2.CAP_PROP_FRAME_HEIGHT, 1080),
            (cv2.CAP_PROP_FPS, 60),
        ]:
            if not cap.set(prop, value):
                print(f'Warning: driver did not accept property {prop} = {value}')
        return cap
    except Exception:
        cap.release()
        raise


def paper_bounds(width, height):
    # shortcut: calibrated to the reference photo; recalibrate if the camera or tray moves.
    scale = min(width / 1920, height / 1080)
    crop_width = max(1, round(SNAPSHOT_SIZE[0] * scale))
    crop_height = max(1, round(SNAPSHOT_SIZE[1] * scale))
    left = round(width * 1030 / 1920 - crop_width / 2)
    top = round(height * 528 / 1080 - crop_height / 2)
    return left, top, left + crop_width, top + crop_height


def fit_preview(frame, width, height, show_roi=True):
    longest_edge = max(width, height)
    if longest_edge > 960:
        # Let the window scale the preview without processing a full-size canvas per frame.
        width = max(1, round(width * 960 / longest_edge))
        height = max(1, round(height * 960 / longest_edge))
    frame_height, frame_width = frame.shape[:2]
    scale = min(width / frame_width, height / frame_height)
    image_width = max(1, round(frame_width * scale))
    image_height = max(1, round(frame_height * scale))
    image = cv2.resize(frame, (image_width, image_height), interpolation=cv2.INTER_LINEAR)
    if show_roi:
        left, top, right, bottom = paper_bounds(frame_width, frame_height)
        x1, x2 = (round(x * image_width / frame_width) for x in (left, right))
        y1, y2 = (round(y * image_height / frame_height) for y in (top, bottom))
        cv2.rectangle(image, (x1, y1), (max(x1, x2 - 1), max(y1, y2 - 1)), (0, 255, 0), 1)
        center = (image_width // 2, image_height // 2)
        cv2.drawMarker(image, center, (0, 0, 0), cv2.MARKER_CROSS, 24, 3)
        cv2.drawMarker(image, center, (0, 255, 255), cv2.MARKER_CROSS, 24, 1)
    if (image_width, image_height) == (width, height):
        return image
    left = (width - image_width) // 2
    top = (height - image_height) // 2
    return cv2.copyMakeBorder(image, top, height - image_height - top,
                              left, width - image_width - left, cv2.BORDER_CONSTANT, value=0)


def capture_frame(frame, full_frame):
    if full_frame:
        return frame
    left, top, right, bottom = paper_bounds(frame.shape[1], frame.shape[0])
    crop = frame[top:bottom, left:right]
    interpolation = cv2.INTER_AREA if crop.shape[1] > SNAPSHOT_SIZE[0] else cv2.INTER_LINEAR
    return cv2.resize(crop, SNAPSHOT_SIZE, interpolation=interpolation)


def publish_preview(path, frame, full_frame):
    preview = fit_preview(frame, 960, 540, show_roi=not full_frame)
    ok, encoded = cv2.imencode('.jpg', preview, [cv2.IMWRITE_JPEG_QUALITY, 75])
    if ok:
        pending = path.with_suffix('.tmp')
        pending.write_bytes(encoded.tobytes())
        # A concurrent read can briefly prevent replacement on Windows.
        with suppress(PermissionError):
            pending.replace(path)


def service_tuning(directory, controls):
    for request in directory.glob('tuning-request-*.json'):
        try:
            payload = json.loads(request.read_text(encoding='utf-8'))
            request.unlink()
        except FileNotFoundError:
            continue
        try:
            result = controls.web_action(payload['action'], payload['fields'])
        except (KeyError, TypeError, ValueError, OSError, cv2.error) as exc:
            result = {'error': str(exc)}
        response = request.with_name(request.name.replace('request-', 'response-', 1))
        pending = response.with_suffix('.tmp')
        pending.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding='utf-8')
        pending.replace(response)


def run(output, profile_dir, full_frame):
    cap = open_camera()
    controls = None
    try:
        controls = CameraControls(cap, profile_dir)
        controls.root.withdraw()
        native_preview = False
        directory = output.parent
        preview_path = directory / 'preview.jpg'
        capture_command = directory / 'capture'
        settings_command = directory / 'settings'
        next_preview = next_tuning = 0.0
        failed_frames = 0
        start, count = perf_counter(), 0
        while not controls.cancelled:
            controls.update()
            if controls.cancelled:
                return
            now = perf_counter()
            if now >= next_tuning:
                service_tuning(directory, controls)
                next_tuning = now + 0.04
            if settings_command.is_file():
                settings_command.unlink()
                if not native_preview:
                    cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL | cv2.WINDOW_FREERATIO)
                    cv2.resizeWindow(WINDOW, 960, 540)
                    native_preview = True
                controls.show()
            ok, frame = cap.read()
            if not ok or frame is None:
                failed_frames += 1
                if failed_frames >= 30:
                    raise RuntimeError('No frame received. Close other apps using this camera.')
                sleep(0.03)
                continue
            failed_frames = 0
            if controls.old_tone:
                frame = apply_old_tone(frame)
            count += 1
            now = perf_counter()
            if now >= next_preview:
                publish_preview(preview_path, frame, full_frame)
                next_preview = now + 0.125
            if now - start >= 1:
                controls.video_status.set(
                    f'Actual {frame.shape[1]}x{frame.shape[0]} | Measured {count / (now - start):.1f} FPS '
                    f'| Driver {cap.get(cv2.CAP_PROP_FPS):g} FPS')
                start, count = now, 0
            key = -1
            if native_preview:
                _, _, width, height = cv2.getWindowImageRect(WINDOW)
                if width > 0 and height > 0:
                    cv2.imshow(WINDOW, fit_preview(frame, width, height, show_roi=not full_frame))
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord('q')) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
                    with suppress(cv2.error):
                        cv2.destroyWindow(WINDOW)
                    native_preview = False
                if key in (ord('t'), ord('T')):
                    controls.show()
            if key in (ord('d'), ord('D')) or controls.driver_requested:
                controls.driver_requested = False
                cap.set(cv2.CAP_PROP_SETTINGS, 1)
                controls.refresh(reset=True)
                start, count = perf_counter(), 0
                continue
            if key in (ord('s'), ord('S')) or controls.capture_requested or capture_command.is_file():
                image = capture_frame(frame, full_frame)
                ok, encoded = cv2.imencode('.jpg', image, [cv2.IMWRITE_JPEG_QUALITY, 95])
                if not ok:
                    raise RuntimeError('Could not encode camera image.')
                output.write_bytes(encoded.tobytes())
                return
    finally:
        try:
            if controls is not None:
                controls.close()
        finally:
            cap.release()
            cv2.destroyAllWindows()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('profile_dir', type=Path)
    parser.add_argument('--full-frame', action='store_true')
    args = parser.parse_args()
    run(args.output, args.profile_dir, args.full_frame)


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, cv2.error) as exc:
        raise SystemExit(str(exc)) from exc
