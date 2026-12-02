from ultralytics import YOLO

def main():

    # โหลดโมเดลเริ่มต้น
    model = YOLO("yolo11s-seg.pt")

    # Train โมเดล
    results = model.train(

        data=r"C:\Users\49553\Desktop\AI Rawmat\appetite\Appetite-rawmat-carrot-1\data.yaml",

        epochs=50,

        # imgsz=768,        # ลดจาก 960 เพื่อไม่ให้ VRAM เต็ม
     
        batch=16,
        workers=2,                                        
        device=0,                   
        patience=30,         
        name="my_food_model_carrot",

        augment=True,

        # color augmentation
        hsv_h=0.005,
        hsv_s=0.4,
        hsv_v=0.3,

        # object augmentation
        mosaic=0.5,
        copy_paste=0.3,
        mixup=0.2,

        # geometry augmentation
        degrees=180,
        scale=0.5,
        close_mosaic=10
    )

    # export โมเดลไปใช้จริง
    model.export(format="onnx")

if __name__ == "__main__":
    main()