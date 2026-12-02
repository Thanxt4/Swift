from ultralytics import YOLO

def main():

    # อัปเกรดเป็น medium เพราะ barley เป็นวัตถุเล็ก ต้องการ feature extraction ที่ดีกว่า
    model = YOLO("yolo11s-seg.pt")

    results = model.train(

        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\Appetite-rawmat-FrenchBean-2\data.yaml",

        imgsz=640,             # เพิ่มจาก 640 → 1280 เพราะ barley เม็ดเล็กมาก ต้องการ resolution สูง
        epochs=120,             # เพิ่มรอบ train เพราะ dataset เล็ก (114 ภาพ)
        batch=8,                # ลด batch เพราะ imgsz ใหญ่ขึ้น (ป้องกัน VRAM เต็ม)
        workers=2,
        device=0,
        patience=30,
        name="my_food_model_MK2-Frenchbean-1",

        augment=True,

       
        hsv_h=0.01,
        hsv_s=0.2,
        hsv_v=0.4,

        degrees=180,           # top-down view หมุนได้ทุกมุม
        scale=0.3,
        fliplr=0.5,
        flipud=0.3,
        translate=0.1,

        mosaic=1.0,
        copy_paste=0.5,
        mixup=0.0,
        close_mosaic=15,
        overlap_mask=True,

        optimizer="AdamW",
        lr0=0.001,
        lrf=0.01,
        warmup_epochs=5,
        weight_decay=0.0005,
    )

    # Export โมเดล
    model.export(format="onnx")

if __name__ == "__main__":
    main()