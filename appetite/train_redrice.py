from ultralytics import YOLO

def main():

    # อัปเกรดเป็น medium เพราะ barley เป็นวัตถุเล็ก ต้องการ feature extraction ที่ดีกว่า
    model = YOLO("yolo11s-seg.pt")

    results = model.train(

        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\dataset_2\data.yaml",

        imgsz=640,             # เพิ่มจาก 640 → 1280 เพราะ barley เม็ดเล็กมาก ต้องการ resolution สูง
        epochs=80,             # เพิ่มรอบ train เพราะ dataset เล็ก (114 ภาพ)
        batch=8,                # ลด batch เพราะ imgsz ใหญ่ขึ้น (ป้องกัน VRAM เต็ม)
        workers=2,
        device=0,
        patience=50,
        name="my_food_model_redrice",

        augment=True,

        # Color Augmentation — barley สีอ่อน/เหลือง ปรับ hsv_s ลงนิดนึงไม่ให้สีเพี้ยนเกิน
        hsv_h=0.015,             # เพิ่มนิดนึง ให้หัด detect ใน hue ที่หลากหลาย
        hsv_s=0.3,              # ลดลง (เดิม 0.4) เพราะ barley สีซีด ถ้า saturate เกินจะจำสีผิด
        hsv_v=0.4,              # เพิ่ม brightness variation เพราะแสงในภาพจริงต่างกันมาก

        # Geometry Augmentation
        degrees=15,             # ลดจาก 180 ให้ตรงกับที่ Roboflow augment ไว้
        scale=0.3,              # ลดลง (เดิม 0.5) เพราะ barley เล็กอยู่แล้ว zoom out เกินหายหมด
        fliplr=0.5,             # flip ซ้าย-ขวา โอเค
        flipud=0.3,             # flip บน-ล่าง ช่วยได้เพราะถ่ายจากมุมบน (top-down view)
        translate=0.1,          # เพิ่ม translation เล็กน้อย ช่วย generalize ตำแหน่ง

        # Object Augmentation — ปรับสำหรับวัตถุเล็ก
        mosaic=0.8,
        copy_paste=0.5,         # เพิ่มขึ้น (เดิม 0.3) — สำคัญมากสำหรับ dataset เล็ก ช่วย paste instance เพิ่ม
        mixup=0.0,              # ปิด mixup — ทำให้ barley เม็ดเล็กๆ หายไปในภาพ blend กัน
        shear=0.0,
        perspective=0.0,
        
        # ปิด Mosaic ก่อนจบ ให้โมเดลจำ instance จริงๆ
        close_mosaic=15,        # เพิ่มเป็น 15 รอบ เพราะ epochs มากขึ้น

        # เพิ่ม overlap_mask สำหรับ instance ที่ซ้อนกัน
        overlap_mask=True,

        # optimizer และ lr tuning สำหรับ dataset เล็ก
        optimizer="AdamW",      # AdamW converge ได้ดีกว่า SGD กับ dataset เล็ก
        lr0=0.001,
        lrf=0.01,
        warmup_epochs=5,        # warmup นานขึ้นเพราะ epochs มากขึ้น
        weight_decay=0.0005,
    )

    # Export โมเดล
    model.export(format="onnx")

if __name__ == "__main__":
    main()