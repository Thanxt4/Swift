from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from local_config import (
    MODEL_CONFIGS,
    MODEL_EXTENSIONS,
    MODEL_SETS,
    PROJECT_ROOT,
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

    ttk.Label(window, text="เลือกไฟล์ .pt หรือ .onnx สำหรับโมเดลของชุดสินค้าที่จะใช้").grid(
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

    fields = {}
    for row, (name, config) in enumerate(MODEL_CONFIGS.items(), start=1):
        default_path = config["path"] if Path(config["path"]).is_file() else ""
        path_var = fields[name] = tk.StringVar(window, value=saved_paths.get(name, default_path))
        sets = ", ".join(code for code, names in MODEL_SETS.items() if name in names)
        ttk.Label(window, text=f"{name} ({sets})").grid(row=row, column=0, sticky="w", padx=12, pady=3)
        ttk.Entry(window, textvariable=path_var, width=58).grid(row=row, column=1, sticky="ew")
        ttk.Button(window, text="Browse…", command=lambda var=path_var: browse(var)).grid(
            row=row, column=2, padx=12,
        )

    started = False

    def save_and_start():
        nonlocal started
        selection = {}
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
        row=len(fields) + 1, column=1, sticky="e", pady=12,
    )
    window.mainloop()
    return 0 if started else 1


if __name__ == "__main__":
    raise SystemExit(main())
