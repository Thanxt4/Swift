"""
QC Inspection System — FastAPI Backend
รัน: python deploy/main.py (http://127.0.0.1:8080)

ใช้ SQLite (ไม่ต้องติดตั้งอะไรเพิ่ม)
ไฟล์ DB: ~/QC_Inspection_Results/qc_inspection.db
"""
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, FileResponse, StreamingResponse, RedirectResponse, Response
import auth
from pathlib import Path
from urllib.parse import quote
import re
import asyncio
from contextvars import ContextVar
import json
import subprocess
import sys
import tempfile
from local_config import (
    DB_PATH, FINISHED_MODEL_CONFIGS, FINISHED_MODEL_SETS, MODEL_CONFIGS,
    MODEL_EXTENSIONS, MODEL_SETS, MP1_INGREDIENTS, SAVE_ROOT, find_finished_model_files, read_model_selection,
)
from fastapi import APIRouter, Depends, FastAPI, File, UploadFile, Form, Request, Query, HTTPException
from typing import Literal, Optional, List
from uuid import UUID, uuid4
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
import uvicorn
import cv2
import numpy as np
import base64
import sqlite3
import threading
import os
import datetime
import base64, os
import io
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.chart import BarChart, Reference
from ultralytics import YOLO
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

# ─────────────────────────────────────────
#  SQLITE CONFIG  (ไม่ต้องติดตั้งอะไรเพิ่ม)
# ─────────────────────────────────────────
DB_TABLE = "inspection_history"
_db_lock = threading.Lock()
FINISHED_ROOT = SAVE_ROOT / "finished"
finished_inspection = ContextVar("finished_inspection", default=False)


def inspection_root():
    return FINISHED_ROOT if finished_inspection.get() else SAVE_ROOT


def inspection_db():
    return FINISHED_ROOT / DB_PATH.name if finished_inspection.get() else DB_PATH

def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(inspection_db(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def _migrate_add_columns(columns: list):
    """เพิ่ม column ใหม่เข้า DB เดิมที่มีอยู่แล้ว (idempotent)"""
    with _db_lock:
        conn = get_conn()
        cur  = conn.cursor()
        cur.execute(f"PRAGMA table_info({DB_TABLE})")
        existing = {row[1] for row in cur.fetchall()}
        for col_name, col_def in columns:
            if col_name not in existing:
                cur.execute(f"ALTER TABLE {DB_TABLE} ADD COLUMN {col_name} {col_def}")
                print(f"  🔧 Migration: added column '{col_name}' to {DB_TABLE}")
            else:
                print(f"  ✅ Migration: column '{col_name}' already exists")
        conn.commit()
        conn.close()

def init_db():
    """สร้างตาราง inspection_history ถ้ายังไม่มี"""
    inspection_db().parent.mkdir(parents=True, exist_ok=True)
    with _db_lock:
        conn = get_conn()
        conn.execute(f"""
            CREATE TABLE IF NOT EXISTS {DB_TABLE} (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp       TEXT    NOT NULL,
                model_used      TEXT    NOT NULL,
                model_set       TEXT    NOT NULL DEFAULT 'MI3',
                confidence      REAL    NOT NULL DEFAULT 0,
                potato          INTEGER NOT NULL DEFAULT 0,
                peas            INTEGER NOT NULL DEFAULT 0,
                carrot          INTEGER NOT NULL DEFAULT 0,
                french_bean     INTEGER NOT NULL DEFAULT 0,
                barley          INTEGER NOT NULL DEFAULT 0,
                sweetpotato     INTEGER NOT NULL DEFAULT 0,
                apple           INTEGER NOT NULL DEFAULT 0,
                purple_potato   INTEGER NOT NULL DEFAULT 0,
                red_rice        INTEGER NOT NULL DEFAULT 0,
                total           INTEGER NOT NULL DEFAULT 0,
                orig_image          TEXT NULL,
                annot_image         TEXT NULL,
                notes               TEXT NULL,
                remark              TEXT NULL,
                final_grade         TEXT NULL,
                grade_potato        TEXT NULL,
                grade_peas          TEXT NULL,
                grade_carrot        TEXT NULL,
                grade_french_bean   TEXT NULL,
                grade_barley        TEXT NULL,
                grade_sweetpotato   TEXT NULL,
                grade_apple         TEXT NULL,
                grade_purple_potato TEXT NULL,
                grade_red_rice      TEXT NULL,
                chicken_weight      REAL NULL,
                beef_weight         REAL NULL,
                total_weight        REAL NULL,
                approved_by         TEXT NULL,
                checked_by          TEXT NULL,
                created_at          TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
        """)
        conn.commit()
        conn.close()
    print(f"  ✅ DB: SQLite ready → {inspection_db()}")
    # ── Migration: เพิ่ม column ใหม่ถ้ายังไม่มี (สำหรับ DB เดิม) ──
    _migrate_add_columns([
        ("total_weight", "REAL NULL"),
        ("checked_by",   "TEXT NULL"),
        ("remark",       "TEXT NULL"),
        ("mp1_french_bean",   "REAL NULL"),
        ("mp1_purple_potato", "REAL NULL"),
        ("mp1_pumpkin",       "REAL NULL"),
        ("mp1_brown_rice",    "REAL NULL"),
        ("duck_weight",       "REAL NULL"),
        ("mb1_barley",        "REAL NULL"),
        ("mb1_carrot",        "REAL NULL"),
        # ── AI Accuracy Target 0.5: จำนวนชิ้นที่ AI confidence ต่ำกว่า 0.5 (นับตอน analyze) ──
        ("lowconf_potato",        "INTEGER NULL DEFAULT 0"),
        ("lowconf_peas",          "INTEGER NULL DEFAULT 0"),
        ("lowconf_carrot",        "INTEGER NULL DEFAULT 0"),
        ("lowconf_french_bean",   "INTEGER NULL DEFAULT 0"),
        ("lowconf_barley",        "INTEGER NULL DEFAULT 0"),
        ("lowconf_sweetpotato",   "INTEGER NULL DEFAULT 0"),
        ("lowconf_apple",         "INTEGER NULL DEFAULT 0"),
        ("lowconf_purple_potato", "INTEGER NULL DEFAULT 0"),
        ("lowconf_red_rice",      "INTEGER NULL DEFAULT 0"),
        # ── Error ที่หน้างานกรอกเอง (แยกตามวัตถุดิบ, ไม่มีสำหรับเนื้อสัตว์) ──
        ("err_potato",        "INTEGER NULL DEFAULT 0"),
        ("err_peas",          "INTEGER NULL DEFAULT 0"),
        ("err_carrot",        "INTEGER NULL DEFAULT 0"),
        ("err_french_bean",   "INTEGER NULL DEFAULT 0"),
        ("err_barley",        "INTEGER NULL DEFAULT 0"),
        ("err_sweetpotato",   "INTEGER NULL DEFAULT 0"),
        ("err_apple",         "INTEGER NULL DEFAULT 0"),
        ("err_purple_potato", "INTEGER NULL DEFAULT 0"),
        ("err_red_rice",      "INTEGER NULL DEFAULT 0"),
        # ── ไลน์ผลิต (Cup3 / Cup9 / Cup10) — เลือกจากหน้า Inspection ──
        ("production_line",   "TEXT NULL"),
    ])

# ── รายชื่อวัตถุดิบ (canonical key) ที่รองรับ low-confidence / manual error tracking ──
RAWMAT_KEYS = ["potato", "peas", "carrot", "french_bean", "barley",
               "sweetpotato", "apple", "purple_potato", "red_rice"]

# ── canonical key -> model name(s) ที่รวมกันเป็น key นั้น (ตรงกับการรวม counts ด้านล่าง) ──
RAWMAT_MODEL_MAP = {
    "potato":        ["Potato Model"],
    "peas":          ["Peas Model"],
    "carrot":        ["Carrot Model", "Carrot MJ2 Model"],
    "french_bean":   ["French Bean Model", "French Bean MA2 Model"],
    "barley":        ["Barley Model"],
    "sweetpotato":   ["Sweetpotato Model"],
    "apple":         ["Apple Model"],
    "purple_potato": ["PurplePotato Model", "PurplePotato MK2 Model"],
    "red_rice":      ["RedRice Model"],
}

# ── เกณฑ์ AI Accuracy Target — ชิ้นที่ AI confidence ต่ำกว่านี้ถือว่าต่ำกว่าเป้า ──
LOW_CONF_THRESHOLD = 0.5

# ─────────────────────────────────────────
#  MODEL CONFIGS
# ─────────────────────────────────────────
# ── Raw material map ใช้ร่วมกันระหว่าง export_excel() และ monthly report endpoints ──
# แต่ละ tuple: (คอลัมน์ count, คอลัมน์ grade) — ชื่อคอลัมน์จริงใน DB_TABLE
MONTHLY_RAWMAT_MAP = {
    "MI3": [("potato","grade_potato"), ("peas","grade_peas"), ("carrot","grade_carrot")],
    "MA2": [("carrot","grade_carrot"), ("french_bean","grade_french_bean")],
    "MF1": [("barley","grade_barley"), ("sweetpotato","grade_sweetpotato"), ("apple","grade_apple")],
    "MJ2": [("purple_potato","grade_purple_potato"), ("peas","grade_peas"), ("carrot","grade_carrot")],
    "MK2": [("red_rice","grade_red_rice"), ("purple_potato","grade_purple_potato"), ("french_bean","grade_french_bean")],
    "MH1": [],   # ไม่มี raw material ให้นับ
    "MB1": [("carrot","grade_carrot"), ("barley","grade_barley")],   # ไม่มีเกรด (grade คอลัมน์จะว่างเสมอ)
}
RAWMAT_LABELS = {
    "potato":"Potato","peas":"Peas","carrot":"Carrot","french_bean":"French Bean",
    "barley":"Barley","sweetpotato":"Sweetpotato","apple":"Apple",
    "purple_potato":"Purple Potato","red_rice":"Red Rice",
}

# ─────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────
def hex_to_bgr(hex_str: str):
    h = hex_str.lstrip("#")
    r, g, b = (int(h[i:i+2], 16) for i in (0, 2, 4))
    return (b, g, r)

def encode_img(canvas) -> str:
    _, buf = cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return base64.b64encode(buf).decode()

def get_contour_mask(img_orig: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> np.ndarray:
    h, w = img_orig.shape[:2]
    mask_out = np.zeros((h, w), dtype=np.uint8)

    pad = 3
    rx1, ry1 = max(0, x1-pad), max(0, y1-pad)
    rx2, ry2 = min(w, x2+pad), min(h, y2+pad)
    roi_w, roi_h = rx2 - rx1, ry2 - ry1

    if roi_w < 8 or roi_h < 8:
        cv2.rectangle(mask_out, (x1,y1),(x2,y2), 255, -1)
        return mask_out

    roi = img_orig[ry1:ry2, rx1:rx2]

    try:
        gc_mask   = np.zeros(roi.shape[:2], np.uint8)
        bgd_model = np.zeros((1,65), np.float64)
        fgd_model = np.zeros((1,65), np.float64)
        border    = max(2, min(roi_w, roi_h) // 6)
        rect      = (border, border, roi_w - border*2, roi_h - border*2)
        cv2.grabCut(roi, gc_mask, rect, bgd_model, fgd_model, 3, cv2.GC_INIT_WITH_RECT)
        fg_mask   = np.where((gc_mask == cv2.GC_FGD) | (gc_mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)

        if fg_mask.sum() < (roi_w * roi_h * 0.05 * 255):
            raise ValueError("GrabCut too sparse")
    except Exception:
        gray    = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        blur    = cv2.GaussianBlur(gray, (5,5), 0)
        _, fg_mask = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    kernel  = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5,5))
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_CLOSE, kernel, iterations=2)
    fg_mask = cv2.morphologyEx(fg_mask, cv2.MORPH_OPEN,  kernel, iterations=1)

    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if contours:
        c  = max(contours, key=cv2.contourArea)
        c += np.array([rx1, ry1])
        cv2.drawContours(mask_out, [c], -1, 255, -1)
    else:
        cv2.rectangle(mask_out, (x1,y1),(x2,y2), 255, -1)

    return mask_out


def make_mask_canvas(img_orig: np.ndarray, boxes: list, bgr: tuple, alpha: float = 0.60) -> np.ndarray:
    if not boxes:
        return img_orig.copy()

    h, w = img_orig.shape[:2]
    combined_mask = np.zeros((h, w), dtype=np.uint8)
    for (x1, y1, x2, y2) in boxes:
        m = get_contour_mask(img_orig, x1, y1, x2, y2)
        combined_mask = cv2.bitwise_or(combined_mask, m)

    colored = np.zeros_like(img_orig)
    colored[combined_mask > 0] = bgr

    glow    = cv2.GaussianBlur(colored, (31, 31), 0)
    canvas  = cv2.addWeighted(img_orig, 1.0, glow, 0.8, 0)
    overlay = canvas.copy()
    overlay[combined_mask > 0] = bgr
    result  = cv2.addWeighted(overlay, alpha, canvas, 1.0 - alpha, 0)
    return result

# ─────────────────────────────────────────
#  PATHS  (เก็บไฟล์รูปไว้ที่ folder เดิม)
# ─────────────────────────────────────────
for root in (SAVE_ROOT, FINISHED_ROOT):
    for sub in ("images/original", "images/annotated"):
        (root / sub).mkdir(parents=True, exist_ok=True)

# ─────────────────────────────────────────
#  URL สำหรับรูปผลตรวจ
# ─────────────────────────────────────────

def path_to_url(p: str, subfolder: str = None) -> str:
    """แปลง local path → URL สำหรับเข้าถึงจากเครื่องอื่น

    หมายเหตุ: ไม่ใช้ os.path.relpath เทียบกับ SAVE_ROOT อีกต่อไป เพราะ record
    เก่าที่ย้ายมาจาก server เดิม อาจมี path เดิม (คนละ drive/โฟลเดอร์) เก็บอยู่ใน DB
    ทำให้ relpath error (ต่าง drive) แล้ว catch เงียบๆ กลายเป็น URL ว่าง
    แทนที่ด้วยการหยิบแค่ชื่อไฟล์ แล้วประกอบ URL ใหม่จาก subfolder ปัจจุบัน
    (ไฟล์รูปจริงถูกย้ายไปอยู่ที่ SAVE_ROOT/images/<subfolder> แล้วบน server ใหม่)
    """
    if not p:
        return ""
    try:
        filename = os.path.basename(p.replace("\\", "/"))
        if not filename:
            return ""
        if not subfolder:
            subfolder = "annotated" if "annot" in p.replace("\\", "/").lower() else "original"
        prefix = "/finished" if finished_inspection.get() else ""
        return f"{prefix}/images/{subfolder}/{quote(filename)}"
    except Exception:
        return ""

# ─────────────────────────────────────────
#  FASTAPI  (สร้าง app ก่อน — ย้ายขึ้นมาจาก บรรทัด 276)
# ─────────────────────────────────────────
app = FastAPI(title="QC Inspection API")
inspection_api = APIRouter()
app.mount("/camera-assets", StaticFiles(directory=Path(__file__).resolve().parent / "camera" / "web"), name="camera-assets")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/images", StaticFiles(directory=os.path.join(SAVE_ROOT, "images")), name="images")

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    print(f"\n  ❌ [Validation Error] {request.url}")
    print(f"     Errors: {exc.errors()}")
    return JSONResponse(
        status_code=422,
        content={"error": "Validation error", "detail": exc.errors()},
    )

# ─────────────────────────────────────────
#  INIT DB
# ─────────────────────────────────────────
try:
    init_db()
except Exception as e:
    print(f"  ❌ DB init error: {e}")
finished_token = finished_inspection.set(True)
try:
    init_db()
    _migrate_add_columns([("mp1_counts", "TEXT")])
except Exception as e:
    print(f"  ❌ Finished DB init error: {e}")
finally:
    finished_inspection.reset(finished_token)

try:
    auth.init_auth(DB_PATH)
except Exception as e:
    print(f"  ❌ Auth init error: {e}")

# ─────────────────────────────────────────
#  LOAD MODELS
# ─────────────────────────────────────────
# โหลด + warmup โมเดล "เบื้องหลัง" หลัง server เปิดแล้ว
#  - หน้าเว็บ / Login ใช้ได้ทันที ไม่ต้องรอโมเดล
#  - โมเดลแต่ละตัวจะถูกใส่ใน `models` หลัง warmup เสร็จเท่านั้น
#  - /api/analyze ที่เข้ามาก่อนโมเดลพร้อม จะรอเฉพาะโมเดลที่ต้องใช้
models = {}
_model_ready = {name: threading.Event() for name in MODEL_CONFIGS}   # set เมื่อโหลดเสร็จ (สำเร็จหรือพัง)
_model_error = {}                                                    # name → error message
# Product overrides are used only by Finished Product. Intermediate uses the ingredient weights.
finished_models = {}
finished_model_ready = {}
finished_model_errors = {}
PRODUCT_LABEL_ALIASES = {
    "FrenchBean": {"greenbean", "yardlongbean"},
    "PurplePotato": {"purplesweetpotato"},
    "RedRice": {"brownrice"},
    "Pumpkin": {"punpkin"},
}
MODEL_WAIT_TIMEOUT = 600  # วินาที: เวลารอสูงสุดของ /api/analyze ถ้าโมเดลยังไม่พร้อม


def _load_and_warmup(name, path):
    t = time.time()
    try:
        task = MODEL_CONFIGS[name]["task"] if path.suffix.lower() == ".onnx" else None
        m = YOLO(str(path), task=task)
        dummy = np.zeros((640, 640, 3), dtype=np.uint8)
        labels = m.predict(source=dummy, conf=0.5, verbose=False)[0].names
        classes = None
        if len(labels) > 1:
            expected_label = MODEL_CONFIGS[name]["short"].casefold()
            classes = [
                class_id for class_id, label in labels.items()
                if re.sub(r"[^a-z0-9]", "", label.casefold()) == expected_label
            ]
            if not classes:
                raise ValueError(f"Model has no class matching {MODEL_CONFIGS[name]['short']}")
        models[name] = (m, classes)
        print(f"  ✅ {name} ready ({time.time() - t:.1f}s)")
    except Exception as e:
        _model_error[name] = str(e)
        print(f"  ❌ {name}: {e}")
    finally:
        _model_ready[name].set()


def _load_finished_model(code, path):
    try:
        if path.suffix.lower() not in MODEL_EXTENSIONS or not path.is_file():
            raise ValueError("ไฟล์โมเดลไม่มีอยู่หรือไม่ใช่ .pt / .onnx")
        task = None
        if path.suffix.lower() == ".onnx":
            from onnxruntime import InferenceSession

            session = InferenceSession(str(path), providers=["CPUExecutionProvider"])
            task = session.get_modelmeta().custom_metadata_map.get("task") or "detect"
            del session
        model = YOLO(str(path), task=task)
        dummy = np.zeros((640, 640, 3), dtype=np.uint8)
        prediction = model.predict(source=dummy, conf=0.5, verbose=False)[0]
        if prediction.boxes is None:
            raise ValueError("ใช้ไฟล์โมเดลสำหรับ Detect หรือ Segment")
        labels = prediction.names
        normalized = {class_id: re.sub(r"[^a-z0-9]", "", label.casefold())
                      for class_id, label in labels.items()}
        owners = {}
        for ingredient in FINISHED_MODEL_SETS[code]:
            short = FINISHED_MODEL_CONFIGS[ingredient]["short"]
            aliases = {short.casefold()} | PRODUCT_LABEL_ALIASES.get(short, set())
            matches = {class_id: ingredient for class_id, label in normalized.items() if label in aliases}
            if not matches:
                raise ValueError(f"โมเดลไม่มีคลาส {short}")
            owners.update(matches)
        finished_models[code] = (model, owners)
        print(f"  ✅ Finished {code} ready")
    except Exception as exc:
        finished_model_errors[code] = str(exc)
        print(f"  ❌ Finished {code}: {exc}")
    finally:
        finished_model_ready[code].set()


def _load_all_models(selection):
    t0 = time.time()
    workers = max(1, int(os.environ.get("QC_LOAD_WORKERS", "4")))
    print(f"Loading + warming up models in background ({workers} at a time)…")
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for code in finished_model_ready:
            ex.submit(_load_finished_model, code, Path(selection[code]))
        for name, config in MODEL_CONFIGS.items():
            path = Path(selection.get(name, config["path"]))
            if path.suffix.lower() not in MODEL_EXTENSIONS or not path.is_file():
                _model_error[name] = "Select an existing .pt or .onnx file"
                _model_ready[name].set()
                continue
            ex.submit(_load_and_warmup, name, path)
    print(f"  ⏱  models ready in {time.time() - t0:.1f}s ({len(models)} ingredient, {len(finished_models)} product)")


@app.on_event("startup")
def _start_model_loading():
    try:
        selection = read_model_selection()
    except (OSError, ValueError) as exc:
        selection = {}
        print(f"Cannot read model selection: {exc}")
    selection.update(find_finished_model_files())
    finished_model_ready.update({
        code: threading.Event() for code in FINISHED_MODEL_SETS
        if selection.get(code)
    })
    threading.Thread(target=_load_all_models, args=(selection,), name="model-loader", daemon=True).start()


async def _wait_models(names) -> None:
    """รอจนโมเดลที่ระบุโหลดเสร็จ (ไม่บล็อก event loop)"""
    pending = [n for n in names if n in _model_ready and not _model_ready[n].is_set()]
    if not pending:
        return
    print(f"  ⏳ [analyze] waiting for models: {pending}")
    deadline = time.time() + MODEL_WAIT_TIMEOUT
    for n in pending:
        left = max(0.0, deadline - time.time())
        await asyncio.to_thread(_model_ready[n].wait, left)


# ──────────────────────────────────────────────────────
#  /api/analyze  — POST
# ──────────────────────────────────────────────────────
def _iou_boxes(a: dict, b: dict) -> float:
    """คำนวณ IoU ระหว่าง 2 boxes (dict ที่มี x1,y1,x2,y2)"""
    ix1 = max(a["x1"], b["x1"]); iy1 = max(a["y1"], b["y1"])
    ix2 = min(a["x2"], b["x2"]); iy2 = min(a["y2"], b["y2"])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    if inter == 0:
        return 0.0
    aa = (a["x2"] - a["x1"]) * (a["y2"] - a["y1"])
    ab = (b["x2"] - b["x1"]) * (b["y2"] - b["y1"])
    union = aa + ab - inter
    return inter / union if union > 0 else 0.0


@inspection_api.post("/api/analyze")
async def analyze(
    file:          UploadFile = File(...),
    conf:          float      = Form(0.40),
    model_set:     str        = Form("MI3"),
    cross_nms:     str        = Form("true"),    # "true" / "false"
    separate_bbox_labels: bool = Form(False),
    cross_nms_iou: float      = Form(0.50),      # IoU threshold สำหรับ cross-class NMS
):
    try:
        model_set     = model_set.upper().strip()
        is_finished = finished_inspection.get()
        separate_labels = is_finished and separate_bbox_labels
        is_mp1 = is_finished and model_set == "MP1"
        configs = FINISHED_MODEL_CONFIGS if is_mp1 else MODEL_CONFIGS
        active_models = (FINISHED_MODEL_SETS if is_finished else MODEL_SETS).get(
            model_set, MODEL_SETS.get(model_set, MODEL_SETS["MI3"])
        )

        product = None
        product_ready = finished_model_ready.get(model_set) if finished_inspection.get() else None
        if product_ready is not None:
            await asyncio.to_thread(product_ready.wait, MODEL_WAIT_TIMEOUT)
            product = finished_models.get(model_set)
            unavailable = [finished_model_errors.get(model_set, "กำลังโหลดโมเดล")] if product is None else []
        elif is_mp1:
            unavailable = ["ยังไม่ได้เลือกไฟล์โมเดล MP1"]
        else:
            await _wait_models(active_models)
            unavailable = [name for name in active_models if name not in models]
        if unavailable:
            return JSONResponse(
                {"error": f"{model_set}: โมเดลยังไม่พร้อม ({', '.join(unavailable)}) "
                          "ตรวจสอบไฟล์โมเดลแล้วเปิดเซิร์ฟเวอร์ใหม่"},
                status_code=503,
            )
        do_cross_nms  = cross_nms.strip().lower() == "true"
        print(f"  [analyze] model_set={model_set}  active={active_models}  cross_nms={do_cross_nms}  iou={cross_nms_iou}")

        data  = await file.read()
        nparr = np.frombuffer(data, np.uint8)
        img   = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            return JSONResponse({"error": "Cannot decode image"}, status_code=400)

        img_h, img_w  = img.shape[:2]
        img_total_px  = img_h * img_w

        canvas_all = img.copy()
        canvas_per = {m: img.copy() for m in active_models}
        boxes_per  = {m: [] for m in active_models}

        # ✅ FIX: init counts ด้วย 0 ทุก model ใน configs
        counts     = {m: 0 for m in configs}
        area_stats = {}

        t_start     = time.perf_counter()
        t_per_model = {}

        # ── Phase 1: Parallel inference ──────────────────────────────
        def _infer(m):
            t0  = time.perf_counter()
            model, classes = models[m]
            res = model.predict(source=img, conf=conf, classes=classes, verbose=False)
            ms  = round((time.perf_counter() - t0) * 1000, 1)
            return m, res, ms

        raw_results = {}
        product_classes = None
        if product is not None:
            model, product_classes = product
            t0 = time.perf_counter()
            results = model.predict(source=img, conf=conf, classes=list(product_classes), verbose=False)
            elapsed = round((time.perf_counter() - t0) * 1000, 1)
            for index, name in enumerate(active_models):
                raw_results[name] = (results, elapsed if index == 0 else 0.0)
        elif active_models:
            with ThreadPoolExecutor(max_workers=len(active_models)) as ex:
                futures = {ex.submit(_infer, m): m for m in active_models}
                for fut in as_completed(futures):
                    m, res, ms = fut.result()
                    raw_results[m] = (res, ms)

        # ── Phase 2: รวบรวม detections ทุก model ────────────────────
        all_det = []  # [{m, bgr, short, x1,y1,x2,y2, conf_val}, ...]
        for m in active_models:
            if m not in raw_results:
                continue
            results, elapsed = raw_results[m]
            t_per_model[m]   = elapsed

            cfg       = configs[m]
            bgr       = hex_to_bgr(cfg["color_hex"])
            boxes_raw = results[0].boxes

            for box in boxes_raw:
                if product_classes is not None and product_classes.get(int(box.cls[0])) != m:
                    continue
                coords = box.xyxy[0].cpu().numpy().flatten().astype(int)
                if len(coords) < 4:
                    continue
                x1, y1, x2, y2 = int(coords[0]), int(coords[1]), int(coords[2]), int(coords[3])
                x1, y1 = max(0, x1), max(0, y1)
                x2, y2 = min(img_w, x2), min(img_h, y2)
                if x2 <= x1 or y2 <= y1:
                    continue  # skip degenerate box
                all_det.append({
                    "m": m, "bgr": bgr, "short": cfg["short"],
                    "x1": x1, "y1": y1, "x2": x2, "y2": y2,
                    "conf_val": float(box.conf[0]),
                })

        # ── Cross-class NMS ──────────────────────────────────────────
        if do_cross_nms and len(all_det) > 1:
            all_det.sort(key=lambda d: d["conf_val"], reverse=True)
            suppressed = [False] * len(all_det)
            for i in range(len(all_det)):
                if suppressed[i]:
                    continue
                for j in range(i + 1, len(all_det)):
                    if suppressed[j]:
                        continue
                    if _iou_boxes(all_det[i], all_det[j]) >= cross_nms_iou:
                        suppressed[j] = True
            kept    = [d for d, s in zip(all_det, suppressed) if not s]
            removed = len(all_det) - len(kept)
            if removed:
                print(f"  [cross_nms] removed {removed} overlapping boxes (iou≥{cross_nms_iou})")
            all_det = kept

        label_layers = {"annot_all": []}
        labels_per_model = {name: [] for name in active_models}
        for detection in all_det:
            name, color = detection["m"], detection["bgr"]
            x1, y1, x2, y2 = (detection[key] for key in ("x1", "y1", "x2", "y2"))
            label = f"{detection['short']} {detection['conf_val']:.2f}"
            baseline = y1 - 6 if y1 > 16 else y1 + 14
            for canvas in (canvas_all, canvas_per[name]):
                cv2.rectangle(canvas, (x1, y1), (x2, y2), color, 2)
                if not separate_labels:
                    cv2.putText(canvas, label, (x1, baseline), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 4)
                    cv2.putText(canvas, label, (x1, baseline), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
            if separate_labels:
                item = [x1, baseline, label, configs[name]["color_hex"]]
                label_layers["annot_all"].append(item)
                labels_per_model[name].append(item)

        # ── สรุป counts และ area_stats ────────────────────────────────
        # ✅ FIX: ใช้ short name เป็น key ของ area_stats เพื่อให้ frontend อ่านได้ทุก model_set
        for m in active_models:
            dets_m      = [d for d in all_det if d["m"] == m]
            counts[m]   = len(dets_m)
            box_px_list = [(d["x2"]-d["x1"])*(d["y2"]-d["y1"]) for d in dets_m]
            boxes_per[m] = [(d["x1"],d["y1"],d["x2"],d["y2"]) for d in dets_m]
            total_model_px = sum(box_px_list)

            short_key = configs[m]["short"]
            if short_key not in area_stats:
                area_stats[short_key] = {
                    "count":    0,
                    "boxes_px": [],
                    "total_px": 0,
                    "pct":      0,
                    "avg_px":   0,
                }
            area_stats[short_key]["count"]    += len(dets_m)
            area_stats[short_key]["boxes_px"] += box_px_list
            area_stats[short_key]["total_px"] += total_model_px
            area_stats[short_key]["pct"]       = round(area_stats[short_key]["total_px"] / img_total_px * 100, 2) if img_total_px > 0 else 0
            area_stats[short_key]["avg_px"]    = round(area_stats[short_key]["total_px"] / area_stats[short_key]["count"]) if area_stats[short_key]["count"] > 0 else 0

        mask_per = {}
        for m in active_models:
            bgr = hex_to_bgr(configs[m]["color_hex"])
            mask_per[m] = make_mask_canvas(img, boxes_per[m], bgr, alpha=0.50)

        combined_all = np.zeros((img_h, img_w), dtype=np.uint8)
        colored_all  = np.zeros_like(img)
        for m in active_models:
            bgr = hex_to_bgr(configs[m]["color_hex"])
            for (x1, y1, x2, y2) in boxes_per[m]:
                m_mask = get_contour_mask(img, x1, y1, x2, y2)
                colored_all[m_mask > 0] = bgr
                combined_all = cv2.bitwise_or(combined_all, m_mask)
        glow_all    = cv2.GaussianBlur(colored_all, (31, 31), 0)
        canvas_g    = cv2.addWeighted(img, 1.0, glow_all, 0.8, 0)
        overlay_all = canvas_g.copy()
        for m in active_models:
            bgr = hex_to_bgr(configs[m]["color_hex"])
            for (x1, y1, x2, y2) in boxes_per[m]:
                m_mask = get_contour_mask(img, x1, y1, x2, y2)
                overlay_all[m_mask > 0] = bgr
        mask_all = cv2.addWeighted(overlay_all, 0.60, canvas_g, 0.40, 0)

        # ── AI Accuracy Target 0.5: นับจำนวนชิ้นที่ AI confidence ต่ำกว่า LOW_CONF_THRESHOLD ──
        # ── (ค่า conf_val ต่อชิ้นที่คำนวณไว้แล้วใน all_det — ไม่เกี่ยวกับ conf slider ที่ใช้กรองตอน predict) ──
        low_conf = {}
        for key, model_names in RAWMAT_MODEL_MAP.items():
            low_conf[key] = sum(
                1 for d in all_det
                if d["m"] in model_names and d["conf_val"] < LOW_CONF_THRESHOLD
            )

        # ✅ FIX: ใช้ .get(..., 0) ทุกตัว — ป้องกัน KeyError เมื่อ model ไม่อยู่ใน active set
        potato        = counts.get("Potato Model", 0)
        peas          = counts.get("Peas Model", 0)
        carrot        = counts.get("Carrot Model", 0) + counts.get("Carrot MJ2 Model", 0)
        french_bean   = counts.get("French Bean Model", 0) + counts.get("French Bean MA2 Model", 0)
        barley        = counts.get("Barley Model", 0)
        sweetpotato   = counts.get("Sweetpotato Model", 0)
        apple         = counts.get("Apple Model", 0)
        purple_potato = counts.get("PurplePotato Model", 0) + counts.get("PurplePotato MK2 Model", 0)
        red_rice      = counts.get("RedRice Model", 0)
        total         = sum(counts.values())

        # ✅ FIX: รับ model name หลายตัว — วนหาตัวที่ active จริงใน canvas_per/mask_per
        def get_annot(key, *model_names):
            for name in model_names:
                if name in canvas_per:
                    if separate_labels:
                        label_layers[key] = labels_per_model[name]
                    return encode_img(canvas_per[name])
            if separate_labels:
                label_layers[key] = label_layers["annot_all"]
            return encode_img(canvas_all)

        def get_mask(*model_names):
            for name in model_names:
                if name in mask_per:
                    return encode_img(mask_per[name])
            return encode_img(mask_all)

        t_total_ms  = round((time.perf_counter() - t_start) * 1000, 1)
        t_inference = sum(t_per_model.values())
        t_overhead  = round(t_total_ms - t_inference, 1)

        print(f"  [timing] total={t_total_ms}ms  inference={t_inference}ms  overhead={t_overhead}ms")
        print(f"  [counts] potato={potato} peas={peas} carrot={carrot} french_bean={french_bean} barley={barley} sweetpotato={sweetpotato} apple={apple} purple_potato={purple_potato} red_rice={red_rice} total={total}")

        return {
            "status":           "ok",
            "model_set":        model_set,
            "active_models":    active_models,
            "confidence":       conf,
            "potato":           potato,
            "peas":             peas,
            "carrot":           carrot,
            "french_bean":      french_bean,
            "barley":           barley,
            "sweetpotato":      sweetpotato,
            "apple":            apple,
            "purple_potato":    purple_potato,
            "red_rice":         red_rice,
            "total":            total,
            **({"mp1_counts": {key: counts[name] for key, name in MP1_INGREDIENTS.items()}} if is_mp1 else {}),
            "low_conf":            low_conf,
            "low_conf_threshold":  LOW_CONF_THRESHOLD,
            "img_width":        img_w,
            "img_height":       img_h,
            "img_total_px":     img_total_px,
            "annot_all":         encode_img(canvas_all),
            "annot_potato":      get_annot("annot_potato", "Potato Model"),
            "annot_peas":        get_annot("annot_peas", "Peas Model"),
            "annot_carrot":      get_annot("annot_carrot", "Carrot Model", "Carrot MJ2 Model"),
            "annot_french_bean": get_annot("annot_french_bean", "French Bean Model", "French Bean MA2 Model"),
            "annot_barley":      get_annot("annot_barley", "Barley Model"),
            "annot_sweetpotato": get_annot("annot_sweetpotato", "Sweetpotato Model"),
            "annot_apple":       get_annot("annot_apple", "Apple Model"),
            "annot_purple_potato": get_annot("annot_purple_potato", "PurplePotato Model", "PurplePotato MK2 Model"),
            "annot_red_rice":    get_annot("annot_red_rice", "RedRice Model"),
            "mask_all":          encode_img(mask_all),
            "mask_potato":       get_mask("Potato Model"),
            "mask_peas":         get_mask("Peas Model"),
            "mask_carrot":       get_mask("Carrot Model", "Carrot MJ2 Model"),
            "mask_french_bean":  get_mask("French Bean Model", "French Bean MA2 Model"),
            "mask_barley":       get_mask("Barley Model"),
            "mask_sweetpotato":  get_mask("Sweetpotato Model"),
            "mask_apple":        get_mask("Apple Model"),
            "mask_purple_potato": get_mask("PurplePotato Model", "PurplePotato MK2 Model"),
            "mask_red_rice":     get_mask("RedRice Model"),
            "area_stats":        area_stats,
            "time_total_ms":     t_total_ms,
            "time_inference_ms": t_inference,
            "time_overhead_ms":  t_overhead,
            "time_per_model_ms": t_per_model,
            **({"bbox_labels": label_layers} if separate_labels else {}),
        }

    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print(f"  ❌ /api/analyze error:\n{tb}")
        return JSONResponse({"error": str(e), "traceback": tb}, status_code=500)


# ──────────────────────────────────────────────────────
#  /api/save  — POST
# ──────────────────────────────────────────────────────
@inspection_api.post("/api/save")
async def save_result(
    file:        UploadFile = File(...),
    annot_b64:   str        = Form(""),
    model:       str        = Form("All Models"),
    model_set:   str        = Form("MI3"),
    production_line: str    = Form(""),
    mp1_counts:  str        = Form(""),
    conf:        str        = Form("0.4"),
    potato:      str        = Form("0"),
    peas:        str        = Form("0"),
    carrot:      str        = Form("0"),
    french_bean: str        = Form("0"),
    barley:      str        = Form("0"),
    sweetpotato: str        = Form("0"),
    apple:       str        = Form("0"),
    purple_potato: str      = Form("0"),
    red_rice:    str        = Form("0"),
    total:       str        = Form("0"),
    notes:       str        = Form(""),
    remark:      str        = Form(""),
    final_grade:         str = Form(""),
    grade_potato:        str = Form(""),
    grade_peas:          str = Form(""),
    grade_carrot:        str = Form(""),
    grade_french_bean:   str = Form(""),
    grade_barley:        str = Form(""),
    grade_sweetpotato:   str = Form(""),
    grade_apple:         str = Form(""),
    grade_purple_potato: str = Form(""),
    grade_red_rice:      str = Form(""),
    chicken_weight:      str = Form(""),
    beef_weight:         str = Form(""),
    total_weight:        str = Form(""),
    mp1_french_bean:     str = Form(""),
    mp1_purple_potato:   str = Form(""),
    mp1_pumpkin:         str = Form(""),
    mp1_brown_rice:      str = Form(""),
    duck_weight:         str = Form(""),
    mb1_barley:          str = Form(""),
    mb1_carrot:          str = Form(""),
    approved_by:         str = Form(""),
    checked_by:          str = Form(""),
    client_ts:           str = Form(""),
    lowconf_potato:        str = Form("0"),
    lowconf_peas:          str = Form("0"),
    lowconf_carrot:        str = Form("0"),
    lowconf_french_bean:   str = Form("0"),
    lowconf_barley:        str = Form("0"),
    lowconf_sweetpotato:   str = Form("0"),
    lowconf_apple:         str = Form("0"),
    lowconf_purple_potato: str = Form("0"),
    lowconf_red_rice:      str = Form("0"),
    err_potato:        str = Form("0"),
    err_peas:          str = Form("0"),
    err_carrot:        str = Form("0"),
    err_french_bean:   str = Form("0"),
    err_barley:        str = Form("0"),
    err_sweetpotato:   str = Form("0"),
    err_apple:         str = Form("0"),
    err_purple_potato: str = Form("0"),
    err_red_rice:      str = Form("0"),
):
    print(f"\n  [save] ── REQUEST RECEIVED ──")
    print(f"  [save] model={model}  model_set={model_set}  production_line={production_line}  total={total}  conf={conf}")

    # แปลงค่าตัวเลข (รับเป็น str กัน FastAPI 400)
    def _f(v):
        try: return float(str(v).strip())
        except: return 0.0
    def _i(v):
        try: return int(float(str(v).strip()))
        except: return 0
    conf          = _f(conf)
    potato        = _i(potato)
    peas          = _i(peas)
    carrot        = _i(carrot)
    french_bean   = _i(french_bean)
    barley        = _i(barley)
    sweetpotato   = _i(sweetpotato)
    apple         = _i(apple)
    purple_potato = _i(purple_potato)
    red_rice      = _i(red_rice)
    total         = _i(total)

    # ── AI Accuracy Target 0.5 (low-confidence count) + Error ที่หน้างานกรอกเอง ──
    lowconf_vals = {
        "lowconf_potato":        _i(lowconf_potato),
        "lowconf_peas":          _i(lowconf_peas),
        "lowconf_carrot":        _i(lowconf_carrot),
        "lowconf_french_bean":   _i(lowconf_french_bean),
        "lowconf_barley":        _i(lowconf_barley),
        "lowconf_sweetpotato":   _i(lowconf_sweetpotato),
        "lowconf_apple":         _i(lowconf_apple),
        "lowconf_purple_potato": _i(lowconf_purple_potato),
        "lowconf_red_rice":      _i(lowconf_red_rice),
    }
    err_vals = {
        "err_potato":        _i(err_potato),
        "err_peas":          _i(err_peas),
        "err_carrot":        _i(err_carrot),
        "err_french_bean":   _i(err_french_bean),
        "err_barley":        _i(err_barley),
        "err_sweetpotato":   _i(err_sweetpotato),
        "err_apple":         _i(err_apple),
        "err_purple_potato": _i(err_purple_potato),
        "err_red_rice":      _i(err_red_rice),
    }
    print(f"  [save] parsed: potato={potato} peas={peas} carrot={carrot} purple_potato={purple_potato} total={total}")
    print(f"  [save] chicken_weight='{chicken_weight}'  beef_weight='{beef_weight}'  model_set='{model_set}'  approved_by='{approved_by}'")

    ts       = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    ts_db    = datetime.datetime.now()

    # ── ถ้าฝั่ง frontend ส่งเวลาที่ "กด Save" ตอนแรกมาด้วย (client_ts) ──
    # ── ให้ใช้เวลานั้นเป็น timestamp ของ record แทนเวลาปัจจุบัน ──
    # ── (กรณีนี้เกิดตอน approve record ที่เคย save แบบ local-pending มาก่อน ──
    # ──  ไม่ต้องการให้เวลาที่บันทึกเปลี่ยนไปเป็นเวลาที่กด Approve) ──
    if client_ts.strip():
        try:
            raw = client_ts.strip()
            if raw.endswith("Z"):
                dt_aware = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
            else:
                dt_aware = datetime.datetime.fromisoformat(raw)
                if dt_aware.tzinfo is None:
                    # ไม่มีข้อมูล timezone มาด้วย → สมมติว่าเป็น UTC (ตรงกับ toISOString() ฝั่ง JS)
                    dt_aware = dt_aware.replace(tzinfo=datetime.timezone.utc)
            # แปลงจาก UTC → เวลาท้องถิ่นของ server (เช่นเดียวกับที่ datetime.now() คืนค่า)
            ts_db = dt_aware.astimezone().replace(tzinfo=None)
        except Exception as e:
            print(f"  ⚠️  client_ts parse error: {e} (raw={client_ts!r}) — ใช้เวลาปัจจุบันแทน")

    is_mp1 = finished_inspection.get() and model_set.upper() == "MP1"
    mp1_counts_json = None
    if is_mp1:
        try:
            count_values = json.loads(mp1_counts)
            if not isinstance(count_values, dict) or set(count_values) != set(MP1_INGREDIENTS):
                raise ValueError()
            if any(type(value) is not int or value < 0 for value in count_values.values()):
                raise ValueError()
        except (ValueError, TypeError):
            return JSONResponse({"error": "จำนวนวัตถุดิบ MP1 ไม่ถูกต้อง"}, status_code=422)
        french_bean = count_values["french_bean"]
        purple_potato = count_values["purple_potato"]
        total = sum(count_values.values())
        mp1_counts_json = json.dumps(count_values)

    uploaded_name = (file.filename or "image.jpg").replace("\\", "/").rsplit("/", 1)[-1]
    raw_basename, extension = os.path.splitext(uploaded_name)
    basename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", raw_basename)[:40] or "image"
    orig_ext = extension.lower() if extension.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"} else ".jpg"
    file_model_set = re.sub(r"[^a-zA-Z0-9_-]", "_", model_set)[:32]

    orig_path = os.path.join(inspection_root(), "images", "original",
                             f"{ts}_{file_model_set}_{basename}_orig{orig_ext}")
    file_data = await file.read()
    with open(orig_path, "wb") as f:
        f.write(file_data)

    annot_path = None
    if annot_b64.strip():
        annot_path = os.path.join(inspection_root(), "images", "annotated",
                                  f"{ts}_{file_model_set}_{basename}_annot.jpg")
        try:
            with open(annot_path, "wb") as f:
                f.write(base64.b64decode(annot_b64))
        except Exception as e:
            print(f"  ⚠️  annot save error: {e}")
            annot_path = None

    view_mode = f"{model} [{model_set.upper()}]"

    # ─── กำหนด crop ที่แต่ละ model_set ใช้ ───────────────────────────────
    # grade field ที่อนุญาตให้บันทึกตาม model_set
    SET_GRADE_FIELDS = {
        "MI3": {"grade_potato", "grade_peas", "grade_carrot"},
        "MA2": {"grade_carrot", "grade_french_bean"},
        "MF1": {"grade_barley", "grade_sweetpotato", "grade_apple"},
        "MJ2": {"grade_purple_potato", "grade_peas", "grade_carrot"},
        "MK2": {"grade_red_rice", "grade_purple_potato", "grade_french_bean"},
    }
    allowed_grades = SET_GRADE_FIELDS.get(model_set.upper(), set())

    def _null_if_empty(v):
        """คืน None ถ้าค่าว่างหรือ whitespace → DB บันทึก NULL"""
        return v.strip() if v and v.strip() else None

    def _grade(field_name: str, v: str):
        """คืน None ถ้า field นี้ไม่อยู่ใน model_set ปัจจุบัน หรือค่าว่าง"""
        if field_name not in allowed_grades:
            return None   # crop ไม่ได้ใช้ใน set นี้ → NULL เสมอ
        return _null_if_empty(v)
    # ─────────────────────────────────────────────────────────────────────

    try:
        conn = get_conn()
        cur  = conn.cursor()

        def _fw(v):
            try:
                val = float(str(v).strip())
                return val if val > 0 else None
            except:
                return None

        CHICKEN_SETS = {"MI3", "MA2", "MF1", "MJ2", "MK2", "MH1", "MF1M", "MP1M", "MB1M", "MB1"}
        BEEF_SETS    = {"MJ2", "MK2"}
        DUCK_SETS    = {"MP1M"}
        MP1_SET      = {"MP1M"}
        MB1_SET      = {"MB1M"}

        def _cnt(v):
            """สำหรับ MB1: barley/carrot เป็นจำนวนชิ้นที่ AI นับได้ (ไม่ใช่น้ำหนัก) — เก็บ 0 ได้จริง ไม่ null ทิ้ง"""
            try:
                return int(float(str(v).strip()))
            except:
                return None

        chicken_weight_val = _fw(chicken_weight) if model_set.upper() in CHICKEN_SETS else None
        beef_weight_val    = _fw(beef_weight)    if model_set.upper() in BEEF_SETS    else None
        duck_weight_val    = _fw(duck_weight)    if model_set.upper() in DUCK_SETS    else None
        total_weight_val   = _fw(total_weight)   if model_set.upper() in CHICKEN_SETS else None
        mp1_french_bean_val   = _fw(mp1_french_bean)   if model_set.upper() in MP1_SET else None
        mp1_purple_potato_val = _fw(mp1_purple_potato) if model_set.upper() in MP1_SET else None
        mp1_pumpkin_val       = _fw(mp1_pumpkin)       if model_set.upper() in MP1_SET else None
        mp1_brown_rice_val    = _fw(mp1_brown_rice)    if model_set.upper() in MP1_SET else None
        mb1_barley_val        = _cnt(mb1_barley)       if model_set.upper() in MB1_SET else None
        mb1_carrot_val        = _cnt(mb1_carrot)       if model_set.upper() in MB1_SET else None
        approved_by_val    = _null_if_empty(approved_by)
        checked_by_val     = _null_if_empty(checked_by)
        production_line_val = _null_if_empty(production_line)
        print(f"  [save] chicken_weight_val={chicken_weight_val}  beef_weight_val={beef_weight_val}  total_weight_val={total_weight_val}  (set={model_set.upper()}, in_chicken={model_set.upper() in CHICKEN_SETS}, in_beef={model_set.upper() in BEEF_SETS})")

        with _db_lock:
          cur.execute(f"""
            INSERT INTO {DB_TABLE}
                (timestamp, model_used, model_set, confidence,
                 potato, peas, carrot, french_bean, barley, sweetpotato, apple, purple_potato, red_rice, total,
                 orig_image, annot_image, notes, remark,
                 final_grade, grade_potato, grade_peas, grade_carrot, grade_french_bean,
                 grade_barley, grade_sweetpotato, grade_apple, grade_purple_potato, grade_red_rice,
                 chicken_weight, beef_weight, total_weight, approved_by, checked_by,
                 mp1_french_bean, mp1_purple_potato, mp1_pumpkin, mp1_brown_rice, duck_weight,
                 mb1_barley, mb1_carrot,
                 lowconf_potato, lowconf_peas, lowconf_carrot, lowconf_french_bean, lowconf_barley,
                 lowconf_sweetpotato, lowconf_apple, lowconf_purple_potato, lowconf_red_rice,
                 err_potato, err_peas, err_carrot, err_french_bean, err_barley,
                 err_sweetpotato, err_apple, err_purple_potato, err_red_rice,
                 production_line{", mp1_counts" if is_mp1 else ""})
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?,
                    ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?{", ?" if is_mp1 else ""})
        """, (
            str(ts_db),
            view_mode,
            model_set.upper(),
            conf,
            potato, peas, carrot, french_bean, barley, sweetpotato, apple, purple_potato, red_rice, total,
            orig_path,
            annot_path or None,
            _null_if_empty(notes),
            _null_if_empty(remark),
            _null_if_empty(final_grade),
            _grade("grade_potato",        grade_potato),
            _grade("grade_peas",          grade_peas),
            _grade("grade_carrot",        grade_carrot),
            _grade("grade_french_bean",   grade_french_bean),
            _grade("grade_barley",        grade_barley),
            _grade("grade_sweetpotato",   grade_sweetpotato),
            _grade("grade_apple",         grade_apple),
            _grade("grade_purple_potato", grade_purple_potato),
            _grade("grade_red_rice",      grade_red_rice),
            chicken_weight_val,
            beef_weight_val,
            total_weight_val,
            approved_by_val,
            checked_by_val,
            mp1_french_bean_val,
            mp1_purple_potato_val,
            mp1_pumpkin_val,
            mp1_brown_rice_val,
            duck_weight_val,
            mb1_barley_val,
            mb1_carrot_val,
            lowconf_vals["lowconf_potato"], lowconf_vals["lowconf_peas"], lowconf_vals["lowconf_carrot"],
            lowconf_vals["lowconf_french_bean"], lowconf_vals["lowconf_barley"], lowconf_vals["lowconf_sweetpotato"],
            lowconf_vals["lowconf_apple"], lowconf_vals["lowconf_purple_potato"], lowconf_vals["lowconf_red_rice"],
            err_vals["err_potato"], err_vals["err_peas"], err_vals["err_carrot"],
            err_vals["err_french_bean"], err_vals["err_barley"], err_vals["err_sweetpotato"],
            err_vals["err_apple"], err_vals["err_purple_potato"], err_vals["err_red_rice"],
            production_line_val,
            *((mp1_counts_json,) if is_mp1 else ()),
        ))
          conn.commit()
          conn.close()
        print(f"  ✅ Saved to SQLite: {ts}")
    except Exception as e:
        print(f"  ❌ DB save error: {e}")
        return JSONResponse({"error": f"DB error: {e}"}, status_code=500)

    return {
        "status": "saved",
        "orig":   path_to_url(orig_path, "original"),
        "annot":  path_to_url(annot_path or "", "annotated"),
        "db":     inspection_db(),
    }


# ──────────────────────────────────────────────────────
#  /api/history  — GET
# ──────────────────────────────────────────────────────
@inspection_api.get("/api/history")
def get_history(limit: int = 100, offset: int = 0):
    """ดึง history แบบ paginated — ไม่ส่ง image path"""
    try:
        conn = get_conn()
        cur  = conn.cursor()
        cur.execute(f"""
            SELECT
                id, timestamp, model_used, model_set, confidence,
                potato, peas, carrot, french_bean, barley, sweetpotato, apple, purple_potato, red_rice, total,
                notes, remark,
                final_grade, grade_potato, grade_peas, grade_carrot, grade_french_bean,
                grade_barley, grade_sweetpotato, grade_apple, grade_purple_potato, grade_red_rice,
                chicken_weight, beef_weight, total_weight, approved_by,
                CASE WHEN approved_by IS NOT NULL AND approved_by != '' THEN 'approved' ELSE 'pending' END AS status,
                checked_by,
                mp1_french_bean, mp1_purple_potato, mp1_pumpkin, mp1_brown_rice, duck_weight,
                mb1_barley, mb1_carrot,
                lowconf_potato, lowconf_peas, lowconf_carrot, lowconf_french_bean, lowconf_barley,
                lowconf_sweetpotato, lowconf_apple, lowconf_purple_potato, lowconf_red_rice,
                err_potato, err_peas, err_carrot, err_french_bean, err_barley,
                err_sweetpotato, err_apple, err_purple_potato, err_red_rice,
                production_line{", mp1_counts" if finished_inspection.get() else ""}
            FROM {DB_TABLE}
            ORDER BY id DESC
            LIMIT ? OFFSET ?
        """, (limit, offset))
        rows = cur.fetchall()
        conn.close()
    except Exception as e:
        print(f"  ❌ DB history error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)

    return [
        {
            "id":            r[0],
            "timestamp":     r[1],
            "model":         r[2] or "–",
            "model_set":     r[3] or "",
            "conf":          float(r[4] or 0),
            "potato":        r[5]  or 0,
            "peas":          r[6]  or 0,
            "carrot":        r[7]  or 0,
            "french_bean":   r[8]  or 0,
            "barley":        r[9]  or 0,
            "sweetpotato":   r[10] or 0,
            "apple":         r[11] or 0,
            "purple_potato": r[12] or 0,
            "red_rice":      r[13] or 0,
            "total":         r[14] or 0,
            "notes":         r[15] or "",
            "remark":        r["remark"] or "",
            "final_grade":          r[17] or "",
            "grade_potato":         r[18] or "",
            "grade_peas":           r[19] or "",
            "grade_carrot":         r[20] or "",
            "grade_french_bean":    r[21] or "",
            "grade_barley":         r[22] or "",
            "grade_sweetpotato":    r[23] or "",
            "grade_apple":          r[24] or "",
            "grade_purple_potato":  r[25] or "",
            "grade_red_rice":       r[26] or "",
            "chicken_weight":  float(r[27]) if r[27] is not None else None,
            "beef_weight":     float(r[28]) if r[28] is not None else None,
            "total_weight":    float(r[29]) if r[29] is not None else None,
            "approved_by":     r[30] or "",
            "status":          r[31] or "pending",
            "checked_by":      r[32] or "",
            "mp1_french_bean":   float(r["mp1_french_bean"])   if r["mp1_french_bean"]   is not None else None,
            "mp1_purple_potato": float(r["mp1_purple_potato"]) if r["mp1_purple_potato"] is not None else None,
            "mp1_pumpkin":       float(r["mp1_pumpkin"])       if r["mp1_pumpkin"]       is not None else None,
            "mp1_brown_rice":    float(r["mp1_brown_rice"])    if r["mp1_brown_rice"]    is not None else None,
            "duck_weight":       float(r["duck_weight"])       if r["duck_weight"]       is not None else None,
            "mb1_barley":        float(r["mb1_barley"])        if r["mb1_barley"]        is not None else None,
            "mb1_carrot":        float(r["mb1_carrot"])        if r["mb1_carrot"]        is not None else None,
            "lowconf_potato":        r["lowconf_potato"]        or 0,
            "lowconf_peas":          r["lowconf_peas"]          or 0,
            "lowconf_carrot":        r["lowconf_carrot"]        or 0,
            "lowconf_french_bean":   r["lowconf_french_bean"]   or 0,
            "lowconf_barley":        r["lowconf_barley"]        or 0,
            "lowconf_sweetpotato":   r["lowconf_sweetpotato"]   or 0,
            "lowconf_apple":         r["lowconf_apple"]         or 0,
            "lowconf_purple_potato": r["lowconf_purple_potato"] or 0,
            "lowconf_red_rice":      r["lowconf_red_rice"]      or 0,
            "err_potato":        r["err_potato"]        or 0,
            "err_peas":          r["err_peas"]          or 0,
            "err_carrot":        r["err_carrot"]        or 0,
            "err_french_bean":   r["err_french_bean"]   or 0,
            "err_barley":        r["err_barley"]        or 0,
            "err_sweetpotato":   r["err_sweetpotato"]   or 0,
            "err_apple":         r["err_apple"]         or 0,
            "err_purple_potato": r["err_purple_potato"] or 0,
            "err_red_rice":      r["err_red_rice"]      or 0,
            "production_line":   r["production_line"]   or "",
            **({"mp1_counts": json.loads(r["mp1_counts"])}
               if finished_inspection.get() and r["mp1_counts"] else {}),
        }
        for r in rows
    ]


@inspection_api.get("/api/history/detail")
def get_history_detail(id: int):
    """ดึง image path เฉพาะ record เดียว — เรียกตอนเปิด popup"""
    try:
        conn = get_conn()
        cur  = conn.cursor()
        cur.execute(f"SELECT id, orig_image, annot_image FROM {DB_TABLE} WHERE id=?", (id,))
        row = cur.fetchone()
        conn.close()
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
    if not row:
        return JSONResponse({"error": "not found"}, status_code=404)
    return {"id": row[0], "orig": path_to_url(row[1] or "", "original"), "annot": path_to_url(row[2] or "", "annotated")}

# ──────────────────────────────────────────────────────
#  /api/approve  — POST
#  Supports partial update:
#    - {id, checked_by}                 → บันทึกชื่อผู้ตรวจสอบ Spec เท่านั้น (ยังไม่ approve)
#    - {id, approved_by, checked_by?}   → Approve (ต้องมี checked_by อยู่แล้วในระบบ หรือส่งมาพร้อมกัน)
# ──────────────────────────────────────────────────────
@inspection_api.post("/api/approve")
async def approve_record(request: Request):
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    record_id   = data.get("id")
    approved_by = (data.get("approved_by") or "").strip()
    checked_by  = (data.get("checked_by") or "").strip()

    if not record_id:
        return JSONResponse({"error": "id is required"}, status_code=400)
    if not approved_by and not checked_by:
        return JSONResponse({"error": "checked_by or approved_by is required"}, status_code=400)

    try:
        conn = get_conn()
        cur  = conn.cursor()

        # ถ้าจะ Approve (มี approved_by) แต่ยังไม่ส่ง checked_by มา ต้องมี checked_by อยู่ในระบบแล้ว
        if approved_by and not checked_by:
            cur.execute(f"SELECT checked_by FROM {DB_TABLE} WHERE id = ?", (record_id,))
            row = cur.fetchone()
            if not row:
                conn.close()
                return JSONResponse({"error": f"record id {record_id} not found"}, status_code=404)
            if not (row[0] or "").strip():
                conn.close()
                return JSONResponse({"error": "checked_by is required (กรุณาบันทึกชื่อผู้ตรวจสอบ Spec ก่อน)"}, status_code=400)

        set_cols, set_vals = [], []
        if checked_by:
            set_cols.append("checked_by = ?")
            set_vals.append(checked_by)
        if approved_by:
            set_cols.append("approved_by = ?")
            set_vals.append(approved_by)
        set_vals.append(record_id)

        cur.execute(f"UPDATE {DB_TABLE} SET {', '.join(set_cols)} WHERE id = ?", tuple(set_vals))
        if cur.rowcount == 0:
            conn.close()
            return JSONResponse({"error": f"record id {record_id} not found"}, status_code=404)
        conn.commit()
        conn.close()
        if approved_by:
            print(f"  ✅ Approved id={record_id} by {approved_by} (checked by {checked_by or '(already saved)'})")
        else:
            print(f"  📝 Spec checked id={record_id} by {checked_by}")
    except Exception as e:
        print(f"  ❌ DB approve error: {e}")
        return JSONResponse({"error": f"DB error: {e}"}, status_code=500)

    return {
        "status":      "approved" if approved_by else "checked",
        "id":          record_id,
        "approved_by": approved_by or None,
        "checked_by":  checked_by or None,
    }

# ──────────────────────────────────────────────────────
#  /api/models  — GET
# ──────────────────────────────────────────────────────
# ──────────────────────────────────────────────────────
#  /api/export_excel  — GET  (สร้าง Excel แบ่งตาม product set)
# ──────────────────────────────────────────────────────
@inspection_api.get("/api/export_excel")
def export_excel(
    year:  Optional[int] = Query(None, description="ปี ค.ศ. เช่น 2026 (ไม่ระบุ = ทุกปี)"),
    month: Optional[int] = Query(None, ge=1, le=12, description="เดือน 1-12 (ไม่ระบุ = ทุกเดือน)"),
    day:   Optional[int] = Query(None, ge=1, le=31, description="วันที่ 1-31 (ไม่ระบุ = ทุกวัน)"),
):
    try:
        conn = get_conn()
        cur  = conn.cursor()

        # ── กรองตามปี/เดือน/วัน ที่เลือก (timestamp เก็บเป็น 'YYYY-MM-DD HH:MM:SS...') ──
        where_clauses = []
        params = []
        if year is not None:
            where_clauses.append("substr(timestamp,1,4) = ?")
            params.append(f"{year:04d}")
        if month is not None:
            where_clauses.append("substr(timestamp,6,2) = ?")
            params.append(f"{month:02d}")
        if day is not None:
            where_clauses.append("substr(timestamp,9,2) = ?")
            params.append(f"{day:02d}")
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

        cur.execute(f"""
            SELECT id, timestamp, model_set, final_grade,
                   potato, peas, carrot, french_bean, barley,
                   sweetpotato, apple, purple_potato, red_rice, total,
                   grade_potato, grade_peas, grade_carrot, grade_french_bean,
                   grade_barley, grade_sweetpotato, grade_apple, grade_purple_potato, grade_red_rice,
                   chicken_weight, beef_weight, total_weight,
                   orig_image, annot_image,
                   approved_by, notes,
                   CASE WHEN approved_by IS NOT NULL AND approved_by != '' THEN 'approved' ELSE 'pending' END AS status,
                   checked_by,
                   mp1_french_bean, mp1_purple_potato, mp1_pumpkin, mp1_brown_rice, duck_weight,
                   mb1_barley, mb1_carrot, remark, production_line
            FROM {DB_TABLE} {where_sql} ORDER BY model_set, timestamp ASC
        """, params)
        rows = cur.fetchall()
        conn.close()
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)

    if not rows:
        return JSONResponse({"error": "ไม่พบข้อมูลตามช่วงวันที่ที่เลือก"}, status_code=404)


    # ── Meat grade limits ────────────────────────────────────────────────────
    MEAT_PCT_LIMITS = {
        "MI3": {"chicken": (50, 100)},
        "MA2": {"chicken": (50, 100)},
        "MF1": {"chicken": (50, 67)},
        "MJ2": {"chicken": (15, 45), "beef": (15, 45)},
        "MK2": {"chicken": (15, 45), "beef": (15, 45)},
    }
    def meat_grade(meat_val, total_val, lim, pset=None):
        if meat_val is None or lim is None: return ""
        try:
            mv = float(meat_val)
            tv = float(total_val) if total_val else 0.0
        except: return ""
        if tv <= 0: return ""
        pct = mv / tv * 100
        aLow, aHigh = lim
        # MI3, MA2: >=50% = A, 40-50% = B, <40% = C
        if pset and str(pset).upper() in ["MI3", "MA2"]:
            if pct >= 50: return "A"
            elif pct >= 40: return "B"
            else: return "C"
        # MF1: >67% = A, 50-67% = B, <50% = C
        if pset and str(pset).upper() == "MF1":
            if pct > 67: return "A"
            elif pct >= 50: return "B"
            else: return "C"
        # Other sets: use original logic
        if aLow <= pct <= aHigh: return "A"
        return "B"

    RANK = {"A": 0, "B": 1, "C": 2}
    def worst_grade(*grades):
        valid = [g for g in grades if g in RANK]
        if not valid: return ""
        return max(valid, key=lambda g: RANK[g])

    RAWMAT_MAP = {
        "MI3": [("potato",4,14),("peas",5,15),("carrot",6,16)],
        "MA2": [("carrot",6,16),("french_bean",7,17)],
        "MF1": [("barley",8,18),("sweetpotato",9,19),("apple",10,20)],
        "MJ2": [("purple_potato",11,21),("peas",5,15),("carrot",6,16)],
        "MK2": [("red_rice",12,22),("purple_potato",11,21),("french_bean",7,17)],
        "MH1": [],   # ไม่มี raw material ให้นับ — มีแค่ chicken/total weight
        "MB1": [("carrot",6,16),("barley",8,18)],   # AI auto-count Carrot + Barley — ไม่มีเกรด (grade คอลัมน์จะว่างเสมอ)
    }
    RAWMAT_LABELS = {
        "potato":"Potato","peas":"Peas","carrot":"Carrot","french_bean":"French Bean",
        "barley":"Barley","sweetpotato":"Sweetpotato","apple":"Apple",
        "purple_potato":"Purple Potato","red_rice":"Red Rice",
    }
    CHICKEN_SETS = {"MI3","MA2","MF1","MH1","MB1"}
    BEEF_SETS    = {"MJ2","MK2"}

    # สี
    CLR_HEADER  = "1E3A5F"
    CLR_SUBHDR  = "2471A3"
    CLR_A_BG    = "1E8449"; CLR_A_FG = "FFFFFF"
    CLR_B_BG    = "B7950B"; CLR_B_FG = "FFFFFF"
    CLR_C_BG    = "C0392B"; CLR_C_FG = "FFFFFF"
    CLR_PENDING = "784212"
    CLR_ALT     = "EBF5FB"
    CLR_WHITE   = "FFFFFF"
    CLR_DARK    = "1A252F"

    thin   = Side(style="thin", color="BDC3C7")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def grade_fill_font(g):
        if g == "A": return PatternFill("solid",start_color=CLR_A_BG,end_color=CLR_A_BG), Font(name="Arial",bold=True,size=10,color=CLR_A_FG)
        if g == "B": return PatternFill("solid",start_color=CLR_B_BG,end_color=CLR_B_BG), Font(name="Arial",bold=True,size=10,color=CLR_B_FG)
        if g == "C": return PatternFill("solid",start_color=CLR_C_BG,end_color=CLR_C_BG), Font(name="Arial",bold=True,size=10,color=CLR_C_FG)
        return None, None

    def format_ts(raw_ts: str) -> str:
        """แปลง timestamp ที่บันทึกไว้ (อาจมีไมโครวินาทีติดมา) ให้เป็นรูปแบบ YYYY-MM-DD HH:MM:SS"""
        if not raw_ts:
            return ""
        s = str(raw_ts).strip()
        # ลองรูปแบบที่มีไมโครวินาที เช่น "2026-07-11 14:23:01.123456"
        for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.datetime.strptime(s, fmt).strftime("%Y-%m-%d %H:%M:%S")
            except ValueError:
                continue
        # ถ้าไม่เข้ารูปแบบไหนเลย ตัดส่วนไมโครวินาทีทิ้งแบบง่ายๆ (ตัดจากจุด "." ตัวแรกถ้ามี)
        return s.split(".")[0]

    from collections import defaultdict
    groups = defaultdict(list)
    for r in rows:
        groups[r[2] or "Unknown"].append(r)

    wb = Workbook()
    wb.remove(wb.active)

    # ── Summary sheet ────────────────────────────────────────────────────────
    ws_sum = wb.create_sheet("📊 Summary", 0)
    ws_sum.sheet_view.showGridLines = False

    ws_sum.merge_cells("A1:I1")
    c = ws_sum["A1"]
    c.value = "QC INSPECTION REPORT — SUMMARY"
    c.font  = Font(name="Arial", bold=True, size=16, color=CLR_WHITE)
    c.fill  = PatternFill("solid", start_color=CLR_HEADER, end_color=CLR_HEADER)
    c.alignment = Alignment(horizontal="center", vertical="center")
    ws_sum.row_dimensions[1].height = 32

    ws_sum.merge_cells("A2:I2")
    c2 = ws_sum["A2"]
    c2.value = "Generated: " + datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    c2.font  = Font(name="Arial", italic=True, size=10, color="7F8C8D")
    c2.fill  = PatternFill("solid", start_color="EBF5FB", end_color="EBF5FB")
    c2.alignment = Alignment(horizontal="center")
    ws_sum.row_dimensions[2].height = 18

    sum_hdrs = ["Product Set","Total Records","Approved","Pending","Grade A","Grade B","Grade C","Grade A %","Grade C %"]
    for ci, h in enumerate(sum_hdrs, 1):
        cell = ws_sum.cell(row=4, column=ci, value=h)
        cell.font      = Font(name="Arial", bold=True, size=11, color=CLR_WHITE)
        cell.fill      = PatternFill("solid", start_color=CLR_SUBHDR, end_color=CLR_SUBHDR)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border    = border
    ws_sum.row_dimensions[4].height = 22

    for ri, (pset, prows) in enumerate(sorted(groups.items()), 5):
        approved  = [r for r in prows if r[30] == "approved"]
        ml = MEAT_PCT_LIMITS.get(pset, {})
        # compute final display grade for each approved row
        def row_display_grade(r, pset=pset, ml=ml):
            veg_g  = r[3] or ""
            chk_g  = meat_grade(r[23], r[25], ml.get("chicken"), pset)
            bef_g  = meat_grade(r[24], r[25], ml.get("beef"), pset)
            return worst_grade(veg_g, chk_g, bef_g)
        final_grades = [row_display_grade(r) for r in approved]
        cnt_a = final_grades.count("A")
        cnt_b = final_grades.count("B")
        cnt_c = final_grades.count("C")
        total_approved = len(approved)
        pct_a = f"{cnt_a/total_approved*100:.1f}%" if total_approved else "–"
        pct_c = f"{cnt_c/total_approved*100:.1f}%" if total_approved else "–"
        vals  = [pset, len(prows), total_approved, len(prows)-total_approved, cnt_a, cnt_b, cnt_c, pct_a, pct_c]
        alt_fill = PatternFill("solid", start_color=CLR_ALT if ri%2==0 else CLR_WHITE, end_color=CLR_ALT if ri%2==0 else CLR_WHITE)
        for ci, v in enumerate(vals, 1):
            cell = ws_sum.cell(row=ri, column=ci, value=v)
            cell.font      = Font(name="Arial", size=10, color=CLR_DARK)
            cell.fill      = alt_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border    = border

    for ci, w in enumerate([14,14,12,10,10,10,10,12,12], 1):
        ws_sum.column_dimensions[get_column_letter(ci)].width = w

    # ── Product sheets ───────────────────────────────────────────────────────
    PRODUCT_ORDER = ["MI3","MA2","MF1","MJ2","MK2","MB1","MH1","MF1M","MP1M","MB1M"]
    sorted_groups = [(k, groups[k]) for k in PRODUCT_ORDER if k in groups]
    sorted_groups += [(k, groups[k]) for k in sorted(groups) if k not in PRODUCT_ORDER]

    for pset, prows in sorted_groups:
        ws = wb.create_sheet(pset)
        ws.sheet_view.showGridLines = False
        ws.freeze_panes = "A4"

        # ── MP1(Manual): sheet แยกต่างหาก ไม่มีการคิด/แสดงเกรดเลย ──────────
        if pset == "MP1M":
            COLS = ["ID", "TimeStamp", "Product Set",
                    "French Bean (g)", "Purple Potato (g)", "Pumpkin (g)", "Brown Rice (g)",
                    "Chicken Fillet (g)", "Chicken %", "Duck Fillet (g)", "Duck %",
                    "Total Weight (g)",
                    "Orig Image URL", "Annot Image URL", "Checked By", "Approved By", "Notes", "Remark", "Line", "Status"]
            ncols = len(COLS)

            ws.merge_cells(f"A1:{get_column_letter(ncols)}1")
            tc = ws["A1"]
            tc.value = f"QC INSPECTION — {pset} (Manual, No Grading)  ({len(prows)} records)"
            tc.font  = Font(name="Arial", bold=True, size=14, color=CLR_WHITE)
            tc.fill  = PatternFill("solid", start_color=CLR_HEADER, end_color=CLR_HEADER)
            tc.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 28

            approved_rows = [r for r in prows if r["status"] == "approved"]
            ws.merge_cells(f"A2:{get_column_letter(ncols)}2")
            sc = ws["A2"]
            sc.value = f"Approved: {len(approved_rows)}/{len(prows)}  |  Manual entry — grading not applicable"
            sc.font      = Font(name="Arial", italic=True, size=10, color=CLR_WHITE)
            sc.fill      = PatternFill("solid", start_color=CLR_SUBHDR, end_color=CLR_SUBHDR)
            sc.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[2].height = 18

            for ci, h in enumerate(COLS, 1):
                cell = ws.cell(row=3, column=ci, value=h)
                cell.font      = Font(name="Arial", bold=True, size=10, color=CLR_WHITE)
                cell.fill      = PatternFill("solid", start_color="2C3E50", end_color="2C3E50")
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border    = border
            ws.row_dimensions[3].height = 20

            for ri, r in enumerate(prows, 4):
                ts        = format_ts(r["timestamp"])
                orig_url  = path_to_url(r["orig_image"] or "", "original")
                annot_url = path_to_url(r["annot_image"] or "", "annotated")
                total_w   = r["total_weight"] or 0
                chicken_w = r["chicken_weight"] or 0
                duck_w    = r["duck_weight"] or 0
                chk_pct   = f"{(chicken_w/total_w*100):.1f}%" if total_w and chicken_w else ""
                duck_pct  = f"{(duck_w/total_w*100):.1f}%"    if total_w and duck_w    else ""

                vals = [
                    r["id"], ts, r["model_set"],
                    r["mp1_french_bean"] or 0, r["mp1_purple_potato"] or 0,
                    r["mp1_pumpkin"] or 0, r["mp1_brown_rice"] or 0,
                    chicken_w, chk_pct, duck_w, duck_pct,
                    total_w,
                    orig_url, annot_url, r["checked_by"] or "", r["approved_by"] or "",
                    r["notes"] or "", r["remark"] or "", r["production_line"] or "", r["status"],
                ]
                alt_fill = PatternFill("solid",
                    start_color=CLR_ALT if ri%2==0 else CLR_WHITE,
                    end_color  =CLR_ALT if ri%2==0 else CLR_WHITE)
                for ci, v in enumerate(vals, 1):
                    cell = ws.cell(row=ri, column=ci, value=v)
                    cell.font      = Font(name="Arial", size=9, color=CLR_DARK)
                    cell.fill      = alt_fill
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    cell.border    = border

            col_widths = [8,18,12, 14,14,12,14, 14,10,14,10, 14, 40,40,14,14,20,20,10,10]
            for ci, w in enumerate(col_widths, 1):
                ws.column_dimensions[get_column_letter(ci)].width = w
            ws.auto_filter.ref = f"A3:{get_column_letter(ncols)}{3+len(prows)}"
            continue

        # ── MB1(Manual): sheet แยกต่างหาก ไม่มีการคิด/แสดงเกรดเลย ──────────
        if pset == "MB1M":
            COLS = ["ID", "TimeStamp", "Product Set",
                    "Barley (pcs, AI)", "Carrot (pcs, AI)",
                    "Chicken Fillet (g)", "Chicken %",
                    "Total Weight (g)",
                    "Orig Image URL", "Annot Image URL", "Checked By", "Approved By", "Notes", "Remark", "Line", "Status"]
            ncols = len(COLS)

            ws.merge_cells(f"A1:{get_column_letter(ncols)}1")
            tc = ws["A1"]
            tc.value = f"QC INSPECTION — {pset} (Manual, No Grading)  ({len(prows)} records)"
            tc.font  = Font(name="Arial", bold=True, size=14, color=CLR_WHITE)
            tc.fill  = PatternFill("solid", start_color=CLR_HEADER, end_color=CLR_HEADER)
            tc.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 28

            approved_rows = [r for r in prows if r["status"] == "approved"]
            ws.merge_cells(f"A2:{get_column_letter(ncols)}2")
            sc = ws["A2"]
            sc.value = f"Approved: {len(approved_rows)}/{len(prows)}  |  Manual entry — grading not applicable"
            sc.font      = Font(name="Arial", italic=True, size=10, color=CLR_WHITE)
            sc.fill      = PatternFill("solid", start_color=CLR_SUBHDR, end_color=CLR_SUBHDR)
            sc.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[2].height = 18

            for ci, h in enumerate(COLS, 1):
                cell = ws.cell(row=3, column=ci, value=h)
                cell.font      = Font(name="Arial", bold=True, size=10, color=CLR_WHITE)
                cell.fill      = PatternFill("solid", start_color="2C3E50", end_color="2C3E50")
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
                cell.border    = border
            ws.row_dimensions[3].height = 20

            for ri, r in enumerate(prows, 4):
                ts        = format_ts(r["timestamp"])
                orig_url  = path_to_url(r["orig_image"] or "", "original")
                annot_url = path_to_url(r["annot_image"] or "", "annotated")
                total_w   = r["total_weight"] or 0
                chicken_w = r["chicken_weight"] or 0
                chk_pct   = f"{(chicken_w/total_w*100):.1f}%" if total_w and chicken_w else ""

                vals = [
                    r["id"], ts, r["model_set"],
                    r["mb1_barley"] or 0, r["mb1_carrot"] or 0,
                    chicken_w, chk_pct,
                    total_w,
                    orig_url, annot_url, r["checked_by"] or "", r["approved_by"] or "",
                    r["notes"] or "", r["remark"] or "", r["production_line"] or "", r["status"],
                ]
                alt_fill = PatternFill("solid",
                    start_color=CLR_ALT if ri%2==0 else CLR_WHITE,
                    end_color  =CLR_ALT if ri%2==0 else CLR_WHITE)
                for ci, v in enumerate(vals, 1):
                    cell = ws.cell(row=ri, column=ci, value=v)
                    cell.font      = Font(name="Arial", size=9, color=CLR_DARK)
                    cell.fill      = alt_fill
                    cell.alignment = Alignment(horizontal="center", vertical="center")
                    cell.border    = border

            col_widths = [8,18,12, 14,14, 14,10, 14, 40,40,14,14,20,20,10,10]
            for ci, w in enumerate(col_widths, 1):
                ws.column_dimensions[get_column_letter(ci)].width = w
            ws.auto_filter.ref = f"A3:{get_column_letter(ncols)}{3+len(prows)}"
            continue

        rawmats     = RAWMAT_MAP.get(pset, [])
        has_chicken = pset in CHICKEN_SETS or pset in BEEF_SETS
        has_beef    = pset in BEEF_SETS
        ml          = MEAT_PCT_LIMITS.get(pset, {})

        # Column names
        COLS = (
            ["ID", "TimeStamp", "Product Set", "Final Grade (Combined)"]
            + [RAWMAT_LABELS[rm[0]] for rm in rawmats]
            + ["Total"]
            + ["Gr." + RAWMAT_LABELS[rm[0]] for rm in rawmats]
            + (["Chicken (g)", "Gr.Chicken"] if has_chicken else [])
            + (["Beef (g)", "Gr.Beef"]       if has_beef    else [])
            + (["Total Weight (g)"] if has_chicken else [])
            + ["Orig Image URL", "Annot Image URL", "Checked By", "Approved By", "Notes", "Remark", "Line", "Status"]
        )
        ncols = len(COLS)

        # Title
        ws.merge_cells(f"A1:{get_column_letter(ncols)}1")
        tc = ws["A1"]
        tc.value = f"QC INSPECTION — {pset}  ({len(prows)} records)"
        tc.font  = Font(name="Arial", bold=True, size=14, color=CLR_WHITE)
        tc.fill  = PatternFill("solid", start_color=CLR_HEADER, end_color=CLR_HEADER)
        tc.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[1].height = 28

        # Sub-header stats (using combined final grade)
        approved_rows = [r for r in prows if r[30] == "approved"]
        def rdg(r):
            return worst_grade(r[3] or "", meat_grade(r[23], r[25], ml.get("chicken"), pset), meat_grade(r[24], r[25], ml.get("beef"), pset))
        fg_list = [rdg(r) for r in approved_rows]
        cnt_a = fg_list.count("A"); cnt_b = fg_list.count("B"); cnt_c = fg_list.count("C")
        ws.merge_cells(f"A2:{get_column_letter(ncols)}2")
        sc = ws["A2"]
        sc.value = f"Approved: {len(approved_rows)}/{len(prows)}  |  Grade A: {cnt_a}  Grade B: {cnt_b}  Grade C: {cnt_c}"
        sc.font      = Font(name="Arial", italic=True, size=10, color=CLR_WHITE)
        sc.fill      = PatternFill("solid", start_color=CLR_SUBHDR, end_color=CLR_SUBHDR)
        sc.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[2].height = 18

        # Header row
        for ci, h in enumerate(COLS, 1):
            cell = ws.cell(row=3, column=ci, value=h)
            cell.font      = Font(name="Arial", bold=True, size=10, color=CLR_WHITE)
            cell.fill      = PatternFill("solid", start_color="2C3E50", end_color="2C3E50")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border    = border
        ws.row_dimensions[3].height = 20

        # Data rows
        for ri, r in enumerate(prows, 4):
            ts        = format_ts(r[1])
            orig_url  = path_to_url(r[26] or "", "original")
            annot_url = path_to_url(r[27] or "", "annotated")
            status    = r[30]
            total_w   = r[25]  # total_weight
            chk_g     = meat_grade(r[23], total_w, ml.get("chicken"), pset)
            bef_g     = meat_grade(r[24], total_w, ml.get("beef"), pset)
            final_g   = worst_grade(r[3] or "", chk_g, bef_g)

            veg_grades = [r[rm[2]] or "" for rm in rawmats]
            meat_part  = ([r[23] or "", chk_g] if has_chicken else []) + ([r[24] or "", bef_g] if has_beef else [])
            tw_part    = ([total_w] if has_chicken else [])

            vals = (
                [r[0], ts, r[2], final_g]
                + [r[rm[1]] or 0 for rm in rawmats]
                + [r[13] or 0]
                + veg_grades
                + meat_part
                + tw_part
                + [orig_url, annot_url, r[31] or "", r[28] or "", r[29] or "", r["remark"] or "", r["production_line"] or "", status]
            )

            alt_fill = PatternFill("solid",
                start_color=CLR_ALT if ri%2==0 else CLR_WHITE,
                end_color  =CLR_ALT if ri%2==0 else CLR_WHITE)

            for ci, v in enumerate(vals, 1):
                cell = ws.cell(row=ri, column=ci, value=v)
                cell.font      = Font(name="Arial", size=9, color=CLR_DARK)
                cell.fill      = alt_fill
                cell.alignment = Alignment(horizontal="center", vertical="center")
                cell.border    = border

            # Final grade cell (col 4) — coloured by combined grade
            gf, gfont = grade_fill_font(final_g)
            if gf:
                cell4 = ws.cell(row=ri, column=4)
                cell4.fill = gf; cell4.font = gfont

            # Colour each individual grade cell (veg grades)
            veg_grade_col_start = 4 + len(rawmats) + 1 + 1  # after ID,TS,Pset,FinalGrade + rawmats + Total
            for gi, g in enumerate(veg_grades):
                gf2, gf2font = grade_fill_font(g)
                if gf2:
                    gcell = ws.cell(row=ri, column=veg_grade_col_start + gi)
                    gcell.fill = gf2; gcell.font = gf2font

            # Colour chicken/beef grade cells
            meat_col = veg_grade_col_start + len(rawmats)
            if has_chicken:
                gf3, gf3font = grade_fill_font(chk_g)
                if gf3:
                    # chicken grade is at meat_col+1 (weight at meat_col, grade at meat_col+1)
                    gcell = ws.cell(row=ri, column=meat_col + 1)
                    gcell.fill = gf3; gcell.font = gf3font
                meat_col += 2
            if has_beef:
                gf4, gf4font = grade_fill_font(bef_g)
                if gf4:
                    gcell = ws.cell(row=ri, column=meat_col + 1)
                    gcell.fill = gf4; gcell.font = gf4font

            # Status col
            sc2 = ws.cell(row=ri, column=ncols)
            if status == "approved":
                sc2.font = Font(name="Arial", bold=True, size=9, color=CLR_A_BG)
            else:
                sc2.font = Font(name="Arial", bold=True, size=9, color=CLR_PENDING)

        # Column widths
        meat_w = ([10,10] if has_chicken else []) + ([10,10] if has_beef else [])
        tw_w   = ([12] if has_chicken else [])
        col_widths = ([8,18,10,12]
                      + [10]*len(rawmats) + [10]
                      + [10]*len(rawmats)
                      + meat_w
                      + tw_w
                      + [40,40,14,14,20,20,10,10])
        for ci, w in enumerate(col_widths, 1):
            ws.column_dimensions[get_column_letter(ci)].width = w

        ws.auto_filter.ref = f"A3:{get_column_letter(ncols)}{3+len(prows)}"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    date_tag = ""
    if year:  date_tag += f"{year:04d}"
    if month: date_tag += f"{month:02d}"
    if day:   date_tag += f"{day:02d}"
    fname = "QC_Report_" + (date_tag if date_tag else datetime.datetime.now().strftime("%Y%m%d")) \
            + "_" + datetime.datetime.now().strftime("%H%M%S") + ".xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"}
    )

# ──────────────────────────────────────────────────────
#  Monthly Comparison Report — shared aggregation helper
#  ใช้ร่วมกันระหว่าง /api/monthly_report (JSON, สำหรับกราฟในหน้าเว็บ)
#  และ /api/monthly_report_excel (ไฟล์ .xlsx พร้อมกราฟฝังในตัว)
# ──────────────────────────────────────────────────────
def _compute_monthly_report(months: List[str], product: Optional[str]):
    """
    months: list ของ 'YYYY-MM' ที่ต้องการเปรียบเทียบ (ลำดับตามที่ผู้ใช้เลือก)
    product: model_set ที่ต้องการ หรือ None/"ALL" = ทุก product ที่มี raw material
    คืนค่า: {
        "months": [...เรียงตามเวลาจริง...],
        "products": {
            "MI3": {
                "rawmats": ["potato","peas","carrot"],
                "labels":  {"potato":"Potato", ...},
                "data": {
                    "potato": {
                        "2025-01": {"total":120,"inspections":34,"avg":3.53,
                                    "grade_a":28,"grade_b":5,"grade_c":1,"graded_total":34,
                                    "grade_a_pct":82.4,"grade_b_pct":14.7,"grade_c_pct":2.9},
                        ...
                    }, ...
                }
            }, ...
        }
    }
    """
    months = [m for m in dict.fromkeys(months) if m]   # dedupe, keep order, drop blanks
    if not months:
        return {"months": [], "products": {}}

    psets = [product.upper()] if product and product.upper() != "ALL" else [
        p for p, rm in MONTHLY_RAWMAT_MAP.items() if rm
    ]
    psets = [p for p in psets if MONTHLY_RAWMAT_MAP.get(p)]

    conn = get_conn()
    cur = conn.cursor()
    placeholders = ",".join(["?"] * len(months))
    result_products = {}

    for pset in psets:
        rawmats = MONTHLY_RAWMAT_MAP[pset]
        count_cols = [rm[0] for rm in rawmats]
        grade_cols = [rm[1] for rm in rawmats]
        select_cols = ", ".join(dict.fromkeys(count_cols + grade_cols))
        cur.execute(f"""
            SELECT substr(timestamp,1,7) AS ym, {select_cols}
            FROM {DB_TABLE}
            WHERE model_set = ? AND substr(timestamp,1,7) IN ({placeholders})
        """, (pset, *months))
        rows = cur.fetchall()

        data = {rm[0]: {m: {"total": 0, "inspections": 0, "grade_a": 0, "grade_b": 0, "grade_c": 0,
                                 "sumsq": 0, "min": None, "max": None}
                         for m in months} for rm in rawmats}

        for r in rows:
            ym = r["ym"]
            if ym not in months:
                continue
            for count_col, grade_col in rawmats:
                bucket = data[count_col][ym]
                c = r[count_col] or 0
                bucket["total"] += c
                bucket["sumsq"] += c * c
                bucket["min"] = c if bucket["min"] is None else min(bucket["min"], c)
                bucket["max"] = c if bucket["max"] is None else max(bucket["max"], c)
                bucket["inspections"] += 1
                g = (r[grade_col] or "").strip().upper()
                if g == "A": bucket["grade_a"] += 1
                elif g == "B": bucket["grade_b"] += 1
                elif g == "C": bucket["grade_c"] += 1

        # คำนวณ avg และ % จาก raw counts
        for count_col, _ in rawmats:
            for m in months:
                b = data[count_col][m]
                b["avg"] = round(b["total"] / b["inspections"], 2) if b["inspections"] else 0
                # ความสม่ำเสมอ: sample SD และ CV% ของจำนวนชิ้นต่อการตรวจ 1 ครั้ง
                n_i = b["inspections"]
                if n_i > 1:
                    mean_i = b["total"] / n_i
                    var_i = max(0.0, (b["sumsq"] - n_i * mean_i * mean_i) / (n_i - 1))
                    b["std"] = round(var_i ** 0.5, 2)
                    b["cv_pct"] = round(b["std"] / mean_i * 100, 1) if mean_i else 0
                else:
                    b["std"] = 0
                    b["cv_pct"] = 0
                b["min"] = b["min"] if b["min"] is not None else 0
                b["max"] = b["max"] if b["max"] is not None else 0
                graded_total = b["grade_a"] + b["grade_b"] + b["grade_c"]
                b["graded_total"] = graded_total
                b["grade_a_pct"] = round(b["grade_a"] / graded_total * 100, 1) if graded_total else 0
                b["grade_b_pct"] = round(b["grade_b"] / graded_total * 100, 1) if graded_total else 0
                b["grade_c_pct"] = round(b["grade_c"] / graded_total * 100, 1) if graded_total else 0

        result_products[pset] = {
            "rawmats": [rm[0] for rm in rawmats],
            "labels": {rm[0]: RAWMAT_LABELS.get(rm[0], rm[0]) for rm in rawmats},
            "data": data,
        }

    return {"months": months, "products": result_products}


# ──────────────────────────────────────────────────────
#  /api/monthly_report  — GET  (JSON สำหรับแสดงกราฟในหน้า History & DB)
# ──────────────────────────────────────────────────────
@inspection_api.get("/api/monthly_report")
def monthly_report(
    months:  str = Query(..., description="รายชื่อเดือนที่จะเปรียบเทียบ คั่นด้วย comma เช่น 2025-01,2025-03,2025-07"),
    product: str = Query("ALL", description="model_set เช่น MI3 หรือ ALL สำหรับทุก product"),
):
    month_list = [m.strip() for m in months.split(",") if m.strip()]
    if not month_list:
        return JSONResponse(status_code=400, content={"error": "ต้องระบุอย่างน้อย 1 เดือน"})
    try:
        return _compute_monthly_report(month_list, product)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})


# ──────────────────────────────────────────────────────
#  /api/monthly_report_excel  — GET  (Excel เปรียบเทียบรายเดือน พร้อมกราฟฝังในตัว)
# ──────────────────────────────────────────────────────
@inspection_api.get("/api/monthly_report_excel")
def monthly_report_excel(
    months:  str = Query(..., description="รายชื่อเดือนที่จะเปรียบเทียบ คั่นด้วย comma เช่น 2025-01,2025-03,2025-07"),
    product: str = Query("ALL", description="model_set เช่น MI3 หรือ ALL สำหรับทุก product"),
):
    month_list = [m.strip() for m in months.split(",") if m.strip()]
    if not month_list:
        return JSONResponse(status_code=400, content={"error": "ต้องระบุอย่างน้อย 1 เดือน"})
    try:
        report = _compute_monthly_report(month_list, product)
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": str(e)})

    if not report["products"]:
        return JSONResponse(status_code=404, content={"error": "ไม่พบข้อมูลของ product/เดือนที่เลือก"})

    wb = Workbook()
    wb.remove(wb.active)

    HEADER_FILL   = PatternFill("solid", fgColor="1F2937")
    SUBHDR_FILL   = PatternFill("solid", fgColor="374151")
    HEADER_FONT   = Font(color="FFFFFF", bold=True, size=11)
    SUBHDR_FONT   = Font(color="FFFFFF", bold=True, size=9)
    LABEL_FONT    = Font(bold=True, size=10)
    THIN          = Side(style="thin", color="D9D9D9")
    BORDER        = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    METRICS       = [("total", "Total Pieces"), ("avg", "Avg / Inspection"),
                      ("grade_a_pct", "Grade A %"), ("grade_b_pct", "Grade B %"), ("grade_c_pct", "Grade C %")]

    for pset, pdata in report["products"].items():
        ws = wb.create_sheet(pset[:31])
        rawmats = pdata["rawmats"]
        labels  = pdata["labels"]
        months_sel = report["months"]

        # ── Title row ──
        ncols = 1 + len(months_sel) * len(METRICS)
        ws.merge_cells(f"A1:{get_column_letter(ncols)}1")
        tc = ws["A1"]
        tc.value = f"Monthly Comparison Report — {pset}"
        tc.font = Font(bold=True, size=14, color="1F2937")
        tc.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[1].height = 24

        # ── Header row 2: month labels (merged across each metric group) ──
        col = 2
        ws.cell(row=2, column=1, value="Raw Material").font = HEADER_FONT
        ws.cell(row=2, column=1).fill = HEADER_FILL
        ws.cell(row=3, column=1).fill = HEADER_FILL
        for m in months_sel:
            ws.merge_cells(start_row=2, start_column=col, end_row=2, end_column=col + len(METRICS) - 1)
            c = ws.cell(row=2, column=col, value=m)
            c.font = HEADER_FONT; c.fill = HEADER_FILL
            c.alignment = Alignment(horizontal="center")
            for j, (_, mlabel) in enumerate(METRICS):
                sc = ws.cell(row=3, column=col + j, value=mlabel)
                sc.font = SUBHDR_FONT; sc.fill = SUBHDR_FILL
                sc.alignment = Alignment(horizontal="center", wrap_text=True)
            col += len(METRICS)

        # ── Data rows ──
        row = 4
        for rm in rawmats:
            ws.cell(row=row, column=1, value=labels.get(rm, rm)).font = LABEL_FONT
            col = 2
            for m in months_sel:
                bucket = pdata["data"][rm].get(m, {})
                for key, _ in METRICS:
                    cell = ws.cell(row=row, column=col, value=bucket.get(key, 0))
                    cell.border = BORDER
                    cell.alignment = Alignment(horizontal="center")
                    col += 1
            row += 1

        for ci in range(1, ncols + 1):
            ws.column_dimensions[get_column_letter(ci)].width = 10 if ci > 1 else 16

        # ── กราฟ: Avg pieces / inspection ต่อเดือน แยกตาม raw material ──
        # สร้างตาราง staging เล็กๆ ไว้ด้านล่าง (ซ่อนไม่ได้ใน sheet เดียวกัน แต่จัดให้ไม่รก) เพื่อป้อนข้อมูลให้ BarChart
        chart_start_row = row + 2
        ws.cell(row=chart_start_row, column=1, value="(ข้อมูลสำหรับกราฟด้านล่าง — Avg pieces / inspection)").font = Font(italic=True, size=8, color="9CA3AF")
        hdr_row = chart_start_row + 1
        ws.cell(row=hdr_row, column=1, value="Month")
        for j, rm in enumerate(rawmats):
            ws.cell(row=hdr_row, column=2 + j, value=labels.get(rm, rm))
        for i, m in enumerate(months_sel):
            ws.cell(row=hdr_row + 1 + i, column=1, value=m)
            for j, rm in enumerate(rawmats):
                ws.cell(row=hdr_row + 1 + i, column=2 + j, value=pdata["data"][rm][m]["avg"])

        chart = BarChart()
        chart.type = "col"
        chart.grouping = "clustered"
        chart.title = f"{pset} — Avg Pieces / Inspection by Month"
        chart.y_axis.title = "Avg pieces / inspection"
        chart.x_axis.title = "Month"
        chart.height = 8
        chart.width = max(14, len(months_sel) * 2.2)
        data_ref = Reference(ws, min_col=2, max_col=1 + len(rawmats), min_row=hdr_row, max_row=hdr_row + len(months_sel))
        cats_ref = Reference(ws, min_col=1, min_row=hdr_row + 1, max_row=hdr_row + len(months_sel))
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        anchor_col = get_column_letter(2 + len(rawmats) + 1)
        ws.add_chart(chart, f"{anchor_col}{chart_start_row}")

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    fname = f"Monthly_Report_{'-'.join(m.replace('-','') for m in month_list)}_{datetime.datetime.now().strftime('%H%M%S')}.xlsx"
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename={fname}"}
    )

# ──────────────────────────────────────────────────────
#  /api/history/delete  — POST  (ลบหลาย records พร้อมกัน)
# ──────────────────────────────────────────────────────
@inspection_api.post("/api/history/delete")
async def delete_history(request: Request):
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    ids = data.get("ids", [])
    if not ids or not isinstance(ids, list):
        return JSONResponse({"error": "ids must be a non-empty list"}, status_code=400)

    try:
        conn = get_conn()
        cur  = conn.cursor()
        placeholders = ",".join(["?" for _ in ids])
        cur.execute(f"DELETE FROM {DB_TABLE} WHERE id IN ({placeholders})", ids)
        deleted = cur.rowcount
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"  ❌ DB delete error: {e}")
        return JSONResponse({"error": str(e)}, status_code=500)

    return {"deleted": deleted, "ids": ids}


@inspection_api.post("/api/history/update")
async def update_history(request: Request):
    """แก้ไขข้อมูล count และ notes ของ record ใน DB"""
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)

    record_id = data.get("id")
    if not record_id:
        return JSONResponse({"error": "id is required"}, status_code=400)

    ALLOWED_FIELDS = {
        "potato", "peas", "carrot", "french_bean", "barley",
        "sweetpotato", "apple", "purple_potato", "red_rice", "total",
        "notes", "remark",
        "final_grade",
        "grade_potato", "grade_peas", "grade_carrot", "grade_french_bean",
        "grade_barley", "grade_sweetpotato", "grade_apple",
        "grade_purple_potato", "grade_red_rice",
        "chicken_weight", "beef_weight", "total_weight",
        "mp1_french_bean", "mp1_purple_potato", "mp1_pumpkin", "mp1_brown_rice", "duck_weight",
        "mb1_barley", "mb1_carrot",
        "production_line",
    }

    updates = {k: v for k, v in data.items() if k in ALLOWED_FIELDS}
    if not updates:
        return JSONResponse({"error": "no valid fields to update"}, status_code=400)

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values     = list(updates.values()) + [record_id]

    try:
        conn = get_conn()
        cur  = conn.cursor()
        with _db_lock:
            cur.execute(f"UPDATE {DB_TABLE} SET {set_clause} WHERE id = ?", values)
            if cur.rowcount == 0:
                conn.close()
                return JSONResponse({"error": f"record id {record_id} not found"}, status_code=404)
            conn.commit()
        conn.close()
        print(f"  ✅ Updated id={record_id} fields={list(updates.keys())}")
    except Exception as e:
        print(f"  ❌ DB update error: {e}")
        return JSONResponse({"error": f"DB error: {e}"}, status_code=500)

    return {"status": "updated", "id": record_id, "updated_fields": list(updates.keys())}


@inspection_api.get("/api/models")
def get_models():
    if finished_inspection.get():
        return {
            code: _finished_model_status(code, ingredients)
            for code, ingredients in FINISHED_MODEL_SETS.items()
        }
    return {
        name: "loaded" if name in models
        else ("loading" if not _model_ready[name].is_set() else "failed")
        for name in MODEL_CONFIGS
    }


def _finished_model_status(code, ingredients):
    if code in finished_model_ready:
        if code in finished_models:
            return "loaded"
        return "failed" if finished_model_ready[code].is_set() else "loading"
    if code == "MP1":
        return "failed"
    if all(name in models for name in ingredients):
        return "loaded"
    return "loading" if any(not _model_ready[name].is_set() for name in ingredients) else "failed"


@inspection_api.get("/api/model_sets")
def get_model_sets():
    if finished_inspection.get():
        return {
            code: {
                "models": [code] if ingredients else [],
                "loaded": [code] if ingredients and _finished_model_status(code, ingredients) == "loaded" else [],
                "loading": [code] if ingredients and _finished_model_status(code, ingredients) == "loading" else [],
                "count": int(bool(ingredients)),
            }
            for code, ingredients in FINISHED_MODEL_SETS.items()
        }
    return {
        set_name: {
            "models": model_list,
            "loaded": [m for m in model_list if m in models],
            "loading": [m for m in model_list if m in _model_ready and not _model_ready[m].is_set()],
            "count":  len(model_list),
        }
        for set_name, model_list in MODEL_SETS.items()
    }


# ──────────────────────────────────────────────────────
#  LOGIN / หน้าเลือกส่วนงาน
#   /login         → หน้า Login
#   /              → หน้าเมนู (Intermediate / Finished Product)
#   /intermediate  → Dashboard เดิม (combine.html)
#   /finished      → Finished Product
# ──────────────────────────────────────────────────────
_HERE_PATH = Path(__file__).resolve().parent
_HERE = str(_HERE_PATH)


def _html(name: str):
    path = os.path.join(_HERE, name)
    if os.path.exists(path):
        return FileResponse(path, media_type="text/html",
                            headers={"Cache-Control": "no-store"})
    return JSONResponse({"error": f"{name} not found"}, status_code=404)


def _current_user(request: Request):
    return auth.get_session_user(request.cookies.get(auth.SESSION_COOKIE))


def _page(request: Request, name: str, section: str = None):
    """เสิร์ฟหน้า HTML เฉพาะเมื่อ login แล้ว และมีสิทธิ์เข้าส่วนนั้น"""
    user = _current_user(request)
    if not user:
        nxt = request.url.path
        return RedirectResponse(url=f"/login?next={nxt}", status_code=303)
    if section and not auth.can_access(user, section):
        # ไม่มีสิทธิ์ → ส่งกลับไปส่วนของตัวเอง
        return RedirectResponse(url=auth.home_path(user), status_code=303)
    return _html(name)


async def use_finished_inspection(request: Request):
    if not auth.can_access(_current_user(request), "finished"):
        raise HTTPException(status_code=403, detail="Finished Product access denied")
    token = finished_inspection.set(True)
    try:
        yield
    finally:
        finished_inspection.reset(token)


app.include_router(inspection_api)
app.include_router(inspection_api, prefix="/finished", dependencies=[Depends(use_finished_inspection)])


@app.get("/finished/images/{group}/{filename}")
def finished_image(request: Request, group: Literal["original", "annotated"], filename: str):
    if not auth.can_access(_current_user(request), "finished"):
        raise HTTPException(status_code=403, detail="Finished Product access denied")
    if filename in {".", ".."} or re.search(r'[<>:"/\\|?*]', filename):
        raise HTTPException(status_code=404)
    folder = FINISHED_ROOT / "images" / group
    image = (folder / filename).resolve()
    if image.parent != folder.resolve() or not image.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(image, headers={"Cache-Control": "private, no-store"})


_camera_lock = threading.Lock()
_camera_session = None


def _camera_user(request: Request):
    local_hosts = {"127.0.0.1", "localhost", "::1"}
    if (
        sys.platform != "win32"
        or request.client is None
        or request.client.host not in local_hosts
        or request.url.hostname not in local_hosts
    ):
        raise HTTPException(status_code=404, detail="Local Windows camera unavailable")
    user = _current_user(request)
    if not user or not auth.can_access(user, "finished"):
        raise HTTPException(status_code=403, detail="Camera access denied")
    if request.method == "POST" and request.headers.get("origin") != str(request.base_url).rstrip("/"):
        raise HTTPException(status_code=403, detail="Camera access denied")
    return user


def _camera_directory(request: Request, session_id: UUID):
    user = _camera_user(request)
    session = _camera_session
    if session and session[:2] == (session_id, user["username"]):
        return session[2]
    return None


@app.get("/api/camera/{session_id}/preview")
def camera_preview(request: Request, session_id: UUID):
    directory = _camera_directory(request, session_id)
    if directory:
        try:
            image = (directory / "preview.jpg").read_bytes()
            return Response(image, media_type="image/jpeg", headers={"Cache-Control": "no-store"})
        except FileNotFoundError:
            pass
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


@app.post("/api/camera/{session_id}/command")
def camera_command(request: Request, session_id: UUID, action: Literal["capture", "settings"]):
    directory = _camera_directory(request, session_id)
    if directory:
        try:
            (directory / action).touch()
            return Response(status_code=204)
        except FileNotFoundError:
            pass
    raise HTTPException(status_code=404, detail="Camera session closed")


@app.post("/api/camera/{session_id}/tuning")
async def camera_tuning(
    request: Request,
    session_id: UUID,
    action: Literal["read", "sync", "set", "auto", "video", "load", "save", "tone", "driver"],
    fields: dict[str, str | float | bool | None],
):
    directory = _camera_directory(request, session_id)
    if directory is None:
        raise HTTPException(status_code=404, detail="ปิดกล้องแล้ว")

    request_id = uuid4().hex
    job = directory / f"tuning-request-{request_id}.json"
    response = directory / f"tuning-response-{request_id}.json"
    pending = job.with_suffix(".tmp")
    try:
        pending.write_text(json.dumps({"action": action, "fields": fields}, allow_nan=False), encoding="utf-8")
        pending.replace(job)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            try:
                result = json.loads(response.read_text(encoding="utf-8"))
            except FileNotFoundError:
                if not directory.is_dir():
                    raise HTTPException(status_code=404, detail="ปิดกล้องแล้ว")
                if await request.is_disconnected():
                    return Response(status_code=204)
                await asyncio.sleep(0.05)
            else:
                return JSONResponse(result, status_code=422 if "error" in result else 200)
        raise HTTPException(status_code=504, detail="กล้องยังไม่ตอบกลับ ลองอ่านค่าจากกล้องอีกครั้ง")
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="ปิดกล้องแล้ว")
    except ValueError:
        raise HTTPException(status_code=422, detail="ค่าตั้งกล้องไม่ถูกต้อง")
    finally:
        pending.unlink(missing_ok=True)
        job.unlink(missing_ok=True)
        response.unlink(missing_ok=True)


@app.post("/api/camera/capture")
async def capture_local_camera(request: Request, session_id: UUID, full_frame: bool = False):
    global _camera_session
    user = _camera_user(request)
    if not _camera_lock.acquire(blocking=False):
        return JSONResponse({"error": "หน้าต่างกล้องเปิดอยู่แล้ว"}, status_code=409)
    try:
        with tempfile.TemporaryDirectory(prefix="camera-", dir=SAVE_ROOT) as temporary:
            directory = Path(temporary)
            _camera_session = (session_id, user["username"], directory)
            output = directory / "capture.jpg"
            command = [
                sys.executable, "-B", "-X", "utf8", os.path.join(_HERE, "camera", "capture.py"),
                str(output), str(SAVE_ROOT / "camera_profiles"),
            ]
            if full_frame:
                command.append("--full-frame")
            deadline = time.monotonic() + 600
            worker = subprocess.Popen(
                command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
            )
            completed = asyncio.create_task(asyncio.to_thread(worker.communicate))
            try:
                while not completed.done():
                    if await request.is_disconnected():
                        return Response(status_code=204)
                    if time.monotonic() >= deadline:
                        return JSONResponse({"error": "หมดเวลารอการถ่ายภาพ กรุณาเปิดกล้องอีกครั้ง"}, status_code=408)
                    await asyncio.sleep(0.1)
            finally:
                if worker.poll() is None:
                    worker.kill()
                _, stderr = await asyncio.shield(completed)
            if worker.returncode != 0:
                reason = stderr.strip().splitlines()
                message = reason[-1] if reason else "เปิดหน้าต่างกล้องไม่สำเร็จ"
                return JSONResponse({"error": message}, status_code=503)
            if not output.is_file():
                return Response(status_code=204)
            return Response(output.read_bytes(), media_type="image/jpeg")
    except OSError as exc:
        print(f"Camera capture failed: {exc}")
        return JSONResponse({"error": "เปิดหน้าต่างกล้องไม่สำเร็จ"}, status_code=503)
    finally:
        _camera_session = None
        _camera_lock.release()


@app.get("/logo.png")
def serve_logo():
    return FileResponse(os.path.join(_HERE, "logo_transparent.png"), media_type="image/png")


@app.get("/login")
def login_page(request: Request):
    user = _current_user(request)
    if user:
        return RedirectResponse(url=auth.home_path(user), status_code=303)
    return _html("login.html")


@app.post("/api/login")
async def api_login(request: Request):
    try:
        body = await request.json()
    except Exception:
        body = {}
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    user = auth.authenticate(username, password)
    if not user:
        return JSONResponse({"error": "ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง"}, status_code=401)
    token = auth.create_session(user["username"])
    resp = JSONResponse({"status": "ok", "user": user, "home": auth.home_path(user)})
    resp.set_cookie(auth.SESSION_COOKIE, token, httponly=True, samesite="lax",
                    max_age=auth.SESSION_HOURS * 3600, path="/")
    return resp


@app.post("/api/logout")
def api_logout(request: Request):
    auth.delete_session(request.cookies.get(auth.SESSION_COOKIE))
    resp = JSONResponse({"status": "logged_out"})
    resp.delete_cookie(auth.SESSION_COOKIE, path="/")
    return resp


@app.get("/logout")
def logout_page(request: Request):
    auth.delete_session(request.cookies.get(auth.SESSION_COOKIE))
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(auth.SESSION_COOKIE, path="/")
    return resp


@app.get("/api/me")
def api_me(request: Request):
    user = _current_user(request)
    if not user:
        return JSONResponse({"error": "not logged in"}, status_code=401)
    return user


@app.get("/")
def serve_home(request: Request):
    user = _current_user(request)
    if user and auth.home_path(user) != "/":
        # user ที่มีสิทธิ์ส่วนเดียว → เข้าส่วนของตัวเองเลย
        return RedirectResponse(url=auth.home_path(user), status_code=303)
    return _page(request, "home.html")


@app.get("/intermediate")
def serve_intermediate(request: Request):
    return _page(request, "combine.html", "intermediate")


@app.get("/finished")
def serve_finished(request: Request):
    return _page(request, "finished.html", "finished")


if __name__ == "__main__":
    # ไม่ใช้ reload เป็นค่าเริ่มต้น: เพราะ reload=True ทำให้โหลดโมเดลทั้งหมด 2 รอบ
    # (รอบแรกตอนรัน main.py, รอบสองใน worker ของ reload) → เปิด server ช้าเป็นเท่าตัว
    # ถ้าต้องการ auto-reload ตอนแก้โค้ด: ตั้ง QC_RELOAD=1 ก่อนรัน
    _reload = os.environ.get("QC_RELOAD") == "1"
    _opts = dict(host=os.environ.get("QC_HOST", "127.0.0.1"), port=8080,
                 timeout_keep_alive=120, limit_max_requests=None,
                 h11_max_incomplete_event_size=104857600)  # 100MB
    if _reload:
        uvicorn.run("main:app", reload=True,
                    reload_dirs=[os.path.dirname(os.path.abspath(__file__))], **_opts)
    else:
        uvicorn.run(app, **_opts)   # ใช้ app ที่โหลดโมเดลไว้แล้ว ไม่โหลดซ้ำ
