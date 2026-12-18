import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SAVE_ROOT = Path(os.environ.get("QC_DATA_DIR", PROJECT_ROOT / "data")).expanduser().resolve()
DB_PATH = SAVE_ROOT / "qc_inspection.db"
MODEL_SELECTION = SAVE_ROOT / "models.json"
MODEL_EXTENSIONS = (".pt", ".onnx")

MODEL_CONFIGS = {
    "Potato Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_potato\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#1eecf7",
        "short":     "Potato",
    },
    "Peas Model": {
        "path":      r"F:\Update_swift\appetite\runs\detect\my_food_model_peas3\weights\best.onnx",
        "task":      "detect",
        "color_hex": "#27ae60",
        "short":     "Peas",
    },
    "Carrot Model": {
        "path":      r"F:\Update_swift\appetite\runs\detect\my_food_model_carrot1\weights\best.pt",
        "task":      "detect",
        "color_hex": "#ff9422",
        "short":     "Carrot",
    },
    "French Bean Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_MK2-Frenchbean-1\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#00e676",
        "short":     "FrenchBean",
    },
    "French Bean MA2 Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_FrechBean15\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#00e676",
        "short":     "FrenchBean",
    },
    "Barley Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_M1-Barley-new-14\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#f5c518",
        "short":     "Barley",
    },
    "Sweetpotato Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_SweetPotato_MF12\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#ff7043",
        "short":     "Sweetpotato",
    },
    "Apple Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_M1-Apple-32\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#e53935",
        "short":     "Apple",
    },
    "PurplePotato Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_purplepotato4\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#8e44ad",
        "short":     "PurplePotato",
    },
    "PurplePotato MK2 Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_MK2-PurplePotato\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#8e44ad",
        "short":     "PurplePotato",
    },
    "Carrot MJ2 Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_carrot_mj211\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#ff9422",
        "short":     "Carrot",
    },
    "RedRice Model": {
        "path":      r"F:\Update_swift\appetite\runs\segment\my_food_model_redrice6\weights\best.onnx",
        "task":      "segment",
        "color_hex": "#c0392b",
        "short":     "RedRice",
    },
}

MODEL_SETS = {
    "MI3": ["Potato Model", "Peas Model", "Carrot Model"],
    "MA2": ["Carrot Model", "French Bean MA2 Model"],
    "MF1": ["Barley Model", "Sweetpotato Model", "Apple Model"],
    "MJ2": ["PurplePotato Model", "Peas Model", "Carrot MJ2 Model"],
    "MK2": ["RedRice Model", "PurplePotato MK2 Model", "French Bean Model"],
    "MH1": [],   # ไม่มีการ detect เลย — ถ่ายรูป + กรอกน้ำหนักไก่ / total weight เท่านั้น
    "MB1": ["Carrot Model", "Barley Model"],   # MB1: AI auto-count Carrot + Barley จากภาพเดียว (เหมือน MI3/MA2/MJ2/MK2) — ไม่มีเกรด, มีแค่ชั่งน้ำหนักไก่/รวม
}

MP1_INGREDIENTS = {
    "french_bean": "French Bean Model",
    "purple_potato": "PurplePotato Model",
    "pumpkin": "Pumpkin Model",
    "brown_rice": "Brown Rice Model",
}

FINISHED_MODEL_SETS = {
    code: MODEL_SETS[code] for code in ("MA2", "MB1", "MF1", "MI3", "MJ2", "MK2")
}
FINISHED_MODEL_SETS["MP1"] = list(MP1_INGREDIENTS.values())

FINISHED_MODEL_CONFIGS = {
    **MODEL_CONFIGS,
    "Pumpkin Model": {"short": "Pumpkin", "color_hex": "#ff9822"},
    "Brown Rice Model": {"short": "BrownRice", "color_hex": "#b08b57"},
}


def find_finished_model_files():
    directories = (PROJECT_ROOT / "model", Path.home() / "Downloads" / "Model")
    found = {}
    for code in FINISHED_MODEL_SETS:
        for directory in directories:
            model = directory / f"{code}_best.pt"
            if model.is_file():
                found[code] = str(model)
                break
    return found


def read_model_selection():
    try:
        selection = json.loads(MODEL_SELECTION.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(selection, dict) or not all(isinstance(path, str) for path in selection.values()):
        raise ValueError("Expected model names and paths in models.json")
    return selection


def save_model_selection(selection):
    SAVE_ROOT.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=SAVE_ROOT, mode="w", encoding="utf-8", delete=False) as file:
        pending = Path(file.name)
    try:
        pending.write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(MODEL_SELECTION)
    finally:
        pending.unlink(missing_ok=True)
