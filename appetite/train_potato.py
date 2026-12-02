from ultralytics import YOLO

def main():
    # 1. โหลดโมเดลเริ่มต้น (ใช้ Medium Model ตามแครอท)
    model = YOLO("yolo11s-seg.pt") 

    # 2. สั่ง Train โดยใช้การตั้งค่าแบบละเอียด
    results = model.train(
        # Path ของมันฝรั่ง
        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\Appetite-rawmat-potato-2\data.yaml",
        
        epochs=90,
        batch=16,
        workers=2,                                        
        device=0,                   
        patience=30,                # รอ 30 รอบถ้าไม่ดีขึ้นค่อยหยุด (เท่ากับแครอท)
        name="my_food_model_potato", # ชื่อโฟลเดอร์เก็บผลลัพธ์
        
        augment=True,               # เปิดระบบเพิ่มข้อมูลอัจฉริยะ

        # เพิ่ม augmentation ด้านรูปร่าง เพื่อให้แยก shape ได้ดีขึ้น
        degrees=180,
        scale=0.5,
        fliplr=0.5,
        flipud=0.5,

        # เพิ่ม erasing เพื่อให้โมเดลไม่ยึด texture มากเกินไป
        erasing=0.4,        # ← เพิ่มใหม่

        hsv_h=0.015,        # ← เพิ่มขึ้นเล็กน้อย ให้ robust กับสีขาว/ครีม
        hsv_s=0.5,
        hsv_v=0.4,

        # Object Augmentation (ช่วยให้โมเดลแยกแยะวัตถุที่ซ้อนกันได้ดีขึ้น)
        mosaic=1.0,
        copy_paste=0.3,
        mixup=0.2,

        # Geometry Augmentation (หมุนและขยายภาพเพื่อให้ AI เก่งขึ้นในทุกมุมมอง)
        degrees=180,
        scale=0.5,

        # ปิด Mosaic ใน 10 รอบสุดท้ายเพื่อให้โมเดลเก็บรายละเอียดขอบวัตถุได้แม่นยำ
        close_mosaic=10
    )

    # 3. Export โมเดลไปใช้งานจริงในรูปแบบ ONNX
    model.export(format="onnx")

if __name__ == "__main__":
    main()