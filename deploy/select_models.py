from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from local_config import (
    MODEL_CONFIGS,
    MODEL_EXTENSIONS,
    FINISHED_MODEL_SETS,
    PROJECT_ROOT,
    find_finished_model_files,
    read_model_selection,
    save_model_selection,
)


def main():
    window = tk.Tk()
    window.title("Swift QC - เลือกไฟล์โมเดล")
    window.columnconfigure(1, weight=1)
    try:
        saved_paths = read_model_selection()
    except (OSError, ValueError) as exc:
        messagebox.showerror("Swift QC", f"อ่านไฟล์ตั้งค่าโมเดลไม่ได้: {exc}", parent=window)
        saved_paths = {}

    ttk.Label(window, text="Finished Product · เลือกไฟล์ .pt หรือ .onnx หนึ่งไฟล์ต่อผลิตภัณฑ์ที่ใช้ AI").grid(
        row=0, column=0, columnspan=3, sticky="w", padx=12, pady=12,
    )

    def browse(path_var):
        current = Path(path_var.get())
        path = filedialog.askopenfilename(
            parent=window,
            title="เลือกไฟล์โมเดล YOLO",
            initialdir=current.parent if current.is_file() else PROJECT_ROOT,
            filetypes=[("YOLO weights", ("*.pt", "*.onnx"))],
        )
        if path:
            path_var.set(path)

    automatic_paths = find_finished_model_files()
    fields = {}
    for row, (name, ingredients) in enumerate(FINISHED_MODEL_SETS.items(), start=1):
        ttk.Label(window, text=name).grid(row=row, column=0, sticky="w", padx=12, pady=3)
        legacy_paths = {saved_paths.get(key, MODEL_CONFIGS.get(key, {}).get("path", "")) for key in ingredients}
        default_path = next(iter(legacy_paths)) if len(legacy_paths) == 1 else ""
        if not Path(default_path).is_file():
            default_path = ""
        path_var = fields[name] = tk.StringVar(window, value=automatic_paths.get(name, saved_paths.get(name, default_path)))
        automatic = name in automatic_paths
        ttk.Entry(window, textvariable=path_var, width=58, state="readonly" if automatic else "normal").grid(
            row=row, column=1, sticky="ew",
        )
        if not automatic:
            ttk.Button(window, text="Browse…", command=lambda var=path_var: browse(var)).grid(
                row=row, column=2, padx=12,
            )

    started = False

    def save_and_start():
        nonlocal started
        selection = {key: path for key, path in saved_paths.items() if key not in FINISHED_MODEL_SETS}
        for name, field in fields.items():
            value = field.get().strip().strip('"')
            if not value:
                continue
            path = Path(value).expanduser().resolve()
            if path.suffix.lower() not in MODEL_EXTENSIONS or not path.is_file():
                messagebox.showerror("Swift QC", f"{name}: กรุณาเลือกไฟล์ .pt หรือ .onnx ที่มีอยู่จริง", parent=window)
                return
            selection[name] = str(path)
        try:
            save_model_selection(selection)
        except OSError as exc:
            messagebox.showerror("Swift QC", f"บันทึกไฟล์ตั้งค่าไม่ได้: {exc}", parent=window)
            return
        started = True
        window.destroy()

    ttk.Button(window, text="บันทึกและเปิดเซิร์ฟเวอร์", command=save_and_start).grid(
        row=len(FINISHED_MODEL_SETS) + 1, column=1, sticky="e", pady=12,
    )
    window.mainloop()
    return 0 if started else 1


if __name__ == "__main__":
    raise SystemExit(main())
