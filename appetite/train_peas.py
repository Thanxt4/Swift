from ultralytics import YOLO

def main():
    # 1. โหลดโมเดลเริ่มต้น (Pre-trained weights)
    # yolo11n (nano), yolo11s (small), yolo11m (medium), yolo11l (large), yolo11x (extra)
    model = YOLO("yolo11s-seg.pt") 

    # 2. สั่ง Train
    results = model.train(
        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\MI3-Peas-1\data.yaml",  # ชื่อไฟล์ config ที่สร้างในข้อ 2
        epochs=100,                # จำนวนรอบการเทรน (แนะนำ 50-100 สำหรับ data น้อย)
        # imgsz=640,                 # ขนาดรูปภาพ (ปกติใช้ 640)
        batch=8,                  # จำนวนรูปต่อรอบ (ลดลงเหลือ 8 หรือ 4 ถ้า VRAM การ์ดจอไม่พอ)
        device=0,                  # ใช้ GPU (ถ้าไม่มีให้ใส่ 'cpu')
        patience=20,               # ถ้าผลไม่ดีขึ้น 20 รอบ ให้หยุดก่อน (Early Stopping)
        name="my_food_model_peas",      # ชื่อโฟลเดอร์ที่จะบันทึกผลลัพธ์
        augment=True,               # เปิด Data Augmentation เพื่อให้โมเดลเก่งขึ้น
        
        hsv_h=0.010,         # ลดลง (กันสีเพี้ยนเกิน)
        hsv_s=0.4,           # ลดลง
        hsv_v=0.3,           # ลดลง
    )

    # 3. Export โมเดลไปใช้งานจริง (จะได้ไฟล์ best.pt)
    model.export(format="onnx") # หรือ export เป็น format อื่นได้ เช่น 'tflite'

if __name__ == "__main__":
    main()