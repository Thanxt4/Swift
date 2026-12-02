from ultralytics import YOLO

def main():

    # อัปเกรดเป็น medium เพราะ barley เป็นวัตถุเล็ก ต้องการ feature extraction ที่ดีกว่า
    model = YOLO("yolo11s-seg.pt")

    results = model.train(

        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\combined_dataset_carrot_MJ2\data.yaml",

        imgsz=640,             # เพิ่มจาก 640 → 1280 เพราะ barley เม็ดเล็กมาก ต้องการ resolution สูง
        epochs=100,             # เพิ่มรอบ train เพราะ dataset เล็ก (114 ภาพ)
        batch=8,                # ลด batch เพราะ imgsz ใหญ่ขึ้น (ป้องกัน VRAM เต็ม)
        workers=2,
        device=0,
        patience=30,
        name="my_food_model_carrot_mj2",

        augment=True,

        # Color Augmentation — barley สีอ่อน/เหลือง ปรับ hsv_s ลงนิดนึงไม่ให้สีเพี้ยนเกิน
        hsv_h=0.015,   # ลดลง — ไม่ให้ hue ของ carrot วนไปใกล้ purple
        hsv_s=0.5,     # เพิ่มขึ้น — ให้โมเดลเรียนรู้ความต่างของ saturation ชัดขึ้น
        hsv_v=0.4,     # คงไว้

        # Geometry Augmentation
        degrees=180,             # ลดจาก 180 → 15 ให้ตรงกับที่ Roboflow augment ไว้ (±15°)
        scale=0.3,              # ลดลง (เดิม 0.5) เพราะ barley เล็กอยู่แล้ว zoom out เกินหายหมด
        fliplr=0.5,             # flip ซ้าย-ขวา โอเค
        flipud=0.3,             # flip บน-ล่าง ช่วยได้เพราะถ่ายจากมุมบน (top-down view)
        translate=0.1,          # เพิ่ม translation เล็กน้อย ช่วย generalize ตำแหน่ง

        # Object Augmentation — ปรับสำหรับวัตถุเล็ก
        mixup=0.0,        # ปิดเลย — ป้องกัน feature ปนกัน
        copy_paste=0.2,   # ลดลง — ลด risk paste instance ผิดบริบท

        # ปิด Mosaic ก่อนจบ ให้โมเดลจำ instance จริงๆ
        close_mosaic=15,        # เพิ่มเป็น 15 รอบ เพราะ epochs มากขึ้น

        # เพิ่ม overlap_mask สำหรับ instance ที่ซ้อนกัน
        overlap_mask=True,

        # optimizer และ lr tuning สำหรับ dataset เล็ก
        optimizer="AdamW",      # AdamW converge ได้ดีกว่า SGD กับ dataset เล็ก
        lr0=0.001,
        lrf=0.01,
        warmup_epochs=5,        # warmup นานขึ้นเพราะ epochs มากขึ้น
        weight_decay=0.001,   # เพิ่มจาก 0.0005 — ป้องกัน overfit บน feature สีเดียว
        dropout=0.1,          # เพิ่ม dropout ถ้า YOLO version รองรับ
    )

    # Export โมเดล
    model.export(format="onnx")

if __name__ == "__main__":
    main()